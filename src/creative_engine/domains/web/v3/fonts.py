"""Embed only requested local families, including their original licenses."""

import base64
import json
import re
from hashlib import sha256
from importlib.resources import files

REGISTRY_SHA = "9e8f46d9da5c50a5aade3ba1981211396bd41adb7fa91ac3bf4e90ea7e070a1b"


def font_head(css: str, directory=None) -> str:
    root = directory or files(__package__).joinpath("resources")

    def checked(name, expected):
        try:
            data = (root / name).read_bytes()
        except OSError:
            raise ValueError("Missing font resource") from None
        if sha256(data).hexdigest() != expected:
            raise ValueError("Invalid font resource")
        return data

    licenses = {}
    faces = []
    for item in json.loads(checked("registry.json", REGISTRY_SHA)):
        family = item["family"]
        if not re.search(
            r"(?<![\w-])" + re.escape(family) + r"(?![\w-])", css, re.IGNORECASE
        ):
            continue
        font = checked(item["file"], item["sha256"])
        licenses[family] = checked(
            item["license_file"], item["license_sha256"]
        ).decode()
        faces.append(
            f"@font-face{{font-family:'{family}';font-weight:{item['weight']};"
            f"font-style:{item['style']};font-display:swap;"
            f"src:url(data:font/woff2;base64,{base64.b64encode(font).decode()}) format('woff2')}}"
        )
    if not faces:
        return ""
    text = "\n".join(licenses.values()).replace("--", "–")
    return "<style>" + "".join(faces) + "</style>\n<!--\n" + text + "\n-->"
