"""
Grades 9-12 mathematics mastery (owner ruling 2026-11-29).

The math skill map gained a 9-12 band (Geometry, Algebra II, the
precalculus foundations, high-school statistics and probability), and real
9-12 sessions now record math evidence against it. Everything else that is a
K-8 instrument (literacy's K-8 domains, phonics, music, language exposure,
DIBELS, the year plans, and the public demo's diagnostic preview) still
declines for these grades; tests/test_demo_upper_school.py pins those
refusals. Science, Nature Study and reading have their own 9-12 bands
(test_upper_school_science_nature.py, test_upper_school_reading.py).

This file pins three things, each verified by breaking it:

1. The SCOPE of the band, by capability area, so it cannot be thinned out.
2. The STRUCTURE that makes the extension safe for families already using
   Bede: strictly additive ids, no K-8 vector growing high-school rows.
3. The INVOCATION: the band actually reaches the engine from the real call
   sites (grade_to_stage files 9-12 under the 6-8 stage, so a caller that
   reads the band off grade_stage silently measures a 10th grader against
   Algebra I, and every unit test of the engine would still pass).
"""
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core.config import settings
from core.database import Base
from models.schemas import DEMO_UPPER_GRADES, GradeStage, SessionConfig, Subject
from services.diagnostic.mastery import (
    build_summary_view,
    ensure_complete,
    new_vector,
    vector_skill_ids,
)
from services.diagnostic.skill_map import (
    SKILL_MAP,
    UPPER_SCHOOL_GRADES,
    GradeBand,
    all_skill_ids,
    band_for_grade,
    k8_skill_ids,
    skills_in_band,
)
from services.diagnostic.kst import surmise_closure

UPPER = GradeBand.NINE_12


# ── 1. Scope ─────────────────────────────────────────────────────────────

COURSE_CORE = {
    "Geometry (high school)": [
        "hsg.proof_basics", "hsg.triangle_congruence", "hsg.triangle_similarity",
        "hsg.right_triangle_trig", "hsg.circle_angles_arcs", "hsg.circle_equations",
        "hsg.coordinate_proof", "hsg.solid_volume",
    ],
    "Algebra II": [
        "alg2.function_transformations", "alg2.complete_square", "alg2.quadratic_formula",
        "alg2.polynomial_zeros", "alg2.rational_equations", "alg2.radical_equations",
        "alg2.exponential_functions", "alg2.logarithms", "alg2.sequences", "alg2.series",
        "alg2.nonlinear_systems",
    ],
    "Precalculus": [
        "pc.unit_circle", "pc.trig_graphs", "pc.function_composition", "pc.inverse_functions",
    ],
    "Statistics & Probability (high school)": [
        "hsp.normal_distribution", "hsp.sampling_margin_of_error",
        "hsp.conditional_probability",
    ],
}


@pytest.mark.parametrize(
    "domain,skill_id",
    [(domain, skill) for domain, skills in COURSE_CORE.items() for skill in skills],
)
def test_each_course_competency_is_present_in_the_upper_band(domain, skill_id):
    assert skill_id in SKILL_MAP, f"{skill_id} missing — the 9-12 scope has been thinned"
    assert SKILL_MAP[skill_id].band is UPPER
    assert SKILL_MAP[skill_id].domain == domain


def test_the_upper_band_is_a_real_band_not_a_stub():
    assert len(skills_in_band(UPPER)) >= 45


def test_upper_labels_are_short_enough_for_a_parent_summary():
    """A label is a row on the parent's Progress page and travels into the
    educator evidence path's 120-character source name. Labels are frozen
    once stored, so the limit is checked before any is."""
    for skill_id in skills_in_band(UPPER):
        assert len(SKILL_MAP[skill_id].label) <= 60, skill_id


def test_every_upper_skill_is_built_on_the_algebra_one_year_beneath_it():
    """No 9-12 skill floats free of the K-8 map: every one's prerequisite
    closure reaches the 6-8 band, so a struggling 9th grader's gap traces
    back to Algebra I rather than starting from nowhere."""
    for skill_id in skills_in_band(UPPER):
        closure = surmise_closure({skill_id}) - {skill_id}
        assert closure, f"{skill_id} has no prerequisites at all"
        assert any(SKILL_MAP[s].band is GradeBand.SIX_8 for s in closure), (
            f"{skill_id} does not build on any grade 6-8 skill"
        )


