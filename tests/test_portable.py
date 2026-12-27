import pytest

from creative_engine.domains.web.craft import detect_bar, distinct, recipe


def test_different_mechanisms():
    a = {"idea": "Push", "path": "A", "gesture": "drag", "payoff": "discovery"}
    b = dict(a, idea="Push again")
    assert not distinct(a, b)
    assert distinct(a, dict(b, path="B", gesture="wheel"))
    assert "data-track" in recipe()


@pytest.mark.browser
def test_visual_detector_not_tag_filter():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p, p.chromium.launch() as b:
        page = b.new_page()
        for tag in ("div", "header", "section"):
            page.set_content(
                f'<{tag} style="display:flex;justify-content:space-between;padding:12px;border-bottom:1px solid"><strong>Site</strong><span>WASHINGTON</span></{tag}>'
            )
            assert detect_bar(page)
        for html in [
            '<header><h1 style="font-size:92px">A real title</h1></header>',
            '<nav style="display:flex;justify-content:space-between"><a href="#a">Part 1</a><a href="#b">Part 2</a></nav>',
            "<main><h1>Home</h1></main>",
        ]:
            page.set_content(html)
            assert not detect_bar(page)


def test_portable_round_trip(tmp_path, monkeypatch):
    import json

    from PIL import Image

    from creative_engine.domains.web import studio

    job = tmp_path / "job.json"
    job.write_text(
        json.dumps(
            {
                "brief": "Woodland",
                "references": [
                    {
                        "url": "https://example.org",
                        "desktop": "Wide",
                        "phone": "Tall",
                        "limitation": "One frame",
                    }
                ],
                "pictures": [
                    {"file": "test.jpg", "description": "Tree", "credit": "Sample"}
                ],
            }
        )
    )
    Image.new("RGB", (48, 48), "green").save(tmp_path / "test.jpg")
    work = tmp_path / "session"
    studio.prepare(job, work)
    assert "example.org" not in (work / "materials.json").read_text()
    ideas = [
        {
            "name": k,
            "reader_outcome": "Learn",
            "spatial_idea": k,
            "sequence": k,
            "motion_and_reversal": "Scroll",
            "mobile": "Portrait",
            "risk": "Crop",
            "transfers": {"R1": "Scale"},
        }
        for k in ["Slide", "Curve"]
    ]
    (work / "directions.json").write_text(
        json.dumps({"concepts": ideas, "recommendation": "Slide"})
    )
    assert studio.direct(job, work).name == "Slide"
    source = work / "source.html"
    source.write_text('<html><head></head><body><img src="art.webp"></body></html>')
    monkeypatch.setattr(studio, "audit", lambda p: (["blocked"], [], []))
    version, report = studio.inspect_page(job, work, source)
    assert not (version / "index.html").exists() and report["errors"]
    job.write_text(job.read_text() + " ")
    with pytest.raises(ValueError, match="changed"):
        studio.inspect_page(job, work, source)


def test_incomplete_direction_retries_once(tmp_path):
    from unittest.mock import Mock

    from creative_engine.domains.web import automatic
    from creative_engine.domains.web.v3.client import ModelCallError

    client = Mock()
    client.budget.receipts = [{"job": "direct", "status": "incomplete"}]
    client.compose.side_effect = ModelCallError
    with pytest.raises(ModelCallError):
        automatic.propose(client, {}, [], tmp_path)
    assert client.compose.call_count == 2
    assert "two" in client.compose.call_args.args[1].lower()
    client.compose.reset_mock()
    client.budget.receipts[0]["status"] = "error"
    with pytest.raises(ModelCallError):
        automatic.propose(client, {}, [], tmp_path)
    assert client.compose.call_count == 1


def test_track_has_one_driver():
    from creative_engine.domains.web.craft import needs_driver

    assert needs_driver("<section data-track></section>")
    assert not needs_driver(
        '<section data-track><script>e.style.setProperty("--progress", p)</script></section>'
    )
    assert not needs_driver("<p>data-track</p>")


def test_compare_actual_geometry_across_widths():
    from creative_engine.domains.web.craft import echoes, opening

    def maps(x, copy="Canopy"):
        return [
            {
                "viewport": [1440, 900],
                "y": 0,
                "out": [
                    ["H1", copy, x, 120, 420, 220, 80, "black"],
                    ["IMG", "photo", 560, 80, 830, 720, 12, "black"],
                ],
            }
        ]

    before = opening(maps(80))
    assert echoes(before, opening(maps(95, "Changed title"))) == [1440]
    assert not echoes(before, opening(maps(690)))
    assert not echoes(before, opening([]))
    assert "Canopy" not in str(before)


def test_review_incomplete_uses_same_client_and_preserves_checks(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from creative_engine.domains.web import automatic as auto

    client = Mock()
    client.budget.receipts = [{"job": "review", "status": "incomplete"}]
    client.compose.side_effect = [
        auto.ModelCallError,
        '{"decision":"revise","evidence":"Missing photo","critical":["photo"],"edits":[]}',
    ]
    monkeypatch.setattr(auto, "evidence", lambda *a: ([], {}))
    concept = Mock()
    concept.model_dump.return_value = {}
    result = auto._assess(
        client,
        tmp_path,
        {"errors": ["Missing photo"]},
        {"request": "Look"},
        concept,
        "<p>Test</p>",
        [],
        [],
        False,
    )
    assert result.decision == "revise" and client.compose.call_count == 2
    assert "Missing photo" in client.compose.call_args.args[1]


def test_against_nonempty_previous_layout_blocks_a_copy(tmp_path, monkeypatch):
    import json

    from PIL import Image

    from creative_engine.domains.web import studio

    job = tmp_path / "job.json"
    job.write_text(
        json.dumps(
            {
                "brief": "Wildlife",
                "references": [
                    {
                        "url": "https://example.org",
                        "desktop": "Big",
                        "phone": "small",
                        "limitation": "One",
                    }
                ],
                "pictures": [
                    {"file": "test.jpg", "description": "Tree", "credit": "Sample"}
                ],
            }
        )
    )
    Image.new("RGB", (48, 48), "green").save(tmp_path / "test.jpg")
    maps = [
        {
            "viewport": [1440, 900],
            "y": 0,
            "out": [
                ["H1", "Private", 20, 40, 320, 160, 48, "black"],
                ["IMG", "photo", 400, 0, 840, 800, 12, "black"],
            ],
            "alerts": [],
        }
    ]
    old = tmp_path / "layout.json"
    old.write_text(json.dumps(maps))
    work = tmp_path / "run"
    studio.prepare(job, work, old)
    assert "Private" not in (work / "materials.json").read_text()
    monkeypatch.setattr(studio, "audit", lambda path: ([], maps, []))
    source = work / "source.html"
    source.write_text('<html><head></head><body><img src="art.webp"></body></html>')
    version, report = studio.inspect_page(job, work, source)
    assert report["repeated_widths"] == [1440] and not (version / "index.html").exists()


def test_review_motion_evidence_requires_correct_page(tmp_path):
    import json

    from creative_engine.domains.web.automatic import review_motion

    path = tmp_path / "verification.json"
    metric = {"run": "390 motion", "matching_states": [6, 2], "reversed": True}
    path.write_text(json.dumps({"measurements": [{"sha256": "correct"}, metric]}))
    assert review_motion(tmp_path, {"html_sha256": "wrong"}) == []
    assert review_motion(tmp_path, {"html_sha256": "correct"}) == [metric]
