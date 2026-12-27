"""One server answers several users at once, up to a limit, and no job runs twice."""

import asyncio

import pytest
from fakeredis import FakeAsyncRedis

from app.config import Settings
from app.services.chat.job_queue import ChatJobQueue
from app.services.chat.worker import run_worker


class FakeChatService:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.started: list[str] = []
        self.running = 0
        self.most_at_once = 0

    async def recover_or_run(self, prepared, **_) -> None:
        self.started.append(prepared.request_id)
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        try:
            await asyncio.sleep(self.seconds)
        finally:
            self.running -= 1


def job(request_id: str) -> dict:
    return {"conversation_id": "c", "request_id": request_id, "user_message_id": "m",
            "model": "groq/fake", "provider": "groq", "messages": [], "user_id": "u", "session_id": "s"}


def settings(**overrides) -> Settings:
    defaults = {"chat_job_claim_idle_ms": 60_000, "chat_job_claim_interval_s": 60.0}
    return Settings(**{**defaults, **overrides})


def queue(redis) -> ChatJobQueue:
    return ChatJobQueue(redis, stream="jobs", group="workers")


async def run_workers(redis, service, config, *, seconds: float, workers: int = 1) -> None:
    stop = asyncio.Event()
    tasks = [
        asyncio.create_task(run_worker(chat_service=service, job_queue=queue(redis), settings=config, stop=stop))
        for _ in range(workers)
    ]
    await asyncio.sleep(seconds)
    stop.set()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def enqueue(redis, *request_ids: str) -> None:
    jobs = queue(redis)
    await jobs.ensure_group()
    for request_id in request_ids:
        await jobs.enqueue(job(request_id))


@pytest.mark.asyncio
async def test_two_users_get_replies_at_the_same_time():
    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=0.3)
    await enqueue(redis, "first", "second")

    await run_workers(redis, service, settings(), seconds=0.15)

    assert service.most_at_once == 2


@pytest.mark.asyncio
async def test_replies_in_progress_never_exceed_the_limit():
    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=0.1)
    await enqueue(redis, *[str(i) for i in range(7)])

    await run_workers(redis, service, settings(chat_worker_concurrency=3), seconds=1.0)

    assert service.most_at_once == 3
    assert sorted(service.started) == [str(i) for i in range(7)]


@pytest.mark.asyncio
async def test_a_full_server_leaves_waiting_jobs_for_other_servers():
    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=0.5)
    await enqueue(redis, "a", "b", "c")

    await run_workers(redis, service, settings(chat_worker_concurrency=1), seconds=0.2)

    pending = await redis.xpending("jobs", "workers")
    assert pending["pending"] == 1, "a server must only take what it can work on now"


@pytest.mark.asyncio
async def test_a_slow_reply_is_not_claimed_and_run_a_second_time():
    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=3.0)
    await enqueue(redis, "slow")
    config = settings(chat_job_claim_idle_ms=200, chat_job_claim_interval_s=0.05)

    # Longer than the worker's 2 s blocking read, so it checks for orphans mid-job.
    await run_workers(redis, service, config, seconds=3.5, workers=2)

    assert service.started == ["slow"]


@pytest.mark.asyncio
async def test_a_job_left_by_a_crashed_server_is_recovered():
    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=0.01)
    await enqueue(redis, "orphan")
    await queue(redis).read_new(block_ms=10)  # taken by a server that then dies
    await asyncio.sleep(0.3)
    config = settings(chat_job_claim_idle_ms=200, chat_job_claim_interval_s=0.05)

    await run_workers(redis, service, config, seconds=0.3)

    assert service.started == ["orphan"]
