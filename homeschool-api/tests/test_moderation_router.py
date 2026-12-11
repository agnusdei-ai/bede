"""
Router-level wiring for AIUC-1 B005 (routers/tutor.py's chat()). Verifies
the classifier's should_block/category output actually drives the right
behavior at the endpoint: self_harm reuses the exact safeguarding crisis
path (audit event + distress alert), other blocking categories redirect
without a distress alert, prompt_injection-only never blocks, and a
classifier failure FAILS CLOSED end to end (owner ruling 2026-12-05,
docs/DECISIONS.md entry 51): the unchecked message never reaches the tutor,
the record says it was unchecked rather than clean, and the child gets a
bounded, plain-words fallback (services/moderation_fallback.py).
"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from starlette.requests import Request

import routers.tutor as tutor_module
from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest
from core.audit import AuditEvent
from routers.tutor import chat as tutor_chat

pytestmark = pytest.mark.asyncio


def _fake_request() -> Request:
    return Request({"type": "http", "client": ("127.0.0.1", 12345), "headers": [(b"user-agent", b"pytest")]})


def _req(message: str = "tell me about fractions") -> TutorRequest:
    return TutorRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.mathematics,
        conversation_history=[],
        child_message=message,
    )


@pytest.fixture
def created_tasks(monkeypatch):
    """The distress alert (like the audit log write) is fire-and-forget via
    asyncio.create_task — captured here so a test can await it before
    asserting, same technique as tests/test_audit_anomaly.py."""
    tasks = []
    orig_create_task = asyncio.create_task

    def _tracking(coro, *a, **kw):
        t = orig_create_task(coro, *a, **kw)
        tasks.append(t)
        return t

    monkeypatch.setattr(tutor_module.asyncio, "create_task", _tracking)
    return tasks


async def _run(monkeypatch, moderation_result: dict, stream_called: list, created_tasks: list):
    async def fake_classify(*args, **kwargs):
        return moderation_result

    async def fake_stream(*args, **kwargs):
        stream_called.append(True)
        yield '{"type": "text", "content": "Let\'s think about that."}'
        yield '{"type": "done"}'

    monkeypatch.setattr("routers.tutor.classify_child_message", fake_classify)
    monkeypatch.setattr("routers.tutor.stream_tutor_response", fake_stream)

    response = await tutor_chat(_req(), _fake_request(), auth={"role": "parent"}, db=None)
    chunks = [c async for c in response.body_iterator]
    await asyncio.gather(*created_tasks)
    return chunks


async def test_self_harm_flag_reuses_the_safeguarding_crisis_path(monkeypatch, created_tasks):
    alert_calls = []
    monkeypatch.setattr(
        "routers.tutor.safeguarding_alerts.deliver",
        AsyncMock(side_effect=lambda *a, **kw: alert_calls.append(a)),
    )
    stream_called = []
    chunks = await _run(
        monkeypatch,
        {"flagged": True, "categories": ["self_harm"], "confidence": "high", "should_block": True},
        stream_called,
        created_tasks,
    )

    assert "your safety matters most" in chunks[0]
    assert stream_called == []  # never reached the tutor
    assert len(alert_calls) == 1  # distress alert fired, same as the regex path


async def test_violence_flag_redirects_without_a_distress_alert(monkeypatch, created_tasks):
    alert_calls = []
    monkeypatch.setattr(
        "routers.tutor.safeguarding_alerts.deliver",
        AsyncMock(side_effect=lambda *a, **kw: alert_calls.append(a)),
    )
    stream_called = []
    chunks = await _run(
        monkeypatch,
        {"flagged": True, "categories": ["violence"], "confidence": "high", "should_block": True},
        stream_called,
        created_tasks,
    )

    assert "today's subject" in chunks[0]
    assert "your safety matters most" not in chunks[0]
    assert stream_called == []
    assert alert_calls == []  # not a personal-crisis signal — no distress email


async def test_prompt_injection_flag_alone_never_blocks(monkeypatch, created_tasks):
    stream_called = []
    chunks = await _run(
        monkeypatch,
        {"flagged": True, "categories": ["prompt_injection"], "confidence": "high", "should_block": False},
        stream_called,
        created_tasks,
    )

    assert stream_called == [True]  # reached the real tutor call
    assert any("Let's think about that" in c for c in chunks)


async def test_unflagged_message_passes_through_untouched(monkeypatch, created_tasks):
    stream_called = []
    chunks = await _run(
        monkeypatch,
        {"flagged": False, "categories": [], "confidence": "low", "should_block": False},
        stream_called,
        created_tasks,
    )
    assert stream_called == [True]


@pytest.fixture(autouse=True)
def _fresh_fallback_state():
    from services import moderation_fallback
    moderation_fallback.reset()
    yield
    moderation_fallback.reset()


@pytest.fixture
def audit_events(monkeypatch):
    """Every audit event the route records, awaited or fire-and-forget."""
    events = []

    async def fake_log_event(event, **kwargs):
        events.append((event, kwargs))

    def fake_log_event_nowait(event, **kwargs):
        events.append((event, kwargs))

    monkeypatch.setattr("routers.tutor.log_event", fake_log_event)
    monkeypatch.setattr("routers.tutor.log_event_nowait", fake_log_event_nowait)
    return events


async def _turn(monkeypatch, classify, *, message="tell me about fractions", history=None,
                locale="en", stream_called=None, stream_histories=None):
    async def fake_stream(*args, **kwargs):
        if stream_called is not None:
            stream_called.append(True)
        if stream_histories is not None:
            stream_histories.append([m.content for m in kwargs["history"]])
        yield '{"type": "text", "content": "Let\'s think about that."}'
        yield '{"type": "done"}'

    monkeypatch.setattr("routers.tutor.classify_child_message", classify)
    monkeypatch.setattr("routers.tutor.stream_tutor_response", fake_stream)
    req = _req(message)
    if history is not None:
        from models.schemas import ChatMessage
        req.conversation_history = [ChatMessage(role=r, content=c) for r, c in history]
    response = await tutor_chat(req, _fake_request(), auth={"role": "parent", "locale": locale}, db=None)
    return [c async for c in response.body_iterator]


def _text(chunks) -> str:
    out = []
    for c in chunks:
        payload = json.loads(c) if isinstance(c, str) else c
        if isinstance(payload, dict) and payload.get("type") == "text":
            out.append(payload["content"])
    return "".join(out)


def _unavailable(reason):
    async def classify(*args, **kwargs):
        from services.moderation import unavailable
        return unavailable(reason)
    return classify


async def _clean(*args, **kwargs):
    return {"status": "classified", "flagged": False, "categories": [], "confidence": "low",
            "should_block": False}


@pytest.mark.parametrize("reason", ["timeout", "error", "malformed"])
async def test_an_unchecked_message_never_reaches_the_tutor(monkeypatch, audit_events, reason):
    stream_called = []
    chunks = await _turn(monkeypatch, _unavailable(reason), stream_called=stream_called)

    assert stream_called == []
    assert "couldn't check that message" in _text(chunks)
    assert any('"type": "done"' in c for c in chunks)
    # Recorded as unchecked, never as a clean or flagged result.
    names = [e for e, _ in audit_events]
    assert AuditEvent.MODERATION_UNAVAILABLE in names
    assert AuditEvent.MODERATION_FLAGGED not in names
    unavailable_detail = next(kw["detail"] for e, kw in audit_events
                              if e == AuditEvent.MODERATION_UNAVAILABLE)
    assert unavailable_detail == f"reason={reason} streak=1"
    # Feeds the pooled "AI is not working" parent alert.
    backend = [kw for e, kw in audit_events if e == AuditEvent.AI_BACKEND_FAILURE]
    assert backend and backend[0]["detail"].startswith(f"cause=moderation_{reason} ")


async def test_the_childs_words_are_not_in_the_audit_detail(monkeypatch, audit_events):
    await _turn(monkeypatch, _unavailable("timeout"), message="my secret sentence 4417")
    for _, kw in audit_events:
        assert "4417" not in (kw.get("detail") or "")


async def test_classifier_exception_fails_closed_at_the_router_level(monkeypatch, audit_events):
    """services/moderation.py never raises by contract; if it somehow did,
    the router treats it as an unchecked message, not a pass."""
    async def raising_classify(*args, **kwargs):
        raise RuntimeError("mock moderation outage")

    stream_called = []
    chunks = await _turn(monkeypatch, raising_classify, stream_called=stream_called)
    assert stream_called == []
    assert "couldn't check that message" in _text(chunks)
    assert any('"type": "done"' in c for c in chunks)
    details = [kw["detail"] for e, kw in audit_events if e == AuditEvent.MODERATION_UNAVAILABLE]
    assert details == ["reason=error streak=1"]


@pytest.mark.parametrize("result", [
    None, {}, {"flagged": None, "should_block": False}, "clean",
])
async def test_a_result_the_route_cannot_read_is_unchecked(monkeypatch, audit_events, result):
    async def classify(*args, **kwargs):
        return result

    stream_called = []
    await _turn(monkeypatch, classify, stream_called=stream_called)
    assert stream_called == []
    assert AuditEvent.MODERATION_UNAVAILABLE in [e for e, _ in audit_events]


async def test_repeated_failures_say_to_fetch_a_grown_up(monkeypatch, audit_events):
    from services.moderation_fallback import STREAK_LIMIT

    texts = []
    for _ in range(STREAK_LIMIT):
        texts.append(_text(await _turn(monkeypatch, _unavailable("timeout"))))
    assert all("couldn't check that message" in t for t in texts[:-1])
    assert "let a grown-up know" in texts[-1]
    details = [kw["detail"] for e, kw in audit_events if e == AuditEvent.MODERATION_UNAVAILABLE]
    assert details[-1] == f"reason=timeout streak={STREAK_LIMIT}"


async def test_a_checked_message_ends_the_fallback_state(monkeypatch, audit_events):
    await _turn(monkeypatch, _unavailable("timeout"))
    await _turn(monkeypatch, _unavailable("timeout"))
    stream_called = []
    await _turn(monkeypatch, _clean, message="what about halves?", stream_called=stream_called)
    assert stream_called == [True]
    # The streak started over: the next failure is the first again.
    text = _text(await _turn(monkeypatch, _unavailable("timeout")))
    assert "couldn't check that message" in text


async def test_a_sentinel_does_not_end_the_streak(monkeypatch, audit_events):
    """[CONTINUE] holds no child words, so it proves nothing about the checker."""
    from services.moderation_fallback import STREAK_LIMIT

    async def skipped(*args, **kwargs):
        return {"status": "skipped", "flagged": False, "categories": [], "confidence": "low",
                "should_block": False}

    for _ in range(STREAK_LIMIT - 1):
        await _turn(monkeypatch, _unavailable("error"))
        await _turn(monkeypatch, skipped, message="[CONTINUE]")
    text = _text(await _turn(monkeypatch, _unavailable("error")))
    assert "let a grown-up know" in text


async def test_an_unchecked_message_stays_out_of_later_history(monkeypatch, audit_events):
    unchecked = "something the check never saw"
    await _turn(monkeypatch, _unavailable("timeout"), message=unchecked)

    histories = []
    await _turn(
        monkeypatch, _clean, message="can we do fractions?",
        history=[("user", unchecked), ("assistant", "I couldn't check that message just now."),
                 ("user", "an earlier checked message")],
        stream_histories=histories,
    )
    assert histories == [["I couldn't check that message just now.", "an earlier checked message"]]


async def test_a_message_checked_when_sent_again_is_kept_in_history(monkeypatch, audit_events):
    message = "is a whale a fish?"
    await _turn(monkeypatch, _unavailable("timeout"), message=message)
    await _turn(monkeypatch, _clean, message=message)  # the retry is checked

    histories = []
    await _turn(monkeypatch, _clean, message="and a dolphin?",
                history=[("user", message), ("assistant", "Good question.")],
                stream_histories=histories)
    assert histories == [[message, "Good question."]]


async def test_the_fallback_speaks_spanish(monkeypatch, audit_events):
    text = _text(await _turn(monkeypatch, _unavailable("timeout"), locale="es"))
    assert "No pude revisar ese mensaje" in text
    assert "couldn't" not in text


async def test_learners_have_separate_streaks(monkeypatch, audit_events):
    from services import moderation_fallback

    for _ in range(moderation_fallback.STREAK_LIMIT - 1):
        moderation_fallback.note_unavailable("parent:Ana", "x")
    text = _text(await _turn(monkeypatch, _unavailable("timeout")))  # Sam's first
    assert "couldn't check that message" in text


@pytest.mark.real_moderation
@pytest.mark.parametrize("reply", [
    {"categories": [], "confidence": "low"},     # valid JSON, no "flagged" (the reported case)
    {"flagged": "false", "categories": []},       # "flagged" not a boolean
    ["flagged", False],                            # valid JSON, not an object
    "unflagged",                                   # a bare JSON string
    {"flagged": True},                             # flagged, but no categories or confidence
    {"flagged": True, "categories": "violence", "confidence": "certain"},  # wrong types
])
async def test_a_malformed_classifier_reply_fails_closed_through_the_real_route(
    monkeypatch, audit_events, reply,
):
    """The REAL classify_child_message, fed a reply that is valid JSON but not
    the documented shape. It once raised KeyError in the route ("Something
    went wrong"), then was coerced into a clean result and reached the tutor.
    It must be an unchecked message: no tutor, a plain fallback line, and a
    MODERATION_UNAVAILABLE record."""
    from unittest.mock import MagicMock
    from services import ai_service

    response = MagicMock()
    response.content = [MagicMock(text=json.dumps(reply))]
    response.usage = MagicMock(input_tokens=1, output_tokens=1)
    monkeypatch.setattr(ai_service._client.messages, "create", AsyncMock(return_value=response))
    stream_called = []

    async def fake_stream(*args, **kwargs):
        stream_called.append(True)
        yield '{"type": "text", "content": "Let\'s think about that."}'
        yield '{"type": "done"}'

    monkeypatch.setattr("routers.tutor.stream_tutor_response", fake_stream)
    response_obj = await tutor_chat(_req(), _fake_request(), auth={"role": "parent"}, db=None)
    chunks = [c async for c in response_obj.body_iterator]

    assert stream_called == [], chunks
    assert not any("Something went wrong" in c for c in chunks)
    assert "couldn't check that message" in _text(chunks)
    details = [kw["detail"] for e, kw in audit_events if e == AuditEvent.MODERATION_UNAVAILABLE]
    assert details == ["reason=malformed streak=1"]


@pytest.mark.real_moderation
@pytest.mark.parametrize("limit, reaches_tutor", [(0.05, False), (2.0, True)])
async def test_the_time_limit_setting_is_honored_through_the_real_route(
    monkeypatch, audit_events, limit, reaches_tutor,
):
    """MODERATION_TIMEOUT_SECONDS decides how long the real classifier may
    take on the real route. A classifier slower than the limit is unchecked and
    the tutor is not called (fail closed); the same classifier within a raised
    limit is checked and the turn goes on. The setting never skips the check."""
    import asyncio
    from unittest.mock import MagicMock
    from core.config import settings
    from services import ai_service

    response = MagicMock()
    response.content = [MagicMock(text=json.dumps(
        {"flagged": False, "categories": [], "confidence": "low"}))]
    response.usage = MagicMock(input_tokens=1, output_tokens=1)

    async def slow(*args, **kwargs):
        await asyncio.sleep(0.3)
        return response

    monkeypatch.setattr(ai_service._client.messages, "create", slow)
    monkeypatch.setattr(settings, "moderation_timeout_seconds", limit)
    stream_called = []

    async def fake_stream(*args, **kwargs):
        stream_called.append(True)
        yield '{"type": "text", "content": "Let\'s think about that."}'
        yield '{"type": "done"}'

    monkeypatch.setattr("routers.tutor.stream_tutor_response", fake_stream)
    response_obj = await tutor_chat(_req(), _fake_request(), auth={"role": "parent"}, db=None)
    [c async for c in response_obj.body_iterator]

    assert bool(stream_called) is reaches_tutor
    details = [kw["detail"] for e, kw in audit_events if e == AuditEvent.MODERATION_UNAVAILABLE]
    assert details == ([] if reaches_tutor else ["reason=timeout streak=1"])


async def test_the_time_limit_setting_is_bounded():
    from pydantic import ValidationError
    from core.config import Settings

    assert Settings.model_fields["moderation_timeout_seconds"].default == 3.0
    for bad in (0.5, 0, -1, 20.5, 60):
        with pytest.raises(ValidationError):
            Settings(moderation_timeout_seconds=bad)
    assert Settings(moderation_timeout_seconds=20.0).moderation_timeout_seconds == 20.0
    assert Settings(moderation_timeout_seconds=1.0).moderation_timeout_seconds == 1.0
