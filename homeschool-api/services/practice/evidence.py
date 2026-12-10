"""A confirmed quiz's marks, counted toward the mastery estimate and the
work record (docs/PRACTICE_COACH.md, "Quizzes count toward progress").

Until this module, a graded quiz the parent uploaded built a practice set and
nothing else: the mastery estimate and the work record were fed only by
sessions with Bede. The owner's ruling (2026-11-11) is that a quiz counts
toward both. How it counts follows the rules those two records already keep:

* **Only the teacher's own marks.** A question marked correct, incorrect or
  partly right becomes one observation; an unmarked question records nothing,
  and Bede never marks one itself for this purpose. A question the parent
  left out (``excluded``) is gone before anything is read.
* **Only once the parent has confirmed the reading**, and only once per quiz
  (``PracticeEvidenceMark``). Editing a reading after it was counted does
  not count it again.
* **Only where the skill is clear.** A math problem maps to one skill in
  ``services/diagnostic/skill_map.py`` when the pack can read it
  (``packs.math.skill_for``); a word problem or anything unclear records
  nothing. Spelling and reading map to the reading-and-spelling engine.
  Grades 3-8 map to the K-8 domains as before. Kindergarten to grade 2 map
  to its K-2 band (literacy.EARLY_DOMAINS), never to the phonics engine,
  which measures decoding and which a marked quiz does not show: a spelling
  question is ``k2_spelling`` (grades 1 and 2 only; a kindergarten spelling
  quiz records nothing), a reading question about a word's meaning is
  ``k2_story_vocabulary``, and a question about who, what or where is
  ``k2_story_details``. A question asking for a judgement or a reason ("why
  do you think") records nothing at K-2: the band has no domain for it, and
  stretching one to fit would be a guess. Grades 9-12 (read from the
  GRADE, never the stage, which files them under 6-8) map a reading question
  to the high-school reading domains: ``hs_literary_analysis`` when it asks
  for a judgement about the work, ``hs_academic_vocabulary`` when it asks
  what a word means, and ``hs_close_reading`` when it asks what the passage
  says. An observation is kept only when that grade records the domain
  (``literacy.is_taught``, the same per-grade gate as a lesson), so an
  untaught domain records nothing rather than something. **A 9-12 spelling
  question records nothing, on purpose** (owner decision 2026-12-08): the
  upper courses teach no spelling, so the per-grade scope gate has nothing
  to cite, and a parent would be shown a record for material the year never
  covers. History, science, geography, grammar and Latin quizzes have no
  matching engine and record nothing.
* **Paper counts for less than live work.** Bede did not see how the answer
  was reached, whether help was given, or how long it took, so every
  observation moves the estimate by ``QUIZ_EVIDENCE_WEIGHT`` of a live one.
* **The work record keeps only completed work**, as it always has: a question
  marked correct is one row, tagged ``source="marked_quiz"``. A wrong or partly
  right answer writes no row (``activity.py``'s standing rule), and nothing
  here describes the child.
* **The privacy setting is honoured.** With ``RETAIN_MASTERY_PROFILES`` off
  no estimate is written; the work record still is, exactly as in a session.

Nothing here is measured for Scripture, Saints & Catechism or Morning Time:
there is no practice pack for them and no engine to write to.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from core.log_redaction import exc_text, learner_ref
from models.practice import GradedAssessment

log = logging.getLogger(__name__)

# How far one marked quiz question moves an estimate, relative to a question
# Bede watched the child answer in a session. Applied as the math engine's
# `confidence` and the literacy engine's `weight`.
QUIZ_EVIDENCE_WEIGHT = 0.5

# A teacher's mark, as the outcome vocabulary every engine already uses.
_MARK_TO_OUTCOME = {"correct": "correct", "incorrect": "incorrect", "partial": "partial"}

# Grade stages the reading-and-spelling engine covers (ai_service's
# _LITERACY_STAGES, by value, so this module does not import ai_service).
_LITERACY_STAGES = ("3-5", "6-8")

# The K-2 stage, by value. Its quizzes map to the engine's K-2 band, and only
# when the learner's own grade is known to be kindergarten to grade 2.
_EARLY_STAGE = "K-2"


@dataclass(frozen=True)
class QuizEvidence:
    subject_area: str   # "mathematics" or "literacy"
    skill_id: str       # a skill_map id, or a literacy domain
    outcome: str        # "correct", "incorrect" or "partial"


def _reading_domain(prompt: str) -> str:
    from services.practice.packs import reading

    if reading._JUDGEMENT.search(prompt):
        return "inference"
    if reading._VOCABULARY.search(prompt):
        return "vocabulary"
    return "literal_comprehension"


def _spelling_domain(assessment: GradedAssessment, section, item) -> str:
    from services.practice.packs import spelling

    if item.teacher_mark == "correct":
        return "spelling_patterns"
    ref = spelling._ref(section, item)
    for error in spelling.classify_errors(assessment):
        if error.item_ref == ref and error.category == "spelling.homophone":
            return "spelling_homophones"
    return "spelling_patterns"


def _upper_reading_domain(prompt: str) -> str:
    """A 9-12 reading question's high-school domain, by the same reading of
    the prompt the K-8 mapping uses: a word's meaning is academic
    vocabulary, a judgement about the work is literary analysis, and what
    the passage says is close reading."""
    from services.practice.packs import reading

    if reading._JUDGEMENT.search(prompt):
        return "hs_literary_analysis"
    if reading._VOCABULARY.search(prompt):
        return "hs_academic_vocabulary"
    return "hs_close_reading"


def _early_reading_domain(prompt: str) -> Optional[str]:
    """A K-2 reading question's domain, or None for a judgement question,
    which the K-2 band has no domain for."""
    from services.practice.packs import reading

    if reading._JUDGEMENT.search(prompt):
        return None
    if reading._VOCABULARY.search(prompt):
        return "k2_story_vocabulary"
    return "k2_story_details"


def evidence_from(
    assessment: GradedAssessment, grade_stage: str, grade: Optional[str] = None,
) -> list[QuizEvidence]:
    """Every observation a confirmed quiz supports. Pure: no I/O (the
    per-grade gate reads the scope file loaded at import).

    `grade` picks the literacy band for kindergarten to grade 2 and for
    grades 9-12; omitted, a quiz is read by its stage exactly as before
    either band was measured, and a K-2 quiz records no reading or
    spelling, since its band cannot be chosen safely."""
    from core.grades import is_upper_school_grade
    from services.diagnostic import literacy
    from services.practice.packs import get_pack

    early = literacy.early_domains(grade) if grade_stage == _EARLY_STAGE else ()

    pack = get_pack(assessment.subject)
    if pack is None:
        return []
    assessment = assessment.reviewed()
    upper = is_upper_school_grade(grade)
    out: list[QuizEvidence] = []
    for section in assessment.sections:
        for item in section.items:
            outcome = _MARK_TO_OUTCOME.get(item.teacher_mark)
            if outcome is None or item.needs_parent():
                continue
            if pack.id == "math":
                from services.practice.packs.math import skill_for

                skill = skill_for(item)
                if skill:
                    out.append(QuizEvidence("mathematics", skill, outcome))
            elif pack.id == "spelling" and upper:
                # Intentionally not assessed for 9-12 (see the docstring).
                continue
            elif pack.id == "reading" and upper:
                domain = _upper_reading_domain(item.prompt)
                if literacy.is_taught(grade, domain):
                    out.append(QuizEvidence("literacy", domain, outcome))
            elif pack.id == "spelling" and grade_stage in _LITERACY_STAGES:
                out.append(QuizEvidence("literacy", _spelling_domain(assessment, section, item), outcome))
            elif pack.id == "reading" and grade_stage in _LITERACY_STAGES:
                out.append(QuizEvidence("literacy", _reading_domain(item.prompt), outcome))
            elif pack.id == "spelling" and literacy.EARLY_SPELLING_DOMAIN in early:
                out.append(QuizEvidence("literacy", literacy.EARLY_SPELLING_DOMAIN, outcome))
            elif pack.id == "reading" and early:
                domain = _early_reading_domain(item.prompt)
                if domain in early:
                    out.append(QuizEvidence("literacy", domain, outcome))
    return out


async def _grade_stage(db, student_name: str) -> Optional[tuple[str, str, str]]:
    """(grade stage, math skill-map band, grade). The first two differ only
    for grades 9-12, which grade_to_stage files under the 6-8 stage while
    the math map measures them against its own 9-12 band; the grade itself
    picks the literacy band and its per-grade gate."""
    from sqlalchemy import select

    from services.diagnostic.skill_map import band_for_grade

    from core import student_keys
    from core.database import StudentConfig
    from core.encryption import decrypt_json
    from models.schemas import SessionConfig
    from routers.pod import _config_aad

    row = (await db.execute(
        select(StudentConfig).where(StudentConfig.student_name == student_name)
    )).scalar_one_or_none()
    if row is None:
        return None
    config = SessionConfig(**decrypt_json(
        row.config_enc, _config_aad(student_name), await student_keys.get_existing(db, student_name)
    ))
    return config.grade_stage.value, band_for_grade(config.grade, config.grade_stage.value), config.grade


async def count_quiz(db, student_name: str, assessment_id: int, assessment: GradedAssessment) -> int:
    """Count a confirmed quiz toward progress, once. Returns how many
    observations were recorded (0 when already counted or nothing applies).

    Best-effort like every other evidence write: a failure is logged and
    swallowed, so it can never undo the parent's confirmation.
    """
    from sqlalchemy.exc import IntegrityError

    from core.config import settings
    from core.database import PracticeEvidenceMark

    try:
        if await db.get(PracticeEvidenceMark, assessment_id) is not None:
            return 0
        stage_and_band = await _grade_stage(db, student_name)
        if stage_and_band is None:
            return 0
        grade_stage, math_band, grade = stage_and_band
        observations = evidence_from(assessment, grade_stage, grade)
        # A literacy observation is kept only when the learner's grade
        # records its domain: a 9-12 learner's stage reads "6-8", so without
        # this a K-8 domain could reach a high-school student's record, and
        # a high-school domain could reach the ledger (which takes any id)
        # for a grade that does not record it. The engine is handed the
        # grade below, so it gates the same way.
        from services.diagnostic import literacy as _literacy

        observations = [
            ev for ev in observations
            if ev.subject_area != "literacy" or _literacy.is_taught(grade, ev.skill_id)
        ]
        # The mark is claimed first and committed, so two confirmations racing
        # each other cannot both count the quiz: the second insert fails on
        # the primary key and records nothing.
        db.add(PracticeEvidenceMark(assessment_id=assessment_id, student_name=student_name))
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            return 0
    except Exception as exc:
        await db.rollback()
        log.warning("Quiz evidence skipped for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return 0

    from services.ai_service import _work_label
    from services.diagnostic import literacy, process_evidence
    from services.diagnostic.activity import record_activity

    recorded = 0
    for ev in observations:
        try:
            if settings.retain_mastery_profiles:
                if ev.subject_area == "mathematics":
                    await process_evidence(
                        db, student_name, f"probe.{ev.skill_id}", ev.outcome,
                        QUIZ_EVIDENCE_WEIGHT, math_band,
                    )
                else:
                    await literacy.process_evidence(
                        db, student_name, ev.skill_id, ev.outcome, weight=QUIZ_EVIDENCE_WEIGHT,
                        grade=grade,
                    )
            if ev.outcome == "correct":
                await record_activity(
                    db, student_name, ev.subject_area, ev.skill_id,
                    _work_label(ev.subject_area, ev.skill_id), ev.outcome, source="marked_quiz",
                )
            recorded += 1
        except Exception as exc:
            log.warning("Quiz evidence write failed for %s/%s: %s", learner_ref(student_name), ev.skill_id, exc_text(exc, student_name))
    return recorded
