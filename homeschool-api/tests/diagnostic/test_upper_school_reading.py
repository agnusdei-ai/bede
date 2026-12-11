"""
Grades 9-12 reading mastery (services/diagnostic/literacy.py's UPPER_DOMAINS,
data/curriculum/upper-observational-scope.json's "literacy" section).

The property that matters most is that Bede never records untaught
material, so the first block holds the scope file to the reviewed,
hash-pinned courses themselves: every cited week exists in that grade's
literature, composition or logic and rhetoric course, its own teaching text
names the domain, and no composition week that teaches only writing is
cited (the student's own essay is Essay Studio's to record). The rest pins
the band split (a K-8 vector never carries a high-school domain), the real
record path, the prompt, the grade focus lines and the demo.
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
from services.diagnostic import literacy, phonics

UPPER = ("9", "10", "11", "12")
SCOPE = _json.loads(catalog_service.UPPER_SCHOOL_SCOPE_FILE.read_text())
SECTION = SCOPE["literacy"]
READING_SUBJECTS = (Subject.language_arts, Subject.living_books)
STRANDS = {"literature", "composition", "logic_rhetoric"}

# A composition week whose title says it teaches only writing (drafting,
# revising, polishing, presenting) is the student's own essay, which Essay
# Studio records. None may be cited for a reading domain.
WRITING_ONLY = re.compile(
    r"draft|revis|refine|polish|proofread|peer review|professional bio|correspondence|"
    r"application essay|citation|editing|workshop|defense|rehearsal|presentation|portfolio",
    re.I,
)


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
    # lesson() verifies the manifest and every lesson file against their
    # pinned SHA-256, so these are the reviewed courses and nothing else.
    return upper_curriculum_service.lesson(f"g{grade}-year-{strand}-w{week:02d}")


def _citations():
    for domain, spec in SECTION["domains"].items():
        for grade, strands in spec["weeks"].items():
            for strand, weeks in strands.items():
                for week in weeks:
                    yield domain, grade, strand, week


# ── The scope file against the pinned courses ────────────────────────────

def test_the_reading_scope_lives_in_the_installed_release_scope():
    assert SCOPE["release_id"] == upper_curriculum_service.RELEASE_ID
    assert "literacy" in SCOPE and "reading" in SCOPE["about"]


def test_every_cited_week_exists_and_teaches_its_domain():
    checked = 0
    for domain, grade, strand, week in _citations():
        terms = SECTION["domains"][domain]["evidence_terms"]
        assert terms, domain
        assert grade in UPPER and strand in STRANDS, (domain, grade, strand)
        lesson = _lesson(grade, strand, week)
        assert lesson["grade"] == int(grade) and lesson["week"] == week
        text = _teaching_text(lesson)
        assert any(t in text for t in terms), (
            f"{domain}: grade {grade} {strand} week {week} ({lesson['title']}) does not teach it"
        )
        checked += 1
    assert checked > 200


def test_reading_draws_only_on_the_literature_composition_and_logic_courses():
    """The literature strand is filed under Living Books, composition under
    Language Arts, and logic and rhetoric under Logic; nothing else is cited."""
    assert upper_curriculum_service.STRAND_SUBJECT["literature"] == "living_books"
    assert upper_curriculum_service.STRAND_SUBJECT["composition"] == "language_arts"
    assert upper_curriculum_service.STRAND_SUBJECT["logic_rhetoric"] == "logic"
    for _, _, strand, _ in _citations():
        assert strand in STRANDS


def test_no_writing_only_composition_week_is_cited_for_reading():
    """No double counting with Essay Studio: a week that teaches drafting,
    revising or presenting the student's own essay is never cited here."""
    for domain, grade, strand, week in _citations():
        title = _lesson(grade, strand, week)["title"]
        if strand == "composition":
            assert not WRITING_ONLY.search(title), (domain, grade, week, title)


def test_the_scope_uses_exactly_the_engines_high_school_domains():
    assert list(SECTION["domains"]) == list(literacy.UPPER_DOMAINS)
    for domain in literacy.UPPER_DOMAINS:
        assert any(SECTION["domains"][domain]["weeks"].values()), f"{domain} is taught nowhere"


