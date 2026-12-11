"""
Grades 9-12 music knowledge and picture study
(services/diagnostic/music.py, services/diagnostic/picture_study.py,
data/curriculum/upper-observational-scope.json).

Built the way tests/diagnostic/test_upper_school_science_nature.py is. The
property that matters most is that Bede never records untaught material, so
the first block holds the scope to the reviewed, hash-pinned fine arts
courses: every cited week exists, its own teaching text names the domain,
and every fine arts week is either cited or listed as deliberately not
recorded (review weeks, the student's own studio work, literature). The rest
pins the band split, the record path, the prompt, the demo and two real
turns.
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
from models.schemas import DEMO_UPPER_GRADES, GradeStage, SessionConfig, Subject
from services import ai_service, catalog_service, upper_curriculum_service
from services.diagnostic import music, picture_study

UPPER = ("9", "10", "11", "12")


@pytest.fixture(autouse=True)
def _new_engines_on(monkeypatch):
    """These engines ship behind NEW_EVIDENCE_ENGINES_ENABLED, off for the
    pilot. This file tests them switched on; the off path is pinned in
    tests/diagnostic/test_new_evidence_engines_flag.py."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
SCOPE = _json.loads(catalog_service.UPPER_SCHOOL_SCOPE_FILE.read_text())
ENGINES = {"music_knowledge": music, "picture_study": picture_study}
RECORDERS = {
    "music_knowledge": ("_record_music_evidence", "record_music_evidence", "<music_checkin>"),
    "picture_study": ("_record_picture_study_evidence", "record_picture_study_evidence",
                      "<picture_study_checkin>"),
}

EXPECTED = {
    "music_knowledge": {
        "9": {"hs_notation_and_theory", "hs_analytical_listening", "hs_musical_form",
              "hs_music_in_its_time"},
        "10": set(music.UPPER_DOMAINS),
        "11": {"hs_notation_and_theory", "hs_musical_form", "hs_styles_and_periods",
               "hs_music_in_its_time"},
        "12": {"hs_analytical_listening", "hs_styles_and_periods", "hs_music_in_its_time"},
    },
    "picture_study": {
        "9": {"hs_visual_analysis", "hs_media_and_technique", "hs_art_in_context",
              "hs_comparing_works"},
        "10": set(picture_study.UPPER_DOMAINS),
        "11": {"hs_media_and_technique", "hs_movements_and_periods", "hs_art_in_context",
               "hs_comparing_works"},
        "12": set(picture_study.UPPER_DOMAINS),
    },
}


def _config(grade="10", **kw) -> SessionConfig:
    base = dict(student_name="Wren", grade=grade, grade_stage=GradeStage.independent)
    base.update(kw)
    return SessionConfig(**base)


def _teaching_text(lesson: dict) -> str:
    text = "\n".join(
        line for line in lesson["steps"][0]["instruction"].split("\n")
        if not line.startswith("Entry check:")
    )
    return f"{lesson['title']} {text}".lower()


def _lesson(grade: str, strand: str, week: int) -> dict:
    # load() verifies every lesson file against its pinned SHA-256.
    return upper_curriculum_service.lesson(f"g{grade}-year-{strand}-w{week:02d}")


def _cited(grade: str) -> set[int]:
    weeks: set[int] = set()
    for area in ENGINES:
        for spec in SCOPE[area]["domains"].values():
            weeks |= set(spec["weeks"].get(grade, {}).get("fine_arts", []))
    return weeks


# ── The scope against the pinned courses ─────────────────────────────────

@pytest.mark.parametrize("area", ENGINES)
def test_every_cited_week_exists_and_teaches_its_domain(area):
    checked = 0
    for domain, spec in SCOPE[area]["domains"].items():
        assert spec["evidence_terms"], domain
        for grade, strands in spec["weeks"].items():
            assert grade in UPPER
            assert set(strands) == {"fine_arts"}, "only the fine arts course teaches Art & Music"
            assert upper_curriculum_service.STRAND_SUBJECT["fine_arts"] == "art_music"
            for week in strands["fine_arts"]:
                lesson = _lesson(grade, "fine_arts", week)
                assert lesson["grade"] == int(grade) and lesson["week"] == week
                assert any(t in _teaching_text(lesson) for t in spec["evidence_terms"]), (
                    f"{area} {domain}: grade {grade} week {week} ({lesson['title']}) does not teach it"
                )
                checked += 1
    assert checked > 40


