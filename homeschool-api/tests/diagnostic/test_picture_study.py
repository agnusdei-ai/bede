"""
Picture-study knowledge engine, services/diagnostic/picture_study.py.

The sibling of tests/diagnostic/test_music.py, and structured the same way:
the refusals first, because they are the part someone would later weaken by
accident. This engine records what a child KNOWS about a picture or a
sculpture. It must never record how they RESPONDED to it, their taste, how
well they draw, or anything about their faith, and "how much did they like
it" looks like richer data and reads in a diff exactly like the fields beside
it. So the guards fail a build rather than rely on a reviewer noticing.

Grades 9-12 are pinned in tests/diagnostic/test_upper_school_art_music.py.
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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog
from core.encryption import decrypt_json, student_aad
from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service
from services.diagnostic.picture_study import (
    CALIBRATION_THRESHOLD,
    DOMAIN_CHECKIN_HINTS,
    DOMAIN_LABELS,
    DOMAINS,
    FORBIDDEN_DOMAIN_SUBSTRINGS,
    SUBJECT_AREA,
    UPPER_DOMAINS,
    apply_evidence,
    build_summary_view,
    get_picture_study_summary,
    new_vector,
    process_evidence,
)

TOOL = "record_picture_study_evidence"


@pytest.fixture(autouse=True)
def _new_engines_on(monkeypatch):
    """These engines ship behind NEW_EVIDENCE_ENGINES_ENABLED, off for the
    pilot. This file tests them switched on; the off path is pinned in
    tests/diagnostic/test_new_evidence_engines_flag.py."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)


def _tool() -> dict:
    return next(t for t in ai_service.TUTOR_TOOLS if t["name"] == TOOL)


def _config(**kw) -> SessionConfig:
    base = dict(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery)
    base.update(kw)
    return SessionConfig(**base)


# ── The refusals ─────────────────────────────────────────────────────────

def test_no_domain_or_label_measures_the_child_s_response_taste_drawing_or_faith():
    for domain in DOMAINS + UPPER_DOMAINS:
        for forbidden in FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in domain.lower(), (domain, forbidden)
            assert forbidden not in DOMAIN_LABELS[domain].lower(), (domain, forbidden)


def test_the_forbidden_list_actually_covers_the_words_someone_would_reach_for():
    """A guard with a narrow vocabulary passes while the thing it forbids
    walks in under a synonym."""
    for word in ("enjoyment", "liked_it", "preference", "favourite_painting", "favorite",
                 "emotional_response", "feelings", "appreciation", "engagement",
                 "love_of_art", "beauty", "aesthetic_sense", "good_taste", "reaction",
                 "personal_opinion", "was_moved", "sense_of_wonder", "delighted",
                 "drawing_quality", "sketchbook", "artistic_talent", "gifted",
                 "faith_connection", "spiritual_response", "devotional", "prayerful",
                 "worshipful", "reverence"):
        assert any(f in word for f in FORBIDDEN_DOMAIN_SUBSTRINGS), word


def test_the_tools_own_description_forbids_recording_a_response():
    """The model reads the tool description, not this module's docstring."""
    described = _tool()["description"].lower()
    assert "never" in described
    for expected in ("liked", "beautiful", "preferred", "moved", "taste", "draws", "faith"):
        assert expected in described, f"the tool description does not rule out {expected!r}"


def test_the_tool_offers_no_field_to_put_a_response_in():
    for field in _tool()["input_schema"]["properties"]:
        for forbidden in FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in field.lower(), f"{field!r} is a response field"
    assert _tool()["input_schema"]["properties"]["domain"]["enum"] == list(DOMAINS + UPPER_DOMAINS)


def test_the_checkin_note_tells_bede_to_delight_without_recording_it():
    note = ai_service._picture_study_checkin_note(_config(), Subject.art_music).lower()
    assert "never record anything about how the child responded" in note
    assert "how well they draw" in note and "faith" in note
    assert "delight in the picture with them" in note
    assert "do not invent a quiz" in note


