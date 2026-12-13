"""
Kindergarten to grade 2 in the reading-and-spelling record
(services/diagnostic/literacy.py's EARLY_DOMAINS).

Before this band, nothing recorded whether a K-2 child understood a story
read to them, and nothing recorded a young child's spelling: phonics.py
measures decoding and literacy.py began at grade 3. These tests pin:

1. The band: additive ``k2_`` ids that collide with nothing (K-8, 9-12 or
   phonics), chosen from the GRADE, with spelling from grade 1 only.
2. The refusals: no id, label, hint or summary measures enjoyment, effort,
   character or faith.
3. The record path: the real recorder, a K-2 learner refused a 3-8 domain,
   promotion keeping the K-2 values, the demo writing the ledger only.
4. The prompt and the invocation: the real subject prompt lists exactly the
   grade's K-2 domains, and a real stream_tutor_response turn records a K-2
   observation and drops a 3-8 domain for a K-2 learner.
"""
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
from services import ai_service
from services.diagnostic import literacy, phonics
from tests.diagnostic.test_upper_school_reading import _turn

EARLY = literacy.EARLY_DOMAINS
COMPREHENSION = literacy.EARLY_COMPREHENSION_DOMAINS
READING_SUBJECTS = (Subject.language_arts, Subject.living_books)