@pytest.mark.parametrize("grade", UPPER)
def test_every_fine_arts_week_is_cited_or_named_as_not_recorded(grade):
    """Nothing the course teaches is left unmapped, and nothing listed as
    not recorded is also cited."""
    listed = SCOPE["fine_arts_not_recorded"]["weeks"][grade]
    assert set(listed) <= {"review", "studio", "literature"}
    not_recorded = set().union(*map(set, listed.values()))
    assert not (not_recorded & _cited(grade)), sorted(not_recorded & _cited(grade))
    assert not_recorded | _cited(grade) == set(range(1, 37))
    for week in listed.get("review", []):
        assert any(w in _lesson(grade, "fine_arts", week)["title"].lower()
                   for w in ("synthesis", "review", "assessment")), week


def test_the_students_own_creative_work_is_never_cited():
    """Songwriting, drawing studies, portfolio and exhibition weeks are the
    student's own making. Judging them would be judging taste and talent."""
    for grade in UPPER:
        for week in SCOPE["fine_arts_not_recorded"]["weeks"][grade].get("studio", []):
            assert week not in _cited(grade)
    for grade, week in (("11", 8), ("11", 7), ("12", 17), ("12", 35)):
        title = _lesson(grade, "fine_arts", week)["title"].lower()
        assert any(w in title for w in ("songwriting", "drawing", "portfolio", "exhibition"))
        assert week in SCOPE["fine_arts_not_recorded"]["weeks"][grade]["studio"]


@pytest.mark.parametrize("area", ENGINES)
def test_the_scope_uses_exactly_the_engines_high_school_domains(area):
    module = ENGINES[area]
    assert list(SCOPE[area]["domains"]) == list(module.UPPER_DOMAINS)
    for domain in module.UPPER_DOMAINS:
        assert any(SCOPE[area]["domains"][domain]["weeks"].values()), f"{domain} is taught nowhere"


@pytest.mark.parametrize("grade", UPPER)
@pytest.mark.parametrize("area", ENGINES)
def test_each_grade_records_exactly_what_its_course_teaches(area, grade):
    module = ENGINES[area]
    assert set(module.recordable_domains(grade)) == EXPECTED[area][grade]
    assert set(module.recordable_domains(grade)) == set(catalog_service.get_upper_school_scope(area, grade))
    assert module.taught_domains(grade) == frozenset(module.recordable_domains(grade))


def test_an_unreadable_scope_records_nothing_rather_than_everything(monkeypatch):
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", {})
    for grade in UPPER:
        assert music.recordable_domains(grade) == ()
        assert picture_study.recordable_domains(grade) == ()
    assert music.recordable_domains("4") == music.DOMAINS
    assert picture_study.recordable_domains("4") == picture_study.DOMAINS


# ── The band split ───────────────────────────────────────────────────────

@pytest.mark.parametrize("area", ENGINES)
def test_ids_are_namespaced_and_never_collide(area):
    module = ENGINES[area]
    assert all(d.startswith("hs_") for d in module.UPPER_DOMAINS)
    assert not any(d.startswith("hs_") for d in module.DOMAINS)
    assert module.ALL_DOMAINS == module.DOMAINS + module.UPPER_DOMAINS
    for domain in module.UPPER_DOMAINS:
        assert module.DOMAIN_LABELS[domain] and module.DOMAIN_CHECKIN_HINTS[domain]
        assert len(domain) <= 40


