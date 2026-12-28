"""Lets a model that can see images look at the latest picture in a chat."""

from __future__ import annotations

import base64
import io
import re
from typing import Any

import litellm
from PIL import Image

# A picture older than this many messages is no longer sent with new questions.
RECENT_MESSAGES = 6
MAX_SIDE = 1024

CANNOT_SEE = (
    "This conversation contains a picture that you cannot see. If the user asks about it, say that this "
    "model cannot view images and suggest choosing one that can, such as Claude or Gemini. Do not describe it "
    "from its caption, its title or the earlier messages."
)
CAN_SEE = "The picture attached to the latest message is the most recent one shown in this conversation."

_LINK = re.compile(r"/api/images/([0-9a-f]{32})")


def latest_image_id(rows: list[dict[str, Any]]) -> str | None:
    for row in reversed(rows[-RECENT_MESSAGES:]):
        if found := _LINK.search(row["content"]):
            return found.group(1)
    return None


def can_see(model: str) -> bool:
    try:
        return bool(litellm.supports_vision(model=model))
    except Exception:  # noqa: BLE001 - an unknown model is treated as text-only
        return False


def as_data_url(data: bytes) -> str | None:
    """A JPEG no larger than MAX_SIDE, so it is cheap to send. None if unreadable."""

    try:
        with Image.open(io.BytesIO(data)) as picture:
            picture.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            picture.convert("RGB").save(out, "JPEG", quality=85)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def attach(messages: list[dict[str, Any]], data_url: str) -> list[dict[str, Any]]:
    """A copy of the prompt with the picture added to the last (user) message."""

    system, *history, question = messages
    return [
        {**system, "content": f"{system['content']}\n\n{CAN_SEE}"},
        *history,
        {
            **question,
            "content": [
                {"type": "text", "text": question["content"]},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]
