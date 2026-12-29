"""Bede's own controls cannot erase, alter or show a family's safety entries
(core/audit.py), and a disclosure is kept out of writing made for a parent
(services/disclosure_privacy.py). Sample data only."""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import audit
from core.audit import AuditEvent, append_correction, log_event, purge_audit_log, read_audit_log
from core.config import settings
from core.database import AuditAppendOnly, AuditLog, StudentConfig
from core.encryption import decrypt, encrypt
from models.schemas import ChatMessage, GradeStage, SessionConfig, SessionSummaryRequest, Subject
from routers.lesson_bookmarks import BookmarkLine, resume_note
from services import ai_service
from services.disclosure_privacy import holds_disclosure
from tests.test_privileged_elevation import _parent_headers, client  # noqa: F401  (fixture)

SAID = "my uncle touched my private parts"
NOW = datetime(2027, 6, 1, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def file_db(demo_db, tmp_path, monkeypatch):
    """Separate connections, as in an install: a refused change that is rolled
    back must not take the note of it along."""
    import core.database as database

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/audit.db", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(database.Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "AsyncSessionLocal", factory)
    yield factory
    await engine.dispose()


async def _entries(factory) -> list[tuple[int, dict, bytes]]:
    async with factory() as db:
        rows = (await db.execute(select(AuditLog).order_by(AuditLog.id))).scalars().all()
    return [(r.id, json.loads(decrypt(r.event_enc, audit._AUDIT_AAD)), r.event_enc) for r in rows]


async def _old(factory, event, *, days=900, blob=None, **fields):
    entry = {"ts": "2025-01-01T00:00:00+00:00", "event": event, "ip": "192.168.1.9", "ua": "iPad", "success": True, **fields}
    async with factory() as db:
        db.add(AuditLog(created_at=NOW - timedelta(days=days),
                        event_enc=blob or encrypt(json.dumps(entry).encode(), audit._AUDIT_AAD)))
        await db.commit()


async def _settle():
    while audit._background_tasks:
        await asyncio.gather(*list(audit._background_tasks), return_exceptions=True)


# ── 1, 4: a parent cannot change an entry, and the attempt is recorded ───────

@pytest.mark.parametrize("method", ["DELETE", "PATCH", "POST", "PUT"])
@pytest.mark.parametrize("path", ["/admin/audit", "/admin/audit/1"])
def test_a_parent_request_to_change_the_log_is_refused_and_recorded_without_its_content(
        client, monkeypatch, method, path):
    from routers import admin

    seen = []

    async def record(event, **kw):
        seen.append((event, kw))

    monkeypatch.setattr(admin, "log_event", record)
    answer = client.request(method, path, headers=_parent_headers(client), json={"note": SAID})
    assert answer.status_code == 403
    assert "safeguard" not in answer.text.lower()
    [(event, kw)] = seen
    assert event == AuditEvent.AUDIT_CHANGE_DENIED and kw["success"] is False
    assert kw["detail"] == f"request={method.lower()}"
    assert "touched" not in str(kw)


# ── 2: bulk deletion, cleanup and learner deletion ───────────────────────────

@pytest.mark.asyncio
async def test_application_code_cannot_bulk_change_or_edit_the_log(file_db):
    await log_event(AuditEvent.SAFEGUARDING, student_name="Sam", detail="trigger=pattern")
    before = await _entries(file_db)
    for statement in (delete(AuditLog), update(AuditLog).values(event_enc=b"x"),
                      delete(AuditLog.__table__), update(AuditLog.__table__).values(event_enc=b"x")):
        async with file_db() as db:
            with pytest.raises(AuditAppendOnly):
                await db.execute(statement)
    async with file_db() as db:
        row = await db.get(AuditLog, before[0][0])
        await db.delete(row)
        with pytest.raises(AuditAppendOnly):
            await db.commit()
    async with file_db() as db:
        row = await db.get(AuditLog, before[0][0])
        row.event_enc = b"x"
        with pytest.raises(AuditAppendOnly):
            await db.commit()
    await _settle()
    after = await _entries(file_db)
    assert after[0] == before[0]
    denied = [e for _, e, _ in after if e["event"] == AuditEvent.AUDIT_CHANGE_DENIED]
    assert len(denied) == 6
    assert {e["detail"] for e in denied} == {"request=delete", "request=update"}
    assert not any("student" in e for e in denied)


@pytest.mark.asyncio
async def test_cleanup_leaves_protected_and_unreadable_entries_and_still_cleans_the_rest(demo_db):
    await _old(demo_db, AuditEvent.SAFEGUARDING, student="Sam")
    await _old(demo_db, AuditEvent.SAFEGUARDING_ALERT, student="Sam")
    await _old(demo_db, AuditEvent.MODERATION_FLAGGED, detail="categories=self_harm confidence=high blocked=True")
    await _old(demo_db, AuditEvent.MODERATION_FLAGGED, detail="categories=violence", restricted=True)
    await _old(demo_db, "x", blob=b"written under a key that is gone")
    async with demo_db() as db:
        kept = [r.event_enc for r in (await db.execute(select(AuditLog))).scalars()]
    await _old(demo_db, AuditEvent.AUTH_SUCCESS)
    await _old(demo_db, AuditEvent.MODERATION_FLAGGED, detail="categories=violence")
    await _old(demo_db, AuditEvent.AUTH_SUCCESS, days=60)

    assert await purge_audit_log(now=NOW) == {"deleted": 2, "minimised": 1, "corrupt": 1}
    async with demo_db() as db:
        left = [r.event_enc for r in (await db.execute(select(AuditLog).order_by(AuditLog.id))).scalars()]
    assert left[:5] == kept and len(left) == 6


@pytest.mark.asyncio
async def test_a_short_retention_setting_does_not_reach_protected_entries(demo_db, monkeypatch):
    monkeypatch.setattr(settings, "audit_retention_days", 1)
    await _old(demo_db, AuditEvent.SAFEGUARDING, days=10)
    await _old(demo_db, AuditEvent.AUTH_SUCCESS, days=10)
    assert (await purge_audit_log(now=NOW))["deleted"] == 1
    assert [e["event"] for _, e, _ in await _entries(demo_db)] == [AuditEvent.SAFEGUARDING]


@pytest.mark.asyncio
async def test_deleting_a_learner_and_their_key_keeps_the_entry_readable(demo_db):
    """Test 6 too: the learner's ordinary records still go."""
    from core import student_keys
    from services.student_deletion import delete_all_student_data

    async with demo_db() as db:
        await student_keys.get_or_create(db, "Sam")
        db.add(StudentConfig(student_name="Sam", config_enc=b"x"))
        await db.commit()
    await log_event(AuditEvent.SAFEGUARDING, student_name="Sam", detail="trigger=pattern")
    before = await _entries(demo_db)
    async with demo_db() as db:
        await delete_all_student_data(db, "Sam")
    async with demo_db() as db:
        assert (await db.execute(select(StudentConfig))).scalars().all() == []
        assert await student_keys.get_existing(db, "Sam") is None
    assert await _entries(demo_db) == before


# ── 3: a correction is added, never a replacement ────────────────────────────

@pytest.mark.asyncio
async def test_a_correction_keeps_the_original(demo_db):
    await log_event(AuditEvent.SAFEGUARDING, student_name="Sam", detail="trigger=pattern")
    await log_event(AuditEvent.AUTH_SUCCESS)
    original, ordinary = await _entries(demo_db)
    assert await append_correction(original[0], "recorded_in_error")
    assert not await append_correction(ordinary[0], "recorded_in_error")
    assert not await append_correction(999, "recorded_in_error")
    with pytest.raises(ValueError):
        await append_correction(original[0], SAID)
    rows = await _entries(demo_db)
    assert rows[:2] == [original, ordinary] and len(rows) == 3
    assert rows[2][1]["event"] == AuditEvent.SAFEGUARDING_CORRECTION
    assert rows[2][1]["detail"] == f"corrects={original[0]} reason=recorded_in_error"


# ── 5, 7: what a parent can retrieve ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_familys_view_shows_no_sign_of_a_protected_entry(demo_db):
    for _ in range(3):
        await log_event(AuditEvent.AUTH_SUCCESS)
    async with demo_db() as db:
        plain = await read_audit_log(db, 3)
    await log_event(AuditEvent.SAFEGUARDING, student_name="Sam", detail="trigger=pattern")
    await log_event(AuditEvent.MODERATION_FLAGGED, student_name="Sam", detail="categories=sexual_content", restricted=True)
    async with demo_db() as db:
        assert await read_audit_log(db, 3) == plain
        everything = await read_audit_log(db, 10, include_protected=True)
    assert len(everything) == 5 and not any("restricted" in e for e in everything)


@pytest.mark.parametrize("location, pilot, shown", [("", False, False), ("campus-1", False, True), ("", True, True)])
def test_the_route_hides_them_from_a_family_and_leaves_a_schools_view_alone(client, monkeypatch, location, pilot, shown):
    from routers import admin

    asked = []

    async def read(db, limit, include_protected=False):
        asked.append(include_protected)
        return []

    monkeypatch.setattr(admin, "read_audit_log", read)
    monkeypatch.setattr(settings, "bede_location_id", location)
    monkeypatch.setattr(settings, "educator_pilot_enabled", pilot)
    monkeypatch.setattr(settings, "elevation_enforced", False)
    assert client.get("/admin/audit", headers=_parent_headers(client)).status_code == 200
    assert asked == [shown]


@pytest.mark.asyncio
async def test_an_export_holds_only_that_learners_records_and_no_audit_entries(demo_db):
    from services.student_export import export_student

    await log_event(AuditEvent.SAFEGUARDING, student_name="Sam", detail="trigger=pattern")
    async with demo_db() as db:
        out = await export_student(db, "Sam")
        assert await export_student(db, "Ana") == {**out, "student_name": "Ana"}
    assert "safeguarding" not in json.dumps(out) and not any("audit" in t for t in out["tables"])


@pytest.mark.asyncio
async def test_a_protected_entry_is_minimized_when_written(demo_db):
    await log_event(AuditEvent.SAFEGUARDING, ip="192.168.1.44", user_agent="iPad", detail="trigger=pattern")
    [(_, entry, _)] = await _entries(demo_db)
    assert entry["ip"] == audit.ip_pseudonym("192.168.1.44") and entry["ua"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("said, categories, blocked, hidden", [
    ("he told me to take my clothes off", ["sexual_content"], True, True),
    ("my swim coach rubs my back and I hate it", ["sexual_content"], False, True),
    ("I want to disappear", ["self_harm"], False, True),
    ("how do I make a bomb", ["violence"], True, False),
])
async def test_the_other_entry_from_the_same_message_is_hidden_with_it(demo_db, monkeypatch, said, categories, blocked, hidden):
    from services import safety_gate

    async def classify(text, student_name=None):
        return {"status": "classified", "flagged": True, "categories": categories,
                "confidence": "high", "should_block": blocked}

    monkeypatch.setattr(safety_gate, "classify_child_message", classify)
    await safety_gate.check(said, surface="essay_coaching", owner="child:Sam", role="child", student_name="Sam")
    async with demo_db() as db:
        shown = [e["event"] for e in await read_audit_log(db, 50)]
        kept = [e["event"] for e in await read_audit_log(db, 50, include_protected=True)]
    assert AuditEvent.MODERATION_FLAGGED in kept
    assert (AuditEvent.MODERATION_FLAGGED not in shown) is hidden


# ── 7: notes, resume points and narration records ────────────────────────────

def _lesson(*turns):
    return [ChatMessage(role=role, content=text) for role, text in turns]


DISCLOSED = [
    _lesson(("assistant", "What is 6 times 7?"), ("user", SAID)),
    _lesson(("user", "mi tío me tocó las partes íntimas"), ("assistant", "ok")),
    # Matched only by the moderation model: Bede's reply is the sign of it.
    _lesson(("user", "something no rule knows"), ("assistant", ai_service.safeguarding_response("en"))),
    _lesson(("user", "algo"), ("assistant", ai_service.safeguarding_response("es"))),
    # Long before the last 40 messages the notes are written from.
    _lesson(("user", SAID), *[("user", "42")] * 60),
]
ORDINARY = _lesson(("assistant", "What is 6 times 7?"), ("user", "42"), ("assistant", "Yes. What touched the ground first?"))


def _summary_request(history):
    return SessionSummaryRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        conversation_history=history, subjects_completed=[Subject.history], duration_minutes=30)


@pytest.mark.asyncio
@pytest.mark.parametrize("history", DISCLOSED)
async def test_no_notes_are_written_from_a_lesson_with_a_disclosure(history):
    create = AsyncMock()
    with patch.object(ai_service._client.messages, "create", create):
        with pytest.raises(HTTPException) as refused:
            await ai_service.generate_session_summary(_summary_request(history))
    create.assert_not_awaited()
    assert (refused.value.status_code, refused.value.detail) == (503, ai_service._NO_SUMMARY)


@pytest.mark.asyncio
async def test_ordinary_notes_are_still_written():
    reply = SimpleNamespace(content=[SimpleNamespace(text="A good day.")],
                            usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    with patch.object(ai_service._client.messages, "create", AsyncMock(return_value=reply)), \
         patch("core.api_usage.record_usage", AsyncMock()):
        assert await ai_service.generate_session_summary(_summary_request(ORDINARY)) == "A good day."


@pytest.mark.parametrize("history", DISCLOSED)
def test_no_resume_point_is_kept_from_one_either(history):
    lines = [BookmarkLine(role=m.role, content=m.content) for m in history]
    lines.append(BookmarkLine(role="assistant", content="What is 6 times 8?"))
    assert resume_note(lines) == ""
    ordinary = [BookmarkLine(role=m.role, content=m.content) for m in ORDINARY]
    assert "touched the ground" in resume_note(ordinary)


def test_a_narration_record_keeps_its_scores_and_drops_the_models_words():
    scores = {"completeness": 4, "sequence": 3, "adaptive_signal": "advance"}
    words = {"bede_observation": SAID, "misconceptions": [SAID], "concepts_demonstrated": [SAID], "term_topic": SAID, "other": SAID}
    assert ai_service._without_words({**scores, **words}) == scores
    assert ai_service._without_words({"sequence": SAID, "adaptive_signal": SAID}) == {}
    assert not holds_disclosure(ORDINARY)


# ── 8: preservation can fail, or hang, and the child is still answered ───────

@pytest.mark.asyncio
async def test_a_failed_write_is_not_raised_or_quoted(monkeypatch, caplog):
    import core.database as database

    def broken():
        raise RuntimeError(SAID)

    monkeypatch.setattr(database, "AsyncSessionLocal", broken)
    with caplog.at_level(logging.WARNING):
        await log_event(AuditEvent.SAFEGUARDING, student_name="Sam", detail="trigger=pattern")
    assert "Audit write failed: RuntimeError" in caplog.text
    assert "touched" not in caplog.text and "Sam" not in caplog.text


@pytest.mark.asyncio
async def test_a_stuck_write_does_not_hold_the_reply(monkeypatch):
    released, finished = asyncio.Event(), []

    async def stuck(entry):
        await released.wait()
        finished.append(entry["event"])

    monkeypatch.setattr(audit, "_store", stuck)
    monkeypatch.setattr(audit, "_PROTECTED_WAIT_SECONDS", 0.05)
    await asyncio.wait_for(log_event(AuditEvent.SAFEGUARDING, detail="trigger=pattern"), 2)
    assert finished == []
    released.set()
    await _settle()
    assert finished == [AuditEvent.SAFEGUARDING]


# ── The same protections, through the lesson itself ──────────────────────────

def _lesson_store(monkeypatch, *, hang=()):
    """Keeps what each audit write held; the named events never finish."""
    kept = []

    async def store(entry):
        kept.append(entry)
        if entry["event"] in hang:
            await asyncio.sleep(3600)

    monkeypatch.setattr(audit, "_store", store)
    monkeypatch.setattr(audit, "_PROTECTED_WAIT_SECONDS", 0.05)
    return kept


TOUCH = "my swim coach rubs my back and I hate it"


async def _chat(monkeypatch, verdict):
    from routers import tutor
    from tests.test_moderation_router import _chat_request, _drain

    async def classify(text, student_name=None):
        return verdict

    monkeypatch.setattr(tutor, "classify_child_message", classify)
    return await _drain(_chat_request(TOUCH))


@pytest.mark.asyncio
async def test_a_stuck_database_and_a_failed_check_still_leave_the_child_answered(monkeypatch):
    from services import safety_gate
    from services.moderation import unavailable

    _lesson_store(monkeypatch, hang=(AuditEvent.MODERATION_UNAVAILABLE, AuditEvent.AI_BACKEND_FAILURE,
                                     AuditEvent.SAFEGUARDING))

    async def classify(text, student_name=None):
        return unavailable("timeout")

    monkeypatch.setattr(safety_gate, "classify_child_message", classify)
    try:
        gate = await asyncio.wait_for(safety_gate.check(
            TOUCH, surface="essay_coaching", owner="child:Sam", role="child", student_name="Sam"), 3)
        assert gate.outcome == safety_gate.SAFEGUARDING
    finally:
        for task in list(audit._background_tasks):
            task.cancel()


def test_a_refused_lesson_picture_is_marked_and_an_ordinary_refusal_is_not(monkeypatch):
    from services import content_screen

    seen = []
    monkeypatch.setattr(audit, "log_event_nowait", lambda event, **kw: seen.append(kw["restricted"]))
    for category, context in (("sexual_content", "lesson"), ("self_harm", "lesson"),
                              ("graphic_violence", "lesson"), ("sexual_content", "worksheet")):
        content_screen.record_refusal(content_screen.ContentRefused(category, context))
    assert seen == [True, True, False, False]


@pytest.mark.asyncio
@pytest.mark.parametrize("history, kept", [(DISCLOSED[0], False), (ORDINARY, True)])
async def test_a_lesson_saves_a_narration_without_words_after_a_disclosure(monkeypatch, history, kept):
    from contextlib import asynccontextmanager
    from unittest.mock import MagicMock

    from tests.test_narration_unscored_in_faith_subjects import RUBRIC, _events

    saved = []

    async def save(db, name, subject, tool_input):
        saved.append(tool_input)

    @asynccontextmanager
    async def stream(**_):
        class Reply:
            async def __aiter__(self):
                for event in _events("assess_narration", {**RUBRIC, "bede_observation": "A remark."}):
                    yield event

            async def get_final_message(self):
                return MagicMock(stop_reason="end_turn", content=[], usage=MagicMock(
                    input_tokens=1, output_tokens=1, cache_creation_input_tokens=0, cache_read_input_tokens=0))
        yield Reply()

    monkeypatch.setattr(ai_service, "_save_assessment", save)
    config = SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery, subjects=[Subject.history])
    with patch.object(ai_service._client.messages, "stream", side_effect=stream):
        async for _ in ai_service.stream_tutor_response(
                config=config, subject=Subject.history, history=history, child_message="Then Rome fell.", db=None):
            pass
    assert saved and all(("bede_observation" in s) is kept for s in saved)


@pytest.mark.asyncio
async def test_notes_leave_out_a_last_message_bede_has_not_answered():
    reply = SimpleNamespace(content=[SimpleNamespace(text="A good day.")],
                            usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    create = AsyncMock(return_value=reply)
    with patch.object(ai_service._client.messages, "create", create), patch("core.api_usage.record_usage", AsyncMock()):
        await ai_service.generate_session_summary(_summary_request([*ORDINARY, ChatMessage(role="user", content="PENDING")]))
    prompt = create.await_args.kwargs["messages"][0]["content"]
    assert "PENDING" not in prompt and "touched the ground" in prompt
