import base64
import io

from PIL import Image

from app.services.chat import vision
from llm_obs_sdk import extractor

LINK = f"![a boat](/api/images/{'a' * 32})"
PROMPT = [{"role": "system", "content": "rules"}, {"role": "user", "content": "what is this?"}]


def test_only_a_recent_picture_is_picked_up():
    picture = {"role": "assistant", "content": LINK}
    text = {"role": "user", "content": "hi"}

    assert vision.latest_image_id([picture, text]) == "a" * 32
    assert vision.latest_image_id([picture] + [text] * vision.RECENT_MESSAGES) is None


def test_a_large_picture_is_shrunk_before_it_is_sent():
    raw = io.BytesIO()
    Image.new("RGB", (3000, 1500), "red").save(raw, "PNG")

    url = vision.as_data_url(raw.getvalue())

    sent = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert sent.size == (1024, 512)
    assert vision.as_data_url(b"not an image") is None


def test_the_picture_reaches_the_model_but_not_the_logs():
    messages = vision.attach(PROMPT, "data:image/jpeg;base64,SECRETPIXELS")

    assert messages[-1]["content"][1]["image_url"]["url"].endswith("SECRETPIXELS")
    assert extractor.extract_prompt_preview(messages, 200) == "what is this?"
    assert PROMPT[-1]["content"] == "what is this?"


def test_models_without_vision_are_recognised():
    assert vision.can_see("anthropic/claude-haiku-5-5")
    assert not vision.can_see("groq/openai/gpt-oss-20b")
