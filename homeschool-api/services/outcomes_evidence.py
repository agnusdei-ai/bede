"""
Counts-only evidence of whether children learn, read from ONE child's parent
export (GET /pod/students/{student}/review). Run by hand; nothing reports home.

The sibling of services/socratic_audit.py, and built the same way: this module
is pure (no I/O, no clock, no network, no database) and
scripts/outcomes_evidence.py does the loading. See docs/OUTCOMES_EVIDENCE.md.

Six questions, each answered only as far as the export can answer it, and
each section states what it cannot show:

1. Progress over the window: per mastery area, skills with evidence, skills
   that crossed into secure inside the window, evidence counts, calibration.
2. The thirty-day mastery guarantee: did any tracked skill become secure within
   thirty calendar days of the first recorded work.
3. Bede's estimate against an adult's marks on a confirmed quiz, as a 2x2.
4. Bede's own questioning behavior, via services/socratic_audit.py.
5. Essay Studio: Bede's proposed reading against the parent's decision.
6. The adaptive teaching trail: recorded teaching moves and later work on the
   same skill (temporal, never causal).

What it refuses to do, enforced rather than promised:

- It never prints a name or any text a child, a parent or Bede wrote: no
  message, essay, answer, label or title. Only counts, dates, area names,
  and the fixed policy and method codes of the adaptive trail.
- It never reads anything about a child's spiritual life. Only the tables in
  READ_TABLES are looked at; the formation record, consent records, sign-in
  PINs and voice data are dropped before any section runs. `render_markdown`
  and `check_clean` refuse a report that contains one of FAITH_WORDS, so a
  future section cannot carry such a word into the output unnoticed.
- No averages over ordinal scales. Probabilities are reported only as counts
  above or below each engine's own secure cutoff (mastery.classify_level).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from services.adaptive_evidence import first_later_work
from services.adaptive_learning import WorkObservation
from services.diagnostic import (
    classical_languages,
    composition,
    computing,
    health_literacy,
    language_exposure,
    literacy,
    logic,
    mastery,
    music,
    geography,
    history,
    nature_study,
    phonics,
    picture_study,
    science,
    spanish_course,
)
from services.essay_studio import ARGUMENT_CALIBRATION_THRESHOLD, RATING_WORDS

REPORT_VERSION = 1

# The only tables any section reads. Everything else in the export (the
# formation record, consent records, child PINs, voice profile, the saved
# plan's free text beyond the grade, drafts, coaching) is dropped first.
READ_TABLES = frozenset({
    "student_config",              # the grade only (section 4's follow-up limit)
    "mastery_profiles",
    "diagnostic_evidence_log",
    "skill_activity_log",
    "practice_assessments",
    "practice_evidence_marks",
    "session_transcripts",
    "essay_proposals",
    "adaptive_instruction_traces",
})

#: Each mastery area's own calibration threshold, imported from its engine,
#: never retyped. The keys are also the allowlist of areas section 1 reports:
#: an area not here (anything that is not a diagnostic engine) is left out.
#: tests/test_outcomes_evidence.py holds this to routers/diagnostic.py's
#: _SUMMARY_BUILDERS plus Essay Studio's separate "argument" row.
CALIBRATION_THRESHOLDS: dict[str, int] = {
    "mathematics": mastery.CALIBRATION_THRESHOLD,
    "composition": composition.CALIBRATION_THRESHOLD,
    "phonics": phonics.CALIBRATION_THRESHOLD,
    "literacy": literacy.CALIBRATION_THRESHOLD,
    "language_exposure": language_exposure.CALIBRATION_THRESHOLD,
    "music_knowledge": music.CALIBRATION_THRESHOLD,
    "picture_study": picture_study.CALIBRATION_THRESHOLD,
    "science": science.CALIBRATION_THRESHOLD,
    "nature_study": nature_study.CALIBRATION_THRESHOLD,
    "logic": logic.CALIBRATION_THRESHOLD,
    "history": history.CALIBRATION_THRESHOLD,
    "geography": geography.CALIBRATION_THRESHOLD,
    "latin": classical_languages.CALIBRATION_THRESHOLD,
    "greek": classical_languages.CALIBRATION_THRESHOLD,
    "spanish_course": spanish_course.CALIBRATION_THRESHOLD,
    "computing": computing.CALIBRATION_THRESHOLD,
    "health_literacy": health_literacy.CALIBRATION_THRESHOLD,
    "argument": ARGUMENT_CALIBRATION_THRESHOLD,
}

#: The areas behind the five subjects the mastery-outcome promise names
#: (models/schemas.py MASTERY_SUBJECTS: Mathematics, Language Arts, Living
#: Books, Science, Nature Study). Language Arts and Living Books are measured
#: by phonics (K-2), literacy (3-12) and composition (narration).
GUARANTEE_AREAS = frozenset({
    "mathematics", "phonics", "literacy", "composition", "science", "nature_study",
})

# The guarantee's length. Sources, quoted:
#   docs/PARENT_SETUP.md: "the learner's guarantee is written in thirty days"
#   site/faq/index.html (#guarantee): families "can cancel their learning plan
#   at the end of a full month" when "their learning outcomes have not been
#   achieved".
# This report's operational reading: at least one tracked skill in a
# GUARANTEE_AREAS area reaches secure (mastery.classify_level) within thirty
# calendar days of the first recorded work. It is a reading for evidence, not
# a legal interpretation of the promise.
GUARANTEE_DAYS = 30

SECURE = "secure"

# Words this report must never contain. Built from the faith entries of
# services/diagnostic/science.py's FORBIDDEN_DOMAIN_SUBSTRINGS and
# services/formation_record.py's FORBIDDEN_FIELD_SUBSTRINGS, widened with the
# faith subjects' own names (the test checks both sources are covered).
FAITH_WORDS: tuple[str, ...] = (
    "faith", "spirit", "devot", "devout", "piety", "pious", "prayer", "prayed",
    "worship", "reverence", "creator", "creation", "god", "church", "bible",
    "scripture", "saint", "catechism", "morning_time", "religio", "sacrament",
)


class FaithWordInReport(ValueError):
    """Raised instead of returning a report that names a faith word."""


# ── Small helpers ────────────────────────────────────────────────────────────

def _parse_time(value: Any) -> Optional[datetime]:
    """An exported timestamp as an aware UTC datetime, or None. SQLite drops
    the zone on read, so a naive value is taken as UTC (what was written)."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class Window:
    """Inclusive calendar dates; None means open on that side."""
    since: Optional[date] = None
    until: Optional[date] = None

    def contains(self, t: Optional[datetime]) -> bool:
        if t is None:
            return False
        d = t.date()
        if self.since and d < self.since:
            return False
        if self.until and d > self.until:
            return False
        return True

    def as_dict(self) -> dict:
        return {
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat() if self.until else None,
        }