def test_the_summary_emits_no_measure_of_the_child_s_response():
    for vector in (new_vector(), new_vector("10")):
        blob = _json.dumps(build_summary_view(vector, "Sam", 9, "2026-01-01T00:00:00")).lower()
        for forbidden in FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in blob, forbidden


# ── Pure units ───────────────────────────────────────────────────────────

def test_new_vector_is_flat_half_across_the_k8_domains():
    vector = new_vector()
    assert list(vector) == list(DOMAINS)
    assert all(p == 0.5 for p in vector.values())


def test_every_domain_has_a_label_and_a_checkin_hint():
    for domain in DOMAINS + UPPER_DOMAINS:
        assert DOMAIN_LABELS.get(domain) and DOMAIN_CHECKIN_HINTS.get(domain)


def test_sculpture_is_part_of_how_a_work_was_made():
    """Picture study rotates to Rodin, so 'how it was made' has to cover a
    bronze or a marble as well as a painting."""
    hint = DOMAIN_CHECKIN_HINTS["medium_and_technique"].lower()
    assert "bronze" in hint and "marble" in hint
    assert "sculpture" in DOMAIN_CHECKIN_HINTS["hs_media_and_technique"].lower()


def test_apply_evidence_moves_up_and_down_on_one_domain_only():
    up, updates = apply_evidence(new_vector(), "artist_and_life", "correct")
    assert up["artist_and_life"] > 0.5 and len(updates) == 1
    assert all(up[d] == 0.5 for d in DOMAINS if d != "artist_and_life")
    down, _ = apply_evidence(new_vector(), "artist_and_life", "incorrect")
    assert down["artist_and_life"] < 0.5


@pytest.mark.parametrize("domain,outcome", [
    ("enjoyment", "correct"),
    ("what_the_picture_shows", "loved_it"),
    ("hs_visual_analysis", "correct"),  # a high-school domain on a K-8 vector
])
def test_apply_evidence_is_a_true_no_op_for_anything_unrecognized(domain, outcome):
    vector = new_vector()
    updated, updates = apply_evidence(vector, domain, outcome)
    assert updates == [] and updated == vector


def test_next_steps_walks_the_developmental_order_rather_than_sorting_by_score():
    vector = {d: 0.5 for d in DOMAINS}
    vector[DOMAINS[-1]] = 0.01
    view = build_summary_view(vector, "Sam", 10, "x")
    assert view["next_steps"][0]["skill_id"] == f"{SUBJECT_AREA}.{DOMAINS[0]}"


def test_summary_view_has_the_shared_shape_and_reports_calibration_honestly():
    view = build_summary_view(new_vector(), "Sam", 1, "x")
    assert view["subject_area"] == SUBJECT_AREA and view["calibration"] is True
    assert {"student_name", "evidence_count", "domains", "gaps", "next_steps", "updated_at"} <= set(view)
    assert len(view["domains"]) == len(DOMAINS)
    assert build_summary_view(new_vector(), "Sam", CALIBRATION_THRESHOLD, "x")["calibration"] is False


# ── DB-backed ────────────────────────────────────────────────────────────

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


async def _stored(db, name="Sam"):
    row = (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == SUBJECT_AREA)
    )).scalar_one_or_none()
    if row is None:
        return None, None
    return row, decrypt_json(
        row.profile_enc,
        student_aad("mastery_profiles", "profile_enc", name, SUBJECT_AREA),
        await student_keys.get_existing(db, name),
    )


@pytest.mark.asyncio
async def test_process_evidence_persists_under_its_own_subject_area(db_session):
    vector = await process_evidence(db_session, "Sam", "period_and_place", "correct")
    assert vector["period_and_place"] > 0.5
    row, stored = await _stored(db_session)
    assert row.evidence_count == 1 and stored["period_and_place"] > 0.5


