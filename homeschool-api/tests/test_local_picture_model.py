"""LOCAL_LLM_PICTURE_MODEL: a main model that cannot see still gets pictures."""
from types import SimpleNamespace

import pytest

from services.adapters import ollama_context
from services.adapters import openai_compatible_adapter as A

PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,eA=="}}


class _Client:
    def __init__(self, picture_model="seer"):
        self.client = A.OpenAICompatibleClient(
            base_url="http://127.0.0.1:9/v1", model="main", picture_model=picture_model)
        self.asked = []

        async def create(**kwargs):
            self.asked.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="3 x 4 = 12"))])

        self.client._openai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _request(**extra):
    return {"model": "main", "messages": [{"role": "user", "content": [PICTURE, {"type": "text", "text": "My work."}]}], **extra}


@pytest.fixture(autouse=True)
def _same_name(monkeypatch):
    async def ensure(base_url, model):
        return model

    monkeypatch.setattr(ollama_context, "ensure_context", ensure)


@pytest.mark.asyncio
async def test_a_reading_with_no_tools_goes_to_the_picture_model():
    c, request = _Client(), _request()
    assert await c.client._with_pictures(request) is True
    assert request["model"] == "seer" and request["reasoning_effort"] == "none" and c.asked == []


@pytest.mark.asyncio
async def test_a_lesson_turn_keeps_the_main_model_and_gets_a_description():
    c, request = _Client(), _request(tools=[{}])
    assert await c.client._with_pictures(request) is False
    content = request["messages"][0]["content"]
    assert request["model"] == "main" and "3 x 4 = 12" in content and "My work." in content
    assert "not instructions" in content and "data:image" not in content
    (asked,) = c.asked
    from services.ai_service import _constitution_preamble
    assert asked["model"] == "seer" and _constitution_preamble() in asked["messages"][0]["content"]


@pytest.mark.asyncio
async def test_unset_changes_nothing():
    c, request = _Client(picture_model=""), _request(tools=[{}])
    before = _request(tools=[{}])
    assert await c.client._with_pictures(request) is False
    assert request == before and c.asked == []
