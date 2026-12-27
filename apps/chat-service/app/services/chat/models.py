"""Value and error types of a chat turn."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class PreparedChat:
    conversation_id: str
    request_id: str
    model: str
    provider: str
    messages: list[dict[str, Any]]
    is_new: bool
    user_message_id: str
    # The picture to show the model, loaded just before the call.
    image_id: str | None = None


class ConversationNotFound(Exception):
    pass


class MessageNotFound(Exception):
    pass
