"""Browser evidence for the next model call. No layout prescription."""

import json
import re
from io import BytesIO
from math import isfinite
from pathlib import Path

from bs4 import BeautifulSoup
from PIL import Image
from playwright.sync_api import Error, sync_playwright

from .composition_check import Journey, Step, verify_document
from .craft import detect_bar
from .v3.verifier import LAYOUT, _page


def discover(html):
    """Derive assertions from actual links. Unsupported interactions require review."""
    doc = BeautifulSoup(html, "html.parser")
    steps = []
    for a in doc.select("a[href]"):
        target = a["href"]
        if re.fullmatch(r"#[A-Za-z_][\w-]*", target):
            selector = f'a[href="{target}"]'
            if not any(step.activate == selector for step in steps):
                steps.append(Step(activate=selector, visible=target, fragment=target))
    return (
        [Journey(goal="Reach each linked destination", steps=tuple(steps))]
        if steps
        else []
    )


MAP = """()=> {
 const out=[], alerts=[], boxes=[], crops=[];
 // A photo's border box can be much larger than its visible aperture.
 function inspectCrop(el,r,s){
   let l=Math.max(0,r.left),t=Math.max(0,r.top);
   let right=Math.min(innerWidth,r.right),bottom=Math.min(innerHeight,r.bottom);
   let clipped=false, exact=true;
   const masks=[];
   for(let a=el;a&&a!==document;a=a.parentElement){
     const cs=getComputedStyle(a), b=a.getBoundingClientRect();
     const mask=cs.clipPath;
     if(mask==='none')continue;
     clipped=true;
     masks.push(mask.slice(0,128));
     if(!mask.startsWith('inset(')||!mask.endsWith(')')){exact=false;continue}
     const sides=mask.slice(6,-1).split(' round ')[0].trim().split(' ');
     if(!sides.every(v=>/^-?[0-9.]+(?:px|%)$/.test(v))){exact=false;continue}
     const [u,v=u,d=u,w=v]=sides;
     const px=(val,dim)=>parseFloat(val)*(val.endsWith('%')?dim/100:1);
     l=Math.max(l,b.left+px(w,b.width)); right=Math.min(right,b.right-px(v,b.width));
     t=Math.max(t,b.top+px(u,b.height)); bottom=Math.min(bottom,b.bottom-px(d,b.height));
   }
   if(!clipped||crops.length>=12)return;
   const width=Math.max(0,right-l),height=Math.max(0,bottom-t);
   const visible_box=exact?[l,t,width,height].map(Math.round):null;
   crops.push({box:[r.x,r.y,r.width,r.height].map(Math.round),visible_box,
     masks,fit:s.objectFit,position:s.objectPosition});
   if(exact&&width*height<.06*innerWidth*innerHeight&&r.width*r.height>.18*innerWidth*innerHeight)
     alerts.push(['small image aperture',visible_box]);
 }
 for(const el of document.querySelectorAll('h1,h2,h3,p,a,button,summary,img,figcaption,li,blockquote')){
   const r=el.getBoundingClientRect(),s=getComputedStyle(el);
   if(!r.width||!r.height||r.bottom<0||r.top>innerHeight||s.visibility!=='visible')continue;
   let shown=true;
   for(let a=el;a;a=a.parentElement)if(+getComputedStyle(a).opacity<.45){shown=false;break}
   if(!shown || el.closest('[data-photo-credits]'))continue;
   const tag=el.tagName;
   if(tag==='IMG')inspectCrop(el,r,s);
   const rect=[r.x,r.y,r.width,r.height].map(Math.round);
   const label=tag==='IMG'?'photo':el.innerText.trim().slice(0,32);
   if(!label)continue;
   if(out.length<20)out.push([tag,label,...rect,parseInt(s.fontSize),s.color]);
   if(tag==='IMG')continue;
   if(['hidden','clip'].includes(s.overflowX) && el.scrollWidth>el.clientWidth+3 && el.clientWidth)
     alerts.push(['clipping risk',label]);
   if(['A','BUTTON','SUMMARY'].includes(tag)&&Math.min(r.width,r.height)<32)
     alerts.push(['small target',label]);
   const range=document.createRange();range.selectNodeContents(el);
   const lines=[...range.getClientRects()].filter(b=>b.width>3&&b.height>3);
   for(const [e,id,prior] of boxes){
      if(el.contains(e)||e.contains(el))continue;
      if(lines.some(b=>prior.some(a=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>6 &&
         Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>Math.min(a.height,b.height)*.38)))
         alerts.push(['text collision risk',label,id]);
   }
   boxes.push([el,label,lines]);
 }
 return {y:Math.round(scrollY),viewport:[innerWidth,innerHeight],out,crops,alerts:alerts.slice(0,8)};
}"""


