"""Image generation, backed by Pollinations.ai.

Pollinations is a free, keyless text-to-image API: a plain GET request
returns the generated image's raw bytes directly (no JSON envelope, no
auth) - so unlike xAI/OpenAI-style providers, this needs no API key at all.
"""

from __future__ import annotations

from urllib.parse import quote

import httpx

POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"

# Only raster formats are stored and served: an SVG from another site could
# carry script, and images are served from the app's own origin.
IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"})


class ImageGenError(Exception):
    pass


async def generate_image(prompt: str) -> tuple[bytes, str]:
    """Generate an image and return its bytes and content type."""

    url = POLLINATIONS_URL.format(prompt=quote(prompt))
    try:
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            resp = await client.get(url, params={"nologo": "true"})
            resp.raise_for_status()
            image_bytes = resp.content
            content_type = resp.headers.get("content-type", "image/jpeg").split(";")[0]
    except httpx.HTTPError as exc:
        raise ImageGenError(str(exc)) from exc

    if content_type not in IMAGE_TYPES:
        raise ImageGenError(f"Image service returned {content_type}, not an image.")
    return image_bytes, content_type
