import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from creative_engine.domains.web import providers as api
from creative_engine.domains.web.v3.client import (
    BudgetExceededError,
    ModelCallError,
    V3Budget,
)


@pytest.mark.parametrize(
    "provider,expected",
    [
        ("anthropic", "api.anthropic.com"),
        ("gemini", "generativelanguage.googleapis.com"),
        ("grok", "api.grok.com"),
        ("deepseek", "api.deepseek.com"),
    ],
)
def test_wire(provider, expected, monkeypatch):
    profile = api.MODELS[provider]
    monkeypatch.setenv(profile.key, "local-fake")
    monkeypatch.setenv("LLM_BASE_URL", "https://unrelated.invalid")
    sent = []

    def wire(host, path, headers, body):
        sent.append((host, path, headers, body))
        return reply(provider)

    monkeypatch.setattr(api, "_post", wire)
    client = api.connect(provider, V3Budget(1))
    assert client.compose("test", "Brief", [], 500) == "hello"
    host, path, headers, body = sent[0]
    assert host == expected and profile.model in str(body) + path
    assert "local-fake" in str(headers) and "local-fake" not in str(
        client.budget.receipts
    )
    assert client.budget.total_calls == 1 and 0 < client.budget.spent_usd < 0.01


def reply(provider):
    if provider == "anthropic":
        return {
            "content": [{"type": "thinking"}, {"type": "text", "text": "hello"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 100, "output_tokens": 90},
        }
    if provider == "gemini":
        return {
            "candidates": [
                {"finishReason": "STOP", "content": {"parts": [{"text": "hello"}]}}
            ],
            "usageMetadata": {
                "promptTokenCount": 100,
                "totalTokenCount": 190,
                "candidatesTokenCount": 60,
                "thoughtsTokenCount": 30,
            },
        }
    if provider == "grok":
        return {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": "hello"}],
                }
            ],
            "usage": {"input_tokens": 100, "output_tokens": 90},
        }
    return {
        "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 90},
    }


