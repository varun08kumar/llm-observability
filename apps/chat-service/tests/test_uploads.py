import io

import pytest
from fastapi import HTTPException
from PIL import Image

from app.api.routes_chat import _read_upload
from app.services.chat.uploads import MAX_STORED_SIDE, MAX_UPLOAD_BYTES, UploadError, clean_picture


def picture(kind: str, size=(40, 20), **options) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, kind, **options)
    return out.getvalue()


@pytest.mark.parametrize("kind", ["PNG", "JPEG"])
def test_png_and_jpeg_are_accepted(kind):
    data, content_type = clean_picture(picture(kind))

    assert content_type == f"image/{kind.lower()}"
    assert Image.open(io.BytesIO(data)).size == (40, 20)


def test_metadata_is_removed_and_the_picture_stays_upright():
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees
    exif[0x010F] = "SecretCamera"

    data, _ = clean_picture(picture("JPEG", exif=exif))

    assert b"SecretCamera" not in data
    assert Image.open(io.BytesIO(data)).size == (20, 40)


def test_a_large_picture_is_scaled_down():
    data, _ = clean_picture(picture("PNG", size=(4000, 1000)))

    assert max(Image.open(io.BytesIO(data)).size) == MAX_STORED_SIDE


@pytest.mark.parametrize("data", [b"", b"not a picture", b"<svg/>", picture("GIF")])
def test_other_files_are_refused(data):
    with pytest.raises(UploadError):
        clean_picture(data)


class Body:
    def __init__(self, size: int):
        self.size = size

    async def stream(self):
        yield b"x" * self.size


@pytest.mark.asyncio
async def test_a_file_over_the_limit_is_refused():
    with pytest.raises(HTTPException) as error:
        await _read_upload(Body(MAX_UPLOAD_BYTES + 1))

    assert error.value.status_code == 413
