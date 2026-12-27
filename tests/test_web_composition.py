import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from creative_engine.domains.web.v3.client import OpenAIV3Client, V3Budget
from creative_engine.domains.web.v3.packager import PackagingError, package_html


def photo(color):
    buf = BytesIO()
    Image.new("RGB", (80, 60), color).save(buf, "JPEG")
    return buf.getvalue()


def test_named_assets_validate_each_slot():
    src = '<html><head></head><body><img src="art.webp"><img src="branch.jpg"></body></html>'
    with pytest.raises(PackagingError):
        package_html(src, photo("red"))
    with pytest.raises(PackagingError):
        package_html(src, photo("red"), assets={"branch.jpg": b"bad"})
    assert (
        package_html(src, photo("red"), assets={"branch.jpg": photo("blue")}).count(
            "data:image/jpeg"
        )
        == 2
    )


def test_contact_budget(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    sdk = Mock()
    monkeypatch.setattr("creative_engine.domains.web.v3.client.OpenAI", sdk)
    client = OpenAIV3Client(V3Budget())
    client._stream_response = Mock(
        return_value=("completed", SimpleNamespace(output_text="page", usage=None), [])
    )
    assert (
        client.compose("proposal", "Forest", [photo("red"), photo("blue")], 3000)
        == "page"
    )
    assert len(client._stream_response.call_args.args[0]) == 3
    assert client.budget.spent_usd >= (32000 * 2.5 + 3000 * 10) / 1e6


def test_no_prescribed_composition():
    from creative_engine.domains.web.composition import (
        Concept,
        explore_prompt,
        page_prompt,
    )

    concept = Concept(
        name="Under",
        reader_outcome="Find moss",
        spatial_idea="Tilt",
        sequence="Wide to close",
        motion_and_reversal="Track the camera",
        mobile="Vertical crop",
        risk="Losing the subject",
        transfers={"R1": "Follow the tree"},
    )
    for prompt in [explore_prompt({}), page_prompt({}, concept, "")]:
        assert all(
            v not in prompt
            for v in ("#act", "#inspect", "--direction", "80px", "1440px h1")
        )
    assert "Follow the tree" in page_prompt({}, concept, "")


def test_no_implicit_files_or_reference_leak(tmp_path):
    from creative_engine.domains.web.composition import context, inspect_inputs

    f = tmp_path / "job.json"
    f.write_text("{}")
    with pytest.raises(ValueError):
        inspect_inputs(f)
    (tmp_path / "p.jpg").write_bytes(photo("green"))
    data = {
        "brief": "Test",
        "references": [
            {
                "url": "https://example.com/example",
                "desktop": "Tower",
                "phone": "Stack",
                "limitation": "Crop",
            }
        ],
        "pictures": [{"file": "p.jpg", "description": "Test", "credit": "Source"}],
    }
    f.write_text(json.dumps(data))
    job, images = inspect_inputs(f)
    assert "example.com" not in json.dumps(context(job, images))
    data["pictures"][0]["file"] = "../outside.jpg"
    f.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="commission directory"):
        inspect_inputs(f)


@pytest.mark.browser
def test_scroll_only_and_static_control():
    from playwright.sync_api import sync_playwright

    from creative_engine.domains.web.composition_check import probe_scroll

    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page()
        page.set_content(
            "<style>body{height:270vh}div{position:sticky;top:0;height:55vh;background:black}</style><div data-motion></div>"
        )
        with pytest.raises(ValueError, match="scroll"):
            probe_scroll(page)
        page.evaluate(
            "addEventListener('scroll',()=>document.querySelector('div').style.transform='translateY('+scrollY/12+'px)')"
        )
        assert probe_scroll(page)["reversed"]


def test_curated_route_rechecks_evidence_and_input_identity(tmp_path):
    from creative_engine.domains.web.composition import (
        Concept,
        Exploration,
        curate,
        run,
    )

    p = tmp_path / "job.json"
    p.write_text(
        json.dumps(
            {
                "brief": "Forest",
                "references": [
                    {
                        "url": "https://example.org",
                        "desktop": "Focus",
                        "phone": "Reorder",
                        "limitation": "Snapshot",
                    }
                ],
                "pictures": [
                    {
                        "file": "tree.jpg",
                        "description": "Tree",
                        "credit": "Photo credit",
                    }
                ],
            }
        )
    )
    file = tmp_path / "tree.jpg"
    file.write_bytes(photo("green"))
    a = Concept(
        name="One",
        reader_outcome="Look",
        spatial_idea="Move",
        sequence="A through B",
        motion_and_reversal="Pan",
        mobile="Stack",
        risk="Crop",
        transfers={"R1": "Scale"},
    )
    b = a.model_copy(
        update={"name": "Two", "spatial_idea": "Observe", "sequence": "All in view"}
    )
    with pytest.raises(ValueError, match="Repeated"):
        Exploration(concepts=[a, a], recommendation="First")
    options = Exploration(concepts=[a, b], recommendation="Second")
    with pytest.raises(ValueError, match="Unknown evidence"):
        curate(
            p,
            tmp_path / "bad",
            options.model_copy(
                update={
                    "concepts": (a, b.model_copy(update={"transfers": {"R9": "X"}}))
                }
            ),
        )
    curate(p, tmp_path / "ideas", options)
    client = Mock(text_model="local-test", budget=V3Budget())
    client.compose.return_value = (
        '<html><head></head><body><img src="art.webp"></body></html>'
    )
    run(p, tmp_path / "draft", client, proposals=tmp_path / "ideas", pick=2)
    assert "Photo credit" in (tmp_path / "draft/draft.html").read_text()
    assert "All in view" in client.compose.call_args.args[1]
    assert not (tmp_path / "draft/index.html").exists()
    file.write_bytes(photo("blue"))
    with pytest.raises(ValueError, match="changed"):
        run(p, tmp_path / "changed", client, proposals=tmp_path / "ideas", pick=1)
    assert client.compose.call_count == 1
