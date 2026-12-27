"""Validate authored source before injecting trusted, immutable offline assets."""

import base64
import re
import unicodedata
from io import BytesIO

from bs4 import BeautifulSoup
from PIL import Image

from .fonts import font_head
from .guard import HoldoutViolation, load_guard

CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "img-src data: blob:; font-src data:; media-src data: blob:; base-uri 'none'; "
    "form-action 'none'; connect-src 'none'; object-src 'none'; frame-src 'none'"
)
SLOT = "art.webp"
RESOURCE_ATTRS = {
    "src",
    "href",
    "xlink:href",
    "action",
    "formaction",
    "srcset",
    "poster",
    "data",
    "background",
    "ping",
    "imagesrcset",
    "manifest",
}
# A data URL contains its own comma. Only the comma after a complete
# candidate (including an optional width/density descriptor) separates images.
SRCSET_ITEM = r"(?:data:[^,\s]*,[^,\s]+|#[^,\s]+)(?:\s+(?:[0-9]+w|[0-9.]+x))?"
SRCSET = re.compile(rf"\s*{SRCSET_ITEM}(?:\s*,\s*{SRCSET_ITEM})*\s*", re.IGNORECASE)
CSS_URL = re.compile(
    r"""\burl\(\s*(?:"([^"]*)"|'([^']*)'|([^()'"]*?))\s*\)""", re.IGNORECASE
)
JS_LITERAL = re.compile(
    r"""//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`""",
    re.DOTALL,
)
UNSAFE = re.compile(
    r"\b(?:eval|fetch|XMLHttpRequest|WebSocket|sendBeacon|importScripts|EventSource|"
    r"Worker|SharedWorker|WebTransport)\b|\b(?:Function|import)\s*\(|\bwindow\s*\.\s*open\b"
)


class PackagingError(ValueError):
    pass


def _check_js(script):
    def literal(match):
        value = match.group()
        if value.startswith("`"):
            for expression in re.findall(r"\$\{(.*?)\}", value, re.DOTALL):
                _check_js(expression)
        return " "

    code = JS_LITERAL.sub(literal, script)
    if UNSAFE.search(code) or re.search(r"\.(?:src|href|poster|srcset)\s*=(?!=)", code):
        raise PackagingError("Disallowed script operation")


def _check_copy(text, locale):
    if locale == "en" and any(
        c.isalpha() and "LATIN" not in unicodedata.name(c, "") for c in text
    ):
        raise PackagingError("Expected English public copy")


def _picture(art, guard):
    try:
        with Image.open(BytesIO(art)) as img:
            img.load()
            mime = Image.MIME[img.format]
        if guard.blocked_image(art):
            raise PackagingError("Excluded artwork")
    except (KeyError, OSError, ValueError) as exc:
        raise PackagingError("Invalid artwork") from exc
    return f"data:{mime};base64," + base64.b64encode(art).decode()


def package_html(
    source: str, art: bytes, *, output_locale="en", guard=None, assets=None
) -> str:
    guard = guard or load_guard()
    uri = _picture(art, guard)
    resources = {SLOT: uri}
    for name, data in (assets or {}).items():
        if name == SLOT or not re.fullmatch(r"[a-zA-Z0-9_-]+[.](jpg|png|webp)", name):
            raise PackagingError("Invalid picture name")
        resources[name] = _picture(data, guard)
    doc = BeautifulSoup(source, "html.parser")
    if (
        not doc.html
        or not doc.head
        or not doc.body
        or doc.find(["iframe", "object", "embed", "base", "form", "frame", "frameset"])
    ):
        raise PackagingError("Invalid document structure")
    if doc.find("meta", attrs={"http-equiv": re.compile("refresh", re.IGNORECASE)}):
        raise PackagingError("Redirect forbidden")
    copy = [doc.get_text(" ", strip=True)]
    for element in doc.find_all(["title", "a"]):
        if guard.blocked_title(element.get_text(" ", strip=True)):
            raise PackagingError("Excluded identity")
    try:
        # Scan authored text, including dynamically rendered strings, before adding binary data.
        for tag in doc.find_all(True):
            if tag.name in {"script", "style"}:
                guard.require_clear(tag.get_text())
            for value in tag.attrs.values():
                if not isinstance(value, str) or not value.startswith("data:"):
                    guard.require_clear(value)
    except HoldoutViolation:
        raise PackagingError("Excluded source") from None
    used = 0

    def resource(value, slot=False):
        nonlocal used
        value = value.strip()
        if slot and value in resources:
            used += 1
            return resources[value]
        if value.startswith("#") or value.lower().startswith("data:"):
            return value
        raise PackagingError("Unembedded resource")

    def css(value):
        value = re.sub(r"/\*.*?\*/", "", value, flags=re.DOTALL)
        if re.search(
            r"@import\b|(?:-webkit-)?image-set\(|\\[0-9a-f]{1,6}", value, re.IGNORECASE
        ):
            raise PackagingError("Disallowed CSS reference")
        if re.search(r"\burl\s*\(", CSS_URL.sub("", value), re.IGNORECASE):
            raise PackagingError("Malformed CSS URL")

        def replace(match):
            url = next(part for part in match.groups() if part is not None)
            return 'url("' + resource(url, True) + '")'

        return CSS_URL.sub(replace, value)

    styles = []
    for tag in doc.find_all(True):
        if tag.name == "script":
            _check_js(tag.get_text())
        if tag.name == "style":
            styles.append(tag.get_text())
            tag.string = css(styles[-1])
        for key, value in list(tag.attrs.items()):
            if key.startswith("on") or key == "srcdoc":
                raise PackagingError("Inline executable attribute")
            if not isinstance(value, str):
                continue
            if key in {"alt", "aria-label", "title", "placeholder"}:
                copy.append(value)
            if key in {"srcset", "imagesrcset"}:
                if not SRCSET.fullmatch(value):
                    raise PackagingError("Unembedded source set")
            elif key in RESOURCE_ATTRS:
                slot = (
                    (key == "src" and tag.name in {"img", "source"})
                    or (key == "poster" and tag.name == "video")
                    or (tag.name == "image" and key in {"href", "xlink:href"})
                )
                tag[key] = resource(value, slot)
            elif key == "style" or re.search(r"\burl\s*\(", value, re.IGNORECASE):
                styles.append(value)
                tag[key] = css(value)
            elif key == "font-family":
                styles.append(value)
    public = " ".join(copy)
    _check_copy(public, output_locale)
    try:
        guard.require_clear(public)
        fonts = font_head("\n".join(styles))
    except ValueError:
        raise PackagingError("Invalid copy or embedded font") from None
    policy = (
        '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="'
        + CSP
        + '">'
        + fonts
    )
    doc.head.insert(0, BeautifulSoup(policy, "html.parser"))
    upright = doc.new_tag("style")
    upright.string = "html,body,body *,body *::before,body *::after{font-style:normal!important;font-synthesis:none!important}"
    doc.head.append(upright)
    html = str(doc)
    if not used or SLOT in html or uri not in html:
        raise PackagingError("Missing or unresolved artwork slot")
    return html