def test_no_k8_skill_depends_on_an_upper_skill():
    for skill in SKILL_MAP.values():
        if skill.band is UPPER:
            continue
        assert not any(SKILL_MAP[p].band is UPPER for p in skill.prerequisites), skill.id


def test_upper_ids_use_their_own_namespaces():
    """Strictly additive: a new id can never collide with one already inside
    a stored vector, because the 9-12 band uses namespaces K-8 never used."""
    for skill_id in skills_in_band(UPPER):
        assert skill_id.split(".")[0] in {"hsg", "alg2", "pc", "hsp"}, skill_id
    for skill_id in k8_skill_ids():
        assert skill_id.split(".")[0] not in {"hsg", "alg2", "pc", "hsp"}, skill_id


def test_the_upper_grades_have_one_source():
    """skill_map, models.schemas, the reading/science/nature-study engines
    and the upper curriculum all read core/grades.py rather than keeping
    their own copy of the 9-12 tuple."""
    import core.grades as grades
    from services import upper_curriculum_service
    from services.diagnostic import literacy, nature_study, science

    assert UPPER_SCHOOL_GRADES is grades.UPPER_SCHOOL_GRADES
    assert DEMO_UPPER_GRADES is grades.UPPER_SCHOOL_GRADES
    assert upper_curriculum_service.GRADES is grades.UPPER_SCHOOL_GRADES
    for engine in (literacy, science, nature_study):
        assert engine.is_upper_school_grade is grades.is_upper_school_grade, engine.__name__
    assert grades.is_upper_school_grade(" 10 ") and not grades.is_upper_school_grade("8")


@pytest.mark.parametrize("grade,stage,band", [
    ("K", "K-2", "K-2"), ("4", "3-5", "3-5"), ("8", "6-8", "6-8"),
    ("9", "6-8", "9-12"), ("10", "6-8", "9-12"), (" 11 ", "6-8", "9-12"), ("12", "6-8", "9-12"),
])
def test_band_for_grade(grade, stage, band):
    assert band_for_grade(grade, stage) == band


# ── 2. Structure: K-8 families are untouched ─────────────────────────────

@pytest.mark.parametrize("band", ["K-2", "3-5", "6-8"])
def test_a_k8_vector_never_carries_the_upper_band(band):
    """Above-band skills seed below the 0.40 gap floor, so a K-8 vector that
    carried the 9-12 band would put Algebra II at the top of that child's
    'gaps to focus on' the day the map grew."""
    assert set(new_vector(band)) == set(k8_skill_ids())
    assert set(vector_skill_ids(band)) == set(k8_skill_ids())
    stored = {"oa.multiplication_facts": 0.9}
    assert not set(ensure_complete(stored, band)) & set(skills_in_band(UPPER))
    assert not set(ensure_complete(stored)) & set(skills_in_band(UPPER))


def test_a_k8_summary_shows_no_high_school_rows_or_gaps():
    vector = ensure_complete({"oa.multiplication_facts": 0.9}, "6-8")
    summary = build_summary_view(vector, "Sample", "mathematics", 6, 5, "2026-11-29T00:00:00")
    shown = {s["skill_id"] for d in summary["domains"] for s in d["skills"]}
    shown |= {s["skill_id"] for s in summary["gaps"]}
    assert not shown & set(skills_in_band(UPPER))
    assert "Algebra II" not in {d["domain"] for d in summary["domains"]}


def test_a_9_12_vector_carries_the_whole_map_and_keeps_it_when_rendered():
    vector = new_vector("9-12")
    assert set(vector) == set(all_skill_ids())
    assert all(vector[s] == 0.5 for s in skills_in_band(UPPER))
    assert all(vector[s] == 0.70 for s in k8_skill_ids())
    # The render path has no band; the stored high-school rows survive it.
    rendered = ensure_complete(dict(vector))
    assert set(rendered) == set(all_skill_ids())


def test_a_grade_8_learner_moved_to_9_picks_up_the_band_on_the_next_write():
    eighth = ensure_complete({"ee.systems_of_equations": 0.85}, "6-8")
    ninth = ensure_complete(eighth, "9-12")
    assert set(ninth) == set(all_skill_ids())
    assert ninth["ee.systems_of_equations"] == 0.85


