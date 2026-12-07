"""The shared evidence contract (docs/DECISIONS.md entry 56): one read-only
description of each record the mastery trace shows, built from records that
already exist. No new evidence table, no backfill, and nothing here writes.

Every item says:

  learner, subject_area, skill_id    whose, and which existing skill id
  activity                           where it came from (practice round,
                                     lesson, marked quiz, recitation, essay)
  at, session_ref                    when, and the sign-in when one was
                                     recorded (None on older records: never
                                     guessed)
  mode                               typed or spoken, recitation only
  attempt                            first_try, after_hint, with_help, or
                                     None when the record does not say
  result, method, judged_by          what was observed, how, and whether an
                                     automatic check or an adult decided

Four kinds are kept apart and never merged:

  participation    the work happened (a rehearsal finished, an essay draft
                   worked on, Letter Time). Not a measure of skill.
  performance      checked work: practice answers checked in code, marked
                   quizzes, recitation passage comparison.
  judgment         Bede's lesson check-ins: Bede's judgment, the recorded
                   exception, labelled as such.
  adult_decision   an adult's accepted or edited rating of Bede's essay
                   reading. Not an independently reviewed rubric.

An answer Bede showed is never recorded as a learner attempt (the work
ledger's standing rule), so no item here is ever "answer shown"; the views
say so in words instead.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from core.session_ref import REF_PATTERN

# ── Which existing records are which ────────────────────────────────────────

#: Code-checked practice: a K-2 practice round, or Map Practice (no source).
PRACTICE_SOURCE = "practice_round"
PRACTICE_AREAS_WITHOUT_SOURCE = ("map_skills",)
#: Never checked: Letter Time's handwriting.
UNCHECKED_AREAS = ("handwriting",)
#: Recitation ledger rows record that practice happened; what was observed
#: is in the recitation observations instead.
RECITATION_SOURCES = ("recitation", "recitation_rehearsal")
MARKED_QUIZ_SOURCE = "marked_quiz"

KIND_PARTICIPATION = "participation"
KIND_PERFORMANCE = "performance"
KIND_JUDGMENT = "judgment"
KIND_ADULT_DECISION = "adult_decision"

METHOD_CODE_CHECK = "code_check"
METHOD_BEDE_JUDGMENT = "bede_judgment"
METHOD_ADULT_MARKED = "adult_marked_quiz"
METHOD_PASSAGE_COMPARISON = "passage_comparison"
METHOD_ADULT_DECISION = "adult_decision_on_bede_reading"
METHOD_NONE = "none"

AUTOMATIC = "automatic"
ADULT = "adult"

#: The existing assistance values, and what each says about the attempt.
_ATTEMPT = {"unaided": "first_try", "with_a_hint": "after_hint", "with_help": "with_help"}

#: Mastery-tracked subjects and the existing subject areas their checked work
#: is recorded under, for "not assessed in this sign-in".
SUBJECT_AREAS = {
    "mathematics": ("mathematics",),
    "language_arts": ("phonics", "literacy", "composition"),
    "living_books": ("literacy",),
    "science": ("science",),
    "nature_study": ("nature_study",),
}


def attempt_of(assistance: object) -> Optional[str]:
    """first_try, after_hint, with_help, or None when not recorded."""
    return _ATTEMPT.get(assistance) if isinstance(assistance, str) else None


def ref_of(value: object) -> Optional[str]:
    """A stored sign-in reference, or None for anything that is not one."""
    return value if isinstance(value, str) and REF_PATTERN.match(value) else None


def classify(subject_area: str, detail: dict) -> tuple[str, str, str]:
    """(kind, method, judged_by) for a work-ledger row."""
    source = detail.get("source")
    if subject_area in UNCHECKED_AREAS or source in RECITATION_SOURCES:
        return KIND_PARTICIPATION, METHOD_NONE, AUTOMATIC
    if source == MARKED_QUIZ_SOURCE:
        return KIND_PERFORMANCE, METHOD_ADULT_MARKED, ADULT
    if source == PRACTICE_SOURCE or subject_area in PRACTICE_AREAS_WITHOUT_SOURCE:
        return KIND_PERFORMANCE, METHOD_CODE_CHECK, AUTOMATIC
    if source is None:
        return KIND_JUDGMENT, METHOD_BEDE_JUDGMENT, AUTOMATIC
    # A source this contract does not know: called participation rather than
    # claimed as performance.
    return KIND_PARTICIPATION, METHOD_NONE, AUTOMATIC


def section_of(subject_area: str, detail: dict) -> Optional[str]:
    """Which part of the grown-ups' summary a ledger row belongs to, or None
    for a row shown elsewhere (recitation) or not shown (unchecked work)."""
    kind, method, _ = classify(subject_area, detail)
    if method == METHOD_CODE_CHECK:
        return "practice"
    if method == METHOD_ADULT_MARKED:
        return "marked_quizzes"
    if method == METHOD_BEDE_JUDGMENT:
        return "lesson_checkins"
    return None


def from_ledger(student_name: str, subject_area: str, skill_id: str, detail: dict,
                at: datetime) -> dict:
    kind, method, judged_by = classify(subject_area, detail)
    return {
        "learner": student_name, "subject_area": subject_area, "skill_id": skill_id,
        "activity": detail.get("source") or "lesson", "at": at.isoformat(),
        "session_ref": ref_of(detail.get("session_ref")), "mode": None,
        "attempt": attempt_of(detail.get("assistance")) if kind == KIND_PERFORMANCE or kind == KIND_JUDGMENT else None,
        "result": "completed" if kind == KIND_PARTICIPATION else "correct",
        "kind": kind, "method": method, "judged_by": judged_by,
    }


def from_observation(student_name: str, obs: dict) -> dict:
    return {
        "learner": student_name, "subject_area": obs.get("area"),
        "skill_id": f"{obs.get('area')}.{obs.get('passage_id')}",
        "activity": obs.get("area"), "at": obs.get("observed_at"),
        "session_ref": ref_of(obs.get("session_ref")),
        "mode": obs.get("mode") if obs.get("mode") in ("typed", "spoken") else None,
        # The aids shown are the assistance; the attempt order is the turn.
        "attempt": None,
        "result": obs.get("counts"),
        "kind": KIND_PERFORMANCE, "method": METHOD_PASSAGE_COMPARISON, "judged_by": AUTOMATIC,
    }


def from_essay_decision(student_name: str, proposal: dict) -> Optional[dict]:
    """An accepted or edited essay reading, as the adult's decision. Pending
    and rejected readings are not evidence of anything."""
    if proposal.get("status") not in ("approved", "edited"):
        return None
    decision = proposal.get("decision") or {}
    final = decision.get("final") or {}
    ratings = final.get("ratings") if isinstance(final.get("ratings"), dict) else {}
    return {
        "learner": student_name, "subject_area": "composition",
        "skill_id": f"essay.{(proposal.get('proposal') or {}).get('exercise')}",
        "activity": "essay_studio", "at": decision.get("decided_at"),
        "session_ref": None, "mode": None, "attempt": None,
        "result": {k: v for k, v in ratings.items() if isinstance(v, str)},
        "decision": proposal.get("status"),
        "kind": KIND_ADULT_DECISION, "method": METHOD_ADULT_DECISION, "judged_by": ADULT,
    }
