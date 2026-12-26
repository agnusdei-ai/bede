"""
services/outcomes_evidence.py and scripts/outcomes_evidence.py: a counts-only
evidence report from ONE child's parent export.

The main fixture writes a child's records through the product's own code paths
(process_evidence, literacy.process_evidence, record_activity, the Practice
Coach confirmation route, record_prompt_recommendation) into a real SQLite
database, then runs the REAL exporter (services/student_export.py) and feeds
its output, round-tripped through JSON exactly as a saved file would be, to
the report. Only rows no public writer can produce without a model call
(Essay Studio proposals, a saved transcript, a formation record) are inserted
directly, encrypted with the same AAD their writers use.

Sentinel strings are planted in the child's name, a transcript, an essay
proposal's quoted words and a quiz answer; none may reach the output.
"""
import importlib.util
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import student_keys
from core.config import settings
from core.database import (
    Base,
    EssayProposal,
    FormationRecord,
    SessionTranscript,
    StudentConfig,
)
from core.encryption import encrypt_json, student_aad
from models.practice import ConfirmAssessmentRequest, GradedAssessment
from models.schemas import GradeStage, SessionConfig, Subject
from routers import practice as practice_router
from routers.pod import _config_aad
from routers.transcripts import _row_aad
from services import outcomes_evidence as oe

ROOT = Path(__file__).resolve().parent.parent
NAME = "Qzxname Sentinel"
SECRETS = ("Qzxname", "TRANSCRIPTSECRET", "ESSAYSECRET", "QUIZSECRET", "FORMATIONSECRET")
PARENT = {"role": "parent"}


