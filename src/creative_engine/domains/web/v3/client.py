"""Single-attempt model calls with a shared, pre-debited per-run budget."""

import base64
from dataclasses import dataclass, field
from math import isfinite
from threading import Lock

from openai import OpenAI, OpenAIError

from ....llm_client import BudgetExceededError, load_model_endpoint
from .guard import HoldoutViolation, load_guard
from .schema import Inspection, V3CommissionPlan

TEXT_MODEL = "gpt-6.2-sol"
IMAGE_MODEL = "gpt-image-2.6-flare"


class UnknownModelPricingError(ValueError):
    pass


class ModelCallError(RuntimeError):
    pass


@dataclass(frozen=True)
class Rate:
    # USD per million tokens, using the project's Round 07 accounting schedule.
    input: float
    output: float
    max_output: int
    cached: float
    write: float
    image: bool = False

    def __post_init__(self):
        if self.max_output <= 0 or not all(
            isfinite(v) and v > 0
            for v in (self.input, self.output, self.cached, self.write)
        ):
            raise UnknownModelPricingError("Invalid model rate")

    def cost(self, usage):
        details = usage.get("input_tokens_details", {})
        cached = details.get("cached_tokens", 0)
        writes = details.get("cache_write_tokens", 0)
        total = usage["input_tokens"]
        output = usage["output_tokens"]
        # Arithmetic would silently turn a boolean token count into an integer.
        if not all(type(v) is int and v >= 0 for v in (total, output, cached, writes)):
            raise ValueError("Invalid usage")
        regular = total - cached - writes
        if regular < 0:
            raise ValueError("Invalid usage")
        return (
            regular * self.input
            + cached * self.cached
            + writes * self.write
            + output * self.output
        ) / 1e6


RATES = {
    TEXT_MODEL: Rate(2, 10, 16000, 0.1, 2.5),
    IMAGE_MODEL: Rate(5, 30, 15000, 5, 5, image=True),
}


@dataclass
class V3Budget:
    max_usd: float = 3.0
    max_total_calls: int = 8
    max_image_calls: int = 2
    total_calls: int = field(default=0, init=False)
    image_calls: int = field(default=0, init=False)
    spent_usd: float = field(default=0, init=False)
    receipts: list = field(default_factory=list, init=False)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)

    def reserve(self, job, amount, image):
        with self._lock:
            if (
                self.total_calls >= self.max_total_calls
                or (image and self.image_calls >= self.max_image_calls)
                or not isfinite(self.max_usd)
                or not isfinite(amount)
                or amount <= 0
                or self.spent_usd + amount > self.max_usd
            ):
                raise BudgetExceededError("Web generation budget exhausted")
            self.spent_usd += amount
            self.total_calls += 1
            self.image_calls += int(image)
            receipt = {"job": job, "reserved_usd": amount, "status": "reserved"}
            self.receipts.append(receipt)
            return receipt

    def settle(self, receipt, actual):
        with self._lock:
            self.spent_usd += actual - receipt["reserved_usd"]
            receipt.update(actual_usd=actual, status="completed")
            if actual > receipt["reserved_usd"]:
                raise BudgetExceededError("Usage exceeded configured reservation")