@pytest.mark.parametrize("area", ENGINES)
@pytest.mark.parametrize("grade", ["K", "3", "8", None])
def test_a_k8_vector_never_carries_a_high_school_domain(area, grade):
    module = ENGINES[area]
    vector = module.new_vector(grade)
    assert vector == module.new_vector() and list(vector) == list(module.DOMAINS)
    for domain in module.UPPER_DOMAINS:
        assert not module.is_taught(grade, domain)
        updated, updates = module.apply_evidence(vector, domain, "correct")
        assert updates == [] and updated == vector


@pytest.mark.parametrize("area", ENGINES)
@pytest.mark.parametrize("grade", UPPER)
def test_a_high_school_vector_holds_only_the_grades_domains(area, grade):
    module = ENGINES[area]
    assert list(module.new_vector(grade)) == list(module.recordable_domains(grade))
    for domain in module.DOMAINS:
        assert not module.is_taught(grade, domain)


def test_the_band_is_read_from_the_grade_never_the_stage():
    config = _config("10")
    assert config.grade_stage == GradeStage.independent
    assert music.recordable_domains(config.grade) != music.recordable_domains("7")
    assert picture_study.recordable_domains(config.grade) != picture_study.recordable_domains("7")


@pytest.mark.parametrize("area", ENGINES)
def test_the_upper_summary_shows_the_high_school_rows_in_order(area):
    module = ENGINES[area]
    vector = module.new_vector("10")
    first, second = module.UPPER_DOMAINS[0], module.UPPER_DOMAINS[1]
    vector[first] = 0.95
    vector[module.UPPER_DOMAINS[-1]] = 0.01
    view = module.build_summary_view(vector, "Wren", 9, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [
        f"{area}.{d}" for d in module.UPPER_DOMAINS]
    assert all(d["skills"][0]["grade_band"] == "9-12" for d in view["domains"])
    assert view["next_steps"][0]["skill_id"] == f"{area}.{second}"  # developmental, not by score


@pytest.mark.parametrize("area", ENGINES)
def test_a_k8_summary_is_unchanged(area):
    module = ENGINES[area]
    view = module.build_summary_view(module.new_vector(), "Sam", 9, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [
        f"{area}.{d}" for d in module.DOMAINS]
    assert all(d["skills"][0]["grade_band"] == "" for d in view["domains"])


@pytest.mark.parametrize("area", ENGINES)
def test_no_high_school_domain_label_or_payload_measures_the_forbidden(area):
    module = ENGINES[area]
    blob = _json.dumps(module.build_summary_view(module.new_vector("10"), "Wren", 9, "x")).lower()
    for domain in module.UPPER_DOMAINS:
        for forbidden in module.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in domain
            assert forbidden not in module.DOMAIN_LABELS[domain].lower(), (domain, forbidden)
    for forbidden in module.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert forbidden not in blob, forbidden


@pytest.mark.parametrize("area", ENGINES)
def test_the_tool_ledger_and_curation_gate_know_every_high_school_domain(area):
    from services.content_curation import known_skill_ids
    module = ENGINES[area]
    tool = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == RECORDERS[area][1])
    assert tool["input_schema"]["properties"]["domain"]["enum"] == list(module.ALL_DOMAINS)
    assert set(module.UPPER_DOMAINS) <= known_skill_ids()
    for domain in module.UPPER_DOMAINS:
        assert ai_service._work_label(area, domain) == module.DOMAIN_LABELS[domain]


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
    return row, decrypt_json(
        row.profile_enc,
        student_aad("mastery_profiles", "profile_enc", name, area),
        await student_keys.get_existing(db, name),
    )


def _recorder(area):
    return getattr(ai_service, RECORDERS[area][0])


@pytest.mark.asyncio
@pytest.mark.parametrize("area,domain", [
    ("music_knowledge", "hs_musical_form"),
    ("picture_study", "hs_movements_and_periods"),
])
async def test_a_grade_10_observation_reaches_the_engine_and_the_ledger(db_session, area, domain):
    assert await _recorder(area)(
        db_session, None, _config("10"), Subject.art_music,
        {"domain": domain, "outcome": "correct"}) is True
    row, vector = await _stored(db_session, area)
    assert row.evidence_count == 1 and vector[domain] > 0.5
    assert set(vector) == EXPECTED[area]["10"]
    ledger = (await db_session.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == area))).scalars().all()
    assert len(ledger) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,area,domain", [
    ("12", "music_knowledge", "hs_notation_and_theory"),  # taught in 9-11, not 12
    ("9", "music_knowledge", "hs_styles_and_periods"),    # not in the grade 9 course
    ("10", "music_knowledge", "form"),                    # a K-8 domain
    ("9", "picture_study", "hs_movements_and_periods"),   # not in the grade 9 course
    ("11", "picture_study", "hs_visual_analysis"),        # grade 11 cites no such week
    ("12", "picture_study", "what_the_picture_shows"),    # a K-8 domain
    ("5", "music_knowledge", "hs_musical_form"),          # a high-school domain at K-8
    ("5", "picture_study", "hs_comparing_works"),
])
async def test_untaught_or_other_band_evidence_is_turned_away(db_session, grade, area, domain):
    stage = GradeStage.core_mastery if grade == "5" else GradeStage.independent
    assert await _recorder(area)(db_session, None, _config(grade, grade_stage=stage), Subject.art_music,
                                 {"domain": domain, "outcome": "correct"}) is False
    assert (await _stored(db_session, area))[0] is None
    assert (await db_session.execute(select(SkillActivityLog))).scalars().all() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("area", ENGINES)