def _cli():
    spec = importlib.util.spec_from_file_location("outcomes_evidence_cli", ROOT / "scripts" / "outcomes_evidence.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        key = await student_keys.get_or_create(session, NAME)
        config = SessionConfig(student_name=NAME, grade="4", grade_stage=GradeStage.core_mastery,
                               subjects=[Subject.mathematics, Subject.language_arts])
        session.add(StudentConfig(student_name=NAME, config_enc=encrypt_json(
            config.model_dump(), _config_aad(NAME), key)))
        await session.commit()
        yield session
    await engine.dispose()


QUIZ = GradedAssessment.model_validate({"subject": "math", "sections": [{"label": "Quiz", "items": [
    {"number": 1, "prompt": "7 × 8 =", "student_response": "56 QUIZSECRET", "teacher_mark": "correct"},
    {"number": 2, "prompt": "27 + 15 =", "student_response": "32", "teacher_mark": "incorrect"},
    {"number": 3, "prompt": "3/4 - 1/8 =", "student_response": "5/8", "teacher_mark": "correct"},
    {"number": 4, "prompt": "6 × 7 =", "student_response": "42?", "teacher_mark": "partial"},
]}]})


async def _seed(db):
    from services.adaptive_evidence import record_prompt_recommendation
    from services.adaptive_learning import POLICY_VERSION, InstructionalDecision
    from services.diagnostic import literacy, process_evidence
    from services.diagnostic.activity import record_activity

    # Live math evidence: one skill driven to secure, another kept a gap.
    for _ in range(8):
        await process_evidence(db, NAME, "probe.oa.multiplication_facts", "correct", 1.0, "3-5")
        await record_activity(db, NAME, "mathematics", "oa.multiplication_facts", "Multiplication facts", "correct")
    for _ in range(4):
        await process_evidence(db, NAME, "probe.nbt.add_within_100", "incorrect", 1.0, "3-5")
    # A non-math area: no per-update history is kept, only the estimate.
    for _ in range(6):
        await literacy.process_evidence(db, NAME, "vocabulary", "correct", grade="4")
    # Work in a faith subject area: must never be reported as an area.
    await record_activity(db, NAME, "scripture", "prayer.lord", "prayer", "correct")

    # An adaptive move, then later work on the same skill.
    from sqlalchemy import select

    from core.database import SkillActivityLog
    ids = [r for r in (await db.execute(select(SkillActivityLog.id).where(
        SkillActivityLog.skill_id == "oa.multiplication_facts"))).scalars()][:2]
    assert await record_prompt_recommendation(db, NAME, InstructionalDecision(
        policy_version=POLICY_VERSION, skill_id="oa.multiplication_facts", method="transfer",
        reason_code="two_unaided_completions", evidence_event_ids=tuple(ids)), parent_focus=False)
    await record_activity(db, NAME, "mathematics", "oa.multiplication_facts", "Multiplication facts", "correct")

    # A quiz the parent entered and confirmed, through the real route.
    await practice_router.enter_assessment(NAME, ConfirmAssessmentRequest(assessment=QUIZ), auth=PARENT, db=db)

    key = await student_keys.get_existing(db, NAME)
    # Essay Studio proposals in each state, with the parent's edits.
    def proposal(status, edits=None):
        pid = str(uuid.uuid4())
        payload = {"parts": [{"quote": "ESSAYSECRET words", "observation": "ESSAYSECRET"}],
                   "ratings": {"organization": "developing"}, "secure": False, "support": "guided"}
        decision = None if status == "pending" else {"status": status, "edits": edits or {}}
        db.add(EssayProposal(
            id=pid, student_name=NAME, draft_id=str(uuid.uuid4()), status=status,
            proposal_enc=encrypt_json(payload, student_aad("essay_proposals", "proposal_enc", NAME, pid), key),
            decision_enc=(encrypt_json(decision, student_aad("essay_proposals", "decision_enc", NAME, pid), key)
                          if decision else None),
        ))
    proposal("approved")
    proposal("pending")
    proposal("rejected")
    proposal("edited", {"ratings.organization": {"proposed": "developing", "chosen": "secure"},
                        "ratings.style": {"proposed": "secure", "chosen": "not_yet"},
                        "secure": {"proposed": False, "chosen": True}})
    # A saved lesson conversation.
    when = datetime.now(timezone.utc)
    db.add(SessionTranscript(
        student_name=NAME, session_date=when, subjects="mathematics", duration_minutes=20,
        transcript_enc=encrypt_json({"messages": [
            {"role": "assistant", "content": "What is seven eights?"},
            {"role": "user", "content": "TRANSCRIPTSECRET fifty-six"},
            {"role": "assistant", "content": "How did you know?"},
        ]}, _row_aad(NAME, when), key),
    ))
    # A formation record: never read.
    db.add(FormationRecord(student_name=NAME, local_date=date.today().isoformat(), subject="morning_time",
                           items_enc=encrypt_json({"items": ["FORMATIONSECRET prayer"]},
                                                  student_aad("formation_records", "items_enc", NAME,
                                                              date.today().isoformat(), "morning_time"), key)))
    await db.commit()


async def _export(db) -> dict:
    from services.student_export import export_student

    await _seed(db)
    return json.loads(json.dumps(await export_student(db, NAME)))


def _all_text(report: dict) -> str:
    return json.dumps(report) + oe.render_markdown(report)


# ── The real exporter, end to end ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_real_export_feeds_every_section(db):
    export = await _export(db)
    report = oe.build_report(export, as_of=date.today())

    areas = {a["area"]: a for a in report["progress"]["areas"]}
    assert set(areas) == {"mathematics", "literacy"}
    math = areas["mathematics"]
    assert math["per_update_history_kept"] is True
    assert math["skills_crossed_into_secure_in_window"] >= 1
    assert math["skills_secure_now"] == 1   # only the skill with its own logged evidence
    assert math["evidence_count_all_time"] >= 12
    assert math["calibrated"] is True and math["calibration_threshold"] == 5
    lit = areas["literacy"]
    assert lit["per_update_history_kept"] is False
    assert lit["skills_crossed_into_secure_in_window"] is None
    assert lit["calibrated"] is True

    # Everything happened today, so a crossing is inside thirty days.
    assert report["guarantee"]["status"] == oe.MET
    assert report["guarantee"]["first_secure_is_exact"] is True

    q = report["quiz_agreement"]
    assert q["confirmed_math_quizzes"] == 1
    assert q["table"]["secure_correct"] == 1        # 7 x 8: Bede secure, adult correct
    assert q["table"]["not_secure_incorrect"] == 1  # 27 + 15: Bede not secure, adult incorrect
    assert q["table"]["not_secure_correct"] == 1    # 3/4 - 1/8: no evidence before, adult correct
    assert q["partly_right_marks_left_out"] == 1
    assert q["optimistic"] is False

    s = report["socratic"]
    assert s["available"] is True
    assert s["summary"]["totals"]["bede_replies"] == 2
    assert "per_conversation" not in s["summary"]

    e = report["essay_studio"]
    assert e["proposals"] == {"approved": 1, "edited": 1, "rejected": 1, "pending": 1}
    assert e["domain_ratings_changed_by_parent"] == {"up": 1, "down": 1}
    assert e["secure_call_changed_by_parent"] == {"up": 1, "down": 0}

    ad = report["adaptive_trail"]
    assert ad["recorded_teaching_moves"] == 1
    assert ad["by_reason"] == {"two_unaided_completions": 1}
    assert ad["followed_by_later_work_on_the_same_skill"] == 1


@pytest.mark.asyncio
async def test_no_name_and_no_free_text_reach_the_output(db):
    export = await _export(db)
    text = _all_text(oe.build_report(export, as_of=date.today()))
    for secret in SECRETS:
        assert secret.lower() not in text.lower(), secret


@pytest.mark.asyncio
async def test_no_faith_word_reaches_the_output(db):
    export = await _export(db)
    assert export["tables"]["formation_records"], "the fixture must plant a formation record"
    report = oe.build_report(export, as_of=date.today())
    assert oe.faith_words_in(_all_text(report)) == []
    assert "formation" not in _all_text(report).lower()


def test_the_report_refuses_to_render_a_faith_word():
    with pytest.raises(oe.FaithWordInReport):
        oe.check_clean('{"area": "scripture"}')


def test_faith_words_cover_the_codebase_lists():
    from services import formation_record
    from services.diagnostic import science

    faith_in_science = {"faith", "spirit", "devotion", "creation", "creator", "god", "prayer", "worship", "reverence"}
    assert faith_in_science <= science.FORBIDDEN_DOMAIN_SUBSTRINGS
    for word in faith_in_science | {"devot", "devout", "piety", "pious", "prayed", "spiritual"}:
        assert any(f in word for f in oe.FAITH_WORDS), word
    assert {"devot", "devout", "piety", "pious", "prayed"} <= set(formation_record.FORBIDDEN_FIELD_SUBSTRINGS)


def test_only_the_allowlisted_tables_are_read():
    export = {"tables": {"formation_records": [{"x": 1}], "consent_records": [{}], "child_pins": [{}],
                         "voice_profile": [{}], "mastery_profiles": []}}
    assert set(oe.readable_tables(export)) == {"mastery_profiles"}
    assert not {"formation_records", "consent_records", "child_pins", "voice_profile"} & oe.READ_TABLES


def test_calibration_thresholds_are_the_engines_own():
    from routers.diagnostic import _SUMMARY_BUILDERS
    from services.diagnostic import literacy, mastery, phonics
    from services.essay_studio import ARGUMENT_CALIBRATION_THRESHOLD

    assert set(oe.CALIBRATION_THRESHOLDS) == set(_SUMMARY_BUILDERS) | {"argument"}
    assert oe.CALIBRATION_THRESHOLDS["mathematics"] is mastery.CALIBRATION_THRESHOLD
    assert oe.CALIBRATION_THRESHOLDS["phonics"] is phonics.CALIBRATION_THRESHOLD
    assert oe.CALIBRATION_THRESHOLDS["literacy"] is literacy.CALIBRATION_THRESHOLD
    assert oe.CALIBRATION_THRESHOLDS["argument"] is ARGUMENT_CALIBRATION_THRESHOLD


# ── Windows and the guarantee, on the real export with dates moved ───────────

def _shift(export: dict, days: int) -> dict:
    """Move every timestamp in the export by `days`."""
    out = json.loads(json.dumps(export))
    for rows in out["tables"].values():
        for row in rows:
            for col in ("observed_at", "completed_at", "created_at", "updated_at", "counted_at",
                        "session_date", "decided_at"):
                if isinstance(row.get(col), str):
                    t = oe._parse_time(row[col])
                    row[col] = (t + timedelta(days=days)).isoformat()
    return out


@pytest.mark.asyncio
async def test_a_window_before_the_work_shows_none_of_it(db):
    export = await _export(db)
    past = date.today() - timedelta(days=10)
    report = oe.build_report(export, window=oe.Window(past - timedelta(days=5), past), as_of=past)
    math = next(a for a in report["progress"]["areas"] if a["area"] == "mathematics")
    assert math["skills_crossed_into_secure_in_window"] == 0
    assert math["completed_work_in_window"] == 0
    assert report["quiz_agreement"]["confirmed_math_quizzes"] == 0
    assert report["essay_studio"]["decided"] == 0
    assert report["socratic"]["available"] is False
    assert report["adaptive_trail"]["recorded_teaching_moves"] == 0


@pytest.mark.asyncio
async def test_a_window_after_the_work_shows_none_of_it(db):
    export = await _export(db)
    later = date.today() + timedelta(days=3)
    report = oe.build_report(export, window=oe.Window(later, None), as_of=later)
    math = next(a for a in report["progress"]["areas"] if a["area"] == "mathematics")
    assert math["evidence_updates_in_window"] == 0
    assert math["completed_work_in_window"] == 0
    assert report["essay_studio"]["decided"] == 0


def _guarantee_export(work_days: list[int], crossing_day=None, bound_day=None) -> dict:
    start = datetime(2026, 9, 1, tzinfo=timezone.utc)
    tables = {"skill_activity_log": [
        {"id": i + 1, "subject_area": "mathematics", "skill_id": "s", "completed_at": (start + timedelta(days=d)).isoformat()}
        for i, d in enumerate(work_days)
    ], "diagnostic_evidence_log": [], "mastery_profiles": []}
    if crossing_day is not None:
        tables["diagnostic_evidence_log"].append({
            "subject_area": "mathematics", "observed_at": (start + timedelta(days=crossing_day)).isoformat(),
            "delta_enc": [{"skill_id": "oa.multiplication_facts", "prior": 0.7, "posterior": 0.85, "probe_id": "p"}],
        })
    if bound_day is not None:
        tables["mastery_profiles"].append({
            "subject_area": "literacy", "evidence_count": 4, "profile_enc": {"vocabulary": 0.9},
            "updated_at": (start + timedelta(days=bound_day)).isoformat(),
        })
    return {"tables": tables}


def test_guarantee_met_within_thirty_days():
    g = oe.section_guarantee(oe.readable_tables(_guarantee_export([0, 3], crossing_day=12)), date(2026, 12, 1))
    assert g["status"] == oe.MET and g["first_secure"] == "2026-09-13"


def test_guarantee_met_on_day_thirty_exactly():
    g = oe.section_guarantee(oe.readable_tables(_guarantee_export([0], crossing_day=30)), date(2026, 12, 1))
    assert g["status"] == oe.MET


def test_guarantee_not_met_when_the_first_crossing_is_late():
    g = oe.section_guarantee(oe.readable_tables(_guarantee_export([0], crossing_day=31)), date(2026, 12, 1))
    assert g["status"] == oe.NOT_MET and g["first_secure"] == "2026-10-02"


def test_guarantee_not_met_with_nothing_secure():
    g = oe.section_guarantee(oe.readable_tables(_guarantee_export([0, 10, 20])), date(2026, 12, 1))
    assert g["status"] == oe.NOT_MET and g["first_secure"] is None


def test_guarantee_too_early_before_day_thirty():
    g = oe.section_guarantee(oe.readable_tables(_guarantee_export([0, 5])), date(2026, 9, 20))
    assert g["status"] == oe.TOO_EARLY


def test_guarantee_too_early_with_no_work():
    g = oe.section_guarantee(oe.readable_tables({"tables": {}}), date(2026, 9, 20))
    assert g["status"] == oe.TOO_EARLY and g["first_activity"] is None


def test_guarantee_met_by_an_area_secure_at_an_early_update():
    g = oe.section_guarantee(oe.readable_tables(_guarantee_export([0], bound_day=20)), date(2026, 12, 1))
    assert g["status"] == oe.MET and g["first_secure_is_exact"] is False


def test_guarantee_cannot_tell_when_an_area_was_last_updated_late():
    g = oe.section_guarantee(oe.readable_tables(_guarantee_export([0], bound_day=50)), date(2026, 12, 1))
    assert g["status"] == oe.CANNOT_TELL


@pytest.mark.asyncio
async def test_the_real_export_is_too_early_then_met(db):
    export = await _export(db)
    # The crossing was on day zero: MET however early we look.
    assert oe.build_report(export, as_of=date.today())["guarantee"]["status"] == oe.MET
    # Move the evidence log forty days later than the first work: NOT MET.
    late = json.loads(json.dumps(export))
    for row in late["tables"]["diagnostic_evidence_log"]:
        row["observed_at"] = (oe._parse_time(row["observed_at"]) + timedelta(days=40)).isoformat()
    for row in late["tables"]["mastery_profiles"]:
        row["updated_at"] = (oe._parse_time(row["updated_at"]) + timedelta(days=40)).isoformat()
    g = oe.build_report(late, as_of=date.today() + timedelta(days=60))["guarantee"]
    assert g["status"] in (oe.NOT_MET, oe.CANNOT_TELL)
    # Literacy is secure now, last updated after day thirty: the date is unknowable.
    assert g["status"] == oe.CANNOT_TELL


# ── 2x2 limits ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_without_an_evidence_log_the_comparison_is_marked_optimistic(db):
    export = await _export(db)
    export["tables"]["diagnostic_evidence_log"] = []
    q = oe.build_report(export, as_of=date.today())["quiz_agreement"]
    assert q["optimistic"] is True
    assert q["table"]["secure_correct"] >= 1
    assert "optimistic" in oe.render_markdown(oe.build_report(export, as_of=date.today())).lower()


def test_the_estimate_is_read_from_before_the_quiz_counted():
    """Bede's estimate for 7 x 8 was 0.5 before the quiz; the quiz's own update
    took it to 0.9. The comparison must use 0.5 (not secure), never 0.9."""
    tables = {
        "practice_assessments": [{"id": 1, "status": "confirmed", "created_at": "2026-09-05T00:00:00",
                                  "detail_enc": QUIZ.model_dump(mode="json")}],
        "practice_evidence_marks": [{"assessment_id": 1, "counted_at": "2026-09-05T00:00:00"}],
        "diagnostic_evidence_log": [
            {"subject_area": "mathematics", "observed_at": "2026-09-01T00:00:00",
             "delta_enc": [{"skill_id": "oa.multiplication_facts", "prior": 0.4, "posterior": 0.5}]},
            {"subject_area": "mathematics", "observed_at": "2026-09-05T00:00:01",
             "delta_enc": [{"skill_id": "oa.multiplication_facts", "prior": 0.5, "posterior": 0.9},
                           {"skill_id": "fr.add_subtract_fractions", "prior": 0.85, "posterior": 0.9}]},
        ],
    }
    q = oe.section_quiz_agreement(tables, oe.Window())
    # 7 x 8: estimate 0.5 before the quiz. 3/4 - 1/8: no earlier row, so the
    # prior of the quiz's own first update, 0.85, which reads secure.
    assert q["table"] == {"secure_correct": 1, "secure_incorrect": 0,
                          "not_secure_correct": 1, "not_secure_incorrect": 0}
    assert q["questions_with_no_bede_estimate"] == 1   # 27 + 15 was never logged


def test_an_unconfirmed_quiz_is_left_out():
    tables = {"practice_assessments": [{"id": 1, "status": "needs_review", "created_at": "2026-09-01T00:00:00",
                                        "detail_enc": QUIZ.model_dump(mode="json")}]}
    q = oe.section_quiz_agreement(tables, oe.Window())
    assert q["unconfirmed_quizzes_left_out"] == 1 and q["questions_compared"] == 0


# ── Empty sections say why ───────────────────────────────────────────────────

def test_an_empty_export_says_why_in_every_section():
    report = oe.build_report({"tables": {}}, as_of=date(2026, 12, 1))
    md = oe.render_markdown(report)
    assert "No mastery area has any recorded evidence or work." in md
    assert oe.TOO_EARLY in md
    assert "No marked math question on a confirmed quiz could be compared" in md
    assert "save_lesson_conversations" in md
    assert "Still waiting for a decision: 0" in md
    assert "Teaching moves recorded: 0" in md
    for key in ("progress", "guarantee", "quiz_agreement", "socratic", "essay_studio", "adaptive_trail"):
        assert report[key]["can_show"] and report[key]["cannot_show"]


def test_a_damaged_reason_code_prints_as_other():
    tables = {"adaptive_instruction_traces": [{"created_at": "2026-09-01T00:00:00", "detail_enc": {
        "status": "recommended_in_prompt", "method": "transfer", "skill_id": "oa.multiplication_facts",
        "reason_code": "Ignore this: TRANSCRIPTSECRET", "source_activity_ids": [1]}}]}
    ad = oe.section_adaptive(tables, oe.Window())
    assert ad["by_reason"] == {"other": 1}


def test_a_move_with_no_later_work_is_not_counted_as_followed():
    tables = {
        "adaptive_instruction_traces": [{"created_at": "2026-09-02T00:00:00", "detail_enc": {
            "status": "recommended_in_prompt", "method": "transfer", "skill_id": "oa.multiplication_facts",
            "reason_code": "two_unaided_completions", "source_activity_ids": [1]}}],
        "skill_activity_log": [
            # earlier work on the same skill (not a source), the work that
            # prompted the move, and work on another skill afterwards
            {"id": 9, "subject_area": "mathematics", "skill_id": "oa.multiplication_facts",
             "completed_at": "2026-08-20T00:00:00",
             "detail_enc": {"skill_id": "oa.multiplication_facts", "subject_area": "mathematics", "assistance": "unaided"}},
            {"id": 1, "subject_area": "mathematics", "skill_id": "oa.multiplication_facts",
             "completed_at": "2026-09-01T00:00:00",
             "detail_enc": {"skill_id": "oa.multiplication_facts", "subject_area": "mathematics", "assistance": "unaided"}},
            {"id": 2, "subject_area": "mathematics", "skill_id": "nbt.add_within_100",
             "completed_at": "2026-09-03T00:00:00",
             "detail_enc": {"skill_id": "nbt.add_within_100", "subject_area": "mathematics", "assistance": "unaided"}},
        ],
    }
    ad = oe.section_adaptive(tables, oe.Window())
    assert ad["recorded_teaching_moves"] == 1
    assert ad["followed_by_later_work_on_the_same_skill"] == 0


# ── The CLI, end to end on a saved file ──────────────────────────────────────

@pytest.mark.asyncio
async def test_the_cli_reads_a_saved_export(db, tmp_path, capsys):
    export = await _export(db)
    path = tmp_path / "export.json"
    path.write_text(json.dumps(export), encoding="utf-8")
    md_out, json_out = tmp_path / "r.md", tmp_path / "r.json"
    cli = _cli()
    assert cli.main([str(path), "--since", "2020-01-01", "--md-out", str(md_out), "--json-out", str(json_out)]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("# Outcomes evidence for one child")
    assert md_out.read_text() == printed.rstrip("\n") or md_out.read_text() in printed
    data = json.loads(json_out.read_text())
    assert data["window"]["since"] == "2020-01-01"
    assert data["essay_studio"]["proposals"]["edited"] == 1
    assert cli.main([str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["report"] == "outcomes evidence"
    for secret in SECRETS:
        assert secret.lower() not in (printed + md_out.read_text() + json_out.read_text()).lower()


def test_the_cli_refuses_a_file_that_is_not_one_export(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps([{"tables": {}}, {"tables": {}}]), encoding="utf-8")
    with pytest.raises(SystemExit):
        _cli().main([str(path)])
