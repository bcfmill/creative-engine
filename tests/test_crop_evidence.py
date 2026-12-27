"""Regression for a large CSS image whose parent shows only a small aperture."""
import pytest
from playwright.sync_api import sync_playwright

from creative_engine.domains.web.audit import MAP


@pytest.mark.browser
def test_inset_parent_is_visible_to_text_only_review():
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content(
            '<body style="margin:0"><div style="clip-path:inset(0 40% 70%)">'
            '<img style="display:block;width:100%;height:400px;object-fit:cover;object-position:40% 46%"></div>'
        )
        frame = page.evaluate(MAP)
        assert frame["out"][0][2:6] == [0, 0, 390, 400]
        crop = frame["crops"][0]
        assert crop["visible_box"] == [156, 0, 78, 120]
        assert crop["position"] == "40% 46%"
        assert crop["fit"] == "cover"
        assert any(alert[0] == "small image aperture" for alert in frame["alerts"])
        page.locator("div").evaluate("e=>e.style.clipPath='none'")
        plain = page.evaluate(MAP)
        assert not plain["crops"] and not plain["alerts"]
