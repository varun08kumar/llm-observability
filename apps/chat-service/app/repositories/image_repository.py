"""SQL for stored images."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from llm_obs_shared.db.models import Conversation, ConversationStatus, Image, Message


class ImageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, *, message_id: str, content_type: str, data: bytes) -> str:
        image = Image(message_id=message_id, content_type=content_type, data=data)
        self._session.add(image)
        await self._session.flush()
        return image.id

    async def get_for_user(self, image_id: str, *, user_id: str) -> Image | None:
        """The image, only if it belongs to one of this user's live conversations."""

        stmt = (
            select(Image)
            .join(Message, Message.id == Image.message_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Image.id == image_id,
                Conversation.user_id == user_id,
                Conversation.status != ConversationStatus.DELETED.value,
            )
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()