def test_not_silent(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(
        api, "_post", lambda *a: (_ for _ in ()).throw(RuntimeError("secret"))
    )
    with pytest.raises(ValueError):
        api.connect("unknown", V3Budget())
    with pytest.raises(BudgetExceededError):
        api.connect("gemini", V3Budget(0.0001)).compose("test", "brief", [], 500)
    c = api.connect("gemini", V3Budget())
    with pytest.raises(ModelCallError, match="^Provider request failed$"):
        c.compose("test", "brief", [], 500)
    assert c.budget.spent_usd == c.budget.receipts[0]["reserved_usd"]


def test_discover_reader_paths():
    from creative_engine.domains.web.audit import discover

    html = '<a href="#river">River</a><article id="river">Life</article><a href="#river">Again</a>'
    paths = discover(html)
    assert paths[0].steps[0].visible == "#river"
    assert paths[0].steps[0].fragment == "#river"


def test_saved_best_and_missing_review():
    from creative_engine.domains.web.automatic import eligible, preferred

    good = {"errors": [], "review": {"decision": "accept", "critical": []}}
    assert eligible(good)
    assert not eligible({"errors": []})
    assert not eligible(dict(good, errors=["overflow"]))
    assert not eligible(
        {"errors": [], "review": {"decision": "accept", "critical": ["cropped face"]}}
    )
    assert preferred(good, dict(good, errors=["regression"])) == good


def _job(tmp_path):
    from io import BytesIO

    from PIL import Image

    stream = BytesIO()
    Image.new("RGB", (80, 60), "green").save(stream, "JPEG")
    (tmp_path / "image.jpg").write_bytes(stream.getvalue())
    path = tmp_path / "job.json"
    path.write_text(
        json.dumps(
            {
                "brief": "Forest",
                "pictures": [
                    {"file": "image.jpg", "credit": "Own work", "description": "A tree"}
                ],
                "references": [
                    {
                        "url": "https://example.org",
                        "desktop": "Side",
                        "phone": "Above",
                        "limitation": "Example",
                    }
                ],
            }
        )
    )
    return path


def _directions():
    return json.dumps(
        {
            "choices": [
                {
                    "name": n,
                    "reader_outcome": "Learn",
                    "spatial_idea": n,
                    "sequence": n,
                    "motion_and_reversal": "Focus",
                    "mobile": "Stack",
                    "risk": "Boundaries",
                    "transfers": {"R1": "Adapt"},
                }
                for n in ["Sky", "Grove"]
            ]
        }
    )


@pytest.mark.parametrize(
    "profile",
    ["sol", "terra", "anthropic", "gemini", "grok", "deepseek", "deepseek-pro"],
)
def test_autonomous_patch_and_rollback(profile, tmp_path, monkeypatch):
    from creative_engine.domains.web import automatic as auto

    client = Mock(
        profile=api.MODELS[profile],
        text_model=api.MODELS[profile].model,
        budget=V3Budget(),
    )
    html = '<!doctype html><html><head></head><body><h1>Grove</h1><img src="art.webp" alt="Tree"></body></html>'
    client.compose.side_effect = [
        _directions(),
        html,
        json.dumps(
            {
                "decision": "revise",
                "evidence": "Tiny type",
                "critical": ["title"],
                "edits": [{"find": "<h1>", "replace": '<h1 style="font-size:48px">'}],
            }
        ),
        json.dumps(
            {
                "decision": "accept",
                "evidence": "Title legible",
                "critical": [],
                "edits": [],
            }
        ),
    ]
    monkeypatch.setattr(auto, "audit", lambda p: ([], [], []))
    out = tmp_path / "out"
    result = auto.build(client, _job(tmp_path), out)
    assert result["phase"] == "accepted" and result["best"] == 1
    assert (out / "first.txt").read_text() == html
    assert (out / "index.html").read_bytes() == (out / "v1/index.html").read_bytes()
    assert [c.args[0] for c in client.compose.call_args_list] == [
        "direct",
        "build",
        "review",
        "review",
    ]
    if profile == "deepseek-pro":
        assert all(not c.args[2] for c in client.compose.call_args_list)
    assert "48px" not in (out / "v0/source.txt").read_text()


def test_patch_requires_unique_non_overlapping_source():
    from creative_engine.domains.web.automatic import Edit, patch

    with pytest.raises(ValueError):
        patch("abcabc", [Edit(find="ab", replace="")])
    with pytest.raises(ValueError):
        patch("abc", [Edit(find="ab", replace=""), Edit(find="bc", replace="")])
    assert (
        patch("abc", [Edit(find="ab", replace="ca"), Edit(find="c", replace="dd")])
        == "cadd"
    )


@pytest.mark.parametrize(
    "profile", ["anthropic", "gemini", "grok", "deepseek", "deepseek-pro"]
)
def test_native_picture_envelope(profile, tmp_path, monkeypatch):
    _job(tmp_path)
    desc = api.MODELS[profile]
    monkeypatch.setenv(desc.key, "fake")
    client = api.connect(profile, V3Budget())
    send = Mock(return_value=reply(profile))
    monkeypatch.setattr(api, "_post", send)
    if not desc.vision:
        with pytest.raises(ValueError):
            client.compose(
                "test", "Brief", [(tmp_path / "image.jpg").read_bytes()], 500
            )
        assert not send.called
        return
    client.compose("test", "Brief", [(tmp_path / "image.jpg").read_bytes()], 500)
    assert "image/jpeg" in json.dumps(send.call_args.args[-1])


def test_frozen_resume_rejects_changes(tmp_path):
    from creative_engine.domains.web import automatic as auto

    p = _job(tmp_path)
    client = Mock(
        profile=api.MODELS["sol"], text_model="gpt-6.2-sol", budget=V3Budget()
    )
    client.compose.side_effect = [_directions(), "<html></html>"]
    out = tmp_path / "run"
    auto.build(client, p, out, draft_only=True)
    (out / "first.txt").write_text("edited")
    with pytest.raises(ValueError, match="identity"):
        auto.resume(client, p, out)
    assert not (out / "index.html").exists()


@pytest.mark.browser
def test_slider_requires_actual_keyboard_and_pointer_change():
    from playwright.sync_api import sync_playwright

    from creative_engine.domains.web.audit import _probe_controls

    with sync_playwright() as p, p.chromium.launch() as b:
        page = b.new_page()
        page.set_content(
            '<input type="range" value="40" min="10" max="80" aria-label="Compare">'
        )
        for mode in ("pointer", "keyboard"):
            errors = []
            _probe_controls(page, mode, errors)
            assert not errors
        page.set_content(
            '<div tabindex="0" role="slider" aria-valuemin="0" aria-valuemax="50" aria-valuenow="12">Move</div>'
        )
        errors = []
        _probe_controls(page, "keyboard", errors)
        assert errors


def test_identity_safe_alternative(tmp_path, monkeypatch):
    from creative_engine.domains.web import automatic as a

    p = _job(tmp_path)
    primary = tmp_path / "primary"
    client = Mock(
        profile=api.MODELS["sol"], text_model="gpt-6.2-sol", budget=V3Budget()
    )
    page = '<!doctype html><html><head></head><body><img src="art.webp"></body></html>'
    client.compose.side_effect = [_directions(), page]
    a.build(client, p, primary, draft_only=True)
    client.text_model = "unrelated"
    with pytest.raises(ValueError, match="mismatch"):
        a.challenger(client, p, primary, tmp_path / "second")
    client.text_model = "gpt-6.2-sol"
    client.compose.side_effect = [
        json.dumps(
            {
                "choice": 1,
                "signature": "B",
                "reason": "Different",
                "phone_check": "Inspect",
            }
        ),
        page,
        json.dumps(
            {"decision": "accept", "critical": [], "evidence": "Checked", "edits": []}
        ),
    ]
    monkeypatch.setattr(a, "audit", lambda p: ([], [], []))
    assert a.challenger(client, p, primary, tmp_path / "second")["phase"] == "accepted"
    assert (
        json.loads((tmp_path / "second/choice.json").read_text())["original_rank"] == 2
    )


def test_rescue_uses_same_client_and_total_budget(tmp_path, monkeypatch):
    from creative_engine.domains.web import automatic as a

    client = Mock(budget=V3Budget(0.25), text_model="fake")

    def first(c, path, out, text_only):
        out.mkdir()
        c.budget.reserve("first", 0.10, False)
        return {"phase": "needs_review"}

    def second(c, path, prior, out):
        assert c is client and c.budget.spent_usd == 0.10
        c.budget.reserve("second", 0.18, False)

    monkeypatch.setattr(a, "build", first)
    monkeypatch.setattr(a, "challenger", second)
    report = a.produce(client, Path("dummy"), tmp_path / "run")
    assert report["phase"] == "needs_review"
    assert report["spent_usd"] == 0.10 and not (tmp_path / "run/index.html").exists()


@pytest.mark.browser
def test_contrast_reveals_bright_background():
    from playwright.sync_api import sync_playwright

    from creative_engine.domains.web.audit import contrast

    with sync_playwright() as p, p.chromium.launch() as b:
        page = b.new_page(viewport={"width": 476, "height": 320})
        page.set_content(
            '<h1 style="font:60px serif;color:#eee;background:linear-gradient(to right,#111,#fff)">WILDLIFE</h1><p>Readable</p>'
        )
        items = contrast(page)
        assert any(i["text"] == "WILDLIFE" and i["weak_fraction"] > 0.12 for i in items)
        page.set_content(
            '<h1 style="font:60px serif;color:#fff;background:#000">WILDLIFE</h1>'
        )
        readings = contrast(page)
        assert readings and max(i["weak_fraction"] for i in readings) == 0


@pytest.mark.parametrize("name", ["anthropic", "deepseek", "gemini", "grok"])
def test_no_fallback_on_truncation_or_absent_usage(name, monkeypatch):
    profile = api.MODELS[name]
    monkeypatch.setenv(profile.key, "fake")
    answer = reply(name)
    if name == "anthropic":
        answer["stop_reason"] = "max_tokens"
    elif name == "gemini":
        answer["candidates"][0]["finishReason"] = "MAX_TOKENS"
    elif name == "deepseek":
        answer["choices"][0]["finish_reason"] = "length"
    else:
        answer["status"] = "incomplete"
    post = Mock(return_value=answer)
    monkeypatch.setattr(api, "_post", post)
    c = api.connect(name, V3Budget())
    with pytest.raises(ModelCallError):
        c.compose("render", "Test", [], 500)
    assert post.call_count == 1 and c.budget.receipts[0]["status"] == "error"
    post.return_value = {}
    with pytest.raises(ModelCallError):
        c.compose("review", "Test", [], 500)
    assert post.call_count == 2
    assert c.budget.spent_usd == pytest.approx(
        c.budget.receipts[0]["actual_usd"] + c.budget.receipts[1]["reserved_usd"]
    )


def test_release_must_be_model_and_browser_accepted(tmp_path, monkeypatch):
    from creative_engine.domains.web import automatic as auto

    p = _job(tmp_path)
    client = Mock(
        profile=api.MODELS["sol"], text_model="gpt-6.2-sol", budget=V3Budget()
    )
    page = '<!doctype html><html><head></head><body><img src="art.webp"></body></html>'
    accepted = json.dumps(
        {"decision": "accept", "critical": [], "evidence": "Looks good", "edits": []}
    )
    client.compose.side_effect = [_directions(), page, accepted, page]
    monkeypatch.setattr(auto, "audit", lambda path: (["broken"], [], []))
    r = auto.build(client, p, tmp_path / "out")
    assert r["phase"] == "needs_review" and r["stopped"] == "RepeatedSource"
    assert not (tmp_path / "out/index.html").exists()


def test_no_key_leaks_between_providers(monkeypatch):
    monkeypatch.setattr(api, "load_dotenv", lambda: None)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("LLM_API_KEY", "fake")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="Missing ANTHROPIC_API_KEY"):
        api.connect("anthropic", V3Budget())