def _rows(tables: dict, label: str) -> list[dict]:
    rows = tables.get(label) or []
    return [r for r in rows if isinstance(r, dict)]


def _decrypted(row: dict, column: str) -> Any:
    value = row.get(column)
    if isinstance(value, dict) and value.get("unreadable") is True and len(value) == 1:
        return None
    return value


def readable_tables(export: dict) -> dict:
    """Only the tables a section reads. Everything else is gone before any
    section sees the export."""
    tables = export.get("tables") if isinstance(export, dict) else None
    if not isinstance(tables, dict):
        raise ValueError("not a parent export: it has no 'tables'")
    return {k: v for k, v in tables.items() if k in READ_TABLES}


def _grade(tables: dict) -> Optional[str]:
    for row in _rows(tables, "student_config"):
        cfg = _decrypted(row, "config_enc")
        if isinstance(cfg, dict) and cfg.get("grade"):
            return str(cfg["grade"])
    return None


@dataclass(frozen=True)
class Delta:
    at: datetime
    row: int
    area: str
    skill_id: str
    probe_id: Optional[str]
    prior: float
    posterior: float


def _deltas(tables: dict) -> tuple[list[Delta], int]:
    """Every per-skill update in the evidence log, in time order, plus how
    many log rows could not be read."""
    out: list[Delta] = []
    unreadable = 0
    for index, row in enumerate(_rows(tables, "diagnostic_evidence_log")):
        at = _parse_time(row.get("observed_at"))
        payload = _decrypted(row, "delta_enc")
        if at is None or not isinstance(payload, list):
            unreadable += 1
            continue
        for d in payload:
            if not isinstance(d, dict):
                continue
            try:
                out.append(Delta(
                    at=at, row=index, area=str(row.get("subject_area") or "mathematics"),
                    skill_id=str(d["skill_id"]), probe_id=d.get("probe_id"),
                    prior=float(d["prior"]), posterior=float(d["posterior"]),
                ))
            except (KeyError, TypeError, ValueError):
                continue
    out.sort(key=lambda d: d.at)
    return out, unreadable


