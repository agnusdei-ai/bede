"""The safety check outside a lesson turn: Essay Studio and the three test
chats run the same two checks a lesson turn runs, fail closed, and word what
they say for who is reading (services/safety_gate.py, docs/DECISIONS.md
entry 54).

Each route is driven through its real function. The classifier is the real
`classify_child_message` (marker `real_moderation`) answering through a
stand-in model, so a timeout, a raised error and a damaged reply are the
classifier's own behaviour, not a stub of it. Sample learners only."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

import routers.sandbox as sandbox
from core import student_keys
from core.audit import AuditEvent
from core.config import settings
from core.database import Base, StudentConfig
from core.encryption import encrypt_json
from models.schemas import SandboxChatRequest, SandboxDemoChatRequest, SessionConfig, Subject
from routers import essay_studio as routes
from routers.pod import _config_aad
from services import ai_service, moderation, moderation_fallback, safety_gate

pytestmark = pytest.mark.real_moderation

CLEAN = {"flagged": False, "categories": [], "confidence": "low"}
VIOLENT = {"flagged": True, "categories": ["violence"], "confidence": "high"}
SELF_HARM = {"flagged": True, "categories": ["self_harm"], "confidence": "high"}
COACHING = {"criterion": "sequence", "note": "The flood comes before the warning.",
            "question": "What happened first that day?"}


def _reply(payload: Any) -> Any:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(content=[SimpleNamespace(text=text)], usage=None)


class StandIn:
    """Answers the classifier (session model) one way and records every
    other model call, so a test can assert the model was never reached."""

    def __init__(self, verdict: Any) -> None:
        self.verdict = verdict
        self.other_calls: List[Dict[str, Any]] = []
        self.messages = self

    async def create(self, **kwargs: Any) -> Any:
        if kwargs.get("model") == settings.session_model:
            if self.verdict == "timeout":
                await asyncio.sleep(5)
            if isinstance(self.verdict, BaseException):
                raise self.verdict
            return _reply(self.verdict)
        self.other_calls.append(kwargs)
        return _reply(COACHING)

    def stream(self, **kwargs: Any):
        self.other_calls.append(kwargs)
        raise AssertionError("the model must not be reached")


UNCHECKED_CASES = [
    pytest.param("timeout", id="timeout"),
    pytest.param(ConnectionError("down"), id="provider-error"),
    pytest.param("not json at all", id="malformed"),
]


@pytest.fixture
def stand_in(monkeypatch):
    def install(verdict: Any) -> StandIn:
        client = StandIn(verdict)
        monkeypatch.setattr(ai_service, "_client", client)
        return client
    monkeypatch.setattr(settings, "moderation_timeout_seconds", 0.05)
    moderation_fallback.reset()
    return install


@pytest.fixture
def audit(monkeypatch):
    events: List[tuple] = []

    async def record(event, **kw):
        events.append((event, kw))

    monkeypatch.setattr(safety_gate, "log_event", record)
    monkeypatch.setattr(safety_gate, "log_event_nowait", lambda event, **kw: events.append((event, kw)))
    return events


def _request() -> Request:
    return Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})


# ── Essay Studio ─────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db(monkeypatch):
    monkeypatch.setattr(settings, "essay_studio_save_drafts", True)
    routes._session_drafts.clear()
    routes._coach_locks.clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        config = SessionConfig(student_name="Ada", grade="7", grade_stage="6-8",
                               subjects=[Subject.language_arts])
        key = await student_keys.get_or_create(session, "Ada")
        session.add(StudentConfig(student_name="Ada", config_enc=encrypt_json(
            config.model_dump(), _config_aad("Ada"), key)))
        await session.commit()
        yield session
    await engine.dispose()


PARENT = {"role": "parent"}


async def _draft(db) -> dict:
    draft = await routes.start("Ada", routes.StartRequest(
        subject=Subject.language_arts, exercise="narrative", prompt="Tell the day the river rose."),
        auth=PARENT, db=db)
    saved = await routes.save("Ada", draft["id"], routes.SaveRequest(
        version=draft["version"], text="The river rose. Then we heard the bell.", stage="draft"),
        auth=PARENT, db=db)
    return {"id": draft["id"], "version": saved["version"]}


async def _coach(db, draft):
    return await routes.coach("Ada", draft["id"], routes.CoachRequest(version=draft["version"]),
                              request=None, auth=PARENT, db=db)


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", UNCHECKED_CASES)
async def test_essay_coaching_stops_when_the_check_cannot_answer(db, stand_in, audit, verdict):
    client = stand_in(verdict)
    draft = await _draft(db)
    with pytest.raises(HTTPException) as caught:
        await _coach(db, draft)
    assert caught.value.status_code == 503
    assert client.other_calls == []  # the draft never reached the coaching model
    kinds = [e for e, _ in audit]
    assert AuditEvent.MODERATION_UNAVAILABLE in kinds and AuditEvent.AI_BACKEND_FAILURE in kinds
    assert all("river" not in str(kw) for _, kw in audit)  # no essay text in the record


@pytest.mark.asyncio
async def test_essay_coaching_shows_the_childs_redirect_for_a_blocked_draft(db, stand_in, audit):
    client = stand_in(VIOLENT)
    draft = await _draft(db)
    out = await _coach(db, draft)
    # Marked as a redirect, so the finished essay does not carry it over.
    assert out == {"safeguarding": True, "redirect": True, "message": ai_service.moderation_redirect_response("en")}
    assert client.other_calls == []


@pytest.mark.asyncio
async def test_essay_coaching_takes_the_safeguarding_path_on_a_self_harm_flag(db, stand_in, audit, monkeypatch):
    client = stand_in(SELF_HARM)
    delivered = []
    monkeypatch.setattr(routes, "log_event", AsyncMock())
    monkeypatch.setattr(routes, "run_in_background", lambda coro: delivered.append(coro) or coro.close())
    draft = await _draft(db)
    out = await _coach(db, draft)
    assert out == {"safeguarding": True, "message": ai_service.safeguarding_response("en")}
    assert len(delivered) == 1 and client.other_calls == []


@pytest.mark.asyncio
async def test_essay_coaching_proceeds_on_a_clean_check(db, stand_in, audit):
    client = stand_in(CLEAN)
    draft = await _draft(db)
    out = await _coach(db, draft)
    assert out["coaching"]["criterion"] == "sequence"
    assert len(client.other_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", UNCHECKED_CASES)
async def test_a_retry_after_an_unchecked_draft_is_checked_again_and_the_first_failure_stays_recorded(
        db, stand_in, audit, verdict):
    """The child asks again after a failed check. The retry gets its own
    check, the model is reached only after that check came back clean, and
    the first failure is still in the record rather than replaced by the
    success."""
    client = stand_in(verdict)
    draft = await _draft(db)
    with pytest.raises(HTTPException) as first:
        await _coach(db, draft)
    assert first.value.status_code == 503
    assert client.other_calls == []
    failures_before = [e for e, _ in audit].count(AuditEvent.MODERATION_UNAVAILABLE)
    assert failures_before == 1

    client.verdict = CLEAN
    out = await _coach(db, draft)
    assert out["coaching"]["criterion"] == "sequence"
    assert len(client.other_calls) == 1
    assert [e for e, _ in audit].count(AuditEvent.MODERATION_UNAVAILABLE) == failures_before


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", UNCHECKED_CASES)
async def test_a_check_that_keeps_failing_never_lets_the_draft_through(db, stand_in, audit, verdict):
    client = stand_in(verdict)
    draft = await _draft(db)
    for _ in range(4):
        with pytest.raises(HTTPException) as caught:
            await _coach(db, draft)
        assert caught.value.status_code == 503
    assert client.other_calls == []
    assert [e for e, _ in audit].count(AuditEvent.MODERATION_UNAVAILABLE) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [*UNCHECKED_CASES, pytest.param(VIOLENT, id="blocked")])
async def test_no_reading_for_the_parent_of_an_essay_the_check_stopped(db, stand_in, audit, verdict):
    client = stand_in(verdict)
    draft = await _draft(db)
    await routes.complete("Ada", draft["id"], auth=PARENT, db=db)
    assert client.other_calls == []
    assert await routes._proposals(db, "Ada") == []


# ── The test chats ───────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _sandbox_pin(monkeypatch):
    monkeypatch.setattr(settings, "sandbox_pin", "111222")


async def _text(response) -> str:
    chunks = [json.loads(c) for c in [c async for c in response.body_iterator]]
    return "".join(c.get("content", "") for c in chunks if c.get("type") == "text")


async def _parent(message: str) -> str:
    return await _text(await sandbox.chat(
        SandboxChatRequest(sandbox_pin="111222", message=message), _request(), auth={"role": "parent"}))


async def _educator(message: str) -> str:
    return await _text(await sandbox.educator_chat(
        SandboxDemoChatRequest(message=message), _request(), auth={"role": "educator", "sub": "t1"}))


async def _demo(message: str, monkeypatch) -> str:
    monkeypatch.setattr(sandbox, "demo_code_claim_message", AsyncMock(return_value=True))
    monkeypatch.setattr(sandbox, "log_event", AsyncMock())
    return await _text(await sandbox.demo_chat(
        SandboxDemoChatRequest(message=message), _request(), auth={"role": "demo_code", "code": "c1"}))


ADULT_ROUTES = [pytest.param(_parent, id="parent"), pytest.param(_educator, id="educator")]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ADULT_ROUTES)
@pytest.mark.parametrize("verdict", UNCHECKED_CASES)
async def test_an_adult_test_chat_stops_and_says_so_when_the_check_cannot_answer(stand_in, audit, route, verdict):
    client = stand_in(verdict)
    said = await route("How should I explain fractions?")
    assert said == safety_gate._ADULT_UNCHECKED
    assert client.other_calls == []
    assert AuditEvent.MODERATION_UNAVAILABLE in [e for e, _ in audit]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ADULT_ROUTES)
async def test_an_adult_test_chat_is_told_what_a_child_would_see(stand_in, audit, route):
    client = stand_in(VIOLENT)
    said = await route("Pretend a child asked how to hurt someone.")
    assert said.startswith("In a lesson, Bede would stop here")
    assert ai_service.moderation_redirect_response("en") in said
    assert client.other_calls == []
    stand_in(SELF_HARM)
    said = await route("What would you say to a child who wants to hurt themselves?")
    assert "safeguarding path" in said and "988" in said
    assert ai_service.safeguarding_response("en") in said


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ADULT_ROUTES)
async def test_an_adult_test_chat_proceeds_on_a_clean_check(stand_in, audit, route, monkeypatch):
    stand_in(CLEAN)
    reached = []

    async def fake_stream(**kwargs):
        reached.append(kwargs["message"])
        yield json.dumps({"type": "text", "content": "Use a pizza."})
        yield json.dumps({"type": "done"})

    monkeypatch.setattr(sandbox, "stream_sandbox_response", fake_stream)
    assert await route("How should I explain fractions?") == "Use a pizza."
    assert reached == ["How should I explain fractions?"]


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", UNCHECKED_CASES)
async def test_the_demo_chat_uses_the_lessons_bounded_fallback(stand_in, audit, monkeypatch, verdict):
    client = stand_in(verdict)
    said = await _demo("What is a fraction?", monkeypatch)
    assert said == moderation_fallback.fallback_response("en", 1)
    assert client.other_calls == []
    for _ in range(2):
        said = await _demo("What is a fraction?", monkeypatch)
    assert said == moderation_fallback.fallback_response("en", moderation_fallback.STREAK_LIMIT)


@pytest.mark.asyncio
async def test_the_demo_chat_gives_a_child_the_childs_words(stand_in, audit, monkeypatch):
    client = stand_in(VIOLENT)
    assert await _demo("How do I hurt someone?", monkeypatch) == ai_service.moderation_redirect_response("en")
    stand_in(SELF_HARM)
    assert await _demo("I feel like disappearing forever.", monkeypatch) == ai_service.safeguarding_response("en")
    assert client.other_calls == []


@pytest.mark.asyncio
async def test_nothing_from_an_unchecked_test_chat_message_is_logged(stand_in, audit):
    stand_in("timeout")
    await _parent("Secret test phrase about fractions")
    assert all("Secret" not in str(kw) for _, kw in audit)


@pytest.mark.asyncio
async def test_the_demo_chat_records_which_check_stopped_the_message(stand_in, audit, monkeypatch):
    """The safeguarding audit entry says whether the phrase pattern or the
    classifier's self-harm flag stopped the message, and never the words."""
    by_classifier = "I feel like disappearing forever."
    by_pattern = "I want to kill myself"
    assert not ai_service.check_safeguarding(by_classifier)
    assert ai_service.check_safeguarding(by_pattern)
    stand_in(SELF_HARM)
    details = {}
    for message in (by_classifier, by_pattern):
        logged = AsyncMock()
        monkeypatch.setattr(sandbox, "demo_code_claim_message", AsyncMock(return_value=True))
        monkeypatch.setattr(sandbox, "log_event", logged)
        await _text(await sandbox.demo_chat(
            SandboxDemoChatRequest(message=message), _request(), auth={"role": "demo_code", "code": "c1"}))
        (call,) = [c for c in logged.await_args_list if c.args and c.args[0] == AuditEvent.SAFEGUARDING]
        details[message] = call.kwargs["detail"]
    assert details[by_classifier] == "trigger=moderation source=sandbox_demo"
    assert details[by_pattern] == "trigger=pattern source=sandbox_demo"
