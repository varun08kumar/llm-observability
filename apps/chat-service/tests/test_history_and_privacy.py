import pytest

from app.config import Settings
from app.services.chat.history import answered_turns
from app.services.llm import client as llm_client
from llm_obs_sdk import extractor


def user(text):
    return {"role": "user", "content": text}


def assistant(text):
    return {"role": "assistant", "content": text}


def test_a_question_whose_reply_failed_is_not_sent_again():
    history = [user("lost"), user("answered"), assistant("yes"), user("also lost")]

    assert answered_turns(history) == [user("answered"), assistant("yes")]


def test_stored_images_are_not_resent_to_the_model():
    image = assistant("![a cat](data:image/png;base64," + "A" * 5000 + ")")

    assert answered_turns([user("draw a cat"), image])[1]["content"] == "![a cat]([image])"


def test_personal_data_is_removed_before_the_preview_is_cut():
    text = "x" * 190 + " someone@example.com"

    assert "someone" not in extractor.preview(text, 200)


@pytest.mark.asyncio
async def test_a_failure_while_building_the_agent_is_recorded(monkeypatch):
    recorded = []

    class Span:
        def __init__(self, **_): pass
        async def __aenter__(self): return self
        async def __aexit__(self, kind, exc, trace):
            recorded.append(exc)
            return False

    def broken(**_):
        raise NotImplementedError("no bind_tools")

    monkeypatch.setattr(llm_client, "observe_stream", Span)
    monkeypatch.setattr(llm_client, "build_agent", broken)

    with pytest.raises(llm_client.LLMError):
        async for _ in llm_client.LLMClient(Settings()).stream(model="groq/fake", messages=[]):
            pass

    assert len(recorded) == 1 and recorded[0] is not None