@pytest.fixture(autouse=True)
def _engines_on(request, monkeypatch):
    """Bede's model-judged K-2 check-in is switched by
    NEW_EVIDENCE_ENGINES_ENABLED (on by default, owner ruling 2026-12-10;
    the operator can turn it off). Every test here runs with it on, except
    those marked `engines_off`, which pin what turning it off does."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled",
                        request.node.get_closest_marker("engines_off") is None)


def _config(grade="1", **kw) -> SessionConfig:
    base = dict(student_name="Wren", grade=grade, grade_stage=GradeStage.foundations)
    base.update(kw)
    return SessionConfig(**base)


# ── The band ─────────────────────────────────────────────────────────────

def test_the_band_is_comprehension_of_a_story_heard_and_spelling():
    assert set(COMPREHENSION) == {
        "k2_story_details", "k2_retelling_sequence", "k2_story_vocabulary", "k2_story_connections"}
    assert literacy.EARLY_SPELLING_DOMAIN == "k2_spelling"
    assert set(EARLY) == set(COMPREHENSION) | {"k2_spelling"}


def test_ids_are_namespaced_and_collide_with_nothing():
    assert all(d.startswith("k2_") for d in EARLY)
    assert not set(EARLY) & set(literacy.DOMAINS)
    assert not set(EARLY) & set(literacy.UPPER_DOMAINS)
    # Decoding stays the phonics record's alone.
    assert not set(EARLY) & set(phonics.DOMAINS)
    for domain in EARLY:
        assert literacy.DOMAIN_LABELS[domain].strip() and literacy.DOMAIN_CHECKIN_HINTS[domain].strip()
        assert len(domain) <= 60  # RecordLiteracyEvidenceInput.domain
    assert list(literacy.ALL_DOMAINS[-len(EARLY):]) == list(EARLY)


@pytest.mark.parametrize("grade", ["K", "k", "0", "1", "2"])
def test_kindergarten_to_grade_2_record_comprehension_and_spelling(grade):
    # Spelling from kindergarten (owner requirement 2026-12-10): sounds to
    # letters there, short words from grade 1, one id for all three.
    assert literacy.recordable_domains(grade) == EARLY
    assert set(literacy.new_vector(grade)) == set(EARLY)


@pytest.mark.parametrize("grade", ["3", "5", "8", None, ""])
def test_grades_3_8_and_no_grade_are_unchanged(grade):
    assert literacy.recordable_domains(grade) == literacy.DOMAINS
    assert set(literacy.new_vector(grade)) == set(literacy.DOMAINS)


@pytest.mark.parametrize("grade", ["K", "1", "2"])
def test_a_k2_vector_never_carries_another_bands_ids(grade):
    vector = literacy.new_vector(grade)
    assert all(d.startswith("k2_") for d in vector)
    for domain in literacy.DOMAINS + literacy.UPPER_DOMAINS:
        updated, updates = literacy.apply_evidence(
            vector, domain, "correct", allowed=literacy.recordable_domains(grade))
        assert updates == [] and updated == vector


def test_the_summary_shows_the_k2_rows_in_developmental_order():
    vector = literacy.new_vector("1")
    vector["k2_story_connections"] = 0.05   # much lower, but last
    vector["k2_story_details"] = 0.45       # weak, and earlier
    view = literacy.build_summary_view(vector, "Wren", 10, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [f"literacy.{d}" for d in EARLY]
    assert all(d["skills"][0]["grade_band"] == "K-2" for d in view["domains"])
    assert view["next_steps"][0]["skill_id"] == "literacy.k2_spelling"
    vector["k2_spelling"] = 0.95
    view = literacy.build_summary_view(vector, "Wren", 10, "x")
    assert view["next_steps"][0]["skill_id"] == "literacy.k2_story_details"
    # Kindergarten shows the same spelling row, first, as grades 1 and 2.
    k_view = literacy.build_summary_view(literacy.new_vector("K"), "Wren", 1, "x")
    assert [d["skills"][0]["skill_id"] for d in k_view["domains"]] == [f"literacy.{d}" for d in EARLY]


def test_a_k8_summary_is_unchanged():
    view = literacy.build_summary_view(literacy.new_vector("4"), "Wren", 1, "x")
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [f"literacy.{d}" for d in literacy.DOMAINS]
    assert all(d["skills"][0]["grade_band"] == "" for d in view["domains"])


def test_a_moved_up_vector_keeps_its_k2_values_and_shows_the_k8_rows():
    stored = {"k2_story_details": 0.9, "k2_spelling": 0.7, "inference": 0.6}
    restored = literacy._restored(stored)
    assert restored["k2_story_details"] == 0.9 and restored["k2_spelling"] == 0.7
    assert set(literacy.DOMAINS) <= set(restored)
    view = literacy.build_summary_view(restored, "Wren", 3, "x")
    assert {d["skills"][0]["skill_id"].split(".", 1)[1] for d in view["domains"]} == set(literacy.DOMAINS)
    # A K-2-only vector stays K-2-only.
    assert set(literacy._restored({"k2_story_details": 0.4, "junk": 1})) == {"k2_story_details"}


# ── The refusals ─────────────────────────────────────────────────────────

def _band_text() -> str:
    parts = []
    for domain in EARLY:
        parts += [domain, literacy.DOMAIN_LABELS[domain], literacy.DOMAIN_CHECKIN_HINTS[domain]]
    view = literacy.build_summary_view(literacy.new_vector("1"), "Wren", 1, "x")
    parts.append(repr(view))
    return " ".join(parts).lower()


def test_nothing_in_the_band_measures_enjoyment_effort_character_or_faith():
    text = _band_text()
    for word in literacy.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert word not in text, word


@pytest.mark.parametrize("synonym", [
    "enjoyment of the story", "liked the story", "favorite character", "loves reading",
    "effort shown", "good behaviour", "faith response", "prayerfulness", "clever reader",
])
def test_the_forbidden_list_is_wide_enough_to_catch_the_obvious_synonyms(synonym):
    assert any(word in synonym for word in literacy.FORBIDDEN_DOMAIN_SUBSTRINGS), synonym


def test_the_note_and_the_tool_refuse_enjoyment_effort_and_faith_in_words_the_model_reads():
    note = ai_service._literacy_checkin_note(_config("1"), Subject.living_books)
    assert "Never record whether\nthey enjoyed the story" in note
    assert "how hard they tried, or anything about their faith" in note
    assert "Do NOT quiz the child" in note
    tool = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "record_literacy_evidence")
    assert "Never record whether the child enjoyed the story" in tool["description"]
    assert tool["input_schema"]["properties"]["domain"]["enum"] == list(literacy.ALL_DOMAINS)


def test_the_ledger_and_the_curation_gate_know_every_k2_domain():
    from services.content_curation import known_skill_ids
    assert set(EARLY) <= known_skill_ids()
    for domain in EARLY:
        assert ai_service._work_label("literacy", domain) == literacy.DOMAIN_LABELS[domain]


# ── The record path ──────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    async with factory() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    await engine.dispose()


async def _stored(db, name="Wren"):
    row = (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == "literacy"))).scalar_one_or_none()
    if row is None:
        return None, None
    vector = decrypt_json(
        row.profile_enc, student_aad("mastery_profiles", "profile_enc", name, "literacy"),
        await student_keys.get_existing(db, name))
    return row, vector


async def _ledger(db):
    return (await db.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == "literacy"))).scalars().all()


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", READING_SUBJECTS)
async def test_a_k2_observation_reaches_the_engine_the_ledger_and_the_summary(db_session, subject):
    assert await ai_service._record_literacy_evidence(
        db_session, None, _config("1"), subject,
        {"domain": "k2_retelling_sequence", "outcome": "correct"}) is True
    row, vector = await _stored(db_session)
    assert row.evidence_count == 1 and vector["k2_retelling_sequence"] > 0.5
    assert set(vector) == set(EARLY)
    assert len(await _ledger(db_session)) == 1
    summary = await literacy.get_literacy_summary(db_session, "Wren")
    assert [d["skills"][0]["skill_id"] for d in summary["domains"]] == [f"literacy.{d}" for d in EARLY]
    assert summary["practice_answers"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,subject,domain", [
    ("1", Subject.living_books, "inference"),             # a 3-8 domain at K-2
    ("2", Subject.language_arts, "spelling_patterns"),
    ("3", Subject.language_arts, "k2_spelling"),          # a K-2 spelling domain at 3-8
    ("9", Subject.language_arts, "spelling_patterns"),    # 9-12 spelling is intentionally not assessed
    ("1", Subject.language_arts, "letter_sound"),         # decoding is phonics'
    ("1", Subject.language_arts, "hs_close_reading"),
    ("1", Subject.mathematics, "k2_story_details"),       # not a reading subject
    ("4", Subject.living_books, "k2_story_details"),      # a K-2 domain at 3-8
])
async def test_other_band_evidence_is_turned_away(db_session, grade, subject, domain):
    stage = GradeStage.core_mastery if grade == "4" else GradeStage.foundations
    assert await ai_service._record_literacy_evidence(
        db_session, None, _config(grade, grade_stage=stage), subject,
        {"domain": domain, "outcome": "correct"}) is False
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", [Subject.morning_time, Subject.scripture, Subject.saints])
async def test_no_comprehension_is_recorded_in_morning_time_scripture_or_saints(db_session, subject):
    """Owner ruling: narration scoring stays out of Morning Time, Scripture
    and Saints. Neither the note nor the recorder reaches those subjects,
    even when a story is retold there."""
    config = _config("1", subjects=[subject])
    assert ai_service._literacy_checkin_note(config, subject) == ""
    prompt = await ai_service._build_subject_prompt(config, subject)
    assert "<literacy_checkin>" not in prompt
    for domain in EARLY:
        assert await ai_service._record_literacy_evidence(
            db_session, None, config, subject, {"domain": domain, "outcome": "correct"}) is False
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []


@pytest.mark.asyncio
async def test_an_unrecognised_grade_filed_under_k2_records_nothing(db_session):
    """grade_to_stage files an unknown grade under K-2. Such a learner must
    never be offered or recorded against the K-8 domains."""
    config = _config("Pre-K")
    assert ai_service._literacy_checkin_note(config, Subject.living_books) == ""
    for domain in ("inference", "k2_story_details"):
        assert await ai_service._record_literacy_evidence(
            db_session, None, config, Subject.living_books, {"domain": domain, "outcome": "correct"}) is False
    assert await _ledger(db_session) == []


@pytest.mark.asyncio
async def test_moving_up_keeps_the_k2_record(db_session):
    await literacy.process_evidence(db_session, "Wren", "k2_story_details", "correct", grade="K")
    _, k = await _stored(db_session)
    assert set(k) == set(EARLY)
    await literacy.process_evidence(db_session, "Wren", "k2_spelling", "correct", grade="1")
    _, one = await _stored(db_session)
    assert one["k2_story_details"] == k["k2_story_details"] and set(one) == set(EARLY)
    await literacy.process_evidence(db_session, "Wren", "inference", "correct", grade="3")
    row, three = await _stored(db_session)
    assert row.evidence_count == 3
    assert {d: three[d] for d in EARLY} == one
    assert set(literacy.DOMAINS) <= set(three)


@pytest.mark.asyncio
async def test_practice_flags_skip_the_boost_and_the_count(db_session):
    await literacy.process_evidence(
        db_session, "Wren", "k2_spelling", "correct", weight=0.5, grade="2",
        skip_calibration_boost=True, count_toward_calibration=False)
    row, vector = await _stored(db_session)
    assert row.evidence_count == 0 and vector["k2_spelling"] == pytest.approx(0.75)
    # Without the flags, the same call keeps the boost and counts, as before.
    await literacy.process_evidence(db_session, "Wren", "k2_story_details", "correct", weight=0.5, grade="2")
    row, vector = await _stored(db_session)
    assert row.evidence_count == 1 and vector["k2_story_details"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_the_k2_demo_writes_the_ledger_only(monkeypatch):
    seen = []

    async def _demo(code, area, domain, outcome, ev):
        seen.append((area, domain))

    async def _never(*a, **k):
        pytest.fail("the demo wrote a mastery estimate")

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _demo)
    monkeypatch.setattr("services.diagnostic.literacy.process_evidence", _never)
    assert await ai_service._record_literacy_evidence(
        None, "ABC123", _config("K"), Subject.living_books,
        {"domain": "k2_story_vocabulary", "outcome": "correct"}) is True
    assert await ai_service._record_literacy_evidence(
        None, "ABC123", _config("K"), Subject.living_books,
        {"domain": "vocabulary", "outcome": "correct"}) is False
    assert seen == [("literacy", "k2_story_vocabulary")]


# ── The prompt ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("grade", ["K", "1", "2"])
@pytest.mark.parametrize("subject", READING_SUBJECTS)
async def test_the_real_subject_prompt_lists_exactly_the_grades_k2_domains(grade, subject):
    prompt = await ai_service._build_subject_prompt(_config(grade), subject)
    assert "<literacy_checkin>" in prompt
    for domain in literacy.ALL_DOMAINS:
        listed = f"  - {domain} (" in prompt
        assert listed == (domain in literacy.recordable_domains(grade)), (grade, domain)


@pytest.mark.asyncio
async def test_only_reading_subjects_carry_the_k2_check_in():
    for subject in (Subject.mathematics, Subject.science, Subject.history):
        prompt = await ai_service._build_subject_prompt(_config("1"), subject)
        assert "<literacy_checkin>" not in prompt


@pytest.mark.asyncio
async def test_a_3_8_prompt_lists_no_k2_domain():
    prompt = await ai_service._build_subject_prompt(
        _config("4", grade_stage=GradeStage.core_mastery), Subject.living_books)
    assert "<literacy_checkin>" in prompt and "k2_" not in prompt


# ── The invocation: the real turn, end to end ────────────────────────────

@pytest.mark.asyncio
async def test_the_real_turn_records_a_k2_comprehension_observation(db_session):
    system = await _turn(db_session, _config("1", subjects=[Subject.living_books]),
                         Subject.living_books, "record_literacy_evidence",
                         {"domain": "k2_story_details", "outcome": "correct"})
    assert "<literacy_checkin>" in system and "k2_story_details" in system
    row, vector = await _stored(db_session)
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
    assert vector["k2_story_details"] > 0.5 and set(vector) == set(EARLY)
    assert len(await _ledger(db_session)) == 1


@pytest.mark.asyncio
async def test_the_real_turn_refuses_a_3_8_domain_for_a_k2_learner(db_session):
    system = await _turn(db_session, _config("K", subjects=[Subject.language_arts]),
                         Subject.language_arts, "record_literacy_evidence",
                         {"domain": "inference", "outcome": "correct"})
    assert "<literacy_checkin>" in system and "  - inference (" not in system
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []


# ── NEW_EVIDENCE_ENGINES_ENABLED: the model-judged check-in's switch ─────

def test_the_judged_check_in_is_on_by_default():
    from core.config import Settings
    assert Settings.model_fields["new_evidence_engines_enabled"].default is True


@pytest.mark.engines_off
@pytest.mark.parametrize("grade", ["K", "1", "2"])
def test_off_there_is_no_k2_check_in_and_nothing_else_changes(grade):
    # The band itself is unchanged: only Bede's judged check-in is switched.
    assert literacy.recordable_domains(grade) == literacy.early_domains(grade) != ()
    assert ai_service._literacy_checkin_note(_config(grade), Subject.living_books) == ""
    assert "<literacy_checkin>" in ai_service._literacy_checkin_note(
        _config("4", grade_stage=GradeStage.core_mastery), Subject.living_books)


@pytest.mark.engines_off
@pytest.mark.asyncio
async def test_off_the_judged_recorder_records_nothing_but_the_band_still_records(db_session):
    for domain in EARLY:
        assert await ai_service._record_literacy_evidence(
            db_session, None, _config("1"), Subject.living_books, {"domain": domain, "outcome": "correct"}) is False
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []
    # Code-checked spelling and a teacher's marks reach the engine either way.
    assert await literacy.process_evidence(db_session, "Wren", "k2_spelling", "correct", grade="1") is not None
    assert await literacy.get_literacy_summary(db_session, "Wren") is not None


@pytest.mark.engines_off
@pytest.mark.asyncio
async def test_off_the_real_turn_carries_no_check_in_and_records_nothing(db_session):
    system = await _turn(db_session, _config("1", subjects=[Subject.living_books]),
                         Subject.living_books, "record_literacy_evidence",
                         {"domain": "k2_story_details", "outcome": "correct"})
    assert "<literacy_checkin>" not in system
    assert (await _stored(db_session))[0] is None
    assert await _ledger(db_session) == []