def test_cli_inventory_and_absent_key(monkeypatch, tmp_path):
    import dotenv
    from typer.testing import CliRunner

    from creative_engine.cli import app

    monkeypatch.setattr(dotenv, "load_dotenv", lambda: None)
    monkeypatch.setattr(api, "load_dotenv", lambda: None)
    monkeypatch.setenv("OPENAI_API_KEY", "sample-private-value")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    inv = CliRunner().invoke(app, ["web-models"])
    assert inv.exit_code == 0 and "sample-private-value" not in inv.output
    assert "XAI_API_KEY (missing)" in inv.output
    assert all(profile.model in inv.output for profile in api.MODELS.values())
    out = tmp_path / "attempt"
    result = CliRunner().invoke(
        app,
        [
            "web-auto",
            "--provider",
            "grok",
            "--commission",
            str(_job(tmp_path)),
            "--output",
            str(out),
            "--max-usd",
            "1",
        ],
    )
    assert result.exit_code == 1 and not out.exists()
    assert "sample-private-value" not in result.output


def test_image_slot_in_a_comment_is_not_delivery(tmp_path, monkeypatch):
    from creative_engine.domains.web import automatic as a

    job = _job(tmp_path)
    from PIL import Image

    Image.new("RGB", (75, 75), "yellow").save(tmp_path / "second.jpg")
    d = json.loads(job.read_text())
    d["pictures"].append(
        {"file": "second.jpg", "credit": "Attribution", "description": "Another tree"}
    )
    job.write_text(json.dumps(d))
    page = '<!doctype html><html><head></head><body><!-- photo1.jpg --><img src="art.webp"></body></html>'
    accepted = json.dumps(
        {"decision": "accept", "critical": [], "evidence": "Looks good", "edits": []}
    )
    monkeypatch.setattr(a, "audit", lambda path: ([], [], []))
    c = Mock(profile=api.MODELS["sol"], text_model="gpt-6.2-sol", budget=V3Budget())
    c.compose.side_effect = [_directions(), page, accepted, page]
    r = a.build(c, job, tmp_path / "out")
    assert not (tmp_path / "out/index.html").exists()
    assert "Missing supplied image photo1.jpg" in r["stages"][0]["errors"]