# Each grade's courses teach all eight areas (the scope cites, per grade,
# the weeks that do), pinned so a scope edit that drops or opens one fails
# here as well as in the citation check.
EXPECTED = {grade: set(literacy.UPPER_DOMAINS) for grade in UPPER}


@pytest.mark.parametrize("grade", UPPER)
def test_each_grade_records_exactly_what_its_courses_teach(grade):
    assert set(literacy.recordable_domains(grade)) == EXPECTED[grade]
    assert set(literacy.recordable_domains(grade)) == set(
        catalog_service.get_upper_school_scope("literacy", grade))
    assert literacy.taught_domains(grade) == frozenset(literacy.recordable_domains(grade))
    # In developmental order, whatever order the scope lists them in.
    assert literacy.recordable_domains(grade) == tuple(
        d for d in literacy.UPPER_DOMAINS if d in EXPECTED[grade])


@pytest.mark.parametrize("grade,domain,strand,week", [
    ("9", "hs_research_and_synthesis", "literature", 25),   # the annotated bibliography
    ("10", "hs_academic_vocabulary", "literature", 28),     # u-topia, "no place"
    ("11", "hs_argument_analysis", "logic_rhetoric", 7),    # stasis theory
    ("12", "hs_research_and_synthesis", "composition", 3),  # the literature review
])
def test_each_grade_cites_its_own_course(grade, domain, strand, week):
    cited = catalog_service.get_upper_school_scope("literacy", grade)[domain]
    assert {"strand": strand, "week": week} in cited
    assert _lesson(grade, strand, week)["grade"] == int(grade)


def test_a_grade_records_nothing_its_courses_do_not_cite(monkeypatch):
    """The gate is per grade: remove a domain's citations for one grade and
    that grade alone stops recording it."""
    edited = _json.loads(_json.dumps(SCOPE))
    edited["literacy"]["domains"]["hs_research_and_synthesis"]["weeks"].pop("10")
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", edited)
    assert not literacy.is_taught("10", "hs_research_and_synthesis")
    assert literacy.is_taught("11", "hs_research_and_synthesis")


@pytest.mark.parametrize("scope", [{}, {k: v for k, v in SCOPE.items() if k != "literacy"}])
def test_an_unreadable_scope_records_nothing_rather_than_everything(monkeypatch, scope):
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", scope)
    for grade in UPPER:
        assert literacy.recordable_domains(grade) == ()
        assert literacy.new_vector(grade) == {}
    # K-8 is untouched by the high-school file.
    assert literacy.recordable_domains("5") == literacy.DOMAINS


# ── The band split ───────────────────────────────────────────────────────

def test_ids_are_namespaced_and_never_collide():
    assert all(d.startswith("hs_") for d in literacy.UPPER_DOMAINS)
    assert not any(d.startswith("hs_") for d in literacy.DOMAINS)
    # The K-2 band (2026-12-08) comes after; K-8 and 9-12 keep their places.
    assert literacy.ALL_DOMAINS == literacy.DOMAINS + literacy.UPPER_DOMAINS + literacy.EARLY_DOMAINS
    assert not set(literacy.UPPER_DOMAINS) & set(phonics.DOMAINS)
    from services.essay_studio import ARGUMENT_DOMAINS
    assert not set(literacy.UPPER_DOMAINS) & set(ARGUMENT_DOMAINS)
    for domain in literacy.UPPER_DOMAINS:
        assert literacy.DOMAIN_LABELS[domain] and literacy.DOMAIN_CHECKIN_HINTS[domain]
        assert len(domain) <= 60  # RecordLiteracyEvidenceInput.domain


@pytest.mark.parametrize("grade", ["3", "5", "8", None])
def test_a_k8_vector_never_carries_a_high_school_domain(grade):
    vector = literacy.new_vector(grade)
    assert vector == literacy.new_vector() and not any(d.startswith("hs_") for d in vector)
    for domain in literacy.UPPER_DOMAINS:
        assert not literacy.is_taught(grade, domain)
        updated, updates = literacy.apply_evidence(vector, domain, "correct")
        assert updates == [] and updated == vector


