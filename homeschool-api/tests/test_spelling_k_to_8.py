"""Spelling is taught and recorded at an appropriate level for every grade
from kindergarten to 8 (owner requirement 2026-12-10), and for none of 9-12
(owner decision 2026-12-08). Function AND invocation:

* kindergarten's early spelling is in the K-2 spelling domain, offered by
  Bede's check-in through the real prompt builder, recorded through the real
  recorder, and its Sound Time invitation follows the existing gates;
* every grade 3-8's check-in note offers a spelling domain with that grade's
  own level line, and the recorder accepts exactly those;
* grades 9-12 are offered and record no spelling.

Each guard was verified by breaking it (see the pull request).
"""
import pytest
from sqlalchemy import select

from core.config import settings
from core.database import SkillActivityLog
from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service, k2_practice
from services.diagnostic import literacy
from tests.diagnostic.test_k2_literacy import _config as _early_config, _ledger, _stored, db_session  # noqa: F401

SPELLING_3_8 = {"spelling_patterns", "spelling_homophones"}


@pytest.fixture(autouse=True)
def _engines_on(monkeypatch):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    k2_practice._offered.clear()
    yield
    k2_practice._offered.clear()


def _config(grade: str, stage: GradeStage, **kw) -> SessionConfig:
    base = dict(student_name="Wren", grade=grade, grade_stage=stage,
                subjects=[Subject.morning_time, Subject.language_arts, Subject.living_books])
    base.update(kw)
    return SessionConfig(**base)


def _stage(grade: str) -> GradeStage:
    from models.schemas import grade_to_stage
    return grade_to_stage(grade)


# ── Every grade has a level line, 9-12 none ──────────────────────────────────

def test_every_grade_k_to_8_has_its_own_spelling_level_line_and_9_to_12_none():
    for grade in ("K", "1", "2", "3", "4", "5", "6", "7", "8"):
        assert ai_service._spelling_level_line(grade).startswith("At this"), grade
    lines = [ai_service._spelling_level_line(g) for g in ("K", "1", "2", "3", "4", "5", "6", "7", "8")]
    assert len(set(lines)) == 9, "a grade's level line must be its own, not another grade's"
    for grade in ("9", "10", "11", "12", "", "13"):
        assert ai_service._spelling_level_line(grade) == ""
    # A line only ever names a domain that grade records.
    for grade in ("K", "1", "2", "3", "4", "5", "6", "7", "8"):
        line = ai_service._spelling_level_line(grade)
        recordable = set(literacy.recordable_domains(grade))
        import re
        for named in re.findall(r"`(\w+)`", line):
            assert named in recordable, (grade, named)


def test_the_kindergarten_line_asks_for_sounds_and_their_letters_never_a_conventional_spelling():
    line = ai_service._spelling_level_line("K")
    assert "sounds and their letters" in line and "invented spelling" in line
    assert "never a conventional spelling" in line


# ── Kindergarten: the check-in offers and records spelling ───────────────────

@pytest.mark.parametrize("subject", [Subject.language_arts, Subject.living_books])
def test_the_kindergarten_check_in_lists_k2_spelling_and_its_level_line(subject):
    note = ai_service._literacy_checkin_note(_early_config("K"), subject)
    assert "k2_spelling (Spelling short words)" in note
    assert ai_service._spelling_level_line("K").strip() in note
    # The reading it never offers: decoding is phonics', K-8 ids are not K's.
    assert "spelling_patterns" not in note.replace(ai_service._spelling_level_line("K"), "")


@pytest.mark.asyncio
async def test_kindergarten_spelling_evidence_is_recorded_by_the_real_recorder(db_session):
    config = _early_config("K")
    assert await ai_service._record_literacy_evidence(
        db_session, None, config, Subject.language_arts, {"domain": "k2_spelling", "outcome": "correct"}) is True
    row, vector = await _stored(db_session)
    assert vector["k2_spelling"] > 0.5 and set(vector) == set(literacy.EARLY_DOMAINS)
    assert [r.skill_id for r in await _ledger(db_session)] == ["k2_spelling"]
    # Not in a subject the check-in does not reach.
    assert await ai_service._record_literacy_evidence(
        db_session, None, config, Subject.mathematics, {"domain": "k2_spelling", "outcome": "correct"}) is False