def _crossed_into_secure(d: Delta) -> bool:
    return mastery.classify_level(d.prior) != SECURE and mastery.classify_level(d.posterior) == SECURE


@dataclass(frozen=True)
class Profile:
    area: str
    vector: Optional[dict]
    evidence_count: int
    updated_at: Optional[datetime]


def _profiles(tables: dict) -> list[Profile]:
    out = []
    for row in _rows(tables, "mastery_profiles"):
        vector = _decrypted(row, "profile_enc")
        out.append(Profile(
            area=str(row.get("subject_area") or ""),
            vector=vector if isinstance(vector, dict) else None,
            evidence_count=int(row.get("evidence_count") or 0),
            updated_at=_parse_time(row.get("updated_at")),
        ))
    return out


def _secure_ids(vector: Optional[dict]) -> set[str]:
    if not vector:
        return set()
    out = set()
    for k, v in vector.items():
        try:
            if mastery.classify_level(float(v)) == SECURE:
                out.add(str(k))
        except (TypeError, ValueError):
            continue
    return out


@dataclass(frozen=True)
class Work:
    id: int
    area: str
    skill_id: str
    at: datetime
    detail: Optional[dict]


def _work(tables: dict) -> list[Work]:
    out = []
    for row in _rows(tables, "skill_activity_log"):
        at = _parse_time(row.get("completed_at"))
        if at is None:
            continue
        detail = _decrypted(row, "detail_enc")
        out.append(Work(
            id=int(row.get("id") or 0), area=str(row.get("subject_area") or ""),
            skill_id=str(row.get("skill_id") or ""), at=at,
            detail=detail if isinstance(detail, dict) else None,
        ))
    out.sort(key=lambda w: (w.at, w.id))
    return out


# ── 1. Progress over the window ──────────────────────────────────────────────

def section_progress(tables: dict, window: Window) -> dict:
    deltas, unreadable = _deltas(tables)
    profiles = {p.area: p for p in _profiles(tables) if p.area in CALIBRATION_THRESHOLDS}
    work = [w for w in _work(tables) if w.area in CALIBRATION_THRESHOLDS]
    areas = sorted(
        set(profiles)
        | {d.area for d in deltas if d.area in CALIBRATION_THRESHOLDS}
        | {w.area for w in work}
    )
    rows = []
    for area in areas:
        profile = profiles.get(area)
        area_deltas = [d for d in deltas if d.area == area]
        in_window = [d for d in area_deltas if window.contains(d.at)]
        threshold = CALIBRATION_THRESHOLDS[area]
        has_log = bool(area_deltas)
        evidenced = {d.skill_id for d in area_deltas}
        secure_now = _secure_ids(profile.vector if profile else None)
        if area == "mathematics":
            # The math vector holds every skill on the map from cold start, so
            # "secure now" is counted only over skills the log shows evidence for.
            secure_now_count = len(secure_now & evidenced) if has_log else None
        else:
            secure_now_count = len(secure_now) if profile and profile.vector is not None else None
        crossed = {d.skill_id for d in in_window if _crossed_into_secure(d)}
        rows.append({
            "area": area,
            "per_update_history_kept": has_log,
            "skills_with_evidence_in_window": len({d.skill_id for d in in_window}) if has_log else None,
            "skills_crossed_into_secure_in_window": len(crossed) if has_log else None,
            "evidence_updates_in_window": len({d.row for d in in_window}) if has_log else None,
            "skills_secure_now": secure_now_count,
            "completed_work_in_window": sum(1 for w in work if w.area == area and window.contains(w.at)),
            "evidence_count_all_time": profile.evidence_count if profile else None,
            "calibration_threshold": threshold,
            "calibrated": (profile.evidence_count >= threshold) if profile else False,
        })
    return {
        "areas": rows,
        "unreadable_log_rows": unreadable,
        "can_show": (
            "For areas with a per-update history (today only mathematics), how many "
            "skills had evidence in the window and how many crossed from not secure to "
            "secure inside it. For every area: completed work in the window, how many "
            "skills read secure as of the export, and whether the area has enough "
            "evidence to be past its engine's own calibration threshold."
        ),
        "cannot_show": (
            "Areas without a per-update history keep only their current estimate, so "
            "when a skill there became secure, and anything about the window except "
            "completed work, cannot be read. Secure is the engine's estimate, not a "
            "test result. An estimate below the calibration threshold is an early "
            "signal. For mathematics a skill counts as secure now only if the log holds its own "
            "evidence; skills the engine raised by inference from related skills are left out. "
            "Nothing here says the tutoring caused the change; there is no "
            "comparison group."
        ),
    }