@pytest.mark.parametrize("grade", UPPER)
def test_a_high_school_vector_holds_only_the_grades_domains(grade):
    vector = literacy.new_vector(grade)
    assert list(vector) == list(literacy.recordable_domains(grade))
    for domain in literacy.DOMAINS:
        assert not literacy.is_taught(grade, domain)


def test_the_band_is_read_from_the_grade_never_the_stage():
    config = _config(grade="10")
    assert config.grade_stage == GradeStage.independent
    assert literacy.recordable_domains(config.grade) != literacy.recordable_domains("7")


def test_the_upper_summary_shows_the_high_school_rows_in_developmental_order():
    vector = literacy.new_vector("11")
    vector["hs_close_reading"] = 0.95
    vector["hs_research_and_synthesis"] = 0.05  # the lowest, but last in order
    view = literacy.build_summary_view(vector, "Wren", 9, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [
        f"literacy.{d}" for d in literacy.UPPER_DOMAINS]
    assert all(d["skills"][0]["grade_band"] == "9-12" for d in view["domains"])
    steps = [s["skill_id"] for s in view["next_steps"]]
    assert steps == ["literacy.hs_academic_vocabulary", "literacy.hs_literary_analysis",
                     "literacy.hs_figurative_and_rhetorical_devices"]
    assert [g["skill_id"] for g in view["gaps"]] == ["literacy.hs_research_and_synthesis"]


def test_a_k8_summary_is_unchanged():
    view = literacy.build_summary_view(literacy.new_vector(), "Sam", 9, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [
        f"literacy.{d}" for d in literacy.DOMAINS]
    assert all(d["skills"][0]["grade_band"] == "" for d in view["domains"])


# Faith, character and agreement with a text are never scored. The reading
# includes the Gita, the Analects, Dante, Milton and Huck's conscience; what
# is measured is how well it was read.
FORBIDDEN = ("faith", "spirit", "belie", "virtue", "piety", "devot", "prayer", "moral",
             "agree", "conscience", "worship", "god")


def test_no_high_school_domain_measures_faith_character_or_agreement():
    view = literacy.build_summary_view(literacy.new_vector("12"), "Wren", 9, "x")
    blob = _json.dumps(view).lower()
    for domain in literacy.UPPER_DOMAINS:
        for word in FORBIDDEN:
            assert word not in domain
            assert word not in literacy.DOMAIN_LABELS[domain].lower()
            assert word not in literacy.DOMAIN_CHECKIN_HINTS[domain].lower()
    for word in FORBIDDEN:
        assert word not in blob, word


def test_argument_analysis_is_reading_and_leaves_the_essay_to_essay_studio():
    hint = literacy.DOMAIN_CHECKIN_HINTS["hs_argument_analysis"]
    assert "never the student's own essay, which Essay Studio records" in hint
    note = ai_service._literacy_checkin_note(_config("10"), Subject.language_arts)
    assert "is recorded in Essay Studio and never here" in note
    assert "never whether they agree with a text's moral or religious claims" in note
    assert "never anything about their faith or character" in note


def test_the_ledger_and_the_curation_gate_know_every_high_school_domain():
    from services.content_curation import known_skill_ids
    assert set(literacy.UPPER_DOMAINS) <= known_skill_ids()
    for domain in literacy.UPPER_DOMAINS:
        assert ai_service._work_label("literacy", domain) == literacy.DOMAIN_LABELS[domain]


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


async def _stored(db, name="Wren"):
    row = (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == "literacy")
    )).scalar_one_or_none()
    if row is None:
        return None, None
    vector = decrypt_json(
        row.profile_enc,
        student_aad("mastery_profiles", "profile_enc", name, "literacy"),
        await student_keys.get_existing(db, name),
    )
    return row, vector


