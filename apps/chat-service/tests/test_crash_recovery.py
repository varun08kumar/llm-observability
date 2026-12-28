"""What the user's conversation holds after a server dies during a reply."""

import asyncio

import pytest
from fakeredis import FakeAsyncRedis
from test_concurrency import enqueue, queue, run_workers, settings

from app.services.chat.keys import partial_key
from app.services.chat.models import PreparedChat
from app.services.chat.service import ChatService

CRASH = {"chat_job_claim_idle_ms": 200, "chat_job_claim_interval_s": 0.05}


class FakeModel:
    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, **_):
        self.calls += 1
        yield {"type": "token", "content": "Full answer."}


def chat_server(redis, saved: list[str]):
    model = FakeModel()
    service = ChatService(db=None, llm=model, settings=settings(**CRASH), redis=redis, job_queue=queue(redis))

    async def save(_conversation_id, content):
        saved.append(content)

    service._persist_assistant = save
    return service, model


async def take_job_then_die(redis):
    """A server reads the job and never acknowledges it."""

    await enqueue(redis, "reply-1")
    [(_, job)] = await queue(redis).read_new(block_ms=10)
    return job


@pytest.mark.asyncio
async def test_crash_mid_reply_saves_what_the_user_already_saw():
    redis, saved = FakeAsyncRedis(decode_responses=True), []
    service, model = chat_server(redis, saved)
    await take_job_then_die(redis)
    await redis.set(partial_key("reply-1"), "Half an ans")  # left by the dead server
    await asyncio.sleep(0.3)

    await run_workers(redis, service, settings(**CRASH), seconds=0.3)

    assert saved == ["Half an ans"]
    assert model.calls == 0, "a different answer must not be generated"
    assert await redis.exists(partial_key("reply-1")) == 0
    assert await redis.xlen("jobs") == 0


@pytest.mark.xfail(strict=True, reason="Known limit: delivery is at-least-once, so the reply is saved twice")
@pytest.mark.asyncio
async def test_crash_after_saving_but_before_marking_done_keeps_one_reply():
    redis, saved = FakeAsyncRedis(decode_responses=True), []
    service, _ = chat_server(redis, saved)
    job = await take_job_then_die(redis)
    # The dead server got as far as saving the reply, but not acknowledging the job.
    prepared_fields = {k: v for k, v in job.items() if k not in ("user_id", "session_id")}
    await service.recover_or_run(PreparedChat(is_new=False, **prepared_fields), user_id="u", session_id="s")
    await asyncio.sleep(0.3)

    await run_workers(redis, service, settings(**CRASH), seconds=0.3)

    assert saved == ["Full answer."]