@pytest.mark.asyncio
async def test_kindergarten_spelling_is_turned_away_when_the_judged_check_ins_are_off(db_session, monkeypatch):
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert await ai_service._record_literacy_evidence(
        db_session, None, _early_config("K"), Subject.language_arts,
        {"domain": "k2_spelling", "outcome": "correct"}) is False
    assert ai_service._literacy_checkin_note(_early_config("K"), Subject.language_arts) == ""


# ── Kindergarten's Sound Time invitation keeps the existing gates ────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("subject,expected", [
    (Subject.language_arts, True), (Subject.living_books, True),
    (Subject.history, False), (Subject.mathematics, False), (Subject.morning_time, False),
])
async def test_sound_time_is_offered_at_kindergarten_only_in_language_arts_or_living_books(subject, expected):
    config = _config("K", GradeStage.foundations,
                     subjects=[Subject.morning_time, Subject.language_arts, Subject.living_books,
                               Subject.history, Subject.mathematics])
    import re
    note = " ".join((await ai_service._build_subject_prompt(config, subject, session_id="s")).split())
    found = re.search(r"offered a short practice round in: ([a-z_, ]+)\.", note)
    assert ("phonics" in (found.group(1).split(", ") if found else [])) is expected
    assert ai_service._practice_allowed(config, subject, None, [], "phonics", session_id="s") is expected


@pytest.mark.asyncio
async def test_sound_time_follows_the_childs_practice_setting_at_kindergarten():
    for setting, expected in (("todays_subjects", True), ("off", False), ("approved_only", False)):
        config = _config("K", GradeStage.foundations, practice_offers=setting)
        assert ("<practice>" in await ai_service._build_subject_prompt(
            config, Subject.language_arts, session_id="s")) is expected, setting


# ── Grades 3-8: each grade's check-in offers and records spelling ────────────

@pytest.mark.parametrize("grade", ["3", "4", "5", "6", "7", "8"])
@pytest.mark.parametrize("subject", [Subject.language_arts, Subject.living_books])
def test_each_grade_3_to_8_check_in_offers_spelling_at_its_own_level(grade, subject):
    config = _config(grade, _stage(grade))
    note = ai_service._literacy_checkin_note(config, subject)
    for domain in SPELLING_3_8:
        assert f"{domain} (" in note, (grade, domain)
    assert ai_service._spelling_level_line(grade).strip() in note
    # Grade 3-8 is never offered a K-2 domain.
    assert "k2_spelling" not in note.replace(ai_service._spelling_level_line(grade), "")


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", ["3", "4", "5", "6", "7", "8"])
async def test_each_grade_3_to_8_records_its_spelling_domains(db_session, grade):
    config = _config(grade, _stage(grade), student_name="Wren")
    for domain in sorted(SPELLING_3_8):
        assert await ai_service._record_literacy_evidence(
            db_session, None, config, Subject.language_arts, {"domain": domain, "outcome": "correct"}) is True, (grade, domain)
    _row, vector = await _stored(db_session)
    assert all(vector[d] > 0.5 for d in SPELLING_3_8)
    # Never a K-2 spelling id at these grades.
    assert await ai_service._record_literacy_evidence(
        db_session, None, config, Subject.language_arts, {"domain": "k2_spelling", "outcome": "correct"}) is False


# ── Grades 9-12: intentionally not assessed ──────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("grade", ["9", "10", "11", "12"])
async def test_grades_9_to_12_are_neither_offered_nor_record_spelling(db_session, grade):
    config = _config(grade, _stage(grade))
    note = ai_service._literacy_checkin_note(config, Subject.language_arts)
    for domain in SPELLING_3_8 | {literacy.EARLY_SPELLING_DOMAIN}:
        assert f"{domain} (" not in note, (grade, domain)
        assert domain not in literacy.recordable_domains(grade)
        assert await ai_service._record_literacy_evidence(
            db_session, None, config, Subject.language_arts, {"domain": domain, "outcome": "correct"}) is False
    assert ai_service._spelling_level_line(grade) == ""
    assert (await _ledger(db_session)) == []


def test_the_coverage_script_reports_spelling_at_each_grade_from_the_same_code():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "evidence_coverage.py"
    import sys
    spec = importlib.util.spec_from_file_location("evidence_coverage_for_spelling", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses look the module up by name
    spec.loader.exec_module(mod)
    by_grade = mod.spelling_coverage()
    assert by_grade["K"]["routes"] == ["round", "check_in", "marked_quiz"]
    assert by_grade["5"]["routes"] == ["check_in", "marked_quiz"]
    assert by_grade["10"]["status"] == "intentionally not assessed"