# ── 2. The thirty-day guarantee ──────────────────────────────────────────────

MET = "MET"
NOT_MET = "NOT MET"
TOO_EARLY = "TOO EARLY TO TELL"
CANNOT_TELL = "CANNOT TELL FROM THIS EXPORT"


def section_guarantee(tables: dict, as_of: date) -> dict:
    deltas, _ = _deltas(tables)
    # Any completed work counts as starting, measured area or not: the
    # earlier start is the stricter reading of the guarantee.
    work = _work(tables)
    starts = [w.at for w in work] + [d.at for d in deltas]
    base = {
        "guarantee_days": GUARANTEE_DAYS,
        "areas_counted": sorted(GUARANTEE_AREAS),
        "can_show": (
            "Whether any skill in Mathematics, Language Arts, Living Books, Science or "
            "Nature Study reached secure within thirty calendar days of the first "
            "recorded work, using full history (the date window does not apply)."
        ),
        "cannot_show": (
            "Only mathematics keeps a dated history of each update. For the other areas "
            "the export shows only that a skill is secure now and when the estimate last "
            "changed, so a skill that became secure and later fell back is invisible, and "
            "one secure now whose estimate last changed after day thirty cannot be dated. "
            "This is a reading for evidence, not a ruling on the promise."
        ),
    }
    if not starts:
        return {**base, "status": TOO_EARLY, "reason": "no recorded work yet",
                "first_activity": None, "deadline": None, "first_secure": None,
                "first_secure_is_exact": None}
    first = min(starts)
    deadline = (first + timedelta(days=GUARANTEE_DAYS)).date()

    exact = [d.at for d in deltas if d.area in GUARANTEE_AREAS and _crossed_into_secure(d)]
    logged_areas = {d.area for d in deltas}
    # An area with no dated history: secure now means it became secure on or
    # before its last update, which is an upper bound on the date.
    bounds = [
        p.updated_at for p in _profiles(tables)
        if p.area in GUARANTEE_AREAS and p.area not in logged_areas
        and p.updated_at is not None and _secure_ids(p.vector)
    ]
    exact_first = min(exact) if exact else None
    bound_first = min(bounds) if bounds else None

    def _day(t):
        return t.date() if t else None

    out = {**base, "first_activity": first.date().isoformat(), "deadline": deadline.isoformat()}
    if exact_first and exact_first.date() <= deadline:
        return {**out, "status": MET, "reason": "a skill's dated update crossed into secure by the deadline",
                "first_secure": exact_first.date().isoformat(), "first_secure_is_exact": True}
    if bound_first and bound_first.date() <= deadline:
        return {**out, "status": MET,
                "reason": "an area was secure at an update made by the deadline",
                "first_secure": bound_first.date().isoformat(), "first_secure_is_exact": False}
    if as_of < deadline:
        return {**out, "status": TOO_EARLY,
                "reason": f"fewer than {GUARANTEE_DAYS} days of history as of {as_of.isoformat()}",
                "first_secure": None, "first_secure_is_exact": None}
    if bound_first:
        return {**out, "status": CANNOT_TELL,
                "reason": "an area is secure now, but its estimate last changed after the deadline, "
                          "so the day it became secure is not in the export",
                "first_secure": None, "first_secure_is_exact": None}
    later = min((t for t in exact), default=None)
    return {**out, "status": NOT_MET,
            "reason": "no tracked skill reached secure by the deadline, as far as the export shows",
            "first_secure": _day(later).isoformat() if later else None,
            "first_secure_is_exact": True if later else None}


# ── 3. Bede's estimate against an adult's marks ──────────────────────────────

