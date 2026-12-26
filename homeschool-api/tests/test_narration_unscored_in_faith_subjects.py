"""
Owner ruling 2026-12-08: narration is never scored in the faith subjects,
Morning Time, Scripture and Saints & Catechism. Each test drives a real
stream_tutor_response turn against a real database in which the model calls
assess_narration anyway, and checks that nothing is written: no
NarrationAssessment row, no composition estimate, no work-record row. The
subject prompt must also tell Bede not to make the call. A scored subject
(Living Books) is the control, so a gate that blocked every subject would
fail here too.

Verified by breaking it: with the dispatch check in _save_assessment
removed, every faith-subject case fails on the database; with the note
removed from the subject prompt, every faith-subject case fails on the
prompt.
"""
from __future__ import annotations

import json as _json
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from anthropic.types import RawContentBlockDeltaEvent, RawContentBlockStartEvent, RawContentBlockStopEvent
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core.config import settings
from core.database import Base, MasteryProfile, NarrationAssessment, SkillActivityLog
from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service

FAITH = (Subject.morning_time, Subject.scripture, Subject.saints)
RUBRIC = {"completeness": 5, "sequence": 5, "detail": 5, "language_quality": 5, "synthesis": 5}
NOTE_TAG = "<narration_not_scored>"


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    await engine.dispose()


def _events(tool="assess_narration", args=RUBRIC):
    yield RawContentBlockStartEvent.model_validate({
        "type": "content_block_start", "index": 0,
        "content_block": {"type": "tool_use", "id": "t0", "name": tool, "input": {}},
    })
    yield RawContentBlockDeltaEvent.model_validate({
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "input_json_delta", "partial_json": _json.dumps(args)},
    })
    yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": 0})


async def _turn(db, subject: Subject, tool="assess_narration", args=RUBRIC,
                said="Then Joseph forgave his brothers.") -> tuple[dict, list[str]]:
    captured: dict = {}

    @asynccontextmanager
    async def _fake(**kwargs):
        captured.update(kwargs)

        class _S:
            def __aiter__(self):
                return self._it()

            async def _it(self):
                for ev in _events(tool, args):
                    yield ev

            async def get_final_message(self):
                msg = MagicMock()
                msg.stop_reason = "end_turn"
                msg.content = []
                msg.usage = MagicMock(input_tokens=1, output_tokens=1,
                                      cache_creation_input_tokens=0, cache_read_input_tokens=0)
                return msg

        yield _S()

    config = SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                           subjects=[subject])
    chunks = []
    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for chunk in ai_service.stream_tutor_response(
            config=config, subject=subject, history=[],
            child_message=said, db=db,
        ):
            chunks.append(chunk)
    return captured, chunks


async def _counts(db) -> tuple[int, int, int]:
    narr = (await db.execute(select(func.count()).select_from(NarrationAssessment))).scalar_one()
    comp = (await db.execute(select(func.count()).select_from(MasteryProfile)
                             .where(MasteryProfile.subject_area == "composition"))).scalar_one()
    ledger = (await db.execute(select(func.count()).select_from(SkillActivityLog))).scalar_one()
    return narr, comp, ledger


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", FAITH, ids=lambda s: s.value)
async def test_a_faith_subject_records_nothing_from_a_narration(subject, db_session):
    captured, chunks = await _turn(db_session, subject)
    assert NOTE_TAG in _json.dumps(captured.get("system", [])), (
        f"the {subject.value} prompt does not tell Bede to leave narration unscored"
    )
    assert await _counts(db_session) == (0, 0, 0), (
        f"a narration in {subject.value} was written to the database"
    )
    assert not any('"assessment"' in c for c in chunks)


@pytest.mark.asyncio
async def test_a_scored_subject_still_records_the_narration(db_session):
    """The control: the same call in Living Books is saved."""
    captured, chunks = await _turn(db_session, Subject.living_books)
    assert NOTE_TAG not in _json.dumps(captured.get("system", []))
    narr, comp, _ledger = await _counts(db_session)
    assert narr == 1 and comp == 1
    assert any('"assessment"' in c for c in chunks)


def test_the_unscored_set_is_exactly_the_faith_subjects():
    assert ai_service.NARRATION_UNSCORED_SUBJECTS == frozenset(FAITH)
    assert all(ai_service.narration_is_scored(s) for s in Subject if s not in FAITH)


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", (*FAITH, Subject.living_books), ids=lambda s: s.value)
async def test_the_behavior_counter_never_counts_in_a_faith_subject(subject, db_session):
    """Nothing is counted about a child in prayer or Scripture (docs/CONSTITUTION.md)."""
    async def counted(*_a):
        calls.append(1)
        return True

    async def reading_writing(*_a):
        return "reading_writing"  # the style the learner profile would carry

    calls: list[int] = []
    with patch.object(ai_service, "_increment_behavior_check", side_effect=counted), \
         patch.object(ai_service, "_load_processing_style_readonly", side_effect=reading_writing):
        await _turn(db_session, subject, tool="invite_handwriting", args={"prompt": "Write the word peace."})
    assert len(calls) == (0 if subject in FAITH else 1)


@pytest.mark.asyncio
async def test_a_prayer_in_a_scored_subject_records_nothing(db_session):
    await _turn(db_session, Subject.living_books, said="Will you pray for my grandma?")
    assert await _counts(db_session) == (0, 0, 0)