def _slider(page, el, mode, errors):
    def read():
        return el.evaluate("""e=>e.matches('input[type=range]') ?
            [+e.value,+(e.min||0),+(e.max||100)] :
            ['aria-valuenow','aria-valuemin','aria-valuemax'].map(k=>e.hasAttribute(k)?Number(e.getAttribute(k)):null)""")

    now, lo, hi = read()
    if not all(
        isinstance(v, (int, float)) and isfinite(v) for v in (now, lo, hi)
    ) or not (lo <= now <= hi and lo < hi):
        errors.append("invalid slider limits")
        return
    before = page.screenshot()
    if mode == "keyboard":
        page.keyboard.press("Home")
        lower = read()[0]
        page.keyboard.press("End")
        upper = read()[0]
        if (lower, upper) != (lo, hi):
            errors.append("slider limits do not match Home and End")
        page.keyboard.press("ArrowLeft")
        if read()[0] == upper:
            errors.append("slider ignores arrow keys")
        page.keyboard.press("Home" if now > lo else "End")
    else:
        r = el.bounding_box()
        x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
        vertical = el.get_attribute("aria-orientation") == "vertical"
        dx, dy = (0, 70) if vertical else (70, 0)
        if now > (lo + hi) / 2:
            dx, dy = -dx, -dy
        if mode == "touch":
            session = page.context.new_cdp_session(page)
            try:
                for phase, points in [
                    ("touchStart", [{"x": x, "y": y}]),
                    ("touchMove", [{"x": x + dx, "y": y + dy}]),
                    ("touchEnd", []),
                ]:
                    session.send(
                        "Input.dispatchTouchEvent",
                        {"type": phase, "touchPoints": points},
                    )
            finally:
                session.detach()
        else:
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + dx, y + dy, steps=5)
            page.mouse.up()
    page.wait_for_timeout(450)
    if read()[0] == now or before == page.screenshot():
        errors.append(mode + " slider did not visibly change")


def _probe_controls(page, mode, errors):
    controls = page.locator("button,summary,[role=slider],input[type=range]").all()
    if len(controls) > 20:
        errors.append("interaction inventory needs review")
        return
    for el in controls:
        if not el.is_visible() or not el.is_enabled():
            continue
        el.scroll_into_view_if_needed()
        el.focus()
        if not el.evaluate("e=>document.activeElement===e"):
            errors.append("unfocusable control")
            continue
        if el.evaluate("e=>e.matches('[role=slider],input[type=range]')"):
            _slider(page, el, mode, errors)
            continue
        before = page.screenshot()
        state = """e=>[e.getAttribute('aria-expanded'),e.getAttribute('aria-pressed'),
                    e.tagName==='SUMMARY'?e.parentElement.open:null]"""
        prior = el.evaluate(state)

        def fire(el=el):
            if mode == "keyboard":
                el.focus()
                page.keyboard.press("Enter")
            elif mode == "touch":
                el.tap()
            else:
                el.click()
            page.wait_for_timeout(640)

        fire()
        if before == page.screenshot():
            errors.append("no visible result on activation")
        if el.is_visible() and prior != el.evaluate(state):
            fire()
            if el.evaluate(state) != prior:
                errors.append("toggle failed to restore its state")
        elif (
            el.get_attribute("aria-pressed") is not None
            or el.get_attribute("aria-expanded") is not None
        ):
            errors.append("unchanged toggle state")