def _estimate_before(skill_id: str, t: datetime, deltas: list[Delta]) -> Optional[float]:
    """Bede's estimate for a skill just before time t: the latest posterior
    logged before t, else the prior of the first update at or after t (the
    value the quiz's own first update started from). None when the log never
    touched the skill."""
    before = [d for d in deltas if d.skill_id == skill_id and d.at < t]
    if before:
        return before[-1].posterior
    after = [d for d in deltas if d.skill_id == skill_id and d.at >= t]
    return after[0].prior if after else None


def section_quiz_agreement(tables: dict, window: Window) -> dict:
    from models.practice import GradedAssessment
    from services.practice.evidence import evidence_from

    deltas, _ = _deltas(tables)
    math_deltas = [d for d in deltas if d.area == "mathematics"]
    profile_vector = next(
        (p.vector for p in _profiles(tables) if p.area == "mathematics" and p.vector), None,
    )
    counted_at = {
        int(r.get("assessment_id")): _parse_time(r.get("counted_at"))
        for r in _rows(tables, "practice_evidence_marks") if r.get("assessment_id") is not None
    }
    table = {"secure_correct": 0, "secure_incorrect": 0, "not_secure_correct": 0, "not_secure_incorrect": 0}
    partial = 0
    no_estimate = 0
    quizzes = 0
    skipped_unconfirmed = 0
    used_current_profile = 0
    unreadable_quizzes = 0
    for row in _rows(tables, "practice_assessments"):
        created = _parse_time(row.get("created_at"))
        if not window.contains(created):
            continue
        if row.get("status") != "confirmed":
            skipped_unconfirmed += 1
            continue
        detail = _decrypted(row, "detail_enc")
        try:
            assessment = GradedAssessment.model_validate(detail)
        except ValueError:  # pydantic's ValidationError; an unreadable quiz is counted, never fatal
            unreadable_quizzes += 1
            assessment = None
        if assessment is None:
            continue
        marks = [ev for ev in evidence_from(assessment, "") if ev.subject_area == "mathematics"]
        if not marks:
            continue
        quizzes += 1
        t = counted_at.get(int(row.get("id") or 0)) or created
        for ev in marks:
            if ev.outcome == "partial":
                partial += 1
                continue
            estimate = _estimate_before(ev.skill_id, t, math_deltas) if (t and math_deltas) else None
            if estimate is None and not math_deltas and profile_vector and ev.skill_id in profile_vector:
                estimate = float(profile_vector[ev.skill_id])
                used_current_profile += 1
            if estimate is None:
                no_estimate += 1
                continue
            side = "secure" if mastery.classify_level(estimate) == SECURE else "not_secure"
            table[f"{side}_{ev.outcome}"] += 1
    compared = sum(table.values())
    agree = table["secure_correct"] + table["not_secure_incorrect"]
    return {
        "confirmed_math_quizzes": quizzes,
        "questions_compared": compared,
        "table": table,
        "agreements": agree,
        "partly_right_marks_left_out": partial,
        "questions_with_no_bede_estimate": no_estimate,
        "unconfirmed_quizzes_left_out": skipped_unconfirmed,
        "unreadable_quizzes": unreadable_quizzes,
        "optimistic": used_current_profile > 0,
        "can_show": (
            "For each marked math question on a quiz the parent confirmed, whether Bede's "
            "estimate for that skill just before the quiz counted (secure or not) agreed "
            "with the adult's mark (correct or incorrect)."
        ),
        "cannot_show": (
            "A single question is a noisy test of a skill, and secure is a claim about the "
            "skill, not about any one question, so some disagreement is expected even from "
            "a perfect estimate. Only math questions whose skill is clear are compared. "
            "When the evidence log is off, the comparison uses today's estimate, which "
            "already includes the quiz's own marks and is therefore optimistic."
        ),
    }


# ── 4. Socratic behavior ─────────────────────────────────────────────────────

def section_socratic(tables: dict, window: Window) -> dict:
    from services import socratic_audit as sa

    grade = _grade(tables)
    audits = []
    unreadable = 0
    for i, row in enumerate(_rows(tables, "session_transcripts"), start=1):
        if not window.contains(_parse_time(row.get("session_date"))):
            continue
        data = _decrypted(row, "transcript_enc")
        if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
            unreadable += 1
            continue
        turns, skipped = sa.normalize_turns(data["messages"])
        audits.append(sa.audit_conversation(turns, label=f"#{i}", grade=grade, skipped=skipped))
    base = {
        "can_show": "How often Bede's own replies asked rather than told, from saved lesson conversations.",
        "cannot_show": (
            "Whether a question was a good one, or anything about the child; see "
            "docs/SOCRATIC_AUDIT.md."
        ),
        "unreadable_transcripts": unreadable,
    }
    if not audits:
        return {**base, "available": False,
                "reason": (
                    "No saved lesson conversations in this window. Saving is off by default; "
                    "a parent can turn on 'save lesson conversations' (save_lesson_conversations) "
                    "for this child in Parent Setup."
                )}
    summary = sa.summarize(audits)
    summary.pop("per_conversation", None)
    return {**base, "available": True, "summary": summary}


