"""Runs a reply as a durable job and relays its events back over Redis."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from redis.exceptions import RedisError

from app.services.chat.keys import cancel_key, event_channel, partial_key
from app.services.chat.models import PreparedChat
from llm_obs_shared.logging import get_logger

logger = get_logger(__name__)


class QueueRelayMixin:
    async def stream_via_queue(
        self, prepared: PreparedChat, *, user_id: str, session_id: str
    ) -> AsyncIterator[dict[str, Any]]:
        """HTTP-facing entry point for streaming: enqueue the actual work as
        a durable job (see job_queue.py) rather than calling the provider
        inline, then relay events back over Redis Pub/Sub as they're
        published by whichever replica's worker ends up processing it
        (almost always this same process, moments later — the queue hop
        adds negligible latency in the common case, and buys durability in
        the uncommon one)."""

        channel = event_channel(prepared.request_id)
        pubsub = self._redis.pubsub()
        try:
            await pubsub.subscribe(channel)
        except RedisError as exc:
            logger.warning("Redis unavailable, streaming inline", extra={"error": str(exc)})
            await pubsub.aclose()
            async for event in self.stream(prepared, user_id=user_id, session_id=session_id):
                yield event
            return
        try:
            job = {
                "conversation_id": prepared.conversation_id,
                "request_id": prepared.request_id,
                "user_message_id": prepared.user_message_id,
                "model": prepared.model,
                "provider": prepared.provider,
                "messages": prepared.messages,
                "image_id": prepared.image_id,
                "user_id": user_id,
                "session_id": session_id,
            }
            try:
                await self._job_queue.enqueue(job)
            except RedisError as exc:
                logger.warning("Redis enqueue failed, streaming inline", extra={"error": str(exc)})
                async for event in self.stream(prepared, user_id=user_id, session_id=session_id):
                    yield event
                return

            deadline = time.monotonic() + self._settings.chat_job_relay_timeout_s
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    yield {"event": "error", "data": {"message": "Timed out waiting for a response."}}
                    return
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=min(remaining, 1.0))
                if message is None:
                    continue
                event = json.loads(message["data"])
                yield event
                if event["event"] in ("done", "error"):
                    return
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()

    async def run_and_publish(self, prepared: PreparedChat, *, user_id: str, session_id: str) -> None:
        """Worker-side counterpart to stream_via_queue: run the real
        completion (persisting as it goes, same as ``stream``) and publish
        each event for any relay currently listening. Runs to completion —
        and still persists — even if nobody ends up listening at all,
        which is the entire point: the client's HTTP connection dying
        doesn't stop this."""

        channel = event_channel(prepared.request_id)
        async for event in self.stream(prepared, user_id=user_id, session_id=session_id):
            try:
                await self._redis.publish(channel, json.dumps(event))
            except RedisError:
                pass

    async def recover_or_run(self, prepared: PreparedChat, *, user_id: str, session_id: str) -> None:
        """Entry point for the worker loop — covers both fresh jobs and ones
        reclaimed from a crashed worker (see chat_worker.py's
        reclaim_orphaned/XAUTOCLAIM).

        A fresh job has no partial buffer yet (nothing has streamed), so this
        just runs normally. A reclaimed job may have one: its original worker
        died mid-stream, after showing the user some tokens but before its own
        ``stream()`` call reached the ``finally`` block that persists and
        cleans up. In that case we persist exactly what was already shown
        instead of silently generating a different answer from scratch —
        the model is never called again here. Whether to get the rest of the
        answer becomes the user's own choice, via the existing Continue
        button, once the truncated message is just sitting in history like
        any other turn.
        """

        try:
            partial = await self._redis.get(partial_key(prepared.request_id))
        except RedisError:
            partial = None
        if partial:
            await self._persist_assistant(prepared.conversation_id, partial)
            try:
                await self._redis.delete(partial_key(prepared.request_id))
            except RedisError:
                pass
            logger.warning(
                "Recovered a crashed worker's partial response",
                extra={"request_id": prepared.request_id, "chars_recovered": len(partial)},
            )
            return
        await self.run_and_publish(prepared, user_id=user_id, session_id=session_id)

    async def request_cancel(self, request_id: str) -> None:
        """Flag a request as cancelled so the worker (which isn't driven by
        the HTTP request/generator anymore, and so can't rely on
        GeneratorExit) stops consuming tokens for it on its next check."""

        try:
            await self._redis.set(cancel_key(request_id), "1", ex=300)
        except RedisError:
            pass
