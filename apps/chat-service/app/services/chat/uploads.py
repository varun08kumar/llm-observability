"""Checks an uploaded picture and re-encodes it before it is stored."""

from __future__ import annotations

import io

from PIL import Image, ImageOps

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_STORED_SIDE = 2048


class UploadError(ValueError):
    """The file is not a picture we accept. The message is shown to the user."""


def clean_picture(data: bytes) -> tuple[bytes, str]:
    """Return (bytes, content type) for a PNG or JPEG.

    The picture is re-encoded so that only pixels are kept: camera metadata
    such as the GPS position is dropped.
    """

    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as picture:
            if picture.width * picture.height > MAX_PIXELS:
                raise UploadError("That picture has too many pixels. Upload a smaller one.")
            kind = "PNG" if picture.format == "PNG" else "JPEG"
            upright = ImageOps.exif_transpose(picture)
            upright.thumbnail((MAX_STORED_SIDE, MAX_STORED_SIDE))
            if kind == "JPEG":
                upright = upright.convert("RGB")
            upright.info.clear()
            out = io.BytesIO()
            upright.save(out, kind)
    except UploadError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise UploadError("Upload a PNG or JPEG picture.") from None
    return out.getvalue(), f"image/{kind.lower()}"