# ── 5. Essay Studio ──────────────────────────────────────────────────────────

_CODE = re.compile(r"[a-z_]{1,40}")
_RANK = {w: i for i, w in enumerate(RATING_WORDS)}


def section_essay(tables: dict, window: Window) -> dict:
    counts = {"approved": 0, "edited": 0, "rejected": 0, "pending": 0}
    ratings_changed = {"up": 0, "down": 0}
    secure_changed = {"up": 0, "down": 0}
    support_changed = 0
    for row in _rows(tables, "essay_proposals"):
        if not window.contains(_parse_time(row.get("created_at"))):
            continue
        status = row.get("status")
        if status not in counts:
            continue
        counts[status] += 1
        if status != "edited":
            continue
        decision = _decrypted(row, "decision_enc")
        edits = decision.get("edits") if isinstance(decision, dict) else None
        for key, change in (edits or {}).items():
            if not isinstance(change, dict):
                continue
            proposed, chosen = change.get("proposed"), change.get("chosen")
            if key.startswith("ratings.") and proposed in _RANK and chosen in _RANK:
                if _RANK[chosen] != _RANK[proposed]:
                    ratings_changed["up" if _RANK[chosen] > _RANK[proposed] else "down"] += 1
            elif key == "secure" and isinstance(chosen, bool) and proposed != chosen:
                secure_changed["up" if chosen else "down"] += 1
            elif key == "support":
                support_changed += 1
    decided = counts["approved"] + counts["edited"] + counts["rejected"]
    return {
        "proposals": counts,
        "decided": decided,
        "domain_ratings_changed_by_parent": ratings_changed,
        "secure_call_changed_by_parent": secure_changed,
        "support_level_changed_by_parent": support_changed,
        "can_show": (
            "How often the parent, reading the essay themselves, accepted Bede's proposed "
            "reading, edited it, or rejected it, and for edits whether a rating went up "
            "or down. 'Accepted' is recorded as approved."
        ),
        "cannot_show": (
            "A parent's reading is one adult's judgment, not an independent expert score, "
            "and a parent may accept without close checking. A rejection records no reason."
        ),
    }


# ── 6. Adaptive teaching trail ───────────────────────────────────────────────

def section_adaptive(tables: dict, window: Window) -> dict:
    from services.adaptive_learning import _METHODS

    work = [
        WorkObservation(event_id=w.id, skill_id=w.skill_id,
                        assistance=(w.detail or {}).get("assistance"), completed_at=w.at)
        for w in _work(tables)
        if w.area == "mathematics" and w.detail
        and w.detail.get("skill_id") == w.skill_id and w.detail.get("subject_area") == "mathematics"
    ]
    by_reason: dict[str, int] = {}
    by_method: dict[str, int] = {}
    followed = 0
    total = 0
    for row in _rows(tables, "adaptive_instruction_traces"):
        at = _parse_time(row.get("created_at"))
        if not window.contains(at):
            continue
        d = _decrypted(row, "detail_enc")
        if not isinstance(d, dict) or d.get("status") != "recommended_in_prompt" or d.get("method") not in _METHODS:
            continue
        source = d.get("source_activity_ids") or []
        if not isinstance(source, list):
            continue
        total += 1
        # Only a short code is printed; anything else (a damaged row) is "other".
        reason = str(d.get("reason_code") or "")
        if not _CODE.fullmatch(reason):
            reason = "other"
        by_reason[reason] = by_reason.get(reason, 0) + 1
        by_method[d["method"]] = by_method.get(d["method"], 0) + 1
        if first_later_work(str(d.get("skill_id")), source, at, work) is not None:
            followed += 1
    return {
        "recorded_teaching_moves": total,
        "by_reason": dict(sorted(by_reason.items())),
        "by_method": dict(sorted(by_method.items())),
        "followed_by_later_work_on_the_same_skill": followed,
        "can_show": (
            "Which teaching moves were prepared for Bede's prompt in math lessons, and how "
            "many were followed later by completed work on the same skill."
        ),
        "cannot_show": (
            "A recorded move was put in the prompt; the export cannot show Bede used it. "
            "Later work is a temporal observation, never evidence the move caused learning."
        ),
    }