async def _ledger(db):
    return (await db.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == "literacy"))).scalars().all()


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", READING_SUBJECTS)
async def test_a_grade_10_reading_observation_reaches_the_engine_and_the_ledger(db_session, subject):
    assert await ai_service._record_literacy_evidence(
        db_session, None, _config("10"), subject,
        {"domain": "hs_argument_analysis", "outcome": "correct"}) is True
    row, vector = await _stored(db_session)
    assert row.evidence_count == 1 and vector["hs_argument_analysis"] > 0.5
    assert set(vector) == EXPECTED["10"]
    assert len(await _ledger(db_session)) == 1
    summary = await literacy.get_literacy_summary(db_session, "Wren")
    assert {d["skills"][0]["skill_id"] for d in summary["domains"]} == {
        f"literacy.{d}" for d in EXPECTED["10"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,subject,domain", [
    ("10", Subject.living_books, "inference"),          # a K-8 domain at 9-12
    ("12", Subject.language_arts, "spelling_patterns"),
    ("5", Subject.living_books, "hs_close_reading"),    # a high-school domain at K-8
    ("11", Subject.living_books, "not_a_domain"),
    ("11", Subject.science, "hs_close_reading"),        # not a reading subject
    ("11", Subject.history, "hs_purpose_and_context"),
])
async def test_untaught_or_other_band_evidence_is_turned_away(db_session, grade, subject, domain):
    stage = GradeStage.core_mastery if grade == "5" else GradeStage.independent
    assert await ai_service._record_literacy_evidence(
        db_session, None, _config(grade, grade_stage=stage), subject,
        {"domain": domain, "outcome": "correct"}) is False
    assert (await _stored(db_session))[0] is None
    assert (await db_session.execute(select(SkillActivityLog))).scalars().all() == []


@pytest.mark.asyncio
async def test_a_domain_the_grade_does_not_cite_is_turned_away(db_session, monkeypatch):
    edited = _json.loads(_json.dumps(SCOPE))
    edited["literacy"]["domains"]["hs_comparative_reading"]["weeks"].pop("11")
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", edited)
    assert await ai_service._record_literacy_evidence(
        db_session, None, _config("11"), Subject.living_books,
        {"domain": "hs_comparative_reading", "outcome": "correct"}) is False
    assert await _ledger(db_session) == []


@pytest.mark.asyncio
async def test_k8_reading_still_records_as_before(db_session):
    config = _config("5", grade_stage=GradeStage.core_mastery)
    assert await ai_service._record_literacy_evidence(
        db_session, None, config, Subject.living_books,
        {"domain": "inference", "outcome": "partial"}) is True
    _, vector = await _stored(db_session)
    assert set(vector) == set(literacy.DOMAINS)


@pytest.mark.asyncio
async def test_promotion_keeps_the_k8_record_and_adds_the_grades_domains(db_session):
    await literacy.process_evidence(db_session, "Wren", "inference", "correct", grade="8")
    _, before = await _stored(db_session)
    await literacy.process_evidence(db_session, "Wren", "hs_close_reading", "correct", grade="9")
    row, after = await _stored(db_session)
    assert row.evidence_count == 2
    assert {d: after[d] for d in literacy.DOMAINS} == before
    assert set(after) == set(literacy.DOMAINS) | EXPECTED["9"]
    summary = await literacy.get_literacy_summary(db_session, "Wren")
    assert {d["skills"][0]["skill_id"].split(".", 1)[1] for d in summary["domains"]} == EXPECTED["9"]
    # A later grade keeps what grade 9 recorded.
    await literacy.process_evidence(db_session, "Wren", "hs_literary_analysis", "partial", grade="10")
    _, later = await _stored(db_session)
    assert later["hs_close_reading"] == after["hs_close_reading"]
    assert {d: later[d] for d in literacy.DOMAINS} == before


@pytest.mark.asyncio
async def test_the_engine_without_a_grade_behaves_as_before(db_session):
    assert await literacy.process_evidence(db_session, "Wren", "hs_close_reading", "correct") is None
    assert (await _stored(db_session))[0] is None
    # The marked-quiz caller passes only a weight, as before.
    assert await literacy.process_evidence(db_session, "Wren", "morphology", "correct", 0.5)
    _, vector = await _stored(db_session)
    assert set(vector) == set(literacy.DOMAINS)


@pytest.mark.asyncio
async def test_the_demo_still_declines_grades_9_12(monkeypatch):
    async def _fail(*a, **k):
        pytest.fail("the demo recorded grades 9-12 reading evidence")

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fail)
    for grade in DEMO_UPPER_GRADES:
        for subject in READING_SUBJECTS:
            assert await ai_service._record_literacy_evidence(
                None, "ABC123", _config(grade), subject,
                {"domain": "hs_close_reading", "outcome": "correct"}) is False


