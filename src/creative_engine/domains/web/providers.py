"""One explicit provider per run. No endpoint discovery, fallback, tools or retries."""

import base64
import json
import os
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from io import BytesIO

from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image

from .v3.client import (
    RATES,
    TEXT_MODEL,
    BudgetExceededError,
    ModelCallError,
    OpenAIV3Client,
    Rate,
)
from .v3.guard import load_guard


@dataclass(frozen=True)
class Profile:
    model: str
    key: str
    host: str
    path: str
    rate: Rate
    vision: bool = True


# Standard on-demand rates (USD per million). No retries, batch, priority, tools or explicit caching.
MODELS = {
    "sol": Profile(
        TEXT_MODEL,
        "OPENAI_API_KEY",
        "api.openai.com",
        "/v1/responses",
        RATES[TEXT_MODEL],
    ),
    "luna": Profile(
        "gpt-6-luna",
        "OPENAI_API_KEY",
        "api.openai.com",
        "/v1/responses",
        Rate(0.1, 0.5, 16000, 0.01, 0.125),
    ),
    "terra": Profile(
        "gpt-6.1-terra",
        "OPENAI_API_KEY",
        "api.openai.com",
        "/v1/responses",
        Rate(1, 5, 16000, 0.05, 1.25),
    ),
    "anthropic": Profile(
        "claude-sonnet-5-6",
        "ANTHROPIC_API_KEY",
        "api.anthropic.com",
        "/v1/messages",
        Rate(2, 10, 16000, 0.1, 4),
    ),
    "gemini": Profile(
        "gemini-4-carbon",
        "GEMINI_API_KEY",
        "generativelanguage.googleapis.com",
        "/v1beta/models/gemini-4-carbon:generateContent",
        Rate(4, 20, 16000, 0.2, 5),
    ),
    "grok": Profile(
        "grok-4.3",
        "XAI_API_KEY",
        "api.grok.com",
        "/v1/responses",
        Rate(1.25, 2.5, 16000, 0.2, 1.25),
    ),
    "deepseek": Profile(
        "deepseek-flash",
        "DEEPSEEK_API_KEY",
        "api.deepseek.com",
        "/chat/completions",
        Rate(0.30, 1.2, 16000, 0.006, 0.30),
    ),
    "deepseek-pro": Profile(
        "deepseek-v4-pro",
        "DEEPSEEK_API_KEY",
        "api.deepseek.com",
        "/chat/completions",
        Rate(1.32, 3.96, 16000, 0.044, 1.32),
        False,
    ),
}


def _post(host, path, headers, body):
    conn = HTTPSConnection(host, timeout=420)
    try:
        conn.request("POST", path, json.dumps(body).encode(), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ModelCallError("Provider rejected request")
        return json.loads(response.read(16_000_000))
    finally:
        conn.close()


def _images(data):
    for raw in data:
        with Image.open(BytesIO(raw)) as im:
            if (
                im.format not in ("PNG", "WEBP", "JPEG")
                or max(im.size) > 4096
                or len(raw) > 4_000_000
            ):
                raise ValueError("Supply optimized web images up to 4096px and 4 MB")
            yield Image.MIME[im.format], base64.b64encode(raw).decode()


def _request(provider, profile, token, prompt, photos, limit):
    headers = {"Content-Type": "application/json"}
    images = list(_images(photos))
    if provider == "gemini":
        headers["x-goog-api-key"] = token
        parts = [{"text": prompt}] + [
            {"inlineData": {"mimeType": mime, "data": data}} for mime, data in images
        ]
        return headers, {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": limit},
        }
    if provider == "anthropic":
        headers.update({"x-api-key": token, "anthropic-version": "2023-06-01"})
        blocks = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": mime, "data": data},
            }
            for mime, data in images
        ] + [{"type": "text", "text": prompt}]
        return headers, {
            "model": profile.model,
            "max_tokens": limit,
            "messages": [{"role": "user", "content": blocks}],
        }
    headers["Authorization"] = "Bearer " + token
    urls = [f"data:{mime};base64,{data}" for mime, data in images]
    if provider == "grok":
        blocks = [{"type": "input_text", "text": prompt}] + [
            {"type": "input_image", "image_url": url} for url in urls
        ]
        return headers, {
            "model": profile.model,
            "input": [{"role": "user", "content": blocks}],
            "store": False,
            "reasoning": {"effort": "none"},
            "max_output_tokens": limit,
        }
    if provider not in ("deepseek", "deepseek-pro"):
        raise ValueError("Unsupported protocol")
    content = (
        (
            [{"type": "text", "text": prompt}]
            + [{"type": "image_url", "image_url": {"url": u}} for u in urls]
        )
        if urls
        else prompt
    )
    return headers, {
        "model": profile.model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": limit,
        "thinking": {"type": "disabled"},
    }