# ── The whole report ─────────────────────────────────────────────────────────

def build_report(export: dict, *, window: Window = Window(), as_of: date) -> dict:
    tables = readable_tables(export)
    report = {
        "report": "outcomes evidence",
        "version": REPORT_VERSION,
        "about": (
            "Counts only, from one child's parent export, run by hand. No name and no "
            "text a child, parent or Bede wrote is included, and nothing is sent anywhere."
        ),
        "window": window.as_dict(),
        "as_of": as_of.isoformat(),
        "progress": section_progress(tables, window),
        "guarantee": section_guarantee(tables, as_of),
        "quiz_agreement": section_quiz_agreement(tables, window),
        "socratic": section_socratic(tables, window),
        "essay_studio": section_essay(tables, window),
        "adaptive_trail": section_adaptive(tables, window),
    }
    check_clean(json.dumps(report))
    return report


def faith_words_in(text: str) -> list[str]:
    low = text.lower()
    return [w for w in FAITH_WORDS if w in low]


def check_clean(text: str) -> None:
    found = faith_words_in(text)
    if found:
        raise FaithWordInReport(
            "refusing to produce a report that contains: " + ", ".join(found)
        )


def _v(x: Any) -> str:
    return "not available" if x is None else str(x)


def render_markdown(report: dict) -> str:
    w = report["window"]
    window_text = f"{w['since'] or 'the start'} to {w['until'] or 'the export'}"
    lines = [
        "# Outcomes evidence for one child",
        "",
        report["about"],
        "",
        f"- Window: {window_text}",
        f"- Read as of: {report['as_of']}",
        "",
        "## 1. Progress over the window",
        "",
    ]
    p = report["progress"]
    if not p["areas"]:
        lines.append("No mastery area has any recorded evidence or work.")
    else:
        lines += [
            "| Area | Skills with evidence | Crossed into secure | Evidence updates | Completed work "
            "| Secure now | Evidence all time | Calibrated (threshold) |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for a in p["areas"]:
            lines.append(
                f"| {a['area']} | {_v(a['skills_with_evidence_in_window'])} | "
                f"{_v(a['skills_crossed_into_secure_in_window'])} | {_v(a['evidence_updates_in_window'])} | "
                f"{a['completed_work_in_window']} | {_v(a['skills_secure_now'])} | "
                f"{_v(a['evidence_count_all_time'])} | {'yes' if a['calibrated'] else 'no'} "
                f"({a['calibration_threshold']}) |"
            )
    if p["unreadable_log_rows"]:
        lines.append(f"\n{p['unreadable_log_rows']} evidence log row(s) could not be read.")
    lines += ["", f"What it shows: {p['can_show']}", "", f"What it cannot show: {p['cannot_show']}", ""]

    g = report["guarantee"]
    lines += [
        "## 2. The thirty-day mastery guarantee",
        "",
        f"- Result: **{g['status']}** ({g['reason']})",
        f"- First recorded work: {_v(g.get('first_activity'))}",
        f"- Day thirty: {_v(g.get('deadline'))}",
        f"- First secure skill: {_v(g.get('first_secure'))}"
        + ("" if g.get("first_secure_is_exact") is not False else " (on or before this date)"),
        "",
        f"What it shows: {g['can_show']}",
        "",
        f"What it cannot show: {g['cannot_show']}",
        "",
    ]

    q = report["quiz_agreement"]
    t = q["table"]
    lines += ["## 3. Bede's estimate against an adult's marks", ""]
    if not q["questions_compared"]:
        lines.append(
            "No marked math question on a confirmed quiz could be compared in this window "
            f"(confirmed math quizzes: {q['confirmed_math_quizzes']}; questions with no Bede "
            f"estimate: {q['questions_with_no_bede_estimate']}; unconfirmed quizzes left out: "
            f"{q['unconfirmed_quizzes_left_out']})."
        )
    else:
        lines += [
            f"Confirmed math quizzes: {q['confirmed_math_quizzes']}. Questions compared: "
            f"{q['questions_compared']}; Bede and the adult agreed on {q['agreements']}.",
            "",
            "| Bede's estimate | Adult marked correct | Adult marked incorrect |",
            "| --- | --- | --- |",
            f"| Secure | {t['secure_correct']} | {t['secure_incorrect']} |",
            f"| Not secure | {t['not_secure_correct']} | {t['not_secure_incorrect']} |",
            "",
            f"Partly right marks left out: {q['partly_right_marks_left_out']}. Questions with no "
            f"Bede estimate: {q['questions_with_no_bede_estimate']}. Unconfirmed quizzes left "
            f"out: {q['unconfirmed_quizzes_left_out']}.",
        ]
        if q["optimistic"]:
            lines.append(
                "\n**Optimistic:** the evidence log is off, so this compares against today's "
                "estimate, which already counts the quiz's own marks."
            )
    lines += ["", f"What it shows: {q['can_show']}", "", f"What it cannot show: {q['cannot_show']}", ""]

    s = report["socratic"]
    lines += ["## 4. How Bede asked", ""]
    if not s["available"]:
        lines.append(s["reason"])
    else:
        sm = s["summary"]
        tot, sh = sm["totals"], sm["shares"]

        def pct(x):
            return "n/a" if x is None else f"{x * 100:.0f}%"
        lines += [
            f"- Conversations: {sm['conversations']}; Bede replies: {tot['bede_replies']}",
            f"- Replies ending with a question: {tot['ends_with_question']} ({pct(sh['ends_with_question'])})",
            f"- Replies with no question: {tot['statement_only']} ({pct(sh['statement_only'])})",
            f"- Told the answer after silence or filler: {tot['handed_over_after_non_attempt']} of "
            f"{tot['question_then_non_attempt']}",
            f"- Longest question-only run: {sm['longest_question_run']}; runs past the limit: "
            f"{tot['runs_past_limit']}",
        ]
    if s["unreadable_transcripts"]:
        lines.append(f"\n{s['unreadable_transcripts']} saved conversation(s) could not be read.")
    lines += ["", f"What it shows: {s['can_show']}", "", f"What it cannot show: {s['cannot_show']}", ""]

    e = report["essay_studio"]
    pr = e["proposals"]
    lines += [
        "## 5. Essay Studio: Bede's reading and the parent's decision",
        "",
        f"- Accepted as proposed: {pr['approved']}",
        f"- Edited by the parent: {pr['edited']}",
        f"- Rejected: {pr['rejected']}",
        f"- Still waiting for a decision: {pr['pending']}",
        f"- In edited readings, domain ratings the parent raised: {e['domain_ratings_changed_by_parent']['up']}, "
        f"lowered: {e['domain_ratings_changed_by_parent']['down']}",
        f"- Secure call raised: {e['secure_call_changed_by_parent']['up']}, lowered: "
        f"{e['secure_call_changed_by_parent']['down']}; support level changed: "
        f"{e['support_level_changed_by_parent']}",
        "",
        f"What it shows: {e['can_show']}",
        "",
        f"What it cannot show: {e['cannot_show']}",
        "",
    ]

    ad = report["adaptive_trail"]
    lines += [
        "## 6. Adaptive teaching trail",
        "",
        f"- Teaching moves recorded: {ad['recorded_teaching_moves']}",
        f"- Followed later by completed work on the same skill: {ad['followed_by_later_work_on_the_same_skill']}",
    ]
    for reason, n in ad["by_reason"].items():
        lines.append(f"- Reason `{reason}`: {n}")
    lines += [
        "",
        f"What it shows: {ad['can_show']}",
        "",
        f"What it cannot show: {ad['cannot_show']}",
        "",
    ]
    text = "\n".join(lines)
    check_clean(text)
    return text


def parse_date(value: Optional[str]) -> Optional[date]:
    return date.fromisoformat(value) if value else None


def window_from(since: Optional[str], until: Optional[str]) -> Window:
    return Window(parse_date(since), parse_date(until))


def iter_exports(obj: Any) -> Iterable[dict]:
    """A parent export, or a list holding exactly the one child's export."""
    if isinstance(obj, dict) and isinstance(obj.get("tables"), dict):
        yield obj
    elif isinstance(obj, list):
        for item in obj:
            yield from iter_exports(item)
