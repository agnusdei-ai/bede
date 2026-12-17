"""
Grades 9-12 Science and Nature Study mastery (services/diagnostic/science.py,
services/diagnostic/nature_study.py, data/curriculum/upper-observational-scope.json).

The property that matters most is that Bede never records untaught
material, so the first block holds the scope file to the reviewed,
hash-pinned courses themselves: every cited week exists in that grade's
course, its own teaching text names the domain, every Science course week
is accounted for, and no domain exists that no course teaches. The rest
pins the band split (a K-8 vector never carries a high-school domain), the
real record path, the prompt, the grade focus lines and the demo.
"""
import json as _json
import re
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
from models.schemas import DEMO_UPPER_GRADES, GradeStage, SessionConfig, Subject
from services import ai_service, catalog_service, upper_curriculum_service
from services.demo_upper_school import GRADE_FOCI
from services.diagnostic import nature_study, science

UPPER = ("9", "10", "11", "12")
SCOPE = _json.loads(catalog_service.UPPER_SCHOOL_SCOPE_FILE.read_text())
ENGINES = {"science": science, "nature_study": nature_study}


def _config(grade="10", **kw) -> SessionConfig:
    base = dict(student_name="Wren", grade=grade, grade_stage=GradeStage.independent)
    base.update(kw)
    return SessionConfig(**base)


def _teaching_text(lesson: dict) -> str:
    """The week's title and its explicit-teaching step, without the
    boilerplate entry-check line every lesson carries."""
    text = "\n".join(
        line for line in lesson["steps"][0]["instruction"].split("\n")
        if not line.startswith("Entry check:")
    )
    return f"{lesson['title']} {text}".lower()


def _lesson(grade: str, strand: str, week: int) -> dict:
    # load() verifies the manifest and every lesson file against their
    # pinned SHA-256, so these are the reviewed courses and nothing else.
    return upper_curriculum_service.lesson(f"g{grade}-year-{strand}-w{week:02d}")


# ── The scope file against the pinned courses ────────────────────────────

def test_the_scope_names_the_installed_release():
    assert SCOPE["release_id"] == upper_curriculum_service.RELEASE_ID


@pytest.mark.parametrize("area", ENGINES)
def test_every_cited_week_exists_and_teaches_its_domain(area):
    section = SCOPE[area]["domains"]
    checked = 0
    for domain, spec in section.items():
        assert spec["evidence_terms"], domain
        for grade, strands in spec["weeks"].items():
            assert grade in UPPER
            for strand, weeks in strands.items():
                assert strand in upper_curriculum_service.STRAND_SUBJECT
                for week in weeks:
                    lesson = _lesson(grade, strand, week)
                    assert lesson["grade"] == int(grade) and lesson["week"] == week
                    text = _teaching_text(lesson)
                    assert any(t in text for t in spec["evidence_terms"]), (
                        f"{area} {domain}: grade {grade} {strand} week {week} "
                        f"({lesson['title']}) does not teach it"
                    )
                    checked += 1
    assert checked > 20


def test_nature_study_draws_only_on_the_nature_study_course_and_the_science_course():
    """The release files its practical arts strand under Nature Study; the
    science courses carry the field weeks. Nothing else is cited."""
    assert upper_curriculum_service.STRAND_SUBJECT["practical_arts"] == "nature_study"
    for spec in SCOPE["nature_study"]["domains"].values():
        for strands in spec["weeks"].values():
            assert set(strands) <= {"practical_arts", "science"}
    for spec in SCOPE["science"]["domains"].values():
        for strands in spec["weeks"].values():
            assert set(strands) == {"science"}


@pytest.mark.parametrize("grade", UPPER)
def test_every_science_course_week_is_accounted_for(grade):
    """Nothing a course teaches is left unmapped: every week is cited by a
    domain or is one of the course's own review or synthesis weeks."""
    review = SCOPE["science"]["review_weeks"][grade]
    for week in review:
        assert re.search(r"synthesis|review|assessment|demonstration|concept mapping",
                         _lesson(grade, "science", week)["title"], re.I), week
    cited = set(review)
    for spec in SCOPE["science"]["domains"].values():
        cited |= set(spec["weeks"].get(grade, {}).get("science", []))
    assert cited == set(range(1, 37))


