"""
The three Grade 8 course engines: Spanish (services/diagnostic/spanish_course.py),
Computing & Research (computing.py) and Movement & Health Literacy
(health_literacy.py), over their shared body (course_engine.py).

Parametrized over all three, since every property below must hold for each.
Movement & Health Literacy carries the strictest refusal (owner ruling
2026-12-08: health KNOWLEDGE only), so its guards come first and are written
to fail a build rather than rely on a reviewer noticing: a "fitness" or
"effort" field looks like richer data and reads, in a diff, exactly like the
fields beside it.
"""
import json as _json
from contextlib import asynccontextmanager
from pathlib import Path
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
from services import ai_service, catalog_service
from services.diagnostic import computing, health_literacy, spanish_course
from services.grade8_curriculum_service import STRAND_SUBJECT

API = Path(__file__).resolve().parents[2]
COURSE_DIR = API / "data" / "curriculum" / "grade8-student"
SCOPE_FILE = API / "data" / "curriculum" / "grade8-course-scope.json"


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
    _Engine(spanish_course, Subject.spanish, "record_spanish_course_evidence",
            lambda c, s: ai_service._spanish_course_checkin_note(c, s),
            lambda *a: ai_service._record_spanish_course_evidence(*a),
            spanish_course.get_spanish_course_summary, "<spanish_course_checkin>"),
    _Engine(computing, Subject.computing, "record_computing_evidence",
            lambda c, s: ai_service._computing_checkin_note(c, s),
            lambda *a: ai_service._record_computing_evidence(*a),
            computing.get_computing_summary, "<computing_checkin>"),
    _Engine(health_literacy, Subject.movement_health, "record_health_literacy_evidence",
            lambda c, s: ai_service._health_literacy_checkin_note(c, s),
            lambda *a: ai_service._record_health_literacy_evidence(*a),
            health_literacy.get_health_literacy_summary, "<health_literacy_checkin>"),
]

engines = pytest.mark.parametrize("e", ENGINES, ids=repr)