@pytest.mark.asyncio
async def test_picture_evidence_never_lands_in_the_music_profile(db_session):
    from services.diagnostic.music import process_evidence as music_evidence
    await process_evidence(db_session, "Sam", "comparing_works", "correct")
    await music_evidence(db_session, "Sam", "form", "correct")
    rows = (await db_session.execute(select(MasteryProfile))).scalars().all()
    assert {r.subject_area for r in rows} == {SUBJECT_AREA, "music_knowledge"}


@pytest.mark.asyncio
async def test_summary_is_none_until_there_is_real_evidence(db_session):
    assert await get_picture_study_summary(db_session, "Sam") is None
    await process_evidence(db_session, "Sam", "what_the_picture_shows", "partial")
    assert (await get_picture_study_summary(db_session, "Sam"))["subject_area"] == SUBJECT_AREA


@pytest.mark.asyncio
async def test_a_picture_study_lesson_writes_both_the_profile_and_the_work_ledger(db_session):
    assert await ai_service._record_picture_study_evidence(
        db_session, None, _config(), Subject.art_music,
        {"domain": "medium_and_technique", "outcome": "correct"},
    ) is True
    assert (await _stored(db_session))[0] is not None
    ledger = (await db_session.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == SUBJECT_AREA)
    )).scalars().all()
    assert len(ledger) == 1


@pytest.mark.asyncio
async def test_the_recorder_is_gated_to_art_music(db_session):
    for subject in (Subject.mathematics, Subject.history, Subject.nature_study):
        assert await ai_service._record_picture_study_evidence(
            db_session, None, _config(), subject,
            {"domain": "artist_and_life", "outcome": "correct"},
        ) is False
    assert (await _stored(db_session))[0] is None
    assert (await db_session.execute(select(SkillActivityLog))).scalars().all() == []


@pytest.mark.asyncio
async def test_a_demo_session_reaches_the_ledger_and_never_the_mastery_profile(monkeypatch):
    recorded = []

    async def _demo(code, area, skill, outcome, ev=None):
        recorded.append((code, area, skill, outcome))

    async def _never(*a, **k):
        pytest.fail("a demo session reached the mastery engine")

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _demo)
    monkeypatch.setattr("services.diagnostic.picture_study.process_evidence", _never)
    assert await ai_service._record_picture_study_evidence(
        None, "ABC123", _config(), Subject.art_music,
        {"domain": "what_the_picture_shows", "outcome": "partial"},
    ) is True
    assert recorded == [("ABC123", SUBJECT_AREA, "what_the_picture_shows", "partial")]


def test_the_work_ledger_labels_picture_study_domains_in_plain_words():
    for domain in DOMAINS + UPPER_DOMAINS:
        assert ai_service._work_label(SUBJECT_AREA, domain) == DOMAIN_LABELS[domain] != domain


def test_the_tool_is_registered_silent():
    from services import tool_registry
    assert TOOL in tool_registry.SILENT_TOOLS
    assert tool_registry.is_dispatchable_by_tutor(TOOL)


def test_the_checkin_note_only_renders_for_art_music():
    assert ai_service._picture_study_checkin_note(_config(), Subject.art_music) != ""
    for subject in (Subject.mathematics, Subject.history, Subject.saints, Subject.nature_study):
        assert ai_service._picture_study_checkin_note(_config(), subject) == ""


@pytest.mark.parametrize("grade,stage", [
    ("K", GradeStage.foundations), ("4", GradeStage.core_mastery), ("7", GradeStage.independent),
])
def test_the_checkin_note_renders_every_k8_domain_for_every_stage(grade, stage):
    note = ai_service._picture_study_checkin_note(_config(grade=grade, grade_stage=stage), Subject.art_music)
    for domain in DOMAINS:
        assert f"  - {domain} (" in note
    assert "hs_" not in note