@pytest.mark.parametrize("area", ENGINES)
def test_the_scope_uses_exactly_the_engines_high_school_domains(area):
    module = ENGINES[area]
    assert list(SCOPE[area]["domains"]) == list(module.UPPER_DOMAINS)
    for domain in module.UPPER_DOMAINS:
        assert any(SCOPE[area]["domains"][domain]["weeks"].values()), f"{domain} is taught nowhere"


def test_each_grades_science_course_is_the_one_its_weeks_teach():
    courses = SCOPE["science"]["courses"]
    assert courses == {"9": "Biology", "10": "Chemistry", "11": "Physics",
                       "12": "Earth and environmental science"}


# The practices each course teaches, pinned so a scope edit that opens one
# a course does not teach fails here as well as in the citation check.
EXPECTED_SCIENCE = {
    "9": {"hs_measurement_and_data", "hs_investigation_design", "hs_models_and_evidence",
          "hs_cell_biology", "hs_genetics", "hs_evolution", "hs_organism_systems", "hs_ecology"},
    "10": {"hs_measurement_and_data", "hs_models_and_evidence", "hs_atoms_and_bonding",
           "hs_stoichiometry", "hs_gases_solutions_acids", "hs_reaction_energy_equilibrium",
           "hs_nuclear"},
    "11": {"hs_measurement_and_data", "hs_models_and_evidence", "hs_motion_and_forces",
           "hs_energy_and_momentum", "hs_waves_and_light", "hs_electricity_magnetism",
           "hs_modern_physics", "hs_nuclear"},
    "12": {"hs_measurement_and_data", "hs_models_and_evidence", "hs_evolution", "hs_ecology",
           "hs_earth_materials", "hs_water_atmosphere_climate", "hs_earth_in_space",
           "hs_resources_human_impact"},
}
EXPECTED_NATURE = {
    "9": set(nature_study.UPPER_DOMAINS),
    "10": {"hs_field_observation_and_record", "hs_change_over_time", "hs_ecology_of_place",
           "hs_stewardship"},
    "11": {"hs_stewardship"},
    "12": set(nature_study.UPPER_DOMAINS),
}


@pytest.mark.parametrize("grade", UPPER)
def test_each_grade_records_exactly_what_its_courses_teach(grade):
    assert set(science.recordable_domains(grade)) == EXPECTED_SCIENCE[grade]
    assert set(nature_study.recordable_domains(grade)) == EXPECTED_NATURE[grade]
    for module, area in ((science, "science"), (nature_study, "nature_study")):
        assert set(module.recordable_domains(grade)) == set(
            catalog_service.get_upper_school_scope(area, grade))
        assert module.taught_domains(grade) == frozenset(module.recordable_domains(grade))


def test_no_experiment_design_evidence_outside_the_course_that_teaches_it():
    for grade in ("10", "11", "12"):
        assert not science.is_taught(grade, "hs_investigation_design")
    assert science.is_taught("9", "hs_investigation_design")


def test_an_unreadable_scope_records_nothing_rather_than_everything(monkeypatch):
    k8_science = science.recordable_domains("4")
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", {})
    for grade in UPPER:
        assert science.recordable_domains(grade) == ()
        assert nature_study.recordable_domains(grade) == ()
    # K-8 is untouched by the high-school file.
    assert science.recordable_domains("4") == k8_science
    assert nature_study.recordable_domains("4") == nature_study.DOMAINS


# ── The band split ───────────────────────────────────────────────────────

@pytest.mark.parametrize("module", [science, nature_study], ids=["science", "nature_study"])
def test_ids_are_namespaced_and_never_collide(module):
    assert all(d.startswith("hs_") for d in module.UPPER_DOMAINS)
    assert not any(d.startswith("hs_") for d in module.DOMAINS)
    assert module.ALL_DOMAINS == module.DOMAINS + module.UPPER_DOMAINS
    for domain in module.UPPER_DOMAINS:
        assert module.DOMAIN_LABELS[domain] and module.DOMAIN_CHECKIN_HINTS[domain]
        assert len(domain) <= 40  # RecordScienceEvidenceInput/RecordNatureStudyEvidenceInput