@pytest.mark.asyncio
async def test_the_k8_demo_ledger_still_records(monkeypatch):
    seen = []

    async def _demo(code, area, domain, outcome, ev):
        seen.append((area, domain))

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _demo)
    assert await ai_service._record_literacy_evidence(
        None, "ABC123", _config("4", grade_stage=GradeStage.core_mastery), Subject.living_books,
        {"domain": "vocabulary", "outcome": "correct"}) is True
    assert seen == [("literacy", "vocabulary")]


# ── The prompt ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("grade", UPPER)
@pytest.mark.parametrize("subject", READING_SUBJECTS)
async def test_the_real_subject_prompt_lists_exactly_the_grades_domains(grade, subject):
    prompt = await ai_service._build_subject_prompt(_config(grade), subject)
    assert "<literacy_checkin>" in prompt
    assert "high-school domains" in prompt
    for domain in literacy.ALL_DOMAINS:
        listed = f"  - {domain} (" in prompt
        assert listed == (domain in literacy.recordable_domains(grade)), (grade, domain)
    # A demo visitor's prompt carries no reading check-in at all.
    demo = await ai_service._build_subject_prompt(_config(grade), subject, demo_code="ABC123")
    assert "<literacy_checkin>" not in demo


@pytest.mark.asyncio
async def test_only_reading_subjects_carry_the_check_in():
    for subject in (Subject.science, Subject.history, Subject.mathematics, Subject.logic):
        prompt = await ai_service._build_subject_prompt(_config("11"), subject)
        assert "<literacy_checkin>" not in prompt


@pytest.mark.asyncio
async def test_a_k8_checkin_note_lists_no_high_school_domain():
    prompt = await ai_service._build_subject_prompt(
        _config("6", grade_stage=GradeStage.independent), Subject.living_books)
    assert "<literacy_checkin>" in prompt
    assert "hs_" not in prompt and "high-school domains" not in prompt
    assert "Essay Studio" not in ai_service._literacy_checkin_note(
        _config("6", grade_stage=GradeStage.independent), Subject.living_books)
    for domain in literacy.DOMAINS:
        assert f"  - {domain} (" in prompt


def test_the_static_guidance_names_reading_for_9_12():
    static = ai_service._build_static_prompt(_config("10"))
    # Changed 2026-12-10: History, music knowledge and picture study have 9-12
    # domains and record by default (NEW_EVIDENCE_ENGINES_ENABLED, on unless a
    # family switches it off; tests/diagnostic/test_new_evidence_engines_flag.py).
    assert ("Mathematics, Science, Nature Study, History, reading (in Language Arts and Living Books), "
            "and music knowledge and picture study (in Art & Music) "
            "have high-school evidence areas") in static
    assert "In a Science, Nature Study, History, Language Arts, Living Books or Art & Music lesson" in static
    k8 = ai_service._build_static_prompt(_config("7"))
    assert "reading (in Language Arts and Living Books) have high-school evidence areas" not in k8


def _line(grade: str, label: str) -> str:
    """The sentence of GRADE_FOCI[grade] that starts with `label`."""
    focus = GRADE_FOCI[grade]
    start = focus.index(label)
    end = focus.find(". ", start)
    return focus[start:end].lower()


@pytest.mark.parametrize("grade", UPPER)
def test_the_grade_focus_agrees_with_the_scope(grade):
    """GRADE_FOCI is what Bede teaches in a 9-12 reading lesson; the scope is
    what Bede records. Two copies of one fact, so each reading area appears
    in the grade's Reading line exactly when the scope says the grade
    teaches it, and writing has its own line."""
    reading = _line(grade, "Reading (")
    for domain in literacy.UPPER_DOMAINS:
        named = literacy.DOMAIN_LABELS[domain].lower() in reading
        assert named == literacy.is_taught(grade, domain), (grade, domain)
    writing = _line(grade, "Writing: ")
    assert not any(literacy.DOMAIN_LABELS[d].lower() in writing for d in literacy.UPPER_DOMAINS)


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
async def test_the_real_turn_records_taught_high_school_reading_evidence(db_session):
    system = await _turn(db_session, _config("11", subjects=[Subject.living_books]),
                         Subject.living_books, "record_literacy_evidence",
                         {"domain": "hs_purpose_and_context", "outcome": "correct"})
    assert "<literacy_checkin>" in system and "hs_purpose_and_context" in system
    row, vector = await _stored(db_session)
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
    assert set(vector) == EXPECTED["11"]
    assert len(await _ledger(db_session)) == 1