@pytest.fixture(autouse=True)
def _engines_on(monkeypatch):
    """The engines ship ON (NEW_EVIDENCE_ENGINES_ENABLED, owner ruling
    2026-12-10). Pinned on here so no test depends on an environment that
    turned it off; the switched-off path has its own section below."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)


def _config(subject=None, **kw) -> SessionConfig:
    """A grade 8 learner on the accepted Grade 8 release, with `subject` in
    the plan (a course subject needs the adult-selected curriculum)."""
    base = dict(
        student_name="Sam", grade="8", grade_stage=GradeStage.independent,
        subjects=[subject] if subject else [Subject.mathematics],
        grade8_curriculum={"week": 1, "pathway": "foundations"},
    )
    base.update(kw)
    return SessionConfig(**base)


def _grade7() -> SessionConfig:
    """A grade 7 learner: the Grade 8 release cannot be selected for them, so
    the recorder is handed the course subject directly, which is exactly the
    case it must refuse."""
    return SessionConfig(student_name="Sam", grade="7", grade_stage=GradeStage.independent)


def _tool(e):
    return next(t for t in ai_service.TUTOR_TOOLS if t["name"] == e.tool)


def _domain_lines(note: str) -> str:
    """Only the listed domains and hints, never the refusal paragraph that
    must name the very words the domain list may not contain."""
    return "\n".join(line for line in note.splitlines() if line.startswith("  - "))


# ── Health knowledge only (owner ruling 2026-12-08) ──────────────────────

H = health_literacy


def test_no_health_domain_label_or_hint_names_the_body_or_performance():
    blob = " ".join([*H.DOMAINS, *H.DOMAIN_LABELS.values(), *H.DOMAIN_CHECKIN_HINTS.values()]).lower()
    found = [f for f in H.FORBIDDEN_DOMAIN_SUBSTRINGS if f in blob]
    assert not found, f"health knowledge names {found}: this records what the learner knows, never their body"


def test_the_health_forbidden_list_catches_the_words_someone_would_reach_for():
    """A guard with a narrow vocabulary passes while the thing it forbids
    walks in under a synonym."""
    for word in (
        "fitness", "fitness_level", "body_image", "body_weight", "weight", "weighed", "bmi",
        "appearance", "looks", "body_shape", "size", "slimness", "muscle_tone", "physique",
        "effort", "effort_level", "performance", "athletic_ability", "sports_skill",
        "competitiveness", "ranking", "speed", "running_speed", "fastest", "quickness",
        "strength", "strong_core", "endurance", "stamina", "flexibility", "agility", "balance",
        "heart_rate", "resting_pulse", "breathing", "calories", "diet", "food_choices",
        "eating", "overeating", "eating_habits", "meals", "nutrition", "sleep_hours", "exercise_minutes", "workout",
        "daily_habits", "active_minutes", "steps_taken", "pain_level", "injuries",
        "symptoms", "diagnosis", "medication", "illness", "disability",
    ):
        assert any(f in word for f in H.FORBIDDEN_DOMAIN_SUBSTRINGS), word


def test_the_health_tool_offers_no_field_or_value_for_the_body():
    schema = _tool(ENGINES[2])["input_schema"]
    surface = list(schema["properties"])
    for spec in schema["properties"].values():
        surface.extend(spec.get("enum", []))
    for item in surface:
        for forbidden in H.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in str(item).lower(), f"{item!r} contains {forbidden!r}"


def test_the_health_tool_description_forbids_the_body_eating_and_exercise():
    described = _tool(ENGINES[2])["description"].lower()
    assert "never record, infer or ask about the learner's own body" in described
    for expected in ("fitness", "weight", "appearance", "eating", "exercise", "effort", "physical performance"):
        assert expected in described, expected


def test_the_health_note_lists_only_knowledge_and_forbids_asking_about_the_body():
    note = ai_service._health_literacy_checkin_note(_config(Subject.movement_health), Subject.movement_health)
    lines = _domain_lines(note).lower()
    assert lines, "the note lists no domains"
    for forbidden in H.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert forbidden not in lines, forbidden
    flat = " ".join(note.split()).lower()
    assert "never ask about or record the learner's own body, weight, appearance, eating, sleep or exercise" in flat
    assert "talking about it is not evidence that it happened" in flat


def test_the_health_summary_payload_names_nothing_about_the_body():
    view = H.build_summary_view(H.new_vector(), "Sam", 9, "2026-01-01T00:00:00")
    blob = _json.dumps(view).lower()
    for forbidden in H.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert forbidden not in blob, forbidden


def test_no_course_tool_offers_the_speed_score_and_a_sent_one_is_never_kept():
    from models.schemas import RecordGrade8CourseEvidenceInput
    for e in ENGINES:
        assert "speed" not in _tool(e)["input_schema"]["properties"], e.tool
    assert RecordGrade8CourseEvidenceInput(domain="x", outcome="correct", speed="brisk").speed is None


# ── The other two engines' refusals ──────────────────────────────────────

@engines
def test_no_domain_label_or_hint_carries_a_forbidden_word(e):
    blob = " ".join([*e.m.DOMAINS, *e.m.DOMAIN_LABELS.values(), *e.m.DOMAIN_CHECKIN_HINTS.values()]).lower()
    assert not [f for f in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS if f in blob]


@engines
def test_the_tool_fields_and_values_carry_no_forbidden_word(e):
    schema = _tool(e)["input_schema"]
    surface = list(schema["properties"])
    for spec in schema["properties"].values():
        surface.extend(spec.get("enum", []))
    for item in surface:
        for forbidden in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert forbidden not in str(item).lower(), f"{item!r} contains {forbidden!r}"


@engines
def test_the_summary_payload_carries_no_forbidden_word(e):
    blob = _json.dumps(e.m.build_summary_view(e.m.new_vector(), "Sam", 9, "x")).lower()
    for forbidden in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert forbidden not in blob, forbidden


@engines
def test_the_note_domain_lines_carry_no_forbidden_word(e):
    lines = _domain_lines(e.note(_config(e.subject), e.subject)).lower()
    for forbidden in e.m.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert forbidden not in lines, forbidden


def test_spanish_and_computing_forbidden_lists_catch_their_synonyms():
    for word in ("native_speaker", "heritage_learner", "home_language", "family_language",
                 "nationality", "ethnicity", "accent_preference", "speaking_speed", "fast_reader",
                 "quickness", "enjoys_spanish", "attitude", "motivation", "engagement", "confidence"):
        assert any(f in word for f in spanish_course.FORBIDDEN_DOMAIN_SUBSTRINGS), word
    for word in ("account_security", "password_habits", "credentials", "personal_data", "device_use",
                 "screen_time", "typing_speed", "fast_coder", "talented", "gifted", "genius",
                 "online_activity", "browsing_history", "engagement"):
        assert any(f in word for f in computing.FORBIDDEN_DOMAIN_SUBSTRINGS), word


def test_spanish_keeps_the_four_modes_apart_in_the_note():
    flat = " ".join(ai_service._spanish_course_checkin_note(_config(Subject.spanish), Subject.spanish).split()).lower()
    assert "a script the learner read is never listening" in flat
    assert "whether spanish is spoken at home" in flat


# ── Scope: tied to the hash-pinned course files ──────────────────────────

def _scope() -> dict:
    return _json.loads(SCOPE_FILE.read_text(encoding="utf-8"))


@engines
def test_the_engine_domains_are_exactly_the_scope_domains_in_order(e):
    section = _scope()[e.m.SUBJECT_AREA]
    assert tuple(section["domains"]) == e.m.DOMAINS
    assert section["subject"] == e.subject.value


@engines
def test_every_cited_week_is_a_lesson_of_this_subject_that_teaches_the_domain(e):
    """Every citation names a real strand of this subject in the accepted
    release, and that week's title or explicit teaching carries one of the
    domain's evidence terms, so the scope cannot claim a week teaches what
    it does not."""
    section = _scope()[e.m.SUBJECT_AREA]
    for domain, spec in section["domains"].items():
        assert spec["weeks"], domain
        for strand, weeks in spec["weeks"].items():
            assert STRAND_SUBJECT[strand] == e.subject.value, (domain, strand)
            lessons = {lesson["week"]: lesson for lesson in
                       _json.loads((COURSE_DIR / f"{strand}.json").read_text(encoding="utf-8"))}
            for week in weeks:
                lesson = lessons[week]
                text = (lesson["title"] + " "
                        + lesson["steps"][0]["instruction"].split("\nEntry check")[0]).lower()
                assert any(t in text for t in spec["evidence_terms"]), (domain, strand, week)


def test_the_scope_names_the_accepted_release():
    from services.grade8_curriculum_service import RELEASE_ID
    assert _scope()["release_id"] == RELEASE_ID
    assert _scope()["grade"] == "8"


@engines
@pytest.mark.parametrize("grade", ["K", "3", "7", "9", "12", "", None])
def test_no_grade_but_8_has_a_recordable_domain(e, grade):
    assert e.m.recordable_domains(grade) == ()
    assert e.m.recordable_domains("8") == e.m.DOMAINS


@engines
def test_an_unreadable_scope_records_nothing_rather_than_everything(e, monkeypatch):
    monkeypatch.setattr(catalog_service, "_GRADE8_COURSE_SCOPE", {})
    assert e.m.recordable_domains("8") == ()
    assert e.note(_config(e.subject), e.subject) == ""


# ── Pure in-memory ───────────────────────────────────────────────────────

@engines
def test_apply_evidence_moves_one_domain_and_ignores_the_unrecognized(e):
    d = e.m.DOMAINS[1]
    up, updates = e.m.apply_evidence(e.m.new_vector(), d, "correct")
    assert up[d] > 0.5 and len(updates) == 1
    assert all(up[x] == 0.5 for x in e.m.DOMAINS if x != d)
    for domain, outcome in (("nope", "correct"), (d, "loved_it")):
        same, none = e.m.apply_evidence(e.m.new_vector(), domain, outcome)
        assert none == [] and same == e.m.new_vector()


@engines
def test_the_engine_uses_the_one_shared_blend(e):
    from services.diagnostic import course_engine, mastery
    assert course_engine._blend is mastery._blend


@engines
def test_summary_shape_calibration_and_next_steps_by_least_secure(e):
    view = e.m.build_summary_view(e.m.new_vector(), "Sam", 1, "x")
    assert view["subject_area"] == e.m.SUBJECT_AREA and view["calibration"] is True
    assert len(view["domains"]) == len(e.m.DOMAINS)
    assert e.m.build_summary_view(e.m.new_vector(), "Sam", e.m.CALIBRATION_THRESHOLD, "x")["calibration"] is False
    vector = e.m.new_vector()
    vector[e.m.DOMAINS[-1]] = 0.05
    vector[e.m.DOMAINS[2]] = 0.2
    steps = [s["skill_id"] for s in e.m.build_summary_view(vector, "Sam", 9, "x")["next_steps"]]
    assert steps[:2] == [f"{e.m.SUBJECT_AREA}.{e.m.DOMAINS[-1]}", f"{e.m.SUBJECT_AREA}.{e.m.DOMAINS[2]}"]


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


async def _profile(db, area):
    return (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == area)
    )).scalar_one_or_none()


async def _ledger(db, area):
    return (await db.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == area)
    )).scalars().all()


@engines
@pytest.mark.asyncio
async def test_process_evidence_persists_under_its_own_subject_area(e, db_session):
    d = e.m.DOMAINS[0]
    vector = await e.m.process_evidence(db_session, "Sam", d, "correct", "8")
    assert vector is not None and vector[d] > 0.5
    row = await _profile(db_session, e.m.SUBJECT_AREA)
    assert row.evidence_count == 1
    stored = decrypt_json(
        row.profile_enc,
        student_aad("mastery_profiles", "profile_enc", "Sam", e.m.SUBJECT_AREA),
        await student_keys.get_existing(db_session, "Sam"),
    )
    assert stored[d] > 0.5


@engines
@pytest.mark.asyncio
async def test_process_evidence_refuses_any_grade_but_8(e, db_session):
    for grade in ("7", "9", None):
        assert await e.m.process_evidence(db_session, "Sam", e.m.DOMAINS[0], "correct", grade) is None
    assert await _profile(db_session, e.m.SUBJECT_AREA) is None


@engines
@pytest.mark.asyncio
async def test_summary_is_none_until_there_is_real_evidence_and_the_router_serves_it(e, db_session):
    from routers.diagnostic import _SUMMARY_BUILDERS
    assert _SUMMARY_BUILDERS[e.m.SUBJECT_AREA] is e.summary
    assert await e.summary(db_session, "Sam") is None
    await e.m.process_evidence(db_session, "Sam", e.m.DOMAINS[0], "partial", "8")
    assert (await e.summary(db_session, "Sam"))["subject_area"] == e.m.SUBJECT_AREA


@engines
@pytest.mark.asyncio
async def test_a_grade_8_lesson_writes_both_the_profile_and_the_work_ledger(e, db_session):
    assert await e.recorder(db_session, None, _config(e.subject), e.subject,
                            {"domain": e.m.DOMAINS[0], "outcome": "correct", "speed": "brisk"}) is True
    assert await _profile(db_session, e.m.SUBJECT_AREA) is not None
    ledger = await _ledger(db_session, e.m.SUBJECT_AREA)
    assert len(ledger) == 1


@engines
@pytest.mark.asyncio
async def test_grade_7_is_refused_and_writes_nothing(e, db_session):
    assert await e.recorder(db_session, None, _grade7(), e.subject,
                            {"domain": e.m.DOMAINS[0], "outcome": "correct"}) is False
    assert await _profile(db_session, e.m.SUBJECT_AREA) is None
    assert await _ledger(db_session, e.m.SUBJECT_AREA) == []
    assert e.note(_grade7(), e.subject) == ""


@engines
@pytest.mark.asyncio
async def test_the_recorder_is_gated_to_its_own_subject(e, db_session):
    for subject in (Subject.mathematics, Subject.science, Subject.spanish,
                    Subject.computing, Subject.movement_health):
        if subject == e.subject:
            continue
        assert await e.recorder(db_session, None, _config(e.subject), subject,
                                {"domain": e.m.DOMAINS[0], "outcome": "correct"}) is False
        assert e.note(_config(e.subject), subject) == ""
    assert await _profile(db_session, e.m.SUBJECT_AREA) is None


@engines
@pytest.mark.asyncio
async def test_a_domain_outside_the_scope_writes_nothing(e, db_session):
    assert await e.recorder(db_session, None, _config(e.subject), e.subject,
                            {"domain": "fitness_level", "outcome": "correct"}) is False
    assert await _ledger(db_session, e.m.SUBJECT_AREA) == []


@engines
@pytest.mark.asyncio
async def test_a_demo_session_reaches_the_ledger_and_never_the_mastery_profile(e, monkeypatch):
    recorded = []

    async def _fake(code, area, skill, outcome, ev=None):
        recorded.append((code, area, skill, outcome))

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fake)
    monkeypatch.setattr(e.m, "process_evidence", lambda *a: pytest.fail("demo reached mastery"))
    assert await e.recorder(None, "ABC123", _config(e.subject), e.subject,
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
    assert _tool(e)["input_schema"]["properties"]["domain"]["enum"] == list(e.m.DOMAINS)


@engines
def test_the_curation_gate_and_outcomes_report_know_the_area(e):
    from services.content_curation import known_skill_ids
    from services.outcomes_evidence import CALIBRATION_THRESHOLDS
    assert set(e.m.DOMAINS) <= known_skill_ids()
    assert CALIBRATION_THRESHOLDS[e.m.SUBJECT_AREA] == e.m.CALIBRATION_THRESHOLD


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


async def _run_turn(e, config, db, demo_code=None):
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
            config=config, subject=e.subject, history=[],
            child_message="ready", db=db, demo_code=demo_code,
        ):
            pass
    return captured


@engines
@pytest.mark.asyncio
async def test_the_real_grade_8_turn_carries_the_note_and_dispatches_the_tool(e, db_session):
    """Asserts the CALL SITES rather than the callees: the subject prompt the
    model is actually handed carries the check-in note, and a tool call the
    model emits reaches the engine through the real dispatch loop and lands
    in the database."""
    captured = await _run_turn(e, _config(e.subject), db_session)
    assert e.tag in _json.dumps(captured.get("system", []))
    row = await _profile(db_session, e.m.SUBJECT_AREA)
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
    assert len(await _ledger(db_session, e.m.SUBJECT_AREA)) == 1


@engines
@pytest.mark.asyncio
async def test_the_real_grade_7_turn_has_no_note_and_records_nothing(e, db_session):
    captured = await _run_turn(e, _grade7(), db_session)
    assert e.tag not in _json.dumps(captured.get("system", []))
    assert await _profile(db_session, e.m.SUBJECT_AREA) is None
    assert await _ledger(db_session, e.m.SUBJECT_AREA) == []


# ── The switch (NEW_EVIDENCE_ENGINES_ENABLED): on by default, can be turned off

def test_the_engines_ship_on_by_default_and_read_the_shared_switch(monkeypatch):
    from core.config import Settings
    from services.diagnostic import course_engine
    assert Settings.model_fields["new_evidence_engines_enabled"].default is True
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert course_engine.engines_enabled() is False
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    assert course_engine.engines_enabled() is True


@engines
@pytest.mark.asyncio
async def test_on_by_default_a_real_grade_8_turn_records_without_any_override(e, db_session, monkeypatch):
    """No fixture forcing it: the shipped default alone records."""
    from core.config import Settings
    monkeypatch.setattr(settings, "new_evidence_engines_enabled",
                        Settings.model_fields["new_evidence_engines_enabled"].default)
    captured = await _run_turn(e, _config(e.subject), db_session)
    assert e.tag in _json.dumps(captured.get("system", []))
    assert await _profile(db_session, e.m.SUBJECT_AREA) is not None


@engines
@pytest.mark.asyncio
async def test_switched_off_a_real_grade_8_turn_has_no_note_and_writes_nothing(e, db_session, monkeypatch):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    captured = await _run_turn(e, _config(e.subject), db_session)
    assert e.tag not in _json.dumps(captured.get("system", []))
    assert await _profile(db_session, e.m.SUBJECT_AREA) is None
    assert await _ledger(db_session, e.m.SUBJECT_AREA) == []


@engines
@pytest.mark.asyncio
async def test_switched_off_the_recorder_refuses_even_the_demo_ledger(e, db_session, monkeypatch):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    recorded = []

    async def _fake(*a, **k):
        recorded.append(a)

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fake)
    tool_input = {"domain": e.m.DOMAINS[0], "outcome": "correct"}
    assert await e.recorder(db_session, None, _config(e.subject), e.subject, tool_input) is False
    assert await e.recorder(None, "ABC123", _config(e.subject), e.subject, tool_input) is False
    assert recorded == []
    assert await e.m.process_evidence(db_session, "Sam", e.m.DOMAINS[0], "correct", "8") is None
    assert await _ledger(db_session, e.m.SUBJECT_AREA) == []
    assert e.note(_config(e.subject), e.subject) == ""


@engines
@pytest.mark.asyncio
async def test_switched_off_no_summary_is_served_even_for_stored_evidence(e, db_session, monkeypatch):
    await e.m.process_evidence(db_session, "Sam", e.m.DOMAINS[0], "correct", "8")
    assert await e.summary(db_session, "Sam") is not None
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert await e.summary(db_session, "Sam") is None


# ── The public demo: the same scoring path, through the shared recorders ──

@engines
@pytest.mark.asyncio
async def test_a_real_demo_turn_reaches_the_demo_ledger_and_never_mastery(e, monkeypatch):
    """The demo has no demo-side code for these engines: a demo lesson turn
    reaches the same recorder through the real dispatch loop, which writes
    the demo work ledger (shown on the demo's ledger card) and never a
    mastery estimate, exactly as for the other observational engines."""
    recorded = []

    async def _fake(code, area, skill, outcome, ev=None):
        recorded.append((code, area, skill, outcome))

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fake)
    monkeypatch.setattr(e.m.ENGINE.__class__, "process_evidence",
                        lambda *a, **k: pytest.fail("demo reached mastery"))
    captured = await _run_turn(e, _config(e.subject), None, demo_code="ABC123")
    assert e.tag in _json.dumps(captured.get("system", []))
    assert recorded == [("ABC123", e.m.SUBJECT_AREA, e.m.DOMAINS[0], "correct")]