def test_the_curation_gate_accepts_every_picture_study_id():
    from services.content_curation import known_skill_ids
    assert set(DOMAINS + UPPER_DOMAINS) <= known_skill_ids()


def test_the_summary_route_and_the_outcomes_report_know_the_area():
    from routers.diagnostic import _SUMMARY_BUILDERS
    from services.outcomes_evidence import CALIBRATION_THRESHOLDS
    assert _SUMMARY_BUILDERS[SUBJECT_AREA] is get_picture_study_summary
    assert CALIBRATION_THRESHOLDS[SUBJECT_AREA] == CALIBRATION_THRESHOLD


# ── The read-back: a second look starts where the first ended ───────────

def test_the_calibration_note_says_nothing_before_it_honestly_can():
    vector = {d: 0.9 for d in DOMAINS}
    assert ai_service._picture_study_calibration_note(
        Subject.art_music, vector, CALIBRATION_THRESHOLD - 1) == ""
    assert ai_service._picture_study_calibration_note(Subject.art_music, None, 99) == ""
    for subject in (Subject.mathematics, Subject.history):
        assert ai_service._picture_study_calibration_note(subject, vector, 10) == ""


def test_the_calibration_note_names_what_to_build_on_not_what_the_child_lacks():
    vector = {d: 0.2 for d in DOMAINS}
    vector["what_the_picture_shows"] = 0.9
    note = ai_service._picture_study_calibration_note(Subject.art_music, vector, 10)
    assert "<picture_study_so_far>" in note
    assert DOMAIN_LABELS["what_the_picture_shows"] in note
    assert DOMAIN_LABELS["artist_and_life"] in note  # the next thing to reach for
    lowered = note.lower()
    for judgment in ("weak", "poor", "struggl", "behind", "cannot", "fail", "bad at"):
        assert judgment not in lowered, judgment
    assert "ever said to them" in lowered


# ── The invocation: the real turn, end to end ────────────────────────────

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


async def _turn(db, config, subject, tool=None, tool_input=None):
    captured = {}
    events = list(_tool_use_events(tool, tool_input)) if tool else []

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
                msg.stop_reason = "tool_use" if tool else "end_turn"
                msg.content = []
                msg.usage = MagicMock(
                    input_tokens=1, output_tokens=1,
                    cache_creation_input_tokens=0, cache_read_input_tokens=0,
                )
                return msg

        yield _S()

    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for _ in ai_service.stream_tutor_response(
            config=config, subject=subject, history=[], child_message="ready", db=db,
        ):
            pass
    return _json.dumps(captured.get("system", []))


@pytest.mark.asyncio
async def test_a_real_kindergarten_turn_carries_the_note_and_records_the_tool_call(db_session):
    config = _config(grade="K", grade_stage=GradeStage.foundations)
    system = await _turn(db_session, config, Subject.art_music, TOOL,
                         {"domain": "what_the_picture_shows", "outcome": "correct"})
    assert "<picture_study_checkin>" in system
    assert "  - what_the_picture_shows (" in system and "hs_visual_analysis" not in system
    row, vector = await _stored(db_session)
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
    assert list(vector) == list(DOMAINS) and vector["what_the_picture_shows"] > 0.5
    ledger = (await db_session.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == SUBJECT_AREA)
    )).scalars().all()
    assert len(ledger) == 1


@pytest.mark.asyncio
async def test_a_real_turn_puts_the_read_back_into_the_prompt(db_session):
    """Asserts the CALL SITE, not the loader: drives the real turn and reads
    the system block the model was handed."""
    for _ in range(CALIBRATION_THRESHOLD):
        await process_evidence(db_session, "Sam", "what_the_picture_shows", "correct")
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    system = await _turn(db_session, _config(), Subject.art_music)
    assert "<picture_study_so_far>" in system, (
        "the turn never loaded the child's picture-study vector, so a second look "
        "starts from the grade")
    assert DOMAIN_LABELS["what_the_picture_shows"] in system