@pytest.mark.asyncio
async def test_the_real_turn_drops_k8_reading_evidence_for_grade_12(db_session):
    system = await _turn(db_session, _config("12", subjects=[Subject.language_arts]),
                         Subject.language_arts, "record_literacy_evidence",
                         {"domain": "inference", "outcome": "correct"})
    assert "<literacy_checkin>" in system and "  - inference (" not in system
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []


# ── Marked quizzes for grades 9-12 ───────────────────────────────────────
#
# A confirmed reading quiz for a 9-12 learner records against the
# high-school reading domains, gated per grade exactly as a lesson is. A
# spelling quiz records nothing for 9-12, on purpose (owner decision
# 2026-12-08): the upper courses teach no spelling, so the scope gate has
# nothing to cite and a parent would be shown a record for material the year
# never covers.

from models.practice import ConfirmAssessmentRequest, GradedAssessment  # noqa: E402
from services.practice import evidence  # noqa: E402


def _quiz(subject: str, items: list[dict]) -> GradedAssessment:
    return GradedAssessment.model_validate({
        "subject": subject,
        "sections": [{"label": "Quiz", "items": [
            {"number": n, **item} for n, item in enumerate(items, start=1)]}],
    })


SPELLING_QUIZ = _quiz("spelling", [
    {"prompt": "Spell: accommodate", "student_response": "accommodate", "teacher_mark": "correct"},
    {"prompt": "Spell: rhythm", "student_response": "rythm", "teacher_mark": "incorrect",
     "teacher_correction": "rhythm"},
])
READING_QUIZ = _quiz("reading", [
    {"prompt": "What does 'hamartia' mean?", "student_response": "a tragic flaw", "teacher_mark": "correct"},
    {"prompt": "Why does Antigone defy Creon?", "student_response": "her duty to bury her brother",
     "teacher_mark": "partial"},
    {"prompt": "Who is Antigone's sister?", "student_response": "Ismene", "teacher_mark": "correct"},
])


def _edited_scope():
    return _json.loads(_json.dumps(SCOPE))


@pytest.mark.parametrize("grade", UPPER)
def test_a_9_12_reading_quiz_maps_to_the_high_school_reading_domains(grade):
    assert [(e.skill_id, e.outcome) for e in evidence.evidence_from(READING_QUIZ, "6-8", grade)] == [
        ("hs_academic_vocabulary", "correct"), ("hs_literary_analysis", "partial"),
        ("hs_close_reading", "correct")]
    for ev in evidence.evidence_from(READING_QUIZ, "6-8", grade):
        assert ev.subject_area == "literacy" and ev.skill_id in literacy.UPPER_DOMAINS


@pytest.mark.parametrize("grade", UPPER)
def test_a_9_12_spelling_quiz_is_intentionally_not_assessed(grade):
    assert evidence.evidence_from(SPELLING_QUIZ, "6-8", grade) == []
    # And no spelling domain exists for these grades to record against.
    assert not any("spell" in d for d in literacy.recordable_domains(grade))


def test_a_k8_quiz_maps_exactly_as_before():
    assert [e.skill_id for e in evidence.evidence_from(SPELLING_QUIZ, "6-8", "7")] == [
        "spelling_patterns", "spelling_patterns"]
    assert [e.skill_id for e in evidence.evidence_from(READING_QUIZ, "6-8", "7")] == [
        "vocabulary", "inference", "literal_comprehension"]
    # Without a grade the stage alone decides, as before.
    assert [e.skill_id for e in evidence.evidence_from(READING_QUIZ, "6-8")] == [
        "vocabulary", "inference", "literal_comprehension"]


