"""Fail closed on frozen identities. Only normalized digests ship with the product."""

import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from typing import Annotated, Literal
from unicodedata import normalize
from urllib.parse import unquote, urlsplit

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field


class HoldoutGuardError(ValueError):
    """The packaged exclusion policy cannot be trusted."""


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SetOfHashes = Annotated[frozenset[Digest], Field(min_length=1)]
_HOST = re.compile(r"(?<![\w.-])(?:[\w-]+\.)+[\w-]+\.?", re.UNICODE)
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


class HoldoutViolation(ValueError):
    """Use opaque errors so a rejected reference does not reenter a prompt."""


def canonical(value: str) -> str:
    return " ".join(
        normalize("NFKC", unquote(value)).casefold().replace("。", ".").split()
    )


def host(value: str) -> str:
    text = canonical(value)
    raw = (
        urlsplit(text if "://" in text else "//" + text.removeprefix("//")).hostname
        or ""
    )
    return raw.rstrip(".").removeprefix("www.").encode("idna").decode("ascii")


def alias(value: str) -> str:
    return "".join(_TOKEN.findall(canonical(value)))


def aliases(value: str) -> set[str]:
    segments = re.split(r"\s+(?:and|x)\s+|[,;&/+|]", canonical(value))
    return {alias(part) for part in (value, *segments) if alias(part)}


@lru_cache(maxsize=16_384)
def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def pixel_digest(image: Image.Image) -> str:
    pixels = image.convert("RGB")
    return sha256(
        f"{image.width}x{image.height}:".encode() + pixels.tobytes()
    ).hexdigest()


class Extension(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal[1]
    inventory_sha256: Digest
    guard_sha256: Digest
    all_site_ids: SetOfHashes
    name_digests_by_len: Annotated[dict[int, SetOfHashes], Field(min_length=1)]
    short_name_digests: SetOfHashes


class HoldoutGuard(BaseModel):
    extension: Extension
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal[1]
    inventory_sha256: Digest
    reserve_sha256: Digest
    site_ids: SetOfHashes
    related_sites: SetOfHashes
    hosts: SetOfHashes
    authors: SetOfHashes
    source_keys: SetOfHashes
    brief_ids: SetOfHashes
    specimens: SetOfHashes
    crop_hashes: SetOfHashes
    pixels: SetOfHashes

    def blocked_host(self, url: str) -> bool:
        try:
            name = host(url)
        except (ValueError, UnicodeError):
            # Long filenames, dotted digests and malformed URLs can occur in free text.
            return False
        parts = name.split(".")
        return any(
            digest(".".join(parts[i:])) in self.hosts
            for i in range(max(1, len(parts) - 1))
        )

    def _identifier(self, value: str) -> bool:
        bare = re.sub(r"^(?:(?:site|link|m)-)+", "", value)
        if bare != value and self._identifier(bare):
            return True
        key = digest(value)
        return (
            key in self.extension.all_site_ids
            or key in self.site_ids
            or key in self.related_sites
            or key in self.brief_ids
            or key in self.specimens
            or key in self.source_keys
            or value in self.crop_hashes
            or value in self.pixels
        )

    def blocked_identity(
        self,
        *,
        site_id="",
        source_url="",
        author="",
        specimen_id="",
        source_key="",
        name="",
        title="",
    ) -> bool:
        return bool(
            any(
                self._identifier(canonical(v))
                for v in (site_id, specimen_id, source_key, source_url)
            )
            or (source_url and self.blocked_host(source_url))
            or any(digest(a) in self.authors for a in aliases(author))
            or any(self.blocked_title(v) for v in (name, title) if v)
        )

    def blocked_title(self, value: str) -> bool:
        # A common short word only constitutes evidence in an identity field.
        return digest(
            canonical(value)
        ) in self.extension.short_name_digests or self.blocked_text(value)

    def blocked_text(self, text: str) -> bool:
        clean = canonical(text)
        if self._identifier(clean) or digest(alias(clean)) in self.authors:
            return True
        if any(
            self._identifier(v.strip(".")) for v in re.findall(r"[\w.-]+", clean) if v
        ):
            return True
        if any(self._identifier(v) for v in re.findall(r"[\w-]+", clean) if v):
            return True
        if any(
            digest(v) in self.extension.all_site_ids
            for v in re.findall("[0-9a-f]{16}", clean)
        ):
            return True
        for pattern in (_HOST, re.compile(r"(?:[a-z0-9-]+\.)+[a-z0-9-]+")):
            if any(self.blocked_host(m.group()) for m in pattern.finditer(clean)):
                return True
        # In a refinement request tag names are syntax. Keep all attributes,
        # body copy and script text in scope, including standalone author aliases.
        prose = clean
        if "<html" in clean and "</html>" in clean:
            prose = re.sub(r"</?[a-z][a-z0-9-]*(?=[\s/>])", " ", clean)
        words = re.findall(r"[a-z0-9]+|[^\W_]+", prose)
        if any(
            digest("".join(words[i : i + n])) in self.authors
            for i in range(len(words))
            for n in range(1, min(5, len(words) - i) + 1)
        ):
            return True
        for size, keys in self.extension.name_digests_by_len.items():
            for i in range(len(clean) - size + 1):
                if sha256(clean[i : i + size].encode()).hexdigest() in keys:
                    return True
        return False

    def blocked(self, value) -> bool:
        if isinstance(value, str):
            return self.blocked_text(value)
        if isinstance(value, BaseModel):
            return self.blocked(value.model_dump(mode="json"))
        if isinstance(value, Mapping):
            for key, item in value.items():
                if (
                    key in {"name", "title", "site_name", "link_title", "site_title"}
                    and isinstance(item, str)
                    and self.blocked_title(item)
                ):
                    return True
                if self.blocked(key) or self.blocked(item):
                    return True
        elif isinstance(value, Iterable) and not isinstance(value, bytes):
            return any(self.blocked(v) for v in value)
        return False

    def require_clear(self, value) -> None:
        if self.blocked(value):
            raise HoldoutViolation(
                "Reserved evaluation identity or asset. Input excluded."
            )

    def blocked_image(self, data: bytes) -> bool:
        if sha256(data).hexdigest() in self.crop_hashes:
            return True
        with Image.open(BytesIO(data)) as image:
            return pixel_digest(image) in self.pixels


def load_guard() -> HoldoutGuard:
    """The public example reserves synthetic identities only. No private benchmark data."""
    tag = digest("reserved-example")
    name = "reserved demonstration site"
    ext = Extension(
        version=1,
        inventory_sha256=tag,
        guard_sha256=tag,
        all_site_ids={tag},
        name_digests_by_len={len(name): {digest(name)}},
        short_name_digests={tag},
    )
    return HoldoutGuard(
        extension=ext,
        version=1,
        inventory_sha256=tag,
        reserve_sha256=tag,
        site_ids={tag},
        related_sites={tag},
        hosts={digest("reserved.invalid")},
        authors={tag},
        source_keys={tag},
        brief_ids={tag},
        specimens={tag},
        crop_hashes={tag},
        pixels={tag},
    )
