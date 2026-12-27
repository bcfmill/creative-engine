"""Composition-independent checks for an offline page and its declared reader journeys."""

from hashlib import sha256
from pathlib import Path

from playwright.sync_api import Error, sync_playwright
from pydantic import Field

from .v3.schema import Frozen, Text, Verification
from .v3.verifier import LAYOUT, VIEWPORTS, _page


class Step(Frozen):
    activate: Text
    visible: Text
    fragment: str | None = None
    text: Text | None = None


class Journey(Frozen):
    goal: Text
    steps: tuple[Step, ...] = Field(min_length=1)


STYLE = """() => [...document.querySelectorAll('[data-motion]')].map(e=>{
    const r=e.getBoundingClientRect(),s=getComputedStyle(e);
    const area=Math.max(0,Math.min(innerWidth,r.right)-Math.max(0,r.left))
      *Math.max(0,Math.min(innerHeight,r.bottom)-Math.max(0,r.top));
    if (area<.015*innerWidth*innerHeight || +s.opacity===0 || s.visibility!=='visible') return null;
    return [s.transform,s.translate,s.scale,s.rotate,s.clipPath,s.opacity];
})"""
UPRIGHT = """() => [...document.body.querySelectorAll('*')].every(e=>
    ![...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim()) ||
    getComputedStyle(e).fontStyle==='normal')"""


def probe_scroll(page, reduced=False):
    """Compare the same rendered element at different positions and on retrace."""
    height = page.evaluate("document.documentElement.scrollHeight-innerHeight")
    if height <= 0:
        raise ValueError("missing scroll travel")
    samples = []
    count = 12
    for i in [*range(count + 1), *range(count - 1, -1, -1)]:
        page.evaluate(
            "y=>scrollTo({top:y,behavior:'instant'})", round(height * i / count)
        )
        page.wait_for_timeout(155)
        samples.append(page.evaluate(STYLE))
    if not samples[0]:
        raise ValueError("no scroll evidence marked")
    if any(len(row) != len(samples[0]) for row in samples):
        raise ValueError("unstable scroll markers")
    variants = []
    for frames in zip(*samples):
        # Require a changing style and agreement on the way back, at visible positions.
        values = {
            tuple(a) for a, b in zip(frames[:count], reversed(frames)) if a and a == b
        }
        variants.append(len(values))
        if reduced and len({tuple(v) for v in frames if v}) > 1:
            raise ValueError("scroll motion remains with reduced motion")
    if not reduced and max(variants) < 3:
        raise ValueError("no reversible scroll change on a visible layer")
    return {"reversed": not reduced, "matching_states": variants, "travel": height}


def exercise(page, flows, mode):
    for flow in flows:
        page.evaluate("scrollTo({top:0,behavior:'instant'})")
        for step in flow.steps:
            target = page.locator(step.activate)
            if mode == "keyboard":
                target.focus()
                if not target.evaluate("e=>document.activeElement===e"):
                    raise ValueError("unfocusable " + step.activate)
                page.keyboard.press("Enter")
            elif mode == "touch":
                target.tap()
            else:
                target.click()
            page.wait_for_timeout(1050)
            if (
                step.fragment is not None
                and page.evaluate("location.hash") != step.fragment
            ):
                raise ValueError("wrong destination for " + step.activate)
            outcome = page.locator(step.visible)
            if not outcome.is_visible() or not outcome.evaluate("""e=>{
              const r=e.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight&&r.left<innerWidth&&
                r.right>0&&+getComputedStyle(e).opacity>0}"""):
                raise ValueError("missing visible result for " + step.activate)
            if step.text and step.text not in outcome.inner_text():
                raise ValueError("wrong content after " + step.activate)
            if page.evaluate(LAYOUT, False) or not page.evaluate(UPRIGHT):
                raise ValueError("post-action layout or typography")


def verify_document(path: Path, flows: list[Journey]):
    data = path.read_bytes()
    errors, measures = [], [{"sha256": sha256(data).hexdigest()}]
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        for size in VIEWPORTS:
            width = size[0]
            main = width in (390, 1440)
            for reduced in (False, True) if main else (False,):
                label = f"{width} {'reduce' if reduced else 'motion'}"
                try:
                    with _page(
                        browser, data.decode(), size, label, errors, reduced
                    ) as page:
                        page.wait_for_timeout(1300 if main else 400)
                        errors.extend(
                            label + " " + e for e in page.evaluate(LAYOUT, False)
                        )
                        if not page.evaluate(UPRIGHT):
                            errors.append(label + " non-upright text")
                        if not main:
                            continue
                        info = probe_scroll(page, reduced)
                        mode = (
                            "keyboard"
                            if reduced
                            else "touch"
                            if width == 390
                            else "pointer"
                        )
                        if (
                            not flows
                            and page.locator(
                                "button,a,summary:not([data-photo-credits] summary)"
                            ).count()
                        ):
                            raise ValueError(
                                "declare a reader journey for interactive content"
                            )
                        exercise(page, flows, mode)
                        measures.append(
                            dict(
                                run=label,
                                input=mode,
                                goals=[j.goal for j in flows],
                                **info,
                            )
                        )
                except (ValueError, Error) as exc:
                    errors.append(
                        label
                        + " "
                        + (
                            str(exc)
                            if isinstance(exc, ValueError)
                            else "browser interaction failed"
                        )
                    )
    return Verification(
        errors=tuple(dict.fromkeys(errors)), measurements=tuple(measures)
    )