@pytest.mark.parametrize("module", [science, nature_study], ids=["science", "nature_study"])
@pytest.mark.parametrize("grade", ["K", "3", "8", None])
def test_a_k8_vector_never_carries_a_high_school_domain(module, grade):
    vector = module.new_vector(grade)
    assert vector == module.new_vector() and not any(d.startswith("hs_") for d in vector)
    for domain in module.UPPER_DOMAINS:
        assert not module.is_taught(grade, domain)
        updated, updates = module.apply_evidence(vector, domain, "correct")
        assert updates == [] and updated == vector


@pytest.mark.parametrize("module", [science, nature_study], ids=["science", "nature_study"])
@pytest.mark.parametrize("grade", UPPER)
def test_a_high_school_vector_holds_only_the_grades_domains(module, grade):
    vector = module.new_vector(grade)
    assert list(vector) == list(module.recordable_domains(grade))
    for domain in module.DOMAINS:
        assert not module.is_taught(grade, domain)


def test_the_band_is_read_from_the_grade_never_the_stage():
    config = _config(grade="10")
    assert config.grade_stage == GradeStage.independent
    assert science.recordable_domains(config.grade) != science.recordable_domains("7")


def test_the_upper_summary_shows_the_high_school_rows_and_walks_the_hybrid():
    vector = science.new_vector("10")
    vector["hs_measurement_and_data"] = 0.95
    vector["hs_stoichiometry"] = 0.2
    view = science.build_summary_view(vector, "Wren", 9, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [
        f"science.{d}" for d in science.UPPER_DOMAINS if d in vector]
    assert all(d["skills"][0]["grade_band"] == "9-12" for d in view["domains"])
    steps = [s["skill_id"] for s in view["next_steps"]]
    assert steps[0] == "science.hs_models_and_evidence"  # first unsecured practice
    assert steps[1] == "science.hs_stoichiometry"  # then the weakest content


def test_a_k8_summary_is_unchanged():
    view = science.build_summary_view(science.new_vector(), "Sam", 9, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [
        f"science.{d}" for d in science.DOMAINS]
    assert all(d["skills"][0]["grade_band"] == "" for d in view["domains"])


@pytest.mark.parametrize("module", [science, nature_study], ids=["science", "nature_study"])
def test_no_high_school_domain_label_or_payload_measures_the_forbidden(module):
    view = module.build_summary_view(module.new_vector("12"), "Wren", 9, "x")
    blob = _json.dumps(view).lower()
    for domain in module.UPPER_DOMAINS:
        for forbidden in module.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in domain
            assert forbidden not in module.DOMAIN_LABELS[domain].lower()
    for forbidden in module.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert forbidden not in blob, forbidden


def test_the_field_record_is_the_record_never_the_picture():
    hint = nature_study.DOMAIN_CHECKIN_HINTS["hs_field_observation_and_record"].lower()
    assert "accuracy of the record, never how it looks as a picture" in hint


def test_the_ledger_and_the_curation_gate_know_every_high_school_domain():
    from services.content_curation import known_skill_ids
    for module in (science, nature_study):
        assert set(module.UPPER_DOMAINS) <= known_skill_ids()
        for domain in module.UPPER_DOMAINS:
            assert ai_service._work_label(module.SUBJECT_AREA, domain) == module.DOMAIN_LABELS[domain]


# ── The record path ──────────────────────────────────────────────────────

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


async def _stored(db, area, name="Wren"):
    row = (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == area)
    )).scalar_one_or_none()
    if row is None:
        return None, None
    vector = decrypt_json(
        row.profile_enc,
        student_aad("mastery_profiles", "profile_enc", name, area),
        await student_keys.get_existing(db, name),
    )
    return row, vector


