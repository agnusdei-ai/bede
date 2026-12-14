"""The switch to low thinking, end to end: the real chat route, the real lesson
stream and the real OpenAI-compatible adapter, against a model server that is
slow to answer. What is checked is the request the server receives."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject, TutorRequest
from routers import tutor
from services import ai_service, lesson_pace
from services.adapters.openai_compatible_adapter import OpenAICompatibleClient

_CHUNK = {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "gpt-oss:20b"}


def _sse(*chunks):
    return "".join(f"data: {json.dumps({**_CHUNK, **c})}\n\n" for c in chunks) + "data: [DONE]\n\n"


@pytest.fixture
def server(monkeypatch):
    """A model server that records each lesson request and answers slowly."""
    from openai import AsyncOpenAI

    seen = []

    async def handler(request):
        body = json.loads(request.content)
        if body.get("tools"):                       # a lesson reply, not a side check
            seen.append(body.get("reasoning_effort"))
        await asyncio.sleep(0.05)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(
            {"choices": [{"index": 0, "delta": {"content": "What do you notice?"}, "finish_reason": None}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        ))

    adapter = OpenAICompatibleClient(base_url="http://127.0.0.1:11434/v1", model="gpt-oss:20b")
    adapter._openai = AsyncOpenAI(
        api_key="not-needed", base_url="http://127.0.0.1:11434/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(ai_service, "_client", adapter)

    async def fine(*args, **kwargs):
        return {"flagged": False, "categories": [], "confidence": "low", "should_block": False}

    async def consented(*args, **kwargs):
        return None

    monkeypatch.setattr(tutor, "classify_child_message", fine)
    monkeypatch.setattr(tutor.consent, "require_collection", consented)
    monkeypatch.setattr(tutor, "log_event_nowait", lambda *a, **k: None)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    monkeypatch.setattr(lesson_pace, "SLOW_SECONDS", 0.01)
    lesson_pace._slow.clear()
    yield seen
    lesson_pace._slow.clear()


def _turn(session_id, message, deeper=True, child=None, **plan):
    config = SessionConfig(
        student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery,
        subjects=[Subject.history], deeper_replies=deeper, **plan,
    )
    history = [] if message == "[START]" else [ChatMessage(role="assistant", content="Tell me about Rome.")]
    req = TutorRequest(
        session_config=config, current_subject=Subject.history, conversation_history=history,
        child_message=message, session_id=session_id, reply_depth=child,
    )
    request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})

    async def run():
        response = await tutor.chat(req, request, auth={"role": "parent"}, db=None)
        return [item async for item in response.body_iterator]

    return asyncio.run(run())


def test_two_slow_replies_move_a_medium_sitting_to_low(server):
    _turn("slow", "[START]")                 # the opener is slow and not counted
    _turn("slow", "It was founded by a river.")
    _turn("slow", "There were seven hills.")
    _turn("slow", "The Romans built roads.")
    _turn("other", "The Romans built roads.")
    assert server == ["medium", "medium", "medium", "low", "medium"]


def test_automatic_medium_also_drops_to_low_when_replies_run_slow(server):
    for message in ("A river.", "Seven hills.", "Roads."):
        _turn("auto", message, deeper=False)
    assert server == ["medium", "medium", "low"]


def test_greetings_and_openers_stay_low_without_the_switch(server):
    _turn("calm", "[START]", deeper=False)
    _turn("calm", "Good morning", deeper=False)
    assert server == ["low", "low"]


def test_the_learners_choice_reaches_the_model_server_and_the_parent_can_switch_it_off(server):
    lesson_pace.SLOW_SECONDS = 60.0                         # nothing counts as slow here
    _turn("kid", "Good morning", deeper=False, child="deeper")
    _turn("kid", "Seven hills.", deeper=False, child="quicker")
    _turn("kid", "Seven hills.", deeper=False, child="quicker", student_reply_choice=False)
    _turn("kid", "Seven hills.", deeper=False, reply_depth="quicker")
    assert server == ["medium", "low", "medium", "low"]


def test_a_sitting_moved_to_low_shifts_back_up_when_replies_are_quick(server, monkeypatch):
    for message in ("A river.", "Seven hills."):
        _turn("back", message, deeper=False)
    assert lesson_pace.quick("back")
    monkeypatch.setattr(lesson_pace, "FAST_SECONDS", 60.0)  # every reply now counts as quick
    for _ in range(lesson_pace.FAST_IN_A_ROW):
        _turn("back", "Roads.", deeper=False)
    _turn("back", "Aqueducts.", deeper=False)
    assert server[-1] == "medium" and not lesson_pace.quick("back")
