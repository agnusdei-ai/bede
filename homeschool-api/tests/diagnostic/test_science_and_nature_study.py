"""
Science and Nature Study mastery engines — services/diagnostic/science.py
and services/diagnostic/nature_study.py.

Modelled on tests/diagnostic/test_music.py and parametrized over both
engines, since every property below must hold for each. The refusals come
first because they are the part that matters most and the part most easily
eroded: a "how curious were they" or "how lovely was the drawing" field
looks like richer data and reads, in a diff, exactly like the fields beside
it. So the guards are written to fail a build rather than rely on a
reviewer noticing.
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
from services.diagnostic import nature_study, science


class _Engine:
    def __init__(self, module, subject, tool, note, recorder, summary, tag):
        self.m = module
        self.subject = subject
        self.tool = tool
        self.note = note
        self.recorder = recorder
        self.summary = summary
        self.tag = tag

    def __repr__(self):
        return self.m.SUBJECT_AREA


ENGINES = [
    _Engine(science, Subject.science, "record_science_evidence",
            lambda c, s: ai_service._science_checkin_note(c, s),
            lambda *a: ai_service._record_science_evidence(*a),
            science.get_science_summary, "<science_checkin>"),
    _Engine(nature_study, Subject.nature_study, "record_nature_study_evidence",
            lambda c, s: ai_service._nature_study_checkin_note(c, s),
            lambda *a: ai_service._record_nature_study_evidence(*a),
            nature_study.get_nature_study_summary, "<nature_study_checkin>"),
]

engines = pytest.mark.parametrize("e", ENGINES, ids=repr)


def _config(**kw) -> SessionConfig:
    base = dict(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery)
    base.update(kw)
    return SessionConfig(**base)


def _tool(e):
    return next(t for t in ai_service.TUTOR_TOOLS if t["name"] == e.tool)


# ── The refusals ─────────────────────────────────────────────────────────

@engines
def test_no_domain_measures_wonder_delight_drawing_or_faith(e):
    for domain in e.m.DOMAINS:
        for forbidden in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in domain.lower(), (
                f"domain {domain!r} contains {forbidden!r}: this engine records what a child "
                "knows and can do, never their wonder, delight, drawing or faith"
            )


@engines
def test_the_forbidden_list_covers_the_words_someone_would_reach_for(e):
    """A guard with a narrow vocabulary passes while the thing it forbids
    walks in under a synonym."""
    for word in (
        "wonder", "sense_of_wonder", "awe", "delight", "enjoyment", "love_of_nature",
        "love_of_science", "curiosity", "curious", "interest_level", "passion",
        "enthusiasm", "preference", "favorite_animal", "favourite", "feelings",
        "emotional_response", "engagement", "attitude", "motivation", "beauty",
        "beautiful_drawing", "pretty", "artistic_quality", "talent", "gifted",
        "neatness", "drawing_quality", "sketch_skill", "faith", "spiritual_growth",
        "devotion", "creation_reverence", "creator", "god_awareness", "prayer",
        "worship", "reverence",
    ):
        assert any(f in word for f in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS), word


@engines
def test_the_tools_description_forbids_recording_wonder_drawing_and_faith(e):
    """The model reads the tool description, not the module docstring."""
    described = _tool(e)["description"].lower()
    assert "never record" in described
    for expected in ("wonder", "curiosity", "delight", "draw", "faith", "never after inventing"):
        assert expected in described, f"the tool description does not rule out {expected!r}"


@engines
def test_the_tool_offers_no_field_to_put_any_of_that_in(e):
    for field in _tool(e)["input_schema"]["properties"]:
        for forbidden in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in field.lower(), f"{field!r} is a forbidden field"


@engines
def test_the_checkin_note_keeps_the_warmth_and_drops_only_the_bookkeeping(e):
    lowered = e.note(_config(), e.subject).lower()
    assert "never record anything about the child's wonder" in lowered
    assert "faith" in lowered
    assert "wonder and delight with them" in lowered


@engines
def test_the_checkin_note_never_invents_an_experiment_and_defers_to_safety(e):
    """Evidence comes from ordinary conversation; the note can never become
    a reason to suggest a hands-on activity the physical-safety rules would
    not already allow, and it names no hazard itself."""
    lowered = e.note(_config(), e.subject).lower()
    assert "do not invent an experiment" in lowered
    assert "physical-safety rules" in lowered
    for hazard in ("fire", "flame", "match", "knife", "climb", "ladder", "boil",
                   "electric", "taste", "throw", "pond", "stream", "river"):
        assert hazard not in lowered, hazard


@engines
def test_the_summary_payload_carries_no_forbidden_word(e):
    """A consuming model can reintroduce a judgment the data does not carry
    just by summarizing it, so the payload itself must be clean."""
    view = e.m.build_summary_view(e.m.new_vector(), "Sam", 9, "2026-01-01T00:00:00")
    blob = _json.dumps(view).lower()
    for forbidden in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert forbidden not in blob, forbidden


def test_nature_records_the_record_never_the_drawing():
    hint = nature_study.DOMAIN_CHECKIN_HINTS["recording_observations"].lower()
    assert "never about how good a drawing looks" in hint


# ── Pure in-memory unit tests ────────────────────────────────────────────

@engines
def test_new_vector_is_flat_and_every_domain_is_described(e):
    vector = e.m.new_vector()
    assert set(vector) == set(e.m.DOMAINS) and all(p == 0.5 for p in vector.values())
    for domain in e.m.DOMAINS:
        assert e.m.DOMAIN_LABELS.get(domain) and e.m.DOMAIN_CHECKIN_HINTS.get(domain)


@engines
def test_apply_evidence_moves_one_domain_in_the_right_direction(e):
    d = e.m.DOMAINS[1]
    up, updates = e.m.apply_evidence(e.m.new_vector(), d, "correct")
    assert up[d] > 0.5 and len(updates) == 1
    assert all(up[x] == 0.5 for x in e.m.DOMAINS if x != d)
    down, _ = e.m.apply_evidence(e.m.new_vector(), d, "incorrect")
    assert down[d] < 0.5


@engines
@pytest.mark.parametrize("domain,outcome", [
    ("sense_of_wonder", "correct"), ("observing_closely", "loved_it"), ("nope", "correct"),
])
def test_apply_evidence_is_a_no_op_for_anything_unrecognized(e, domain, outcome):
    vector = e.m.new_vector()
    updated, updates = e.m.apply_evidence(vector, domain, outcome)
    assert updates == [] and updated == vector


@engines
def test_summary_view_shape_and_calibration(e):
    view = e.m.build_summary_view(e.m.new_vector(), "Sam", 1, "2026-01-01T00:00:00")
    assert view["subject_area"] == e.m.SUBJECT_AREA
    assert view["calibration"] is True
    assert len(view["domains"]) == len(e.m.DOMAINS)
    assert {"student_name", "evidence_count", "gaps", "next_steps", "updated_at"} <= set(view)
    settled = e.m.build_summary_view(e.m.new_vector(), "Sam", e.m.CALIBRATION_THRESHOLD, "x")
    assert settled["calibration"] is False


def test_nature_next_steps_walk_the_developmental_order():
    """Looking precedes naming precedes recording; a child still learning
    to look is not pointed at habitats however low that number is."""
    vector = {d: 0.5 for d in nature_study.DOMAINS}
    vector[nature_study.DOMAINS[-1]] = 0.01
    view = nature_study.build_summary_view(vector, "Sam", 10, "x")
    assert [s["skill_id"] for s in view["next_steps"]] == [
        f"nature_study.{d}" for d in nature_study.DOMAINS[:3]
    ]


def test_science_next_steps_take_the_first_practice_then_the_weakest_content():
    """The practices have an order; the content strands do not. So the
    first unsecured practice comes first, then content by probability."""
    vector = {d: 0.5 for d in science.DOMAINS}
    vector["explaining_with_evidence"] = 0.01  # a LATER practice, very low
    vector["physical_science"] = 0.1
    vector["earth_and_space"] = 0.3
    view = science.build_summary_view(vector, "Sam", 10, "x")
    assert [s["skill_id"] for s in view["next_steps"]] == [
        "science.observation_and_questions",  # first practice, not the lowest one
        "science.physical_science",
        "science.earth_and_space",
    ]


def test_science_practices_are_ordered_measure_before_fair_test():
    p = science.PRACTICE_DOMAINS
    assert p.index("observation_and_questions") < p.index("measurement_and_data") < p.index("fair_tests") < p.index("explaining_with_evidence")
    assert set(science.DOMAINS) == set(science.PRACTICE_DOMAINS) | set(science.CONTENT_DOMAINS)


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


@engines
@pytest.mark.asyncio
async def test_process_evidence_persists_under_its_own_subject_area(e, db_session):
    d = e.m.DOMAINS[0]
    vector = await e.m.process_evidence(db_session, "Sam", d, "correct")
    assert vector is not None and vector[d] > 0.5
    row = (await db_session.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == e.m.SUBJECT_AREA)
    )).scalar_one()
    assert row.evidence_count == 1
    stored = decrypt_json(
        row.profile_enc,
        student_aad("mastery_profiles", "profile_enc", "Sam", e.m.SUBJECT_AREA),
        await student_keys.get_existing(db_session, "Sam"),
    )
    assert stored[d] > 0.5


@pytest.mark.asyncio
async def test_the_two_engines_never_share_a_profile(db_session):
    await science.process_evidence(db_session, "Sam", "life_science", "correct")
    await nature_study.process_evidence(db_session, "Sam", "naming_living_things", "correct")
    rows = (await db_session.execute(select(MasteryProfile))).scalars().all()
    assert {r.subject_area for r in rows} == {"science", "nature_study"}
    assert all(r.evidence_count == 1 for r in rows)


@engines
@pytest.mark.asyncio
async def test_summary_is_none_until_there_is_real_evidence(e, db_session):
    assert await e.summary(db_session, "Sam") is None
    await e.m.process_evidence(db_session, "Sam", e.m.DOMAINS[0], "partial")
    assert (await e.summary(db_session, "Sam"))["subject_area"] == e.m.SUBJECT_AREA


@engines
@pytest.mark.asyncio
async def test_the_router_serves_this_area(e, db_session):
    from routers.diagnostic import _SUMMARY_BUILDERS
    assert _SUMMARY_BUILDERS[e.m.SUBJECT_AREA] is e.summary


# ── Wiring ───────────────────────────────────────────────────────────────

@engines
@pytest.mark.asyncio
async def test_a_lesson_writes_both_the_profile_and_the_work_ledger(e, db_session):
    assert await e.recorder(db_session, None, _config(), e.subject,
                            {"domain": e.m.DOMAINS[0], "outcome": "correct"}) is True
    assert (await db_session.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == e.m.SUBJECT_AREA)
    )).scalar_one_or_none() is not None
    ledger = (await db_session.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == e.m.SUBJECT_AREA)
    )).scalars().all()
    assert len(ledger) == 1


@engines
@pytest.mark.asyncio
async def test_the_recorder_is_gated_to_its_own_subject(e, db_session):
    others = [s for s in (Subject.mathematics, Subject.science, Subject.nature_study, Subject.art_music)
              if s != e.subject]
    for subject in others:
        assert await e.recorder(db_session, None, _config(), subject,
                                {"domain": e.m.DOMAINS[0], "outcome": "correct"}) is False
    assert (await db_session.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == e.m.SUBJECT_AREA)
    )).scalar_one_or_none() is None


@engines
@pytest.mark.asyncio
async def test_a_demo_session_reaches_the_ledger_and_never_the_mastery_profile(e, monkeypatch):
    recorded = []

    async def _fake(code, area, skill, outcome, ev=None, input_mode=None):
        recorded.append((code, area, skill, outcome))

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fake)
    monkeypatch.setattr(e.m, "process_evidence", lambda *a: pytest.fail("demo reached mastery"))
    assert await e.recorder(None, "ABC123", _config(), e.subject,
                            {"domain": e.m.DOMAINS[1], "outcome": "partial"}) is True
    assert recorded == [("ABC123", e.m.SUBJECT_AREA, e.m.DOMAINS[1], "partial")]


@engines
def test_the_work_ledger_labels_domains_in_plain_words(e):
    for domain in e.m.DOMAINS:
        label = ai_service._work_label(e.m.SUBJECT_AREA, domain)
        assert label == e.m.DOMAIN_LABELS[domain] and label != domain


@engines
def test_the_tool_is_registered_silent_and_its_enum_is_the_engines(e):
    from services import tool_registry
    assert e.tool in tool_registry.SILENT_TOOLS
    assert tool_registry.is_dispatchable_by_tutor(e.tool)
    # Changed 2026-11-29: the enum also carries the grades 9-12 domains
    # (ALL_DOMAINS = DOMAINS + UPPER_DOMAINS); each grade accepts only its
    # own at the recorder (tests/diagnostic/test_upper_school_science_nature.py).
    assert _tool(e)["input_schema"]["properties"]["domain"]["enum"] == list(e.m.ALL_DOMAINS)
    assert list(e.m.ALL_DOMAINS)[:len(e.m.DOMAINS)] == list(e.m.DOMAINS)


@engines
def test_the_checkin_note_renders_only_for_its_subject_and_every_stage(e):
    for stage in GradeStage:
        note = e.note(_config(grade_stage=stage), e.subject)
        assert e.tag in note
        for domain in e.m.DOMAINS:
            assert domain in note
    for subject in (Subject.mathematics, Subject.history, Subject.art_music):
        assert e.note(_config(), subject) == ""


@engines
def test_the_curation_gate_accepts_these_skill_ids(e):
    from services.content_curation import known_skill_ids
    assert set(e.m.DOMAINS) <= known_skill_ids()


# ── The invocation: the real turn, end to end ────────────────────────────

def _tool_use_events(block_id, tool_name, tool_input):
    yield RawContentBlockStartEvent.model_validate({
        "type": "content_block_start", "index": 0,
        "content_block": {"type": "tool_use", "id": block_id, "name": tool_name, "input": {}},
    })
    yield RawContentBlockDeltaEvent.model_validate({
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "input_json_delta", "partial_json": _json.dumps(tool_input)},
    })
    yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": 0})


@engines
@pytest.mark.asyncio
async def test_the_real_turn_carries_the_note_and_dispatches_the_tool(e, db_session):
    """Asserts the CALL SITES rather than the callees: the subject prompt
    the model is actually handed carries the check-in note, and a tool call
    the model emits reaches the engine through the real dispatch loop and
    lands in the database. Every test above keeps passing if either wiring
    is deleted from stream_tutor_response; this one does not."""
    captured = {}
    events = list(_tool_use_events("t0", e.tool, {"domain": e.m.DOMAINS[0], "outcome": "correct"}))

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
            config=_config(), subject=e.subject, history=[],
            child_message="ready", db=db_session,
        ):
            pass

    assert e.tag in _json.dumps(captured.get("system", []))
    row = (await db_session.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == e.m.SUBJECT_AREA)
    )).scalar_one_or_none()
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
