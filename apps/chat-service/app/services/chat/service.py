"""Chat orchestration: conversation state + inference + streaming.

This is the service layer. It coordinates repositories and the LLM
client but contains no framework or SQL details itself.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import Settings
from app.repositories.conversation_repository import (
    ConversationRepository,
    MessageRepository,
)
from app.services.chat import vision
from app.services.chat.compaction import compact
from app.services.chat.history import answered_turns, derive_title, system_prompt
from app.services.chat.images import ImageTurnsMixin
from app.services.chat.job_queue import ChatJobQueue
from app.services.chat.keys import cancel_key, partial_key
from app.services.chat.models import ConversationNotFound, MessageNotFound, PreparedChat
from app.services.chat.relay import QueueRelayMixin
from app.services.llm.client import LLMClient, LLMError
from app.services.llm.providers import provider_for_model
from llm_obs_sdk import observation_context
from llm_obs_shared.db.session import Database
from llm_obs_shared.logging import get_logger

logger = get_logger(__name__)


class ChatService(QueueRelayMixin, ImageTurnsMixin):
    def __init__(
        self,
        *,
        db: Database,
        llm: LLMClient,
        settings: Settings,
        redis: Redis,
        job_queue: ChatJobQueue,
    ) -> None:
        self._db = db
        self._llm = llm
        self._settings = settings
        self._redis = redis
        self._job_queue = job_queue

    async def _fit_history(
        self,
        conversation_id: str,
        *,
        rows: list[dict[str, Any]],
        summary: str | None,
        message: str,
        model: str,
        user_id: str,
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Compact if the history is over budget, and save a new summary."""

        async def summarize(messages: list[dict[str, Any]]) -> str:
            with observation_context(
                conversation_id=conversation_id,
                user_id=user_id,
                endpoint="/chat/compaction",
                request_id=uuid.uuid4().hex,
            ):
                return await self._llm.summarize(model=model, messages=messages)

        summary, turns, covered = await compact(
            answered_turns(rows),
            summary=summary,
            new_message=message,
            budget=self._settings.context_token_budget,
            keep_tokens=self._settings.context_keep_tokens,
            summarize=summarize,
        )
        if covered:
            async with self._db.session() as session:
                await ConversationRepository(session).set_summary(
                    conversation_id, summary, through=(covered["created_at"], covered["id"])
                )
        return summary, [{"role": t["role"], "content": t["content"]} for t in turns]

    async def prepare(
        self,
        *,
        user_id: str,
        message: str,
        conversation_id: str | None,
        model: str | None,
        edit_message_id: str | None = None,
    ) -> PreparedChat:
        """Resolve conversation, persist the user turn, and assemble the prompt.

        If ``edit_message_id`` is set, that message (which must be an existing
        ``user`` turn in this conversation) and everything after it — including
        whatever the model replied — is deleted first, and ``message`` is
        inserted as its replacement. The rest of the flow is identical to a
        normal turn: the model sees only history up to the edit point.
        """

        model = model or self._settings.default_model
        provider = provider_for_model(model)
        request_id = uuid.uuid4().hex

        async with self._db.session() as session:
            conv_repo = ConversationRepository(session)
            msg_repo = MessageRepository(session)

            is_new = False
            if conversation_id:
                conversation = await conv_repo.get(conversation_id, user_id=user_id)
                if conversation is None:
                    raise ConversationNotFound(conversation_id)
            else:
                if edit_message_id:
                    raise ConversationNotFound(conversation_id)
                title = derive_title(message)
                conversation = await conv_repo.create(user_id=user_id, title=title)
                conversation_id = conversation.id
                is_new = True

            if edit_message_id:
                target = await msg_repo.get(edit_message_id, conversation_id=conversation_id)
                if target is None or target.role != "user":
                    raise MessageNotFound(edit_message_id)
                # A summary that covers the edited turn describes text that is
                # about to disappear.
                if conversation.summary_through_at and target.created_at <= conversation.summary_through_at:
                    await conv_repo.set_summary(conversation_id, None, through=None)
                    await session.refresh(conversation)
                await msg_repo.delete_from(conversation_id, edit_message_id)

            summary, rows = None, []
            if not is_new:
                summary = conversation.summary
                after = None
                if conversation.summary_through_at:
                    after = (conversation.summary_through_at, conversation.summary_through_id)
                stored = await msg_repo.history(
                    conversation_id, limit=self._settings.max_history_messages, after=after
                )
                rows = [
                    {"role": m.role, "content": m.content, "id": m.id, "created_at": m.created_at} for m in stored
                ]
            user_message = await msg_repo.add(conversation_id=conversation_id, role="user", content=message)
            await conv_repo.touch(conversation_id)

        # Outside the session: summarizing calls the model, which can take seconds.
        summary, history = await self._fit_history(
            conversation_id, rows=rows, summary=summary, message=message, model=model, user_id=user_id
        )
        system = system_prompt()
        if summary:
            system += f"\n\nSummary of the earlier part of this conversation:\n{summary}"
        image_id = vision.latest_image_id(rows)
        if image_id and not vision.can_see(model):
            system += f"\n\n{vision.CANNOT_SEE}"
            image_id = None
        prompt_messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": message}]

        return PreparedChat(
            conversation_id=conversation_id,
            request_id=request_id,
            model=model,
            provider=provider,
            messages=prompt_messages,
            is_new=is_new,
            user_message_id=user_message.id,
            image_id=image_id,
        )

    async def _messages_for(self, prepared: PreparedChat, user_id: str) -> list[dict[str, Any]]:
        """The prompt, with the latest picture attached if the model can see it."""

        if not prepared.image_id:
            return prepared.messages
        found = await self.get_image(prepared.image_id, user_id=user_id)
        data_url = found and vision.as_data_url(found[0])
        return vision.attach(prepared.messages, data_url) if data_url else prepared.messages

    async def _persist_assistant(self, conversation_id: str, content: str) -> None:
        async with self._db.session() as session:
            msg_repo = MessageRepository(session)
            conv_repo = ConversationRepository(session)
            await msg_repo.add(conversation_id=conversation_id, role="assistant", content=content)
            await conv_repo.touch(conversation_id)

    async def complete(self, prepared: PreparedChat, *, user_id: str, session_id: str) -> dict[str, Any]:
        """Non-streaming completion."""

        with observation_context(
            session_id=session_id,
            conversation_id=prepared.conversation_id,
            user_id=user_id,
            endpoint="/chat",
            request_id=prepared.request_id,
        ):
            content, usage = await self._llm.complete(
                model=prepared.model, messages=await self._messages_for(prepared, user_id)
            )
        await self._persist_assistant(prepared.conversation_id, content)
        return {"content": content, "usage": usage}

    async def stream(
        self, prepared: PreparedChat, *, user_id: str, session_id: str
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream a completion as semantic events; persists the final message.

        Client cancellation propagates as ``GeneratorExit``/``CancelledError``;
        we still persist whatever was generated so the conversation stays
        consistent, and the SDK records the call as cancelled.
        """

        collected: list[str] = []
        usage: dict[str, Any] = {}
        errored = False
        yield {"event": "start", "data": {
            "conversation_id": prepared.conversation_id,
            "request_id": prepared.request_id,
            "user_message_id": prepared.user_message_id,
            "model": prepared.model,
            "provider": prepared.provider,
        }}
        try:
            with observation_context(
                session_id=session_id,
                conversation_id=prepared.conversation_id,
                user_id=user_id,
                endpoint="/chat/stream",
                request_id=prepared.request_id,
            ):
                messages = await self._messages_for(prepared, user_id)
                async for event in self._llm.stream(model=prepared.model, messages=messages):
                    if event["type"] == "token":
                        collected.append(event["content"])
                        try:
                            async with self._redis.pipeline(transaction=False) as pipe:
                                pipe.append(partial_key(prepared.request_id), event["content"])
                                pipe.expire(partial_key(prepared.request_id), self._settings.chat_partial_ttl_s)
                                await pipe.execute()
                        except RedisError:
                            pass
                        yield {"event": "token", "data": {"content": event["content"]}}
                    elif event["type"] == "usage":
                        usage = {k: v for k, v in event.items() if k != "type"}
                        yield {"event": "usage", "data": usage}
                    elif event["type"] == "tool_call":
                        yield {"event": "tool_call", "data": {"name": event["name"], "query": event["query"]}}
                    try:
                        if await self._redis.exists(cancel_key(prepared.request_id)):
                            logger.info("Chat job cancelled", extra={"request_id": prepared.request_id})
                            break
                    except RedisError:
                        pass
        except LLMError as exc:
            errored = True
            yield {"event": "error", "data": {"message": str(exc)}}
        except Exception:  # noqa: BLE001 - the client must hear about it, not wait for a timeout
            errored = True
            logger.exception("Chat completion failed", extra={"request_id": prepared.request_id})
            yield {"event": "error", "data": {"message": "Something went wrong while generating the reply."}}
        finally:
            text = "".join(collected)
            if text:
                await self._persist_assistant(prepared.conversation_id, text)
            # This process is finishing the job itself (whether cleanly,
            # cancelled, or errored) — nothing will need to recover it, so
            try:
                await self._redis.delete(partial_key(prepared.request_id))
            except RedisError:
                pass
        if not errored:
            yield {"event": "done", "data": {
                "conversation_id": prepared.conversation_id,
                "usage": usage,
            }}