def test_a_9_12_reading_quiz_records_only_domains_the_grade_records(monkeypatch):
    edited = _edited_scope()
    edited["literacy"]["domains"]["hs_literary_analysis"]["weeks"].pop("11")
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", edited)
    assert [e.skill_id for e in evidence.evidence_from(READING_QUIZ, "6-8", "11")] == [
        "hs_academic_vocabulary", "hs_close_reading"]
    assert [e.skill_id for e in evidence.evidence_from(READING_QUIZ, "6-8", "12")] == [
        "hs_academic_vocabulary", "hs_literary_analysis", "hs_close_reading"]


async def _enroll(db, name: str, grade: str) -> None:
    from core.database import StudentConfig
    from core.encryption import encrypt_json
    from routers.pod import _config_aad

    key = await student_keys.get_or_create(db, name)
    config = _config(grade, student_name=name, subjects=[Subject.language_arts, Subject.living_books])
    db.add(StudentConfig(student_name=name, config_enc=encrypt_json(
        config.model_dump(), _config_aad(name), key)))
    await db.commit()


async def _confirm(db, name: str, quiz: GradedAssessment) -> dict:
    from routers import practice as practice_router

    return await practice_router.enter_assessment(
        name, ConfirmAssessmentRequest(assessment=quiz), auth={"role": "parent"}, db=db)


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", UPPER)
async def test_a_confirmed_9_12_reading_quiz_records_through_the_real_route(db_session, grade):
    await _enroll(db_session, "Wren", grade)
    view = await _confirm(db_session, "Wren", READING_QUIZ)
    assert view["status"] == "confirmed" and view["counted"] == 3
    row, vector = await _stored(db_session)
    assert row.evidence_count == 3
    assert set(vector) == EXPECTED[grade]  # the high-school band, never a K-8 domain
    assert vector["hs_academic_vocabulary"] > 0.5 and vector["hs_close_reading"] > 0.5
    # Only completed work goes on the ledger, tagged as a marked quiz.
    rows = await _ledger(db_session)
    assert sorted(r.skill_id for r in rows) == ["hs_academic_vocabulary", "hs_close_reading"]
    key = await student_keys.get_existing(db_session, "Wren")
    for r in rows:
        detail = decrypt_json(r.detail_enc, student_aad(
            "skill_activity_log", "detail_enc", "Wren", "literacy", r.skill_id), key)
        assert detail["source"] == "marked_quiz"
        assert detail["label"] == literacy.DOMAIN_LABELS[r.skill_id]


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", UPPER)
async def test_a_confirmed_9_12_spelling_quiz_records_nothing(db_session, grade):
    await _enroll(db_session, "Wren", grade)
    view = await _confirm(db_session, "Wren", SPELLING_QUIZ)
    assert view["status"] == "confirmed" and view["counted"] == 0
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []


@pytest.mark.asyncio
async def test_a_confirmed_9_12_quiz_writes_nothing_the_grade_does_not_record(db_session, monkeypatch):
    edited = _edited_scope()
    for domain in literacy.UPPER_DOMAINS:
        edited["literacy"]["domains"][domain]["weeks"].pop("9")
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", edited)
    await _enroll(db_session, "Wren", "9")
    view = await _confirm(db_session, "Wren", READING_QUIZ)
    assert view["counted"] == 0
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []


@pytest.mark.asyncio
async def test_a_confirmed_k8_quiz_still_records_k8_domains(db_session):
    await _enroll(db_session, "Wren", "7")
    view = await _confirm(db_session, "Wren", SPELLING_QUIZ)
    assert view["counted"] == 2
    _, vector = await _stored(db_session)
    assert set(vector) == set(literacy.DOMAINS)
    assert [r.skill_id for r in await _ledger(db_session)] == ["spelling_patterns"]


def test_a_question_asking_what_an_author_means_is_analysis_not_vocabulary():
    """"What does Homer mean by ...?" asks about the work, not a word's
    dictionary sense, though it uses the word "mean": judgement is checked
    first, exactly as the K-8 mapping does."""
    quiz = _quiz("reading", [{"prompt": "What does Homer mean by 'the wine-dark sea'?",
                              "student_response": "the sea looks deep and strange", "teacher_mark": "correct"}])
    assert [e.skill_id for e in evidence.evidence_from(quiz, "6-8", "9")] == ["hs_literary_analysis"]
    assert [e.skill_id for e in evidence.evidence_from(quiz, "6-8", "7")] == ["inference"]