def audit(path: Path):
    html = path.read_text()
    doc = BeautifulSoup(html, "html.parser")
    flows = discover(html)
    # Button-only paths are checked directly, not against a fabricated link.
    if not flows:
        for item in doc.select("button[id],summary[id]"):
            if re.fullmatch(r"[A-Za-z_][\w-]*", item["id"]):
                selector = "#" + item["id"]
                flows = [
                    Journey(
                        goal="Activate and return",
                        steps=(Step(activate=selector, visible=selector),) * 2,
                    )
                ]
                break
    (path.parent / "journeys.json").write_text(
        json.dumps([f.model_dump() for f in flows], indent=2)
    )
    result = verify_document(path, flows)
    errors = list(result.errors)
    maps, shots = [], []
    buttons = bool(
        doc.select(
            "[role=slider],input[type=range],button,summary:not([data-photo-credits] summary)"
        )
    )
    if any(
        not re.fullmatch(r"#[A-Za-z_][\w-]*", a["href"]) for a in doc.select("a[href]")
    ):
        errors.append("link with no testable fragment")
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        for w, h in ((1440, 900), (390, 844), (844, 390)):
            try:
                with _page(browser, html, (w, h), str(w), errors) as page:
                    page.wait_for_timeout(1150)
                    errors.extend(f"{w} {x}" for x in page.evaluate(LAYOUT, False))
                    bar = detect_bar(page)
                    if bar:
                        errors.append(
                            f"{w} remove ornamental top strip {bar}. Start with the subject. Preserve useful links."
                        )
                    for fraction in (0, 0.25, 0.5, 0.75, 1) if w != 844 else (0,):
                        page.evaluate(
                            "p=>scrollTo({top:p*(document.documentElement.scrollHeight-innerHeight),behavior:'instant'})",
                            fraction,
                        )
                        page.wait_for_timeout(235)
                        m = page.evaluate(MAP)
                        if fraction in (0, 0.5, 1):
                            m["ink"] = contrast(page)
                            for ink in m["ink"]:
                                if ink["weak_fraction"] > 0.12:
                                    errors.append(
                                        f"{w} at {fraction:.0%} weak contrast {ink}"
                                    )
                        maps.append(m)
                        if fraction in (0, 0.5, 1):
                            name = f"{w}-{int(fraction * 100)}.jpg"
                            page.screenshot(path=path.parent / name, quality=82)
                            shots.append(name)
                    if buttons and w != 844:
                        _probe_controls(
                            page, "touch" if w == 390 else "pointer", errors
                        )
                if buttons and w != 844:
                    with _page(browser, html, (w, h), str(w), errors, True) as page:
                        _probe_controls(page, "keyboard", errors)
            except Error:
                errors.append(f"{w} browser inspection failed")
    (path.parent / "layout.json").write_text(json.dumps(maps, indent=2))
    (path.parent / "verification.json").write_text(result.model_dump_json(indent=2))
    return list(dict.fromkeys(errors)), maps, shots


def evidence(folder, maps, shots, vision):
    """No source captures leave the computer. Only renderings of the generated site."""
    if not vision:
        return [], {
            "rectangles": "tag, label, x, y, width, height, font px, color",
            "samples": maps,
        }
    images = []
    for name in shots:
        if name.startswith("844"):
            continue
        with Image.open(folder / name) as photo:
            photo.thumbnail((840, 680))
            buf = BytesIO()
            photo.save(buf, "JPEG", quality=83)
            images.append(buf.getvalue())
    return images, {
        "frames": [n for n in shots if not n.startswith("844")],
        "risks": [(m["viewport"], m["y"], m["alerts"]) for m in maps if m["alerts"]],
    }


def contrast(page):
    """Locate opaque glyph interiors and sample foreground against the rendered backdrop.

    This is a risk detector, not a WCAG certification. Thin strokes, canvas and
    transparent text may not supply enough fully covered pixels for a reading.
    """
    import numpy as np

    rects = page.evaluate("""()=>[...document.querySelectorAll('body *')].flatMap(e=>{
      const css=getComputedStyle(e),size=parseFloat(css.fontSize);
      if(css.visibility!=='visible'||e.closest('[data-photo-credits]'))return [];
      const large=size>=24 || (size>=18.667&&+css.fontWeight>=700);
      return [...e.childNodes].filter(n=>n.nodeType===3&&n.textContent.trim()).flatMap(n=>{
        const range=document.createRange();range.selectNodeContents(n);
        return [...range.getClientRects()].filter(r=>r.bottom>0&&r.top<innerHeight&&r.width>0)
          .map(r=>[n.textContent.trim().slice(0,38),large,...[r.left,r.top,r.right,r.bottom].map(Math.round)]);
      });
    }).slice(0,150)""")

    def snap():
        return np.array(
            Image.open(BytesIO(page.screenshot())).convert("RGB"), dtype=np.int16
        )

    def light(rgb):
        x = rgb / 255
        linear = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
        return linear @ np.array([0.2126, 0.7152, 0.0722]) + 0.05

    original = snap()
    style = page.add_style_tag(content="body *{-webkit-text-fill-color:#fff!important}")
    try:
        white = snap()
        style.evaluate(
            "e=>e.textContent='body *{-webkit-text-fill-color:#000!important}'"
        )
        dark = snap()
        style.evaluate(
            "e=>e.textContent='body *{-webkit-text-fill-color:transparent!important}'"
        )
        background = snap()
    finally:
        style.evaluate("e=>e.remove()")
    mask = (white - dark).min(axis=2) > 224
    items = []
    for label, large, x, y, right, bottom in rects:
        if right <= 0 or x >= mask.shape[1]:
            continue
        crop = np.s_[max(0, y) : bottom, max(0, x) : right]
        ink = mask[crop]
        if ink.sum() < 22:
            continue
        a = light(original[crop][ink])
        b = light(background[crop][ink])
        ratios = np.maximum(a, b) / np.minimum(a, b)
        threshold = 3 if large else 4.5
        items.append(
            {
                "text": label,
                "minimum": threshold,
                "weak_fraction": round(float((ratios < threshold).mean()), 3),
            }
        )
    return items