async def test_promotion_keeps_the_k8_record_and_adds_the_grades_domains(db_session, area):
    module = ENGINES[area]
    k8_domain, hs_domain = module.DOMAINS[0], module.UPPER_DOMAINS[-1]
    await module.process_evidence(db_session, "Wren", k8_domain, "correct", "8")
    _, before = await _stored(db_session, area)
    await module.process_evidence(db_session, "Wren", hs_domain, "correct", "10")
    row, after = await _stored(db_session, area)
    assert row.evidence_count == 2
    assert {d: after[d] for d in module.DOMAINS} == before
    assert set(after) == set(module.DOMAINS) | EXPECTED[area]["10"]
    summary_fn = music.get_music_summary if area == "music_knowledge" else picture_study.get_picture_study_summary
    summary = await summary_fn(db_session, "Wren")
    assert {d["skills"][0]["skill_id"].split(".", 1)[1] for d in summary["domains"]} == EXPECTED[area]["10"]


@pytest.mark.asyncio
@pytest.mark.parametrize("area", ENGINES)
async def test_the_engine_without_a_grade_behaves_as_before(db_session, area):
    module = ENGINES[area]
    assert await module.process_evidence(db_session, "Wren", module.UPPER_DOMAINS[0], "correct") is None
    assert (await _stored(db_session, area))[0] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("area", ENGINES)
async def test_the_demo_still_declines_grades_9_12(monkeypatch, area):
    async def _fail(*a, **k):
        pytest.fail("the demo recorded grades 9-12 evidence")

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fail)
    for grade in DEMO_UPPER_GRADES:
        domain = ENGINES[area].recordable_domains(grade)[0]
        assert await _recorder(area)(None, "ABC123", _config(grade), Subject.art_music,
                                     {"domain": domain, "outcome": "correct"}) is False


# ── The prompt ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("grade", UPPER)
async def test_the_real_subject_prompt_lists_exactly_the_grades_domains(grade):
    prompt = await ai_service._build_subject_prompt(_config(grade), Subject.art_music)
    demo = await ai_service._build_subject_prompt(_config(grade), Subject.art_music, demo_code="ABC123")
    for area, module in ENGINES.items():
        tag = RECORDERS[area][2]
        assert tag in prompt
        for domain in module.ALL_DOMAINS:
            listed = f"  - {domain} (" in prompt
            assert listed == (domain in module.recordable_domains(grade)), (grade, domain)
        assert tag not in demo
    assert "high-school domains" in prompt


@pytest.mark.asyncio
async def test_a_k8_art_music_prompt_lists_no_high_school_domain():
    prompt = await ai_service._build_subject_prompt(
        _config("4", grade_stage=GradeStage.core_mastery), Subject.art_music)
    assert "<music_checkin>" in prompt and "<picture_study_checkin>" in prompt
    assert "hs_" not in prompt and "high-school domains" not in prompt


