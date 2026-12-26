"""
NEW_EVIDENCE_ENGINES_ENABLED: the switch on the newer, Bede-estimated
evidence engines (picture study, and music's grades 9-12 band). Owner ruling
2026-12-10: they are ON by default, and a family can switch them off.

Switched off must mean all of it: no check-in note in the prompt, the silent tool
refused at dispatch, nothing written, no read-back, no summary and no
Progress row (the summary route answers "switched off"). Music for K-8 is
not behind the flag and must behave exactly as before. Both paths are driven
through a real `stream_tutor_response` turn, since a gate that only the unit
functions honour is not a gate.
"""
import json as _json
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from anthropic.types import (
    RawContentBlockDeltaEvent,
    RawContentBlockStartEvent,
    RawContentBlockStopEvent,
)
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core.config import Settings, settings
from core.database import Base, MasteryProfile, SkillActivityLog
from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service
from services.diagnostic import music, picture_study


def _config(grade="K", **kw) -> SessionConfig:
    stage = {"K": GradeStage.foundations, "4": GradeStage.core_mastery}.get(grade, GradeStage.independent)
    base = dict(student_name="Wren", grade=grade, grade_stage=stage)
    base.update(kw)
    return SessionConfig(**base)


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)


# ── The setting itself ───────────────────────────────────────────────────

def test_the_engines_are_on_by_default():
    assert Settings.model_fields["new_evidence_engines_enabled"].default is True


def test_compose_passes_the_setting_on_by_default():
    from pathlib import Path
    compose = (Path(__file__).resolve().parents[3] / "docker-compose.yml").read_text()
    assert "- NEW_EVIDENCE_ENGINES_ENABLED=${NEW_EVIDENCE_ENGINES_ENABLED:-true}" in compose