@pytest.mark.asyncio
async def test_a_grade_10_chemistry_observation_reaches_the_engine_and_the_ledger(db_session):
    assert await ai_service._record_science_evidence(
        db_session, None, _config("10"), Subject.science,
        {"domain": "hs_stoichiometry", "outcome": "correct"}) is True
    row, vector = await _stored(db_session, "science")
    assert row.evidence_count == 1 and vector["hs_stoichiometry"] > 0.5
    assert set(vector) == EXPECTED_SCIENCE["10"]
    ledger = (await db_session.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == "science"))).scalars().all()
    assert len(ledger) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,area,domain", [
    ("10", "science", "hs_cell_biology"),          # taught in grade 9, not 10
    ("11", "science", "hs_investigation_design"),  # taught in grade 9 only
    ("10", "science", "life_science"),             # a K-8 domain
    ("11", "nature_study", "hs_identification"),   # grade 11 teaches stewardship only
    ("12", "nature_study", "observing_closely"),   # a K-8 domain
    ("5", "science", "hs_stoichiometry"),          # a high-school domain at K-8
    ("5", "nature_study", "hs_stewardship"),
])
async def test_untaught_or_other_band_evidence_is_turned_away(db_session, grade, area, domain):
    recorder = (ai_service._record_science_evidence if area == "science"
                else ai_service._record_nature_study_evidence)
    subject = Subject.science if area == "science" else Subject.nature_study
    stage = GradeStage.core_mastery if grade == "5" else GradeStage.independent
    assert await recorder(db_session, None, _config(grade, grade_stage=stage), subject,
                          {"domain": domain, "outcome": "correct"}) is False
    assert (await _stored(db_session, area))[0] is None
    assert (await db_session.execute(select(SkillActivityLog))).scalars().all() == []


@pytest.mark.asyncio
async def test_a_grade_11_stewardship_observation_records(db_session):
    assert await ai_service._record_nature_study_evidence(
        db_session, None, _config("11"), Subject.nature_study,
        {"domain": "hs_stewardship", "outcome": "partial"}) is True
    _, vector = await _stored(db_session, "nature_study")
    assert set(vector) == {"hs_stewardship"}


@pytest.mark.asyncio
async def test_promotion_keeps_the_k8_record_and_adds_the_grades_domains(db_session):
    await science.process_evidence(db_session, "Wren", "life_science", "correct", "8")
    _, before = await _stored(db_session, "science")
    await science.process_evidence(db_session, "Wren", "hs_genetics", "correct", "9")
    row, after = await _stored(db_session, "science")
    assert row.evidence_count == 2
    assert {d: after[d] for d in science.DOMAINS} == before
    assert set(after) == set(science.DOMAINS) | EXPECTED_SCIENCE["9"]
    summary = await science.get_science_summary(db_session, "Wren")
    assert {d["skills"][0]["skill_id"].split(".", 1)[1] for d in summary["domains"]} == EXPECTED_SCIENCE["9"]
    # A later grade adds its own course and keeps grade 9's.
    await science.process_evidence(db_session, "Wren", "hs_stoichiometry", "correct", "10")
    _, later = await _stored(db_session, "science")
    assert later["hs_genetics"] == after["hs_genetics"]
    assert EXPECTED_SCIENCE["10"] <= set(later)


@pytest.mark.asyncio
async def test_the_engine_without_a_grade_behaves_as_before(db_session):
    assert await science.process_evidence(db_session, "Wren", "hs_stoichiometry", "correct") is None
    assert await nature_study.process_evidence(db_session, "Wren", "hs_stewardship", "correct") is None
    assert (await _stored(db_session, "science"))[0] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("area", ["science", "nature_study"])
async def test_the_demo_still_declines_grades_9_12(monkeypatch, area):
    recorder = (ai_service._record_science_evidence if area == "science"
                else ai_service._record_nature_study_evidence)
    subject = Subject.science if area == "science" else Subject.nature_study
    domain = "hs_measurement_and_data" if area == "science" else "hs_stewardship"

    async def _fail(*a, **k):
        pytest.fail("the demo recorded grades 9-12 evidence")

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fail)
    for grade in DEMO_UPPER_GRADES:
        assert await recorder(None, "ABC123", _config(grade), subject,
                              {"domain": domain, "outcome": "correct"}) is False