@pytest.mark.asyncio
async def test_other_upper_subjects_carry_neither_note():
    for subject in (Subject.history, Subject.science, Subject.living_books):
        prompt = await ai_service._build_subject_prompt(_config("10"), subject)
        assert "<music_checkin>" not in prompt and "<picture_study_checkin>" not in prompt


FOCUS_PHRASES = {
    "hs_notation_and_theory": "notation, scales and harmony",
    "hs_analytical_listening": "listening analysis",
    "hs_musical_form": "musical form",
    "hs_styles_and_periods": "musical styles and periods",
    "hs_music_in_its_time": "music in its time and place",
    "hs_visual_analysis": "visual analysis",
    "hs_media_and_technique": "media and technique",
    "hs_movements_and_periods": "movements and periods in art",
    "hs_art_in_context": "art in its time and place",
    "hs_comparing_works": "comparing works",
}


@pytest.mark.parametrize("grade", UPPER)
def test_the_grade_focus_agrees_with_the_scope(grade):
    """GRADE_FOCI is what Bede teaches in a 9-12 Art & Music lesson; the
    scope is what Bede records. Two copies of one fact, so each domain is
    named in the focus line exactly when the grade's course teaches it."""
    from services.demo_upper_school import GRADE_FOCI
    focus = GRADE_FOCI[grade]
    start = focus.index("Art & Music")
    line = focus[start:focus.index(". ", start)].lower()
    for area, module in ENGINES.items():
        assert set(FOCUS_PHRASES) >= set(module.UPPER_DOMAINS)
        for domain in module.UPPER_DOMAINS:
            assert (FOCUS_PHRASES[domain] in line) == module.is_taught(grade, domain), (grade, domain)


def test_the_upper_read_back_uses_the_grades_band():
    vector = {d: 0.9 for d in music.UPPER_DOMAINS}
    note = ai_service._music_calibration_note(Subject.art_music, vector, 9, grade="11")
    assert music.DOMAIN_LABELS["hs_notation_and_theory"] in note
    assert music.DOMAIN_LABELS["hs_analytical_listening"] not in note  # not taught in 11
    assert ai_service._music_calibration_note(Subject.art_music, vector, 9, grade="4") == ""


# ── The invocation: real turns, end to end ───────────────────────────────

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


async def _turn(db, config, tool=None, tool_input=None):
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
            config=config, subject=Subject.art_music, history=[], child_message="ready", db=db,
        ):
            pass
    return _json.dumps(captured.get("system", []))


@pytest.mark.asyncio
@pytest.mark.parametrize("area,domain", [
    ("picture_study", "hs_art_in_context"),
    ("music_knowledge", "hs_styles_and_periods"),
])
async def test_a_real_grade_10_turn_records_taught_evidence(db_session, area, domain):
    system = await _turn(db_session, _config("10"), RECORDERS[area][1], {"domain": domain, "outcome": "correct"})
    assert RECORDERS[area][2] in system
    row, vector = await _stored(db_session, area)
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
    assert set(vector) == EXPECTED[area]["10"] and vector[domain] > 0.5


@pytest.mark.asyncio
async def test_a_real_grade_12_turn_drops_untaught_music_evidence(db_session):
    system = await _turn(db_session, _config("12"), "record_music_evidence",
                         {"domain": "hs_notation_and_theory", "outcome": "correct"})
    assert "<music_checkin>" in system and "  - hs_notation_and_theory (" not in system
    assert (await _stored(db_session, "music_knowledge"))[0] is None


@pytest.mark.asyncio
async def test_a_real_grade_10_turn_reads_the_music_record_back(db_session):
    for _ in range(music.CALIBRATION_THRESHOLD):
        await music.process_evidence(db_session, "Wren", "hs_musical_form", "correct", "10")
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    system = await _turn(db_session, _config("10"))
    assert "<music_so_far>" in system
    assert music.DOMAIN_LABELS["hs_musical_form"] in system
