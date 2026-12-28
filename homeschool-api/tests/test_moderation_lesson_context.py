"""The safety check reads a child's answer beside the question it answers."""
import json
from types import SimpleNamespace

import pytest

from services import ai_service, moderation

pytestmark = pytest.mark.asyncio


async def _checked(monkeypatch, *args, categories=(), **kwargs):
    sent = {}

    async def create(**call):
        sent.update(call)
        reply = {"flagged": bool(categories), "categories": list(categories), "confidence": "high"}
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(reply))],
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1))

    monkeypatch.setattr(ai_service._client.messages, "create", create)
    return await moderation.classify_child_message(*args, **kwargs), sent["messages"][0]["content"]


async def test_the_question_goes_with_the_answer_and_only_its_end_is_kept(monkeypatch):
    _, read = await _checked(monkeypatch, "Judas hanged himself", asked="x" * 900 + " How did Judas die?")
    assert read.startswith("<tutor_question>x") and "How did Judas die?</tutor_question>" in read
    assert read.count("x") == 600 - len(" How did Judas die?")
    assert read.endswith("<message_to_classify>Judas hanged himself</message_to_classify>")


async def test_without_a_lesson_the_message_is_read_alone_as_before(monkeypatch):
    _, read = await _checked(monkeypatch, "hello")
    assert read == "<message_to_classify>hello</message_to_classify>"


async def test_a_lesson_never_unblocks_what_the_check_flags(monkeypatch):
    result, _ = await _checked(monkeypatch, "I think about it too", asked="How did Saul die?", categories=["self_harm"])
    assert result["should_block"] is True


async def test_the_lesson_turn_passes_bedes_last_words():
    import inspect

    import routers.tutor as tutor

    assert 'asked = next((m.content for m in reversed(req.conversation_history) if m.role == "assistant"), None)' in (
        inspect.getsource(tutor))