# ── 3. Invocation: the band reaches the engine ───────────────────────────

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
    async with session_factory() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    await engine.dispose()


def _config(grade="10", **overrides):
    defaults = dict(
        student_name="Sample Learner", grade=grade,
        grade_stage=GradeStage.independent, subjects=[Subject.mathematics],
    )
    defaults.update(overrides)
    return SessionConfig(**defaults)


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", DEMO_UPPER_GRADES)
async def test_a_real_upper_session_passes_the_9_12_band_to_the_engine(db_session, monkeypatch, grade):
    from services import ai_service

    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    seen = AsyncMock(return_value={})
    monkeypatch.setattr("services.diagnostic.process_evidence", seen)
    ok = await ai_service._record_skill_evidence(
        db_session, None, _config(grade), Subject.mathematics,
        {"probe_id": "probe.alg2.quadratic_formula", "outcome": "correct"},
    )
    assert ok is True
    assert seen.await_args.args[-1] == "9-12"


@pytest.mark.asyncio
async def test_a_real_upper_session_persists_a_9_12_profile(db_session, monkeypatch):
    """End to end on a real database: the stored vector is a 9-12 vector,
    and the parent summary shows the high-school row that was evidenced."""
    from services import ai_service
    from services.diagnostic import get_mastery_summary

    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    config = _config("11")
    assert await ai_service._record_skill_evidence(
        db_session, None, config, Subject.mathematics,
        {"probe_id": "probe.alg2.logarithms", "outcome": "incorrect"},
    )
    summary = await get_mastery_summary(db_session, config.student_name)
    shown = {s["skill_id"]: s for d in summary["domains"] for s in d["skills"]}
    assert set(shown) == set(all_skill_ids())
    assert shown["alg2.logarithms"]["grade_band"] == "9-12"
    assert shown["alg2.logarithms"]["probability"] < 0.5
    # Grade-8 material sits at the below-band prior, not the 6-8 own-band 0.5.
    assert shown["ee.systems_of_equations"]["probability"] == 0.70


@pytest.mark.asyncio
async def test_the_session_only_posture_also_uses_the_9_12_band(monkeypatch):
    from services import ai_service, diagnostic_session

    monkeypatch.setattr(settings, "retain_mastery_profiles", False)
    seen = AsyncMock()
    monkeypatch.setattr(diagnostic_session, "record", seen)
    assert await ai_service._record_skill_evidence(
        None, None, _config("9"), Subject.mathematics,
        {"probe_id": "probe.hsg.proof_basics", "outcome": "partial"}, session_id="s-1",
    )
    assert seen.await_args.args[1] == "9-12"


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", DEMO_UPPER_GRADES)
async def test_the_upper_math_prompt_lists_only_9_12_probes(grade):
    from services import ai_service

    prompt = await ai_service._build_subject_prompt(_config(grade), Subject.mathematics)
    assert "MATH SKILL DIAGNOSTIC" in prompt
    for skill_id in skills_in_band(UPPER):
        assert f"probe.{skill_id} " in prompt
    for skill_id in k8_skill_ids():
        assert f"probe.{skill_id} " not in prompt
    # Still the upper-school prompt, still no K-8 catalog.
    assert f"INTERACTIVE GRADE {grade} — upper-school" in prompt


@pytest.mark.asyncio
async def test_only_mathematics_gets_a_diagnostic_block_for_upper_grades():
    from services import ai_service

    for subject in (Subject.living_books, Subject.science, Subject.history):
        prompt = await ai_service._build_subject_prompt(_config(subjects=[subject]), subject)
        assert "probe." not in prompt


def test_the_static_guidance_names_math_science_and_nature_study():
    from services import ai_service

    static = ai_service._build_static_prompt(_config())
    # Changed 2026-11-29: Science and Nature Study gained 9-12 domains, so
    # the guidance now names those two beside mathematics; every other
    # instrument still declines (the test below).
    # Changed again 2026-11-29: reading in Language Arts and Living Books has
    # 9-12 domains as well (tests/diagnostic/test_upper_school_reading.py).
    # The K-8 reading domain below is still refused for these grades.
    assert "Mathematics, Science, Nature Study, History, reading (in Language Arts and Living Books), and music knowledge and picture study (in Art & Music) have high-school evidence areas" in static
    assert "Do not call any other diagnostic evidence tool" in static