# ── The prompt ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("grade", UPPER)
async def test_the_real_subject_prompt_lists_exactly_the_grades_domains(grade):
    for module, subject, tag in (
        (science, Subject.science, "<science_checkin>"),
        (nature_study, Subject.nature_study, "<nature_study_checkin>"),
    ):
        prompt = await ai_service._build_subject_prompt(_config(grade), subject)
        assert tag in prompt
        assert "high-school domains" in prompt
        for domain in module.ALL_DOMAINS:
            listed = f"  - {domain} (" in prompt
            assert listed == (domain in module.recordable_domains(grade)), (grade, domain)
        # A demo visitor's prompt carries no check-in at all.
        demo = await ai_service._build_subject_prompt(_config(grade), subject, demo_code="ABC123")
        assert tag not in demo


@pytest.mark.asyncio
async def test_a_k8_checkin_note_lists_no_high_school_domain():
    for subject in (Subject.science, Subject.nature_study):
        prompt = await ai_service._build_subject_prompt(
            _config("4", grade_stage=GradeStage.core_mastery), subject)
        assert "hs_" not in prompt and "high-school domains" not in prompt


def test_the_static_guidance_names_science_and_nature_study_for_9_12():
    static = ai_service._build_static_prompt(_config("11"))
    # Changed 2026-11-29: reading gained grades 9-12 domains too
    # (tests/diagnostic/test_upper_school_reading.py), so the guidance names it.
    assert "Mathematics, Science, Nature Study, History, reading (in Language Arts and Living Books), and music knowledge and picture study (in Art & Music) have high-school evidence areas" in static
    assert "only with a domain id its check-in block in the subject context lists" in static
    assert "Do not call any other diagnostic evidence tool" in static
    k8 = ai_service._build_static_prompt(_config("7"))
    assert "Science and Nature Study have high-school evidence areas" not in k8


def _line(grade: str, label: str) -> str:
    """The sentence of GRADE_FOCI[grade] that starts with `label`."""
    focus = GRADE_FOCI[grade]
    start = focus.index(label)
    end = focus.find(". ", start)
    return focus[start:end].lower()


@pytest.mark.parametrize("grade", UPPER)
def test_the_grade_focus_agrees_with_the_scope(grade):
    """GRADE_FOCI is what Bede teaches in a 9-12 Science or Nature Study
    lesson; the scope is what Bede records. Two copies of one fact, so each
    named practice and nature-study domain appears in the focus line exactly
    when the scope says the grade teaches it."""
    science_line = _line(grade, f"Science ({SCOPE['science']['courses'][grade]}):")
    for domain in science.UPPER_PRACTICE_DOMAINS:
        named = science.DOMAIN_LABELS[domain].lower() in science_line
        assert named == science.is_taught(grade, domain), (grade, domain)
    nature_line = _line(grade, "Nature Study:")
    for domain in nature_study.UPPER_DOMAINS:
        named = nature_study.DOMAIN_LABELS[domain].lower() in nature_line
        assert named == nature_study.is_taught(grade, domain), (grade, domain)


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


async def _turn(db, config, subject, tool, tool_input):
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
            config=config, subject=subject, history=[], child_message="ready", db=db,
        ):
            pass
    return _json.dumps(captured.get("system", []))


@pytest.mark.asyncio
async def test_the_real_turn_records_taught_high_school_evidence(db_session):
    system = await _turn(db_session, _config("12"), Subject.nature_study,
                         "record_nature_study_evidence",
                         {"domain": "hs_identification", "outcome": "correct"})
    assert "<nature_study_checkin>" in system
    row, vector = await _stored(db_session, "nature_study")
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
    assert set(vector) == EXPECTED_NATURE["12"]


@pytest.mark.asyncio
async def test_the_real_turn_drops_untaught_high_school_evidence(db_session):
    system = await _turn(db_session, _config("11"), Subject.science, "record_science_evidence",
                         {"domain": "hs_investigation_design", "outcome": "correct"})
    assert "<science_checkin>" in system and "hs_investigation_design" not in system
    assert (await _stored(db_session, "science"))[0] is None