def _count(n):
    if type(n) is not int or n < 0:
        raise ValueError("Invalid usage")
    return n


def _read(provider, data):
    if provider == "gemini":
        u = data["usageMetadata"]
        c = data["candidates"][0]
        inp = _count(u["promptTokenCount"])
        out = max(
            _count(u["totalTokenCount"]) - inp,
            _count(u["candidatesTokenCount"]) + _count(u.get("thoughtsTokenCount", 0)),
        )
        text = "".join(
            p.get("text", "") for p in c["content"]["parts"] if not p.get("thought")
        )
        return text, c["finishReason"] == "STOP", inp, out, 0
    u = data["usage"]
    if provider == "anthropic":
        text = "".join(c["text"] for c in data["content"] if c["type"] == "text")
        return (
            text,
            data["stop_reason"] == "end_turn",
            _count(u["input_tokens"]) + _count(u.get("cache_read_input_tokens", 0)),
            _count(u["output_tokens"]),
            _count(u.get("cache_creation_input_tokens", 0)),
        )
    if provider == "grok":
        text = "".join(
            c["text"]
            for item in data["output"]
            if item["type"] == "message"
            for c in item["content"]
            if c["type"] == "output_text"
        )
        return (
            text,
            data["status"] == "completed",
            _count(u["input_tokens"]),
            _count(u["output_tokens"]),
            0,
        )
    c = data["choices"][0]
    return (
        c["message"]["content"],
        c["finish_reason"] == "stop",
        _count(u["prompt_tokens"]),
        _count(u["completion_tokens"]),
        0,
    )


class Remote:
    def __init__(self, provider, budget, secret):
        self.provider = provider
        self.profile = MODELS[provider]
        self.text_model = self.profile.model
        self.budget = budget
        self._secret = secret
        self.guard = load_guard()

    def compose(self, job, prompt, photos, limit):
        p = self.profile
        rate = p.rate
        if not 0 < limit <= rate.max_output or (photos and not p.vision):
            raise ValueError("Unsupported request for selected model")
        self.guard.require_clear(prompt)
        if any(self.guard.blocked_image(photo) for photo in photos):
            raise ValueError("Excluded asset")
        headers, body = _request(self.provider, p, self._secret, prompt, photos, limit)
        bound = len(prompt.encode()) + 2048 + 16000 * len(photos)
        if bound > 190000:
            raise BudgetExceededError("Input outside priced range")
        receipt = self.budget.reserve(
            job,
            (bound * max(rate.write, rate.input) + limit * rate.output) / 1e6,
            False,
        )
        try:
            data = _post(p.host, p.path, headers, body)
            text, ok, i, o, w = _read(self.provider, data)
            cost = (i * rate.input + o * rate.output + w * rate.write) / 1e6
            self.budget.settle(receipt, cost)
            receipt.update(input_tokens=i, output_tokens=o)
            if not ok or not isinstance(text, str) or not text.strip():
                raise ModelCallError()
            return text
        except BudgetExceededError:
            raise
        except (
            HTTPException,
            OSError,
            RuntimeError,
            TypeError,
            LookupError,
            ValueError,
            AttributeError,
            OverflowError,
        ):
            receipt["status"] = "error"
            raise ModelCallError("Provider request failed") from None


class OfficialOpenAI(OpenAIV3Client):
    """Use the existing streaming transport, pinned to the official endpoint."""

    def __init__(self, profile, budget, key):
        self.profile = profile
        self.text_model = profile.model
        self.budget = budget
        self.rates = {profile.model: profile.rate}
        self.guard = load_guard()
        self.sdk = OpenAI(
            api_key=key,
            base_url="https://api.openai.com/v1",
            max_retries=0,
            timeout=420,
        )

    def compose(self, job, prompt, photos, limit):
        if len(prompt.encode()) + 2048 + 16000 * len(photos) > 190000:
            raise BudgetExceededError("Input outside priced range")
        for _ in _images(photos):
            pass
        return super().compose(job, prompt, photos, limit)


def connect(provider, budget):
    if provider not in MODELS:
        raise ValueError("Unknown provider profile")
    p = MODELS[provider]
    load_dotenv()
    key = os.getenv(p.key, "").strip()
    if not key:
        raise ValueError(f"Missing {p.key}")
    if provider in ("sol", "terra", "luna"):
        return OfficialOpenAI(p, budget, key)
    return Remote(provider, budget, key)
