"""Data-access for conversations and messages.

The repository is the *only* place that speaks SQL, keeping the service layer
persistence-agnostic (repository pattern).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from llm_obs_shared.db.models import Conversation, ConversationStatus, Message


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, *, user_id: str, title: str) -> Conversation:
        conversation = Conversation(user_id=user_id, title=title, status=ConversationStatus.ACTIVE.value)
        self._session.add(conversation)
        await self._session.flush()
        return conversation

    async def get(self, conversation_id: str, *, user_id: str) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.status != ConversationStatus.DELETED.value,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(
        self, *, user_id: str, limit: int = 50, offset: int = 0, search: str | None = None
    ) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.status != ConversationStatus.DELETED.value,
            )
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if search:
            stmt = stmt.where(Conversation.title.ilike(f"%{search}%"))
        return list((await self._session.execute(stmt)).scalars().all())

    async def soft_delete(self, conversation_id: str, *, user_id: str) -> bool:
        stmt = (
            update(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .values(status=ConversationStatus.DELETED.value, updated_at=datetime.now(UTC))
        )
        result = await self._session.execute(stmt)
        return result.rowcount > 0

    async def touch(self, conversation_id: str) -> None:
        await self._session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(updated_at=datetime.now(UTC))
        )

    async def set_title(self, conversation_id: str, title: str) -> None:
        await self._session.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(title=title)
        )

    async def set_summary(
        self, conversation_id: str, summary: str | None, *, through: tuple[datetime, str] | None
    ) -> None:
        through_at, through_id = through or (None, None)
        await self._session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(summary=summary, summary_through_at=through_at, summary_through_id=through_id)
        )

    async def count_active(self) -> int:
        stmt = select(func.count()).select_from(Conversation).where(
            Conversation.status == ConversationStatus.ACTIVE.value
        )
        return int((await self._session.execute(stmt)).scalar_one())


class MessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, *, conversation_id: str, role: str, content: str) -> Message:
        message = Message(conversation_id=conversation_id, role=role, content=content)
        self._session.add(message)
        await self._session.flush()
        return message

    async def history(
        self, conversation_id: str, *, limit: int, after: tuple[datetime, str] | None = None
    ) -> list[Message]:
        # Fetch the latest `limit` messages (desc), then re-sort ascending so
        # the model sees them in chronological order. Without the subquery the
        # plain .limit() would return the *oldest* N messages, cutting off
        # recent context in long conversations.
        conditions = [Message.conversation_id == conversation_id]
        if after:
            conditions.append(tuple_(Message.created_at, Message.id) > tuple_(*after))
        latest = (
            select(Message.id)
            .where(*conditions)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
            .subquery()
        )
        stmt = (
            select(Message)
            .where(Message.id.in_(select(latest.c.id)))
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get(self, message_id: str, *, conversation_id: str) -> Message | None:
        stmt = select(Message).where(
            Message.id == message_id, Message.conversation_id == conversation_id
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def delete_from(self, conversation_id: str, message_id: str) -> bool:
        """Delete ``message_id`` and every message after it (editing a user
        turn invalidates whatever the model said in response to it, so that
        reply — and anything after it — has to go along with the edit)."""

        ordered = await self.history(conversation_id, limit=10_000)
        ids = [m.id for m in ordered]
        if message_id not in ids:
            return False
        to_delete = ids[ids.index(message_id) :]
        await self._session.execute(delete(Message).where(Message.id.in_(to_delete)))
        return True
