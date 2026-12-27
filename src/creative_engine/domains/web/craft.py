"""Content-led composition checks and a small, optional native-scroll driver."""

import re
from difflib import SequenceMatcher

DIRECTION = """Start by deciding what the visitor should discover. No default navigation.
Leave the first frame free of a utility strip, corner logo plus opposite metadata, top
rule, faux location or issue labels. If a destination is useful, integrate the way there
in the subject. Preserve real navigation that the brief explicitly needs.
For each candidate use a different reading path AND a different physical relationship
between text and subject. Discard a candidate if another photograph or brand could replace
the subject without changing the gesture. Imagine the first frame, transition and last
frame as one composition. Name what stays put, what moves, what the move reveals and how
the sequence works on a phone. Do not resort to identical split openings across ideas.
Respect intentional silence and negative space. No minimum amount of UI."""

REVIEW = """Check whether the first frame has a specific visual idea before reading the copy.
Look for a repeated slim brand/metadata strip even if implemented with divs. If present,
remove its container and move indispensable information into the narrative. Compare crops,
alignment, whitespace and typography across the entry, transition and ending. Explain what
motion teaches and what the composition loses on a phone. Repair a weak or generic opening,
not only broken code. Do not inflate contrast by covering the focal point."""


def recipe():
    return (
        DIRECTION
        + """
An optional local scroll driver is supplied by packaging. For it, put data-track on a
stationary section with scroll travel and data-motion on its visible moving descendant.
Do not write a second JS driver for --progress. The driver updates the CSS variable --progress on the section from 0 (top meets the viewport
top) to 1 (bottom meets the viewport bottom), retracing on reverse. Use a sticky inner stage
and CSS calc() to choreograph transforms or masks. Use multiple phases with a readable hold,
a purposeful change in scale and a visible endpoint. No lagging transitions on scrubbed
properties. Under prefers-reduced-motion: reduce, render the whole content statically in
reading order without pinning. You can instead use your own native motion with data-motion
and no data-track. Never attach data-motion just to an idle micro-animation."""
    )


DRIVER = """<script>
(() => {
 const stages = Array.from(document.querySelectorAll('[data-track]'));
 const quiet = matchMedia('(prefers-reduced-motion: reduce)');
 let frame = 0;
 function draw() {
   frame = 0;
   const values = stages.map(e => {
     const r = e.getBoundingClientRect();
     return Math.max(0, Math.min(1, -r.top / Math.max(1,r.height - innerHeight)));
   });
   stages.forEach((e,i) => {
     if (quiet.matches) e.style.removeProperty('--progress');
     else e.style.setProperty('--progress', values[i].toFixed(5));
   });
 }
 function schedule(){ if(!frame) frame = requestAnimationFrame(draw); }
 addEventListener('scroll',schedule,{passive:true});
 addEventListener('resize',schedule);
 addEventListener('pageshow',schedule);
 quiet.addEventListener('change',schedule);
 const ro = new ResizeObserver(schedule);
 stages.forEach(e => ro.observe(e));
 draw();
})();
</script>"""


def distinct(a, b):
    def similarity(k):
        def clean(d):
            return re.sub(r"[^\w]+", " ", d[k].casefold()).strip()

        return SequenceMatcher(None, clean(a), clean(b), autojunk=False).ratio()

    return sum(similarity(k) < 0.79 for k in ("path", "gesture", "payoff")) >= 2


def structure(concept):
    return {
        "path": concept.sequence,
        "gesture": concept.motion_and_reversal,
        "payoff": concept.spatial_idea,
    }


def detect_bar(page):
    """Recognize a shallow, wide, opposing pair. Do not reject useful menus by tag."""
    return page.evaluate("""() => {
     for(const e of document.body.querySelectorAll('*')){
       const b=e.getBoundingClientRect(),s=getComputedStyle(e);
       if(b.top< -2||b.top>Math.min(80,innerHeight*.1)||b.height>Math.min(110,innerHeight*.18)
          ||b.height<10||b.width<innerWidth*.72||s.visibility==='hidden'||+s.opacity<.2)continue;
       const children=[...e.children].filter(c=>{
          const r=c.getBoundingClientRect(),cs=getComputedStyle(c);
          return r.width>4&&r.height>4&&cs.visibility==='visible'&&+cs.opacity>.2&&
            (c.innerText?.trim()||c.matches('img,svg')||c.querySelector('img,svg'));
       }).sort((a,b)=>a.getBoundingClientRect().x-b.getBoundingClientRect().x);
       if(children.length<2||children.length>4||e.querySelectorAll('a,button,select,input').length>=2)continue;
       const left=children[0],right=children.at(-1),l=left.getBoundingClientRect(),r=right.getBoundingClientRect();
       if(l.left>innerWidth*.21||r.right<innerWidth*.8||r.left-l.right<innerWidth*.17||
          Math.min(l.bottom,r.bottom)<Math.max(l.top,r.top))continue;
       if([left,right,...e.querySelectorAll('*')].some(c=>parseFloat(getComputedStyle(c).fontSize)>31&&c.innerText?.trim()))continue;
       if(right.matches('a,button')||right.querySelector('a,button'))continue;
       return {top:Math.round(b.top),height:Math.round(b.height),width:Math.round(b.width),
         rule:parseFloat(s.borderBottomWidth)>0,groups:children.length};
     }
     return null;
    }""")


def motion_evidence(maps):
    """Summarize shifts of scale and density as observations, never a beauty score."""
    return [
        {
            "width": m["viewport"][0],
            "y": m["y"],
            "largest_type": max(
                (n[6] for n in m["out"] if n[0] != "IMG" and n[6]), default=0
            ),
            "pictures": [n[2:6] for n in m["out"] if n[0] == "IMG"],
            "text_blocks": sum(n[0] != "IMG" for n in m["out"]),
        }
        for m in maps
    ]


def needs_driver(source):
    from bs4 import BeautifulSoup

    doc = BeautifulSoup(source, "html.parser")
    return doc.select_one("[data-track]") is not None and not any(
        re.search(
            r"""setProperty\s*\(\s*['"\x60]--progress['"\x60]""", script.get_text()
        )
        for script in doc.select("script")
    )


def opening(maps):
    """Keep normalized boxes only. Never transfer copy, URLs or pixel data."""
    result = {}
    for m in maps:
        width, height = m["viewport"]
        if m["y"] != 0 or width in result:
            continue
        boxes = {}
        for tag, _, x, y, w, h, *_ in m["out"]:
            if tag not in ("H1", "IMG"):
                continue
            box = [
                round(a / limit, 3)
                for a, limit in zip(
                    (x + w / 2, y + h / 2, w, h), (width, height, width, height)
                )
            ]
            if (
                tag not in boxes
                or w * h > boxes[tag][2] * boxes[tag][3] * width * height
            ):
                boxes[tag] = box
        if boxes:
            result[width] = boxes
    return result


def echoes(first, candidate):
    """A review flag for a similar opening. Missing evidence never counts as a match."""
    matches = []
    for width, boxes in candidate.items():
        other = first.get(width, first.get(str(width), {}))
        if len(boxes) != 2 or boxes.keys() != other.keys():
            continue
        if all(
            abs(a - b) <= tolerance
            for tag in boxes
            for a, b, tolerance in zip(boxes[tag], other[tag], (0.11, 0.16, 0.13, 0.16))
        ):
            matches.append(width)
    return sorted(matches)
