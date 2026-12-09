"""
Logic mastery engine (services/diagnostic/logic.py) and Bede's silent
check-in (`record_logic_evidence`).

The refusals come first because they are the part that matters most and is
most easily eroded: "did the student agree", "were they convinced", "how
charitable were they" each look like richer data and read, in a diff,
exactly like the fields beside them. So the guards fail a build rather than
rely on a reviewer.
"""
import json as _json
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog
from core.encryption import decrypt_json, student_aad
from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service, logic_catalog
from services.diagnostic import logic
from tests.diagnostic.test_science_and_nature_study import _tool_use_events


@pytest.fixture(autouse=True)
def _check_ins_on(monkeypatch):
    """The model-judged check-in ships off (NEW_EVIDENCE_ENGINES_ENABLED,
    release decision 2026-12-08). Every test here exercises it switched on;
    the off state has its own tests at the end of this file."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)


def _config(grade="4", stage=GradeStage.core_mastery, **kw) -> SessionConfig:
    base = dict(student_name="Sam", grade=grade, grade_stage=stage,
                subjects=[Subject.morning_time, Subject.logic])
    base.update(kw)
    return SessionConfig(**base)


def _tool():
    return next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "record_logic_evidence")


# ── The refusals ─────────────────────────────────────────────────────────

def test_no_domain_scores_belief_agreement_faith_or_character():
    for domain in logic.ALL_DOMAINS:
        for forbidden in logic.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in domain, f"{domain!r} contains {forbidden!r}"


def test_the_forbidden_list_covers_the_words_someone_would_reach_for():
    """A narrow list passes while the thing it forbids walks in under a
    synonym, so it is checked against the names someone would actually give
    such a domain."""
    reach_for = (
        "agreement", "agrees_with_conclusion", "convinced", "persuaded", "belief", "believes",
        "accepts_argument", "faith_engagement", "spiritual_growth", "piety", "devotion",
        "charity", "charitable", "kindness", "humility", "virtue", "character", "moral_reasoning",
        "political_view", "respect_for_parents", "obedience", "enjoyment", "loves_logic", "religious",
    )
    for word in reach_for:
        assert any(f in word for f in logic.FORBIDDEN_DOMAIN_SUBSTRINGS), word


def test_the_tool_description_forbids_recording_agreement_faith_and_character():
    text = _tool()["description"]
    for phrase in ("agrees with any conclusion", "convinced", "faith", "charitable"):
        assert phrase in text


def test_the_tool_offers_no_field_to_put_any_of_that_in():
    props = _tool()["input_schema"]["properties"]
    for name in props:
        for forbidden in logic.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in name, name
    for value in props["domain"]["enum"]:
        for forbidden in logic.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in value, value


def test_the_checkin_note_refuses_agreement_faith_and_character_and_never_invents():
    for grade, stage in (("4", GradeStage.core_mastery), ("7", GradeStage.independent),
                         ("11", GradeStage.independent)):
        note = ai_service._logic_checkin_note(_config(grade, stage), Subject.logic)
        assert "<logic_checkin>" in note
        assert "Never record whether the student agrees with any conclusion" in note
        assert "faith or beliefs" in note and "charitable" in note
        assert "Do NOT invent" in note


def test_the_summary_payload_carries_no_forbidden_word():
    for grade in ("4", "7"):
        view = logic.build_summary_view(logic.new_vector(grade), "Sam", 2, "2026-12-08T00:00:00")
        keys_and_labels = _json.dumps(view).lower()
        for forbidden in logic.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in keys_and_labels, forbidden


# ── The engine ───────────────────────────────────────────────────────────

def test_the_domains_are_the_catalogs_own_content():
    # Every 3-5 move belongs to exactly one informal domain, and every
    # informal domain is drawn from a move the catalog teaches.
    moves = {m["move_id"] for m in logic_catalog._MOVES}
    assert set(logic.MOVE_DOMAIN) == moves
    assert set(logic.MOVE_DOMAIN.values()) == set(logic.INFORMAL_DOMAINS)
    # The formal domains are the catalog's syllogisms, fallacies and Summa.
    assert logic_catalog._SYLLOGISMS and logic_catalog._FALLACIES and logic_catalog._SUMMA_ARTICLES
    assert set(logic.FORMAL_DOMAINS) == {
        "categorical_syllogisms", "conditional_arguments", "validity_and_truth",
        "informal_fallacies", "disputed_question_form",
    }
    for domain in logic.ALL_DOMAINS:
        assert logic.DOMAIN_LABELS[domain] and logic.DOMAIN_CHECKIN_HINTS[domain]


@pytest.mark.parametrize("grade,band", [
    ("K", ()), ("1", ()), ("2", ()), ("", ()), ("Pre-K", ()),
    ("3", logic.INFORMAL_DOMAINS), ("5", logic.INFORMAL_DOMAINS),
    ("6", logic.FORMAL_DOMAINS), ("8", logic.FORMAL_DOMAINS), ("12", logic.FORMAL_DOMAINS),
])
def test_the_band_is_read_from_the_grade_and_k2_has_none(grade, band):
    assert logic.recordable_domains(grade) == band
    assert set(logic.new_vector(grade)) == set(band)


def test_next_steps_walk_the_taught_order_not_the_lowest_number():
    vector = logic.new_vector("4")
    vector["the_other_side"] = 0.05           # lowest, but last in order
    vector["reasons_and_claims"] = 0.95       # secure
    view = logic.build_summary_view(vector, "Sam", 5, "x")
    assert [s["skill_id"] for s in view["next_steps"]] == [
        "logic.generalizations", "logic.cause_and_sequence", "logic.contradiction",
    ]
    assert logic.focus_domain("4", vector) == "generalizations"
    assert logic.focus_domain("4") == "reasons_and_claims"
    assert logic.focus_domain("7") == "categorical_syllogisms"
    assert logic.focus_domain("2") is None


def test_a_formal_vector_shows_the_formal_band_only():
    vector = {**logic.new_vector("5"), **logic.new_vector("6")}
    view = logic.build_summary_view(vector, "Sam", 1, "x")
    assert {d["skills"][0]["skill_id"] for d in view["domains"]} == {
        f"logic.{d}" for d in logic.FORMAL_DOMAINS}


@pytest.mark.parametrize("domain,outcome", [("nope", "correct"), ("contradiction", "maybe")])
def test_apply_evidence_is_a_no_op_for_anything_unrecognized(domain, outcome):
    vector = logic.new_vector("4")
    after, updates = logic.apply_evidence(vector, domain, outcome)
    assert after == vector and updates == []


# ── DB-backed ────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    await engine.dispose()


async def _row(db):
    return (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == "logic")
    )).scalar_one_or_none()


@pytest.mark.asyncio
async def test_process_evidence_persists_under_its_own_area_and_refuses_another_band(db_session):
    assert await logic.process_evidence(db_session, "Sam", "categorical_syllogisms", "correct", "4") is None
    assert await logic.process_evidence(db_session, "Sam", "contradiction", "correct", "2") is None
    assert await _row(db_session) is None
    vector = await logic.process_evidence(db_session, "Sam", "contradiction", "correct", "4")
    assert vector["contradiction"] > 0.5 and "categorical_syllogisms" not in vector
    row = await _row(db_session)
    stored = decrypt_json(row.profile_enc, student_aad("mastery_profiles", "profile_enc", "Sam", "logic"),
                          await student_keys.get_existing(db_session, "Sam"))
    assert stored == vector and row.evidence_count == 1
    # Promoted to grade 6: the formal band is added and every 3-5 value kept.
    vector = await logic.process_evidence(db_session, "Sam", "informal_fallacies", "partial", "6")
    assert vector["contradiction"] == stored["contradiction"]
    assert set(logic.FORMAL_DOMAINS) <= set(vector)


@pytest.mark.asyncio
async def test_the_router_serves_this_area_and_the_summary_is_none_until_evidence(db_session):
    from routers.diagnostic import _SUMMARY_BUILDERS
    assert _SUMMARY_BUILDERS["logic"] is logic.get_logic_summary
    assert await logic.get_logic_summary(db_session, "Sam") is None
    await logic.process_evidence(db_session, "Sam", "generalizations", "correct", "3")
    summary = await logic.get_logic_summary(db_session, "Sam")
    assert summary["subject_area"] == "logic" and summary["practice_answers"] == 0


# ── The recorder ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_lesson_writes_both_the_profile_and_the_work_ledger(db_session):
    assert await ai_service._record_logic_evidence(
        db_session, None, _config(), Subject.logic, {"domain": "contradiction", "outcome": "correct"}) is True
    assert await _row(db_session) is not None
    ledger = (await db_session.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == "logic"))).scalars().all()
    assert len(ledger) == 1 and ledger[0].skill_id == "contradiction"


@pytest.mark.asyncio
async def test_the_recorder_refuses_other_subjects_another_band_and_k2(db_session):
    for subject in (Subject.mathematics, Subject.language_arts, Subject.scripture):
        assert await ai_service._record_logic_evidence(
            db_session, None, _config(), subject, {"domain": "contradiction", "outcome": "correct"}) is False
    # A 3-5 student is never given a formal domain, and a 6-12 student never an informal one.
    assert await ai_service._record_logic_evidence(
        db_session, None, _config(), Subject.logic, {"domain": "informal_fallacies", "outcome": "correct"}) is False
    assert await ai_service._record_logic_evidence(
        db_session, None, _config("7", GradeStage.independent), Subject.logic,
        {"domain": "contradiction", "outcome": "correct"}) is False
    # K-2: SessionConfig drops Logic, and the recorder refuses on its own as well.
    k2 = SessionConfig(student_name="Sam", grade="2", grade_stage=GradeStage.foundations,
                       subjects=[Subject.logic, Subject.mathematics])
    assert Subject.logic not in k2.subjects
    assert await ai_service._record_logic_evidence(
        db_session, None, k2, Subject.logic, {"domain": "contradiction", "outcome": "correct"}) is False
    assert await _row(db_session) is None
    assert (await db_session.execute(select(SkillActivityLog))).scalars().all() == []


@pytest.mark.asyncio
async def test_a_demo_session_reaches_the_ledger_and_never_the_mastery_profile(monkeypatch):
    recorded = []

    async def _fake(code, area, skill, outcome, ev=None):
        recorded.append((code, area, skill, outcome))

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fake)
    monkeypatch.setattr(logic, "process_evidence", lambda *a, **k: pytest.fail("demo reached mastery"))
    assert await ai_service._record_logic_evidence(
        None, "ABC123", _config(), Subject.logic, {"domain": "generalizations", "outcome": "partial"}) is True
    assert recorded == [("ABC123", "logic", "generalizations", "partial")]


def test_the_work_ledger_labels_domains_in_plain_words():
    for domain in logic.ALL_DOMAINS:
        assert ai_service._work_label("logic", domain) == logic.DOMAIN_LABELS[domain] != domain


def test_the_tool_is_registered_silent_and_its_enum_is_the_engines():
    from services import tool_registry
    assert "record_logic_evidence" in tool_registry.SILENT_TOOLS
    assert tool_registry.is_dispatchable_by_tutor("record_logic_evidence")
    assert _tool()["input_schema"]["properties"]["domain"]["enum"] == list(logic.ALL_DOMAINS)


def test_the_checkin_note_lists_only_the_grades_band_and_only_in_logic():
    informal = ai_service._logic_checkin_note(_config(), Subject.logic)
    formal = ai_service._logic_checkin_note(_config("9", GradeStage.independent), Subject.logic)
    for d in logic.INFORMAL_DOMAINS:
        assert d in informal and f"  - {d} " not in formal
    for d in logic.FORMAL_DOMAINS:
        assert d in formal and f"  - {d} " not in informal
    for subject in (Subject.mathematics, Subject.science, Subject.art_music):
        assert ai_service._logic_checkin_note(_config(), subject) == ""
    k2 = SessionConfig(student_name="Sam", grade="1", grade_stage=GradeStage.foundations)
    assert ai_service._logic_checkin_note(k2, Subject.logic) == ""


def test_the_curation_gate_accepts_these_skill_ids():
    from services.content_curation import known_skill_ids
    assert set(logic.ALL_DOMAINS) <= known_skill_ids()


# ── The invocation: the real turn, end to end ────────────────────────────

async def _turn(db, config, tool_input):
    captured = {}
    events = list(_tool_use_events("t0", "record_logic_evidence", tool_input))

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
                msg.usage = MagicMock(input_tokens=1, output_tokens=1,
                                      cache_creation_input_tokens=0, cache_read_input_tokens=0)
                return msg

        yield _S()

    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for _ in ai_service.stream_tutor_response(
            config=config, subject=Subject.logic, history=[], child_message="ready", db=db,
        ):
            pass
    return _json.dumps(captured.get("system", []))


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", ["7", "11"])
async def test_the_real_turn_carries_the_note_and_dispatches_the_tool(db_session, grade):
    """Asserts the CALL SITES: the subject prompt the model is actually
    handed carries the check-in note, and a tool call the model emits reaches
    the engine through the real dispatch loop and lands in the database.
    Every test above keeps passing if either wiring is deleted from
    stream_tutor_response; this one does not. Grade 11 runs through the
    separate grades 9-12 prompt path."""
    system = await _turn(db_session, _config(grade, GradeStage.independent),
                         {"domain": "validity_and_truth", "outcome": "correct"})
    assert "<logic_checkin>" in system
    row = await _row(db_session)
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"


@pytest.mark.asyncio
async def test_a_real_turn_never_records_a_domain_outside_the_grades_band(db_session):
    await _turn(db_session, _config("4"), {"domain": "informal_fallacies", "outcome": "correct"})
    assert await _row(db_session) is None
    assert (await db_session.execute(select(SkillActivityLog))).scalars().all() == []


# ── The release flag: the model-judged check-in ships off ────────────────

def test_the_flag_ships_off_and_compose_and_both_env_examples_carry_it():
    from pathlib import Path
    from core.config import Settings
    assert Settings.model_fields["new_evidence_engines_enabled"].default is False
    repo = Path(__file__).resolve().parents[3]
    assert "NEW_EVIDENCE_ENGINES_ENABLED=${NEW_EVIDENCE_ENGINES_ENABLED:-false}" in (
        repo / "docker-compose.yml").read_text()
    for env in (repo / ".env.example", repo / "homeschool-api" / ".env.example"):
        assert "NEW_EVIDENCE_ENGINES_ENABLED=false" in env.read_text(), env


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", ["7", "11"])
async def test_with_the_flag_off_no_note_reaches_the_prompt_and_the_tool_records_nothing(
        db_session, monkeypatch, grade):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    config = _config(grade, GradeStage.independent)
    assert ai_service._logic_checkin_note(config, Subject.logic) == ""
    system = await _turn(db_session, config, {"domain": "validity_and_truth", "outcome": "correct"})
    assert "<logic_checkin>" not in system
    assert await _row(db_session) is None
    assert (await db_session.execute(select(SkillActivityLog))).scalars().all() == []
    assert await ai_service._record_logic_evidence(
        None, "ABC123", config, Subject.logic, {"domain": "validity_and_truth", "outcome": "correct"}) is False
