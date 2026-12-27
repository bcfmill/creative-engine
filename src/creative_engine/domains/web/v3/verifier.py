"""Run each page on an isolated offline origin."""

from contextlib import contextmanager

from .packager import CSP

VIEWPORTS = ((320, 640), (390, 844), (768, 1024), (1024, 768), (1280, 800), (1440, 900))
DOCUMENT = "https://web-v3.invalid/index.html"
LAYOUT = """initial => {
  const errors = [];
  if (document.documentElement.scrollWidth > innerWidth + 1) errors.push('horizontal overflow');
  if ([...document.images].some(i => !i.complete || !i.naturalWidth)) errors.push('broken image');
  const ids = [...document.querySelectorAll('[id]')].map(e => e.id);
  if (new Set(ids).size !== ids.length) errors.push('duplicate id');
  if ([...document.querySelectorAll('a[href^="#"]')].some(a =>
      !document.getElementById(decodeURIComponent(a.hash.slice(1))))) errors.push('broken anchor');
  if (initial) {
    const act = document.getElementById('act'), r = act?.getBoundingClientRect();
    if (!r || !r.width || !r.height || act.disabled || r.top < 0 || r.bottom > innerHeight ||
        r.left < 0 || r.right > innerWidth || +getComputedStyle(act).opacity === 0 ||
        !act.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2)))
      errors.push('primary not reachable above fold');
  }
  return errors;
}"""


@contextmanager
def _page(browser, html, size, label, errors, reduced=False):
    width, height = size
    with browser.new_context(
        offline=True,
        service_workers="block",
        viewport={"width": width, "height": height},
        has_touch=width == 390,
        reduced_motion="reduce" if reduced else "no-preference",
    ) as context:
        page = context.new_page()
        loaded = False

        def route_request(route):
            nonlocal loaded
            request = route.request
            if (
                not loaded
                and request.url == DOCUMENT
                and request.is_navigation_request()
                and request.frame == page.main_frame
            ):
                loaded = True
                route.fulfill(
                    body=html,
                    headers={
                        "content-type": "text/html; charset=utf-8",
                        "content-security-policy": CSP,
                    },
                )
            elif (
                request.url.startswith(("data:", "blob:"))
                and not request.is_navigation_request()
            ):
                route.continue_()
            else:
                errors.append(label + " blocked request")
                route.abort("blockedbyclient")

        context.route("**/*", route_request)
        context.set_default_timeout(3000)
        page.on("pageerror", lambda _: errors.append(label + " pageerror"))
        page.on(
            "console",
            lambda msg: (
                errors.append(label + " console.error") if msg.type == "error" else None
            ),
        )
        page.goto(DOCUMENT, wait_until="load", timeout=8000)
        page.evaluate("() => document.fonts.ready.then(() => true)")
        yield page
