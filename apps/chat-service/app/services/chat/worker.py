"""Background consumer that turns queued chat jobs into LLM calls.

Runs inside every chat-service replica (not a separate deployment/image),
so the job queue's crash-survival property comes for free from the
existing multi-replica setup (see infra/k8s/21-chat-service.yaml's
HorizontalPodAutoscaler): if the replica that enqueued a job dies before
finishing it, another replica's worker loop reclaims and finishes it.

Each worker processes up to ``settings.chat_worker_concurrency`` jobs in
parallel (via asyncio tasks + a semaphore), so multiple users receive
streaming replies at the same time from a single replica. Scale out
replicas to increase total throughput further.
"""

from __future__ import annotations

import asyncio
import time

from app.config import Settings
from app.services.chat.job_queue import ChatJobQueue, JobEntry
from app.services.chat.service import ChatService, PreparedChat
from llm_obs_shared.logging import get_logger

logger = get_logger(__name__)


async def run_worker(
    *,
    chat_service: ChatService,
    job_queue: ChatJobQueue,
    settings: Settings,
    stop: asyncio.Event,
) -> None:
    await job_queue.ensure_group()
    limit = settings.chat_worker_concurrency
    in_flight: set[asyncio.Task] = set()
    last_reclaim = 0.0
    logger.info("Chat job worker started", extra={"concurrency": limit})
    while not stop.is_set():
        try:
            # Take only what can start now. Anything else stays in the stream,
            # where a replica with a free slot can pick it up.
            if len(in_flight) >= limit:
                await asyncio.wait(in_flight, return_when=asyncio.FIRST_COMPLETED)
                continue

            now = time.monotonic()
            if now - last_reclaim >= settings.chat_job_claim_interval_s:
                last_reclaim = now
                orphaned = await job_queue.reclaim_orphaned(
                    idle_ms=settings.chat_job_claim_idle_ms, count=limit - len(in_flight)
                )
                for entry in orphaned:
                    logger.warning("Reclaimed orphaned chat job", extra={"request_id": entry[1].get("request_id")})
                    _spawn(chat_service, job_queue, entry, settings, in_flight)

            free = limit - len(in_flight)
            if free > 0:
                for entry in await job_queue.read_new(block_ms=2000, count=free):
                    _spawn(chat_service, job_queue, entry, settings, in_flight)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one bad iteration must not kill the worker
            logger.exception("Chat job worker loop error")
            await asyncio.sleep(1)

    # Drain in-flight tasks before the lifespan shuts down.
    if in_flight:
        await asyncio.gather(*in_flight, return_exceptions=True)
    logger.info("Chat job worker stopped")


def _spawn(
    chat_service: ChatService,
    job_queue: ChatJobQueue,
    entry: JobEntry,
    settings: Settings,
    in_flight: set[asyncio.Task],
) -> None:
    task = asyncio.create_task(_process_with_heartbeat(chat_service, job_queue, entry, settings))
    in_flight.add(task)
    task.add_done_callback(in_flight.discard)


async def _process_with_heartbeat(
    chat_service: ChatService, job_queue: ChatJobQueue, entry: JobEntry, settings: Settings
) -> None:
    heartbeat = asyncio.create_task(_keep_claimed(job_queue, entry[0], settings.chat_job_claim_idle_ms / 3000))
    try:
        await _process(chat_service, job_queue, entry)
    finally:
        heartbeat.cancel()


async def _keep_claimed(job_queue: ChatJobQueue, message_id: str, every_s: float) -> None:
    """Show that this job's server is alive, so a long reply isn't mistaken
    for one abandoned by a crash and run again elsewhere."""

    while True:
        await asyncio.sleep(every_s)
        try:
            await job_queue.touch(message_id)
        except Exception:  # noqa: BLE001 - try again on the next beat
            logger.warning("Could not refresh the claim on a chat job")


async def _process(chat_service: ChatService, job_queue: ChatJobQueue, entry: JobEntry) -> None:
    message_id, job = entry
    prepared = PreparedChat(
        conversation_id=job["conversation_id"],
        request_id=job["request_id"],
        user_message_id=job["user_message_id"],
        model=job["model"],
        provider=job["provider"],
        messages=job["messages"],
        image_id=job.get("image_id"),
        is_new=False,
    )
    try:
        await chat_service.recover_or_run(prepared, user_id=job["user_id"], session_id=job["session_id"])
    except Exception:  # noqa: BLE001 - a poison-pill job must not wedge the queue forever
        logger.exception("Chat job failed", extra={"request_id": job.get("request_id")})
    finally:
        await job_queue.ack(message_id)
