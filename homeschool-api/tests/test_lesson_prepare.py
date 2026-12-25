"""Preparing a lesson prompt on the local model server ahead of the first turn."""
import json
from types import SimpleNamespace

import pytest

import services.ai_service as ai
from core import constitution_gate as gate
from models.schemas import SessionConfig, Subject
from services.adapters import openai_compatible_adapter as oa


def _config():
    return SessionConfig(student_name="Learner 1", grade="3", grade_stage="3-5")


class _Recorder:
    def __init__(self):
        self.calls = []

    async def create(self, **request):
        self.calls.append(request)


def _local_client(recorder):
    async def model():
        return "gpt-oss:20b"

    return SimpleNamespace(
        _model="gpt-oss:20b", _model_slots=True, _resolved_model=model,
        _openai=SimpleNamespace(chat=SimpleNamespace(completions=recorder)),
    )


@pytest.mark.asyncio
async def test_prime_sends_the_lesson_request_cut_to_one_token_at_both_levels():
    recorder = _Recorder()
    messages = oa._Messages(_local_client(recorder))
    tools = [{"name": "t", "description": "d", "input_schema": {"type": "object", "properties": {}}}]
    for deeper in (False, True):
        oa.DEEPER_REPLIES.set(deeper)
        await messages.prime(model="x", max_tokens=500, system="s", messages=[{"role": "user", "content": "[START]"}], tools=tools)
    assert [c["max_tokens"] for c in recorder.calls] == [1, 1]
    assert [c["reasoning_effort"] for c in recorder.calls] == ["low", oa._THINKING_LEVEL]
    assert "stream" not in recorder.calls[0]


@pytest.mark.asyncio
async def test_prime_is_refused_without_the_constitution():
    class Inner:
        async def prime(self, **kwargs):
            raise AssertionError("must not be sent")

    client = gate.gate_messages(SimpleNamespace(messages=Inner()))
    with pytest.raises(gate.ConstitutionNotCarriedError):
        await client.messages.prime(model="x", system="no constitution here", messages=[])


@pytest.mark.asyncio
async def test_preparing_a_lesson_yields_no_reply_and_sends_what_the_opener_sends(monkeypatch):
    sent = []

    class Client:
        async def prime_local(self, **kwargs):
            sent.append((oa.DEEPER_REPLIES.get(), kwargs))
            return True

    monkeypatch.setattr(ai, "_client", Client())
    chunks = [json.loads(c) async for c in ai.stream_tutor_response(
        _config(), Subject.science, [], "[START]", role="child", prepare_only=True)]
    assert [c["type"] for c in chunks] == ["prepared", "prepared"]
    assert [level for level, _ in sent] == [False, True]
    assert sent[0][1]["messages"] == [{"role": "user", "content": "[START]"}]
    assert gate.system_text(sent[0][1]["system"]).count("Learner 1") >= 1
    assert sent[0][1]["tools"]


@pytest.mark.asyncio
async def test_nothing_is_prepared_when_lessons_go_to_a_cloud_provider(monkeypatch):
    from services.adapters import router

    client = router.FailoverClient()
    monkeypatch.setattr(client, "_live_order", lambda: ["anthropic"])
    assert await client.prime_local(model="x", system="s", messages=[]) is False


def test_preparation_is_off_by_default():
    from core.config import Settings

    assert Settings.model_fields["local_lesson_prepare"].default is False