def test_by_default_both_engines_record(monkeypatch):
    """Nothing set: picture study records at every grade and music records
    its 9-12 band, because the default is on."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled",
                        Settings.model_fields["new_evidence_engines_enabled"].default)
    assert picture_study.recordable_domains("K") == picture_study.DOMAINS
    assert music.recordable_domains("10") == music.UPPER_DOMAINS


# ── Engines and notes ────────────────────────────────────────────────────

@pytest.mark.parametrize("grade", ["K", "4", "8", "9", "10", "12"])
def test_off_picture_study_records_nothing_at_any_grade(off, grade):
    assert picture_study.recordable_domains(grade) == ()
    assert ai_service._picture_study_checkin_note(_config(grade), Subject.art_music) == ""


@pytest.mark.parametrize("grade", ["9", "10", "11", "12"])
def test_off_music_records_nothing_for_9_12(off, grade):
    assert music.recordable_domains(grade) == ()
    assert ai_service._music_checkin_note(_config(grade), Subject.art_music) == ""


@pytest.mark.parametrize("grade", ["K", "4", "8"])
def test_off_music_k8_is_unchanged(off, grade):
    assert music.recordable_domains(grade) == music.DOMAINS
    note = ai_service._music_checkin_note(_config(grade), Subject.art_music)
    assert "<music_checkin>" in note
    for domain in music.DOMAINS:
        assert f"  - {domain} (" in note


def test_on_both_come_back(on):
    assert picture_study.recordable_domains("K") == picture_study.DOMAINS
    assert music.recordable_domains("10") == music.UPPER_DOMAINS


def test_the_9_12_guidance_names_art_music_only_when_on(monkeypatch):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    off_text = ai_service._build_static_prompt(_config("11"))
    assert ("Mathematics, Science, Nature Study and reading (in Language Arts and Living Books) "
            "have high-school evidence areas") in off_text
    assert "picture study" not in off_text
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    on_text = ai_service._build_static_prompt(_config("11"))
    assert ("Mathematics, Science, Nature Study, History, reading (in Language Arts and Living Books), and "
            "music knowledge and picture study (in Art & Music) have high-school evidence areas") in on_text
    assert "In a Science, Nature Study, History, Language Arts, Living Books or Art & Music lesson" in on_text


# ── Storage, the summary route ──────────────────────────────────────────

@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    async with session_factory() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    await engine.dispose()


async def _rows(db, area):
    profile = (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == area))).scalars().all()
    ledger = (await db.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == area))).scalars().all()
    return profile, ledger


@pytest.mark.asyncio
async def test_off_the_recorders_write_nothing(db_session, off):
    assert await ai_service._record_picture_study_evidence(
        db_session, None, _config("4"), Subject.art_music,
        {"domain": "artist_and_life", "outcome": "correct"}) is False
    assert await ai_service._record_music_evidence(
        db_session, None, _config("10"), Subject.art_music,
        {"domain": "hs_musical_form", "outcome": "correct"}) is False
    assert await picture_study.process_evidence(db_session, "Wren", "artist_and_life", "correct") is None
    for area in ("picture_study", "music_knowledge"):
        assert await _rows(db_session, area) == ([], [])


@pytest.mark.asyncio
async def test_off_the_summary_route_says_switched_off_even_with_a_stored_row(db_session, monkeypatch):
    from routers import diagnostic as router

    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    await picture_study.process_evidence(db_session, "Wren", "artist_and_life", "correct")
    assert await picture_study.get_picture_study_summary(db_session, "Wren") is not None

    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert await picture_study.get_picture_study_summary(db_session, "Wren") is None
    with pytest.raises(HTTPException) as caught:
        await router.get_student_mastery_summary(
            "Wren", MagicMock(), subject_area="picture_study", auth={"role": "parent"}, db=db_session)
    assert caught.value.status_code == 404
    assert caught.value.detail == router.AREA_SWITCHED_OFF
    assert router.SWITCHABLE_AREAS == {"picture_study"}


# ── Real turns, off and on ──────────────────────────────────────────────

def _tool_use_events(tool_name, tool_input):
    yield RawContentBlockStartEvent.model_validate({
        "type": "content_block_start", "index": 0,
        "content_block": {"type": "tool_use", "id": "t0", "name": tool_name, "input": {}},
    })
    yield RawContentBlockDeltaEvent.model_validate({
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "input_json_delta", "partial_json": _json.dumps(tool_input)},
    })
    yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": 0})


async def _turn(db, config, tool, tool_input, demo_code=None):
    captured = {}
    events = list(_tool_use_events(tool, tool_input))

    @asynccontextmanager
    async def _fake(**kwargs):
        captured.update(kwargs)

        class _S:
            def __aiter__(self):
                return self._it()

            async def _it(self):
                for ev in events:
                    yield ev

            async def get_final_message(self):
                msg = MagicMock()
                msg.stop_reason = "tool_use"
                msg.content = []
                msg.usage = MagicMock(
                    input_tokens=1, output_tokens=1,
                    cache_creation_input_tokens=0, cache_read_input_tokens=0,
                )
                return msg

        yield _S()

    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for _ in ai_service.stream_tutor_response(
            config=config, subject=Subject.art_music, history=[], child_message="ready", db=db,
            demo_code=demo_code,
        ):
            pass
    return _json.dumps(captured.get("system", []))


@pytest.mark.asyncio
async def test_off_a_real_k_turn_has_no_note_refuses_the_tool_and_writes_nothing(db_session, off, monkeypatch):
    async def _never(*a, **k):
        pytest.fail("the picture-study recorder was reached while the engines are off")

    async def _no_load(*a, **k):
        pytest.fail("the picture-study read-back ran while the engines are off")

    monkeypatch.setattr(ai_service, "_record_picture_study_evidence", _never)
    monkeypatch.setattr(ai_service, "_load_picture_study_vector_readonly", _no_load)
    system = await _turn(db_session, _config("K"), "record_picture_study_evidence",
                         {"domain": "what_the_picture_shows", "outcome": "correct"})
    assert "<picture_study_checkin>" not in system and "<picture_study_so_far>" not in system
    assert "<music_checkin>" in system  # K-8 music is untouched
    assert await _rows(db_session, "picture_study") == ([], [])


@pytest.mark.asyncio
async def test_off_a_real_grade_10_music_turn_writes_nothing(db_session, off):
    system = await _turn(db_session, _config("10"), "record_music_evidence",
                         {"domain": "hs_musical_form", "outcome": "correct"})
    assert "<music_checkin>" not in system and "<picture_study_checkin>" not in system
    assert await _rows(db_session, "music_knowledge") == ([], [])


@pytest.mark.asyncio
async def test_on_a_real_k_turn_carries_the_note_and_records(db_session, on):
    system = await _turn(db_session, _config("K"), "record_picture_study_evidence",
                         {"domain": "what_the_picture_shows", "outcome": "correct"})
    assert "<picture_study_checkin>" in system
    profile, ledger = await _rows(db_session, "picture_study")
    assert len(profile) == 1 and len(ledger) == 1


@pytest.mark.asyncio
async def test_on_a_real_grade_10_music_turn_records(db_session, on):
    system = await _turn(db_session, _config("10"), "record_music_evidence",
                         {"domain": "hs_musical_form", "outcome": "correct"})
    assert "<music_checkin>" in system
    profile, ledger = await _rows(db_session, "music_knowledge")
    assert len(profile) == 1 and len(ledger) == 1


# ── The public demo: the same scoring path the product has there ─────────

@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,expected", [(True, 1), (False, 0)])
async def test_a_real_demo_turn_writes_the_work_ledger_only_when_on(monkeypatch, enabled, expected):
    """The demo has no mastery estimate for any light engine; its picture
    study goes to the work ledger, the card a demo visitor sees, through the
    same server path a family's does, and follows the same setting."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", enabled)
    recorded = []

    async def _demo(code, area, skill, outcome, ev=None):
        recorded.append((code, area, skill, outcome))

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _demo)
    await _turn(None, _config("K"), "record_picture_study_evidence",
                {"domain": "artist_and_life", "outcome": "correct"}, demo_code="ABC123")
    picture = [r for r in recorded if r[1] == "picture_study"]
    assert len(picture) == expected
    if expected:
        assert picture[0] == ("ABC123", "picture_study", "artist_and_life", "correct")
