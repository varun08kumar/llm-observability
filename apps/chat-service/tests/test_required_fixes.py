"""One test for each change needed to fix the two reported chat problems.

See docs/MINIMAL_FIX.md. Each test fails if its change is removed.
"""

import asyncio

import pytest
from fakeredis import FakeAsyncRedis
from test_concurrency import FakeChatService, enqueue, queue, run_workers, settings
from test_streaming import chunk, events, fake_model

from app.config import Settings
from app.services.chat.worker import run_worker
from app.services.llm import agent

SEARCH = [chunk(tool_call=("call-1", "web_search", '{"query": "news"}')), chunk(usage=(20, 5))]
ANSWER = [chunk("Big "), chunk("news."), chunk(usage=(40, 6))]


def fake_search(monkeypatch) -> list[str]:
    searched: list[str] = []

    async def search(query, **_):
        searched.append(query)
        return []

    monkeypatch.setattr(agent, "_do_web_search", search)
    return searched


# Problem 1: chat timed out.


def test_1_the_agent_can_be_built():
    """Needs bind_tools. Without it every question fails before reaching the model."""

    assert agent.build_agent(model="groq/fake", settings=Settings())


@pytest.mark.asyncio
async def test_2_a_web_search_question_runs_the_search(monkeypatch):
    """Needs the streamed tool call to be passed on to the agent."""

    searched = fake_search(monkeypatch)
    fake_model(monkeypatch, SEARCH, ANSWER)

    await events()

    assert searched == ["news"]


@pytest.mark.asyncio
async def test_3_the_answer_after_a_search_arrives_in_pieces(monkeypatch):
    """Needs streaming even when tools are offered, not one block at the end."""

    fake_search(monkeypatch)
    fake_model(monkeypatch, SEARCH, ANSWER)

    result = await events()

    assert [e["content"] for e in result if e["type"] == "token"] == ["Big ", "news."]


@pytest.mark.asyncio
async def test_4_the_token_count_includes_every_model_call(monkeypatch):
    """Needs the usage chunk at the end of each stream."""

    fake_search(monkeypatch)
    fake_model(monkeypatch, SEARCH, ANSWER)

    result = await events()

    assert result[-1] == {"type": "usage", "prompt_tokens": 60, "completion_tokens": 11, "total_tokens": 71}


# Problem 2: one reply at a time.


@pytest.mark.asyncio
async def test_5_a_second_user_does_not_wait_for_the_first():
    """Needs each job to run as its own task."""

    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=0.3)
    await enqueue(redis, "first", "second")

    await run_workers(redis, service, settings(), seconds=0.15)

    assert service.started == ["first", "second"]


@pytest.mark.asyncio
async def test_6_the_number_of_replies_at_once_is_limited():
    """Needs the chat_worker_concurrency setting, 10 by default."""

    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=0.3)
    await enqueue(redis, *[str(i) for i in range(12)])

    await run_workers(redis, service, settings(), seconds=0.15)

    assert service.most_at_once == 10


@pytest.mark.asyncio
async def test_7_a_long_reply_is_not_run_twice():
    """Needs the heartbeat, so crash recovery leaves a live server's job alone."""

    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=3.0)
    await enqueue(redis, "slow")
    config = settings(chat_job_claim_idle_ms=200, chat_job_claim_interval_s=0.05)

    await run_workers(redis, service, config, seconds=3.5, workers=2)

    assert service.started == ["slow"]


@pytest.mark.asyncio
async def test_8_a_server_shutting_down_finishes_its_replies():
    """Needs the worker to wait for running jobs before it stops."""

    redis, service = FakeAsyncRedis(decode_responses=True), FakeChatService(seconds=3.0)  # outlasts the 2 s queue read
    await enqueue(redis, "a", "b")
    stop = asyncio.Event()
    worker = asyncio.create_task(
        run_worker(chat_service=service, job_queue=queue(redis), settings=settings(), stop=stop)
    )
    await asyncio.sleep(0.1)

    stop.set()
    await asyncio.wait_for(worker, timeout=10)

    assert service.running == 0
