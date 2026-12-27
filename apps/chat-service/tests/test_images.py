from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.chat import images
from app.services.chat.history import answered_turns


class FakeDatabase:
    @asynccontextmanager
    async def session(self):
        yield None


@pytest.mark.asyncio
async def test_the_message_links_to_the_image_instead_of_containing_it(monkeypatch):
    saved = {}

    class Messages:
        def __init__(self, session):
            pass

        async def add(self, **fields):
            return SimpleNamespace(id="m1", **fields)

    class Images:
        def __init__(self, session):
            pass

        async def add(self, **fields):
            saved.update(fields)
            return "0" * 32

    class Conversations:
        def __init__(self, session):
            pass

        async def touch(self, conversation_id):
            pass

    monkeypatch.setattr(images, "MessageRepository", Messages)
    monkeypatch.setattr(images, "ImageRepository", Images)
    monkeypatch.setattr(images, "ConversationRepository", Conversations)
    service = images.ImageTurnsMixin()
    service._db = FakeDatabase()

    message = await service._save_image_reply("c1", alt="a [red] fox", data=b"\x89PNG", content_type="image/png")

    assert message.content == f"![a (red) fox](/api/images/{'0' * 32})"
    assert saved == {"message_id": "m1", "content_type": "image/png", "data": b"\x89PNG"}


def test_image_links_are_not_sent_to_the_model():
    history = [
        {"role": "user", "content": "draw a fox"},
        {"role": "assistant", "content": f"![fox](/api/images/{'a' * 32})"},
    ]

    assert answered_turns(history)[1]["content"] == "![fox]([image])"
