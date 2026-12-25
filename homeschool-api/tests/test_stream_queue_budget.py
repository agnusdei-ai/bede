"""Waiting for Bede's own model slot is not the model stalling.

With one model slot and four children, 7 of 36 lesson turns were lost: the
45 s stall clock (core/sse_utils.py) ran while a turn was still queued in
services/local_model_slots.py. These drive the real queue, the real adapter
stream and the real wrapper, with a stub model and scaled times.
"""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

import core.sse_utils as sse
import routers.sandbox as sandbox
import routers.tutor as tutor
from core.audit import AuditEvent
from core.config import settings
from models.schemas import SandboxChatRequest, SandboxDemoChatRequest
from services import local_model_slots as slots
from services import pilot_authz
from services.adapters.openai_compatible_adapter import OpenAICompatibleClient
from test_tutor_stream_resilience import _fake_request, _tutor_request

pytestmark = pytest.mark.asyncio

STEP = 0.2
ROOMY = STEP * 5  # for a turn that must not stall, even on a loaded runner
TOOLS = [{"name": "offer_socratic_hint", "description": "hint", "input_schema": {"type": "object"}}]


@pytest.fixture(autouse=True)
def _one_slot(monkeypatch):
    monkeypatch.setattr(settings, "local_model_slots", 1)
    monkeypatch.setattr(settings, "local_lesson_concurrency", 0)
    slots._reset_for_tests()
    yield
    slots._reset_for_tests()


def _model(*, first_word_after=0.0, silent=False) -> OpenAICompatibleClient:
    """The real local adapter in front of a stub server."""
    client = OpenAICompatibleClient(base_url="http://127.0.0.1:9/v1", model="stub", model_slots=True)

    async def create(**_):
        async def chunks():
            await asyncio.sleep(30 if silent else first_word_after)
            delta = SimpleNamespace(content="Cells.", tool_calls=None)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason="stop")], usage=None)
        return chunks()

    client._openai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client


async def _turn(client, rounds=1, before=0.0):
    await asyncio.sleep(before)
    for _ in range(rounds):
        async with client.messages.stream(
            messages=[{"role": "user", "content": "hi"}], tools=TOOLS, max_tokens=10,
        ) as stream:
            async for event in stream:
                if getattr(getattr(event, "delta", None), "type", None) == "text_delta":
                    yield json.dumps({"type": "text", "content": event.delta.text})


@asynccontextmanager
async def _slot_taken(seconds=5.0):
    """Another child's reply holds the only slot, for `seconds` counted from
    when someone queues behind it, so a wait is never shortened by a slow
    runner."""
    started = asyncio.Event()

    async def holder():
        async with slots.turn(slots.LESSON):
            started.set()
            while all(w[2].done() for w in slots._queue._waiting):
                await asyncio.sleep(0.005)
            await asyncio.sleep(seconds)

    task = asyncio.create_task(holder())
    await started.wait()
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def _run(agen, step=STEP, queue=1.0, total=3.0):
    return [x async for x in sse.with_stall_timeout(agen, step, queue, total)]


def _free():
    assert slots._queue._busy == 0
    assert all(w[2].done() for w in slots._queue._waiting)


async def test_the_budgets():
    assert sse.STREAM_STALL_TIMEOUT_SECONDS == 45.0
    assert sse.STREAM_QUEUE_TIMEOUT_SECONDS == 120.0
    assert sse.STREAM_TURN_TIMEOUT_SECONDS == 240.0


async def test_a_wait_longer_than_the_stall_budget_is_not_a_stall():
    async with _slot_taken(ROOMY * 1.5):
        out = await _run(_turn(_model()), step=ROOMY, queue=5.0, total=10.0)
    assert len(out) == 1
    _free()


async def test_a_silent_model_is_still_a_stall_after_queueing():
    async with _slot_taken(STEP * 2):
        with pytest.raises(sse.StallTimeout):
            await _run(_turn(_model(silent=True)))
    _free()


async def test_the_step_budget_is_not_restarted_by_a_wait():
    """Model time before and after the queue adds up to one budget."""
    async with _slot_taken(STEP * 2.5):
        with pytest.raises(sse.StallTimeout):
            await _run(_turn(_model(first_word_after=STEP * 0.7), before=STEP * 0.7))


async def test_the_wait_has_its_own_bound_and_leaves_no_place_behind():
    async with _slot_taken():
        with pytest.raises(sse.QueueWaitTimeout):
            await _run(_turn(_model()), queue=STEP * 2)
    _free()


async def test_the_waits_of_every_tool_round_add_up():
    async def two_waits():
        for _ in range(2):
            async with _slot_taken(STEP * 1.5):
                async for item in _turn(_model()):
                    yield item

    with pytest.raises(sse.QueueWaitTimeout):
        await _run(two_waits(), step=5.0, queue=STEP * 2.25)