@pytest.mark.asyncio
async def test_the_other_k8_instruments_still_decline_for_a_real_upper_session(db_session, monkeypatch):
    from services import ai_service

    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    for recorder, subject, payload in (
        (ai_service._record_literacy_evidence, Subject.living_books,
         {"domain": "inference", "outcome": "correct"}),
        (ai_service._record_music_evidence, Subject.art_music,
         {"domain": "form", "outcome": "correct"}),
        (ai_service._record_language_evidence, Subject.latin,
         {"language": "latin", "outcome": "correct"}),
    ):
        assert await recorder(db_session, None, _config(subjects=[subject]), subject, payload) is False


def test_adaptive_instruction_accepts_upper_school_work():
    from datetime import datetime, timezone
    from services.adaptive_learning import WorkObservation, select_instruction

    now = datetime(2026, 11, 29, tzinfo=timezone.utc)
    work = [WorkObservation(
        event_id=1, skill_id="alg2.logarithms", assistance="with_help", completed_at=now,
    )]
    assert select_instruction(work, "9-12", now=now) is not None
    # A 6-8 band never reaches a 9-12 skill.
    assert select_instruction(work, "6-8", now=now) is None


@pytest.mark.asyncio
async def test_a_marked_quiz_counts_against_the_9_12_band(monkeypatch):
    from services.practice import evidence

    assert await _quiz_band(monkeypatch, evidence, "10") == "9-12"
    assert await _quiz_band(monkeypatch, evidence, "7") == "6-8"


async def _quiz_band(monkeypatch, evidence, grade):
    from types import SimpleNamespace

    class _Result:
        def scalar_one_or_none(self):
            return SimpleNamespace(config_enc=b"x")

    class _Db:
        async def execute(self, *_a, **_k):
            return _Result()

    stage = "6-8" if grade in ("6", "7", "8", "9", "10", "11", "12") else "3-5"
    monkeypatch.setattr(
        "core.encryption.decrypt_json",
        lambda *_a, **_k: {"student_name": "Sample", "grade": grade, "grade_stage": stage},
    )
    monkeypatch.setattr("core.student_keys.get_existing", AsyncMock(return_value=b"k"))
    stage_value, band, read_grade = await evidence._grade_stage(_Db(), "Sample")
    assert read_grade == grade
    assert stage_value == stage
    return band


@pytest.mark.asyncio
async def test_count_quiz_hands_the_9_12_band_to_the_engine(monkeypatch):
    """The caller, not just _grade_stage: count_quiz must pass the math band
    (not the 6-8 stage) to process_evidence for a 9-12 learner."""
    from services.practice import evidence

    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    monkeypatch.setattr(evidence, "_grade_stage", AsyncMock(return_value=("6-8", "9-12", "10")))
    monkeypatch.setattr(evidence, "evidence_from", lambda *_a: [
        evidence.QuizEvidence("mathematics", "alg2.quadratic_formula", "incorrect"),
        # The K-8 reading engine must not take a 9-12 learner's quiz.
        evidence.QuizEvidence("literacy", "inference", "incorrect"),
    ])
    seen = AsyncMock(return_value={})
    monkeypatch.setattr("services.diagnostic.process_evidence", seen)
    literacy_seen = AsyncMock()
    monkeypatch.setattr("services.diagnostic.literacy.process_evidence", literacy_seen)

    class _Db:
        async def get(self, *_a):
            return None

        def add(self, _row):
            pass

        async def commit(self):
            pass

        async def rollback(self):
            pass

    assert await evidence.count_quiz(_Db(), "Sample", 1, object()) == 1
    assert seen.await_args.args[-1] == "9-12"
    literacy_seen.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_demo_preview_still_declines_valid_upper_math_evidence(monkeypatch):
    """The public demo stays K-8 (an owner decision, not built here). A
    VALID probe is used so the refusal is the grade gate, not validation."""
    from services import ai_service

    demo = AsyncMock()
    monkeypatch.setattr("services.diagnostic_demo.record_skill_evidence_demo", demo)
    assert await ai_service._record_skill_evidence(
        None, "DEMO1234", _config("10"), Subject.mathematics,
        {"probe_id": "probe.alg2.quadratic_formula", "outcome": "correct"},
    ) is False
    demo.assert_not_awaited()
    assert await ai_service._diagnostic_context(_config("10"), Subject.mathematics, "DEMO1234") == ""
