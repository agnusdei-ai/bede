"""Three ways a child waited on the model for nothing, and what must stay true
while removing them: safety checks first, every note whole and in order, each
learner's words only in their own request, and a cloud prompt left as it was.
Sample data only; the model and the server are stand-ins."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import httpx
import pytest

from models.schemas import ChatMessage, SessionConfig, Subject
from services import ai_service
from services import lesson_seats
from services import local_model_residency as residency
from services import local_model_slots as slots

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _local(monkeypatch):
    monkeypatch.setattr(ai_service.settings, "local_model_slots", 1)
    monkeypatch.setattr(slots, "local_model_is_primary", lambda: True)
    slots._reset_for_tests()
    residency._asked_at = None
    yield
    slots._reset_for_tests()


# ── The private note steps aside ─────────────────────────────────────────────

async def _child(order, name="reply", priority=slots.LESSON, after=0.02, hold=0.01):
    await asyncio.sleep(after)
    async with slots.turn(priority):
        order.append(name)
        await asyncio.sleep(hold)


def _note(order, name, seconds=0.1):
    async def call():
        order.append(f"{name} starts")
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            order.append(f"{name} dropped")
            raise
        order.append(f"{name} done")
        return name
    return call


async def test_a_note_steps_aside_for_a_child_and_is_still_written():
    order = []
    note, *_ = await asyncio.gather(
        slots.stepping_aside(_note(order, "note")), _child(order), _child(order, "check", slots.CHECK))
    assert note == "note"
    assert order == ["note starts", "note dropped", "check", "reply", "note starts", "note done"]


async def test_two_notes_keep_their_order_when_the_first_is_dropped():
    order = []

    async def second():
        await asyncio.sleep(0.01)
        return await slots.stepping_aside(_note(order, "second"))

    assert (await asyncio.gather(slots.stepping_aside(_note(order, "first")), second(), _child(order)))[:2] == [
        "first", "second"]
    assert [x for x in order if x.endswith("done")] == ["first done", "second done"]


async def test_a_note_is_finished_once_it_has_given_way_long_enough(monkeypatch):
    monkeypatch.setattr(ai_service.settings, "local_model_step_aside_seconds", 0)
    order = []
    await asyncio.gather(slots.stepping_aside(_note(order, "note")), _child(order))
    assert order == ["note starts", "note done", "reply"]


async def test_a_busy_house_cannot_hold_a_note_back_forever(monkeypatch):
    monkeypatch.setattr(ai_service.settings, "local_model_step_aside_seconds", 0.1)
    order, stop = [], asyncio.Event()

    async def children():
        while not stop.is_set():
            await _child(order, after=0, hold=0.005)

    busy = [asyncio.ensure_future(children()) for _ in range(3)]
    try:
        assert await asyncio.wait_for(slots.stepping_aside(_note(order, "note", 0.05)), 3) == "note"
    finally:
        stop.set()
        await asyncio.gather(*busy)


async def test_a_notes_failure_is_reported_and_frees_the_model():
    async def broken():
        raise ValueError("no")
    with pytest.raises(ValueError):
        await slots.stepping_aside(broken)
    order = []
    await asyncio.wait_for(_child(order), 1)
    assert order == ["reply"]


async def test_a_note_that_is_stopped_frees_the_model():
    order = []
    task = asyncio.ensure_future(slots.stepping_aside(_note(order, "note", 5)))
    await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.wait_for(_child(order), 1)
    assert order == ["note starts", "note dropped", "reply"]


async def test_a_dropped_math_note_keeps_each_learners_own_words(monkeypatch):
    asked = []

    class Model:
        async def create(self, **kw):
            asked.append(kw["messages"][0]["content"])
            await asyncio.sleep(0.05)
            return MagicMock(content=[MagicMock(type="text", text='{"probe_id": "none", "outcome": "correct"}')])

    monkeypatch.setattr(ai_service, "_client", MagicMock(messages=Model()))

    def note(name, said):
        config = SessionConfig(student_name=name, grade="4", grade_stage="3-5")
        return ai_service._math_evidence_in(config, [ChatMessage(role="assistant", content=f"A question for {name}?")], said)

    await asyncio.gather(note("Sam", "it is 21"), note("Lucy", "it is 45"), _child([]))
    assert len(asked) == 3  # Sam's was dropped once and asked again
    assert all(("Sam" in a) != ("Lucy" in a) and ("21" in a) == ("Sam" in a) for a in asked)
    assert asked[0] == asked[1]


# ── The lesson's instructions stay the same from turn to turn ────────────────

async def _requests(monkeypatch, subject="mathematics", grade="4", stage="3-5", name="Sam"):
    sent = []

    class Model:
        def stream(self, **kw):
            sent.append(kw)
            raise RuntimeError("captured")

        async def create(self, **kw):
            raise RuntimeError("no verdict")

    monkeypatch.setattr(ai_service, "_client", MagicMock(messages=Model(), primary_only=None))
    config = SessionConfig(student_name=name, grade=grade, grade_stage=stage)
    history = []
    for asked, said in (("What is 84 divided by 4?", "21"), ("How did you do it?", "I split it"), ("Why?", "both parts share evenly")):
        history.append(ChatMessage(role="assistant", content=asked))
        with pytest.raises(RuntimeError, match="captured"):
            async for _ in ai_service.stream_tutor_response(
                    config, Subject(subject), list(history), said, time_remaining_seconds=100 + 10 * len(history)):
                pass
        history.append(ChatMessage(role="user", content=said))
    return [("".join(b["text"] for b in kw["system"]), kw["messages"][-1]["content"], kw["tools"]) for kw in sent]


@pytest.mark.parametrize("subject,grade,stage", [("mathematics", "4", "3-5"), ("history", "7", "6-8"), ("logic", "12", "6-8")])
async def test_a_local_model_gets_the_same_instructions_every_turn(monkeypatch, subject, grade, stage):
    turns = await _requests(monkeypatch, subject, grade, stage)
    assert len({system for system, _, _ in turns}) == 1
    assert all(tools == turns[0][2] for _, _, tools in turns)
    system, said, _ = turns[2]
    assert "<pacing>" not in system and "<time_remaining>" not in system
    assert "3 turn(s) in a" in said and "<time_remaining>" in said
    assert said.index("[Note from the app, not from the child: ") < said.index("<pacing>")


@pytest.mark.parametrize("verdict,hint", [("right", False), ("wrong", True), (None, True)])
async def test_the_reminder_never_asks_for_a_hint_after_a_right_answer(monkeypatch, verdict, hint):
    async def judge(*args, **kwargs):
        return verdict
    monkeypatch.setattr(ai_service, "_judge_answer", judge)
    reminder = (await _requests(monkeypatch, "history", "7", "6-8"))[2][1].split("<pacing>")[1].split("</pacing>")[0]
    assert ("offer_socratic_hint" in reminder) == hint
    assert ("Do not offer a hint" in reminder) == (not hint)


async def test_a_cloud_prompt_is_left_as_it_was(monkeypatch):
    monkeypatch.setattr(slots, "local_model_is_primary", lambda: False)
    system, said, _ = (await _requests(monkeypatch))[2]
    assert "<pacing>" in system and "<time_remaining>" in system
    assert "<pacing>" not in said and "<time_remaining>" not in said


# ── The model stays while a child is in a lesson ─────────────────────────────

def _server(minutes, name="gpt-oss:20b-bede-ctx32k", status=200):
    asked = []

    def answer(request):
        if request.url.path == "/api/ps":
            until = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")
            return httpx.Response(status, json={"models": [{"name": name, "expires_at": until}]})
        asked.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})
    return httpx.AsyncClient(transport=httpx.MockTransport(answer)), asked


@pytest.fixture
def _model(monkeypatch):
    monkeypatch.setattr(residency.settings, "local_llm_model", "gpt-oss:20b")
    monkeypatch.setattr(residency.settings, "local_llm_base_url", "http://model.test:11434/v1")


async def test_the_model_stays_as_long_as_a_seat_and_no_words_are_sent(_model):
    http, asked = _server(minutes=5)
    await residency.stay_for_lesson(http)
    await residency.stay_for_lesson(http)  # at most once a minute
    assert asked == [("/api/generate", {"model": "gpt-oss:20b-bede-ctx32k",
                                        "keep_alive": f"{lesson_seats.SEAT_HOLD_SECONDS}s"})]


@pytest.mark.parametrize("server", [dict(minutes=60), dict(minutes=5, name="another:7b"), dict(minutes=5, status=404)])
async def test_a_longer_stay_another_model_or_another_server_is_left_alone(_model, server):
    http, asked = _server(**server)
    await residency.stay_for_lesson(http)
    assert asked == []


async def test_it_can_be_turned_off(_model, monkeypatch):
    monkeypatch.setattr(residency.settings, "local_model_stays_for_lessons", False)
    http, asked = _server(minutes=5)
    await residency.stay_for_lesson(http)
    assert asked == []


async def test_a_server_that_does_not_answer_never_breaks_a_lesson(_model):
    def refuse(request):
        raise httpx.ConnectError("no")
    await residency.stay_for_lesson(httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