async def test_the_overall_limit_covers_every_round():
    with pytest.raises(sse.TurnLimitTimeout):
        await _run(_turn(_model(first_word_after=STEP * 0.6), rounds=6), step=5.0, total=STEP * 2)
    _free()


async def test_background_work_waiting_in_line_does_not_stop_the_clock():
    async def background():
        async with slots.turn(slots.BACKGROUND):
            pass

    async def stalls():
        task = asyncio.create_task(background())
        try:
            await asyncio.sleep(30)
        finally:
            task.cancel()
        yield "never"

    async with _slot_taken():
        with pytest.raises(sse.StallTimeout):
            await asyncio.wait_for(_run(stalls()), STEP * 4)


async def test_a_wait_at_the_lesson_gate_is_not_a_stall(monkeypatch):
    monkeypatch.setattr(settings, "local_lesson_concurrency", 1)
    monkeypatch.setattr(settings, "local_model_slots", 0)
    from services.adapters import openai_compatible_adapter as adapter
    monkeypatch.setattr(adapter, "_LESSON_GATES", {})
    gate = adapter._lesson_gate({"tools": TOOLS})
    await gate.acquire()
    asyncio.get_running_loop().call_later(ROOMY * 1.5, gate.release)
    assert len(await _run(_turn(_model()), step=ROOMY, queue=5.0, total=10.0)) == 1


async def test_a_stream_stepped_by_new_tasks_frees_its_slot(monkeypatch):
    """pilot_authz.guarded_stream steps each item in a new task."""
    async def ok(*_args, **_kwargs):
        return None

    monkeypatch.setattr(pilot_authz, "require_valid", ok)
    out = [x async for x in pilot_authz.guarded_stream(
        sse.with_stall_timeout(_turn(_model(), rounds=2), 5.0), None, stage="test", interval=1.0)]
    assert len(out) == 2
    _free()


# ── The routes ────────────────────────────────────────────────────────────────

@pytest.fixture
def short_queue(monkeypatch):
    monkeypatch.setattr(sse, "STREAM_QUEUE_TIMEOUT_SECONDS", STEP)
    monkeypatch.setattr(sse, "STREAM_TURN_TIMEOUT_SECONDS", 3.0)


def _events(monkeypatch, module):
    calls = []
    monkeypatch.setattr(module, "log_event_nowait", lambda event, **kw: calls.append((event, kw)))
    return calls


def _busy_only(chunks, calls, subject, locale="en"):
    texts = [json.loads(c) for c in chunks]
    assert {"type": "text", "content": sse.busy_message(locale)} in texts
    assert texts[-1] == {"type": "done"}
    events = [e for e, _ in calls]
    assert events.count(AuditEvent.MODEL_QUEUE_TIMEOUT) == 1
    assert AuditEvent.AI_BACKEND_FAILURE not in events
    detail = next(kw for e, kw in calls if e == AuditEvent.MODEL_QUEUE_TIMEOUT)["detail"]
    assert detail == f"cause=queue subject={subject}"


@pytest.mark.parametrize("locale", ["en", "es"])
async def test_the_tutor_says_it_is_busy_and_raises_no_backend_alarm(monkeypatch, short_queue, locale):
    calls = _events(monkeypatch, tutor)
    monkeypatch.setattr(tutor, "stream_tutor_response", lambda **_: _turn(_model()))
    async with _slot_taken():
        response = await tutor.chat(_tutor_request(), _fake_request(),
                                    auth={"role": "parent", "locale": locale}, db=None)
        chunks = [c async for c in response.body_iterator]
    _busy_only(chunks, calls, "science", locale)
    assert sse.busy_message("en") != sse.busy_message("es")


@pytest.mark.parametrize("route,subject", [("parent", "sandbox"), ("educator", "sandbox_educator"),
                                           ("demo", "sandbox_demo")])
async def test_each_sandbox_route_says_it_is_busy(monkeypatch, short_queue, demo_db, route, subject):
    calls = _events(monkeypatch, sandbox)
    monkeypatch.setattr(sandbox, "stream_sandbox_response", lambda **_: _turn(_model()))
    monkeypatch.setattr(settings, "sandbox_pin", "111222")

    async def claimed(_code):
        return True

    monkeypatch.setattr(sandbox, "demo_code_claim_message", claimed)
    async with _slot_taken():
        if route == "parent":
            response = await sandbox.chat(SandboxChatRequest(sandbox_pin="111222", message="test"),
                                          _fake_request(), auth={"role": "parent"})
        else:
            endpoint = sandbox.educator_chat if route == "educator" else sandbox.demo_chat
            response = await endpoint(SandboxDemoChatRequest(message="test"), _fake_request(),
                                      auth={"role": route, "code": "x"})
        chunks = [c async for c in response.body_iterator]
    _busy_only(chunks, calls, subject)