class OpenAIV3Client:
    def __init__(
        self,
        budget,
        *,
        text_model=TEXT_MODEL,
        image_model=IMAGE_MODEL,
        rates=None,
        guard=None,
    ):
        self.budget = budget
        self.guard = guard or load_guard()
        self.rates = RATES if rates is None else rates
        for model, image in ((text_model, False), (image_model, True)):
            if model not in self.rates or self.rates[model].image != image:
                raise UnknownModelPricingError("Missing model pricing")
        self.text_model, self.image_model = text_model, image_model
        try:
            base_url, api_key = load_model_endpoint()
            if not api_key or not api_key.strip():
                raise ModelCallError("Model client unavailable")
            self.sdk = OpenAI(
                base_url=base_url, api_key=api_key, max_retries=0, timeout=420
            )
        except (OpenAIError, ValueError, TypeError, OSError, RuntimeError):
            raise ModelCallError("Model client unavailable") from None

    def _stream_response(self, content, limit, *, inspection=False):
        deltas = []
        options = {}
        if inspection:
            # Strict output requires every field, even when local validation has a default.
            schema = Inspection.model_json_schema()
            schema["required"] = list(schema["properties"])
            schema["properties"]["defects"].pop("default", None)
            options["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": "art_inspection",
                    "strict": True,
                    "schema": schema,
                }
            }
        try:
            with self.sdk.responses.create(
                model=self.text_model,
                input=[{"role": "user", "content": content}],
                max_output_tokens=limit,
                store=False,
                reasoning={"effort": "medium"},
                service_tier="default",
                stream=True,
                **options,
            ) as stream:
                for event in stream:
                    if event.type == "response.output_text.delta":
                        deltas.append(event.delta)
                    elif event.type in (
                        "response.completed",
                        "response.incomplete",
                        "response.failed",
                    ):
                        if event.response is None:
                            break
                        return (
                            event.type.removeprefix("response."),
                            event.response,
                            deltas,
                        )
        except BudgetExceededError:
            raise
        except Exception:  # noqa: BLE001 - redact SDK transport details
            # Transport errors during iteration can include raw response data.
            raise ModelCallError from None
        raise ModelCallError

    def _call(self, job, prompt, limit, art=None, *, image=False, additional=()):
        self.guard.require_clear(prompt)
        photos = (() if art is None else (art,)) + tuple(additional)
        if any(self.guard.blocked_image(data) for data in photos):
            raise HoldoutViolation("Excluded asset")
        model = self.image_model if image else self.text_model
        rate = self.rates[model]
        if not 0 < limit <= rate.max_output:
            raise BudgetExceededError("Invalid output token limit")
        # Byte upper bound for text, plus framing and a high-detail allowance per image.
        tokens = len(prompt.encode()) + 2048 + 16000 * len(photos)
        reserve = (
            tokens * max(rate.input, rate.cached, rate.write) + limit * rate.output
        ) / 1e6
        receipt = self.budget.reserve(job, reserve, image)
        status = None
        try:
            if image:
                response = self.sdk.images.generate(
                    model=model,
                    prompt=prompt,
                    size="1536x1024",
                    quality="medium",
                    output_format="webp",
                    output_compression=93,
                    n=1,
                )
            else:
                content = [{"type": "input_text", "text": prompt}]
                for picture in photos:
                    mime = (
                        "jpeg"
                        if picture.startswith(b"\xff\xd8")
                        else "png"
                        if picture.startswith(b"\x89PNG")
                        else "webp"
                    )
                    uri = (
                        f"data:image/{mime};base64,"
                        + base64.b64encode(picture).decode()
                    )
                    content.append(
                        {"type": "input_image", "image_url": uri, "detail": "high"}
                    )
                status, response, deltas = self._stream_response(
                    content, limit, inspection=job == "inspect"
                )
            usage = getattr(response, "usage", None)
            if usage is not None:
                self.budget.settle(receipt, rate.cost(usage.model_dump()))
            else:
                receipt["status"] = "unmetered"
            if image:
                return base64.b64decode(response.data[0].b64_json, validate=True)
            if (
                status != "completed"
                or getattr(response, "status", "completed") != "completed"
            ):
                raise ModelCallError
            text = getattr(response, "output_text", None) or "".join(deltas)
            if not isinstance(text, str) or not text:
                raise ModelCallError
            return text
        except BudgetExceededError:
            raise
        except (
            OpenAIError,
            ValueError,
            TypeError,
            OSError,
            RuntimeError,
            AttributeError,
            LookupError,
            OverflowError,
        ):
            receipt["status"] = "error"
            raise ModelCallError("Model request failed") from None
        finally:
            # Settlement can mark even a rejected response completed or raise on overrun.
            if status in ("incomplete", "failed"):
                receipt["status"] = status

    def plan(self, prompt):
        return V3CommissionPlan.model_validate_json(self._call("plan", prompt, 4000))

    def generate_image(self, prompt):
        return self._call(
            "art", prompt, self.rates[self.image_model].max_output, image=True
        )

    def inspect_image(self, prompt, art):
        return Inspection.model_validate_json(self._call("inspect", prompt, 1200, art))

    def render(self, prompt, art):
        return self._call("render", prompt, 16000, art)

    def compose(self, job, prompt, photos, limit):
        """Use the same stream, holdout guard and pre-debited budget for multi-image work."""
        return self._call(job, prompt, limit, additional=photos)
