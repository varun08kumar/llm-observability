"""Replies stream piece by piece, with and without web search, and count tokens."""

from types import SimpleNamespace as NS

import litellm
import pytest

from app.config import Settings
from app.services.llm import agent as langgraph_agent
from app.services.llm.client import LLMClient


def chunk(content=None, tool_call=None, usage=None):
    if usage:
        prompt, completion = usage
        return NS(choices=[], usage=NS(prompt_tokens=prompt, completion_tokens=completion,
                                       total_tokens=prompt + completion))
    calls = None
    if tool_call:
        call_id, name, arguments = tool_call
        calls = [NS(id=call_id, index=0, function=NS(name=name, arguments=arguments))]
    return NS(choices=[NS(delta=NS(content=content, tool_calls=calls))], usage=None)


def fake_model(monkeypatch, *turns):
    """Each turn is the list of chunks one model call streams back."""

    remaining = list(turns)

    async def acompletion(**kwargs):
        assert kwargs.get("stream") is True, "the model was not asked to stream"

        async def generate(chunks):
            for item in chunks:
                yield item

        return generate(remaining.pop(0))

    monkeypatch.setattr(litellm, "acompletion", acompletion)


async def events():
    client = LLMClient(Settings())
    return [e async for e in client.stream(model="groq/fake", messages=[{"role": "user", "content": "hi"}])]


@pytest.mark.asyncio
async def test_a_plain_answer_arrives_in_pieces_with_token_counts(monkeypatch):
    fake_model(monkeypatch, [chunk("The sea "), chunk("is wide."), chunk(usage=(11, 4))])

    result = await events()

    assert [e["content"] for e in result if e["type"] == "token"] == ["The sea ", "is wide."]
    assert result[-1] == {"type": "usage", "prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}


@pytest.mark.asyncio
async def test_web_search_runs_and_the_answer_still_streams(monkeypatch):
    searched = []

    async def fake_search(query, **_):
        searched.append(query)
        return []

    monkeypatch.setattr(langgraph_agent, "_do_web_search", fake_search)
    fake_model(
        monkeypatch,
        # The search request is split across chunks, as providers send it.
        [chunk(tool_call=("call-1", "web_search", '{"query": ')),
         chunk(tool_call=(None, None, '"go release"}')),
         chunk(usage=(20, 5))],
        [chunk("Go "), chunk("1.27."), chunk(usage=(40, 6))],
    )

    result = await events()

    assert searched == ["go release"]
    assert {"type": "tool_call", "name": "web_search", "query": "go release"} in result
    assert [e["content"] for e in result if e["type"] == "token"] == ["Go ", "1.27."]
    assert result[-1]["total_tokens"] == 71
