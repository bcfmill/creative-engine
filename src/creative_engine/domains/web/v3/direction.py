from io import BytesIO

from PIL import Image


def validate_photo(data, credit, guard):
    if not credit or not credit.strip():
        raise ValueError("Supply a photographer and usage credit")
    guard.require_clear(credit)
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in ("WEBP", "JPEG", "PNG") or getattr(
                image, "is_animated", False
            ):
                raise ValueError("Expected a single photograph")
            image.load()
    except OSError:
        raise ValueError("Unreadable photograph") from None
    if guard.blocked_image(data):
        raise ValueError("Excluded photograph")
    return True
