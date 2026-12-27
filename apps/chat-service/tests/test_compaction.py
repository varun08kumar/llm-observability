import pytest

from app.services.chat.compaction import compact, split
from app.services.llm.client import LLMError


def turns(pairs: int) -> list[dict]:
    out = []
    for i in range(pairs):
        out.append({"role": "user", "content": f"question {i} " + "word " * 50})
        out.append({"role": "assistant", "content": f"answer {i} " + "word " * 50})
    return out


async def fails(messages):
    raise LLMError("provider down")


@pytest.mark.asyncio
async def test_a_short_history_is_sent_as_it_is():
    history = turns(2)

    summary, sent, covered = await compact(
        history, summary=None, new_message="hi", budget=10_000, keep_tokens=5_000, summarize=fails
    )

    assert (summary, sent, covered) == (None, history, None)


@pytest.mark.asyncio
async def test_older_turns_are_summarized_and_recent_ones_kept_word_for_word():
    history, asked = turns(10), []

    async def summarize(messages):
        asked.append(messages[-1]["content"])
        return "the user asked ten things"

    summary, sent, covered = await compact(
        history, summary="earlier facts", new_message="hi", budget=1_000, keep_tokens=250, summarize=summarize
    )

    assert summary == "the user asked ten things"
    assert sent == history[-len(sent):] and sent[0]["role"] == "user"
    assert covered == history[-len(sent) - 1]
    assert "earlier facts" in asked[0] and "question 0" in asked[0]


@pytest.mark.asyncio
async def test_a_failed_summary_still_respects_the_budget_and_saves_nothing():
    summary, sent, covered = await compact(
        turns(10), summary="old", new_message="hi", budget=500, keep_tokens=250, summarize=fails
    )

    assert summary == "old" and covered is None and 0 < len(sent) < 20


def test_one_turn_larger_than_the_budget_goes_into_the_summary():
    older, recent = split(turns(1), keep_tokens=10)

    assert len(older) == 2 and recent == []
