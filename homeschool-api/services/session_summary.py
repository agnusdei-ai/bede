"""The grown-ups' per-session summary (docs/DECISIONS.md entry 56, phase 1).

One entry per sign-in, organised around mastery goals rather than time. Each
piece says who decided it, as in the scoring matrix:

  * practice: code-checked answers (Sound Time, Number Time, Map Practice),
    counted right on the first try and after a hint. The work ledger never
    records a missed or shown answer, and neither does this summary (owner
    ruling 2026-12-07). Decided by code.
  * lesson_checkins: skills Bede noted during a lesson. They move mastery on
    Bede's judgment alone, the one recorded exception to "no mastery change
    from model output alone", and are labelled so. Decided by Bede.
  * recitation: the session's recitation observations, each a proposal for
    the educator. Nothing moves mastery in phase 1.
  * essay: Essay Studio drafts worked on in the session's span, and readings
    awaiting the educator.

Every practice and check-in skill carries a next step taken from that
skill's own mastery engine; a recitation observation carries its own.

Never reported: minutes, durations, percentages, a score or a level for the
child. The summary is for adults only; no child route serves it.

Only work written while MASTERY_TRACE_ENABLED is on carries a session
reference, so work from before phase 1 does not appear here.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from core.log_redaction import learner_ref
from core.session_ref import REF_PATTERN
from services import recitation_observations as observations

log = logging.getLogger(__name__)

#: Code-checked ledger rows: a practice round, or Map Practice (which records
#: with no source). Handwriting is never checked, so it is not here.
_PRACTICE_AREAS_WITHOUT_SOURCE = ("map_skills",)
_NOT_CHECKED_AREAS = ("handwriting",)
#: Recitation ledger rows are shown through their observations instead.
_RECITATION_SOURCES = ("recitation", "recitation_rehearsal")
_MAX_LEDGER_ROWS = 400
MAX_SESSIONS = 10

SummaryFor = Callable[[str], Awaitable[Optional[dict]]]


def kind_of(subject_area: str, detail: dict) -> Optional[str]:
    """practice, lesson_checkin, or None for a row the summary leaves out."""
    source = detail.get("source")
    if source in _RECITATION_SOURCES or source == "marked_quiz":
        return None
    if subject_area in _NOT_CHECKED_AREAS:
        return None
    if source == "practice_round" or subject_area in _PRACTICE_AREAS_WITHOUT_SOURCE:
        return "practice"
    if source is None:
        return "lesson_checkin"
    return None


def next_step(summary: Optional[dict], skill_id: str) -> Optional[dict]:
    """The next step for one skill, from its own engine's summary: keep
    practising it while it is not secure, else the engine's first next step.
    None when there is no mastery record for it."""
    if not summary:
        return None
    level = None
    for domain in summary.get("domains") or []:
        for skill in domain.get("skills") or []:
            sid = str(skill.get("skill_id", ""))
            if sid == skill_id or sid.endswith("." + skill_id):
                level, label = skill.get("level"), skill.get("label")
                break
        if level:
            break
    if not level:
        return None
    if level != "secure":
        return {"kind": "keep_practising", "label": label}
    for step in summary.get("next_steps") or []:
        sid = str(step.get("skill_id", ""))
        if sid != skill_id and not sid.endswith("." + skill_id):
            return {"kind": "move_on", "label": step.get("label")}
    return {"kind": "secure", "label": label}


def group(ledger: list[dict], recitation: list[dict]) -> dict[str, dict]:
    """Ledger rows ({subject_area, skill_id, detail, on}) and observation rows,
    grouped by session reference. Rows without a valid reference are left out."""
    sessions: dict[str, dict] = {}

    def entry(ref: str) -> dict:
        return sessions.setdefault(ref, {"session": ref, "first": None, "last": None,
                                         "practice": {}, "lesson_checkins": {}, "recitation": []})

    def stretch(s: dict, when: datetime) -> None:
        s["first"] = when if s["first"] is None or when < s["first"] else s["first"]
        s["last"] = when if s["last"] is None or when > s["last"] else s["last"]

    for row in ledger:
        d = row["detail"]
        ref = d.get("session_ref")
        if not isinstance(ref, str) or not REF_PATTERN.match(ref):
            continue
        kind = kind_of(row["subject_area"], d)
        if kind is None:
            continue
        s = entry(ref)
        stretch(s, row["at"])
        key = (row["subject_area"], row["skill_id"])
        item = s["practice" if kind == "practice" else "lesson_checkins"].setdefault(key, {
            "subject_area": row["subject_area"], "skill_id": row["skill_id"],
            "label": d.get("label") or row["skill_id"], "first_try": 0, "after_hint": 0,
        })
        if d.get("assistance") == "unaided":
            item["first_try"] += 1
        else:
            item["after_hint"] += 1
    for obs in recitation:
        ref = obs.get("session_ref")
        if not isinstance(ref, str) or not REF_PATTERN.match(ref):
            continue
        s = entry(ref)
        stretch(s, obs["at"])
        s["recitation"].append(observations.view(obs))
    return sessions


async def _ledger_rows(db, student_name: str) -> list[dict]:
    from sqlalchemy import select

    from core import student_keys
    from core.database import SkillActivityLog
    from core.encryption import decrypt_json, student_aad

    rows = (await db.execute(
        select(SkillActivityLog).where(SkillActivityLog.student_name == student_name)
        .order_by(SkillActivityLog.completed_at.desc()).limit(_MAX_LEDGER_ROWS)
    )).scalars().all()
    if not rows:
        return []
    key = await student_keys.get_existing(db, student_name)
    out = []
    for r in rows:
        try:
            d = decrypt_json(r.detail_enc, student_aad(
                "skill_activity_log", "detail_enc", student_name, r.subject_area, r.skill_id), key)
        except Exception:
            log.warning("session summary: a ledger row was unreadable for %s", learner_ref(student_name))
            continue
        out.append({"subject_area": r.subject_area, "skill_id": r.skill_id, "detail": d,
                    "at": _aware(r.completed_at)})
    return out


def _aware(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


async def _essay(db, student_name: str, first: Optional[datetime], last: Optional[datetime]) -> dict:
    """Plaintext columns only: drafts updated in the span, and readings
    awaiting the educator. Nothing the student wrote is read."""
    from sqlalchemy import func, select

    from core.database import EssayDraft, EssayProposal

    drafts: list[str] = []
    if first is not None and last is not None:
        found = (await db.execute(
            select(EssayDraft.status, EssayDraft.updated_at).where(EssayDraft.student_name == student_name)
        )).all()
        drafts = sorted(status for status, at in found if first <= _aware(at) <= last)
    pending = (await db.execute(
        select(func.count()).select_from(EssayProposal).where(
            EssayProposal.student_name == student_name, EssayProposal.status == "pending")
    )).scalar_one()
    return {"drafts": drafts, "readings_awaiting_you": int(pending)}


async def _finish(db, student_name: str, s: dict, summary_for: SummaryFor, summaries: dict) -> dict:
    async def summary(area: str) -> Optional[dict]:
        if area not in summaries:
            try:
                summaries[area] = await summary_for(area)
            except Exception:
                summaries[area] = None
        return summaries[area]

    async def items(table: dict) -> list[dict]:
        out = []
        for item in table.values():
            out.append({**item, "next_step": next_step(await summary(item["subject_area"]), item["skill_id"])})
        return sorted(out, key=lambda i: (i["subject_area"], i["label"]))

    return {
        "session": s["session"],
        "on": s["last"].date().isoformat() if s["last"] else None,
        "practice": {"decided_by": "code", "skills": await items(s["practice"])},
        "lesson_checkins": {"decided_by": "bede", "skills": await items(s["lesson_checkins"])},
        "recitation": {"decided_by": "educator", "proposals_only": True, "observations": s["recitation"]},
        "essay": {"decided_by": "educator", **await _essay(db, student_name, s["first"], s["last"])},
    }


async def recent(db, student_name: str, summary_for: SummaryFor, limit: int = MAX_SESSIONS) -> list[dict]:
    """The latest sessions, newest first."""
    obs = await observations.read(db, student_name)
    obs = [{**o, "at": _aware(datetime.fromisoformat(o["observed_at"])) if o.get("observed_at")
            else datetime.combine(o["on"], datetime.min.time(), timezone.utc)} for o in obs]
    sessions = group(await _ledger_rows(db, student_name), obs)
    ordered = sorted(sessions.values(), key=lambda s: s["last"], reverse=True)[:limit]
    summaries: dict = {}
    return [await _finish(db, student_name, s, summary_for, summaries) for s in ordered]


async def current(db, student_name: str, ref: str, since: Optional[datetime],
                  summary_for: SummaryFor) -> dict:
    """One session, for the end-of-session summary: the sign-in `ref`, with
    essay work counted from `since` (the sign-in's own start)."""
    sessions = [s for s in await recent(db, student_name, summary_for, limit=MAX_SESSIONS * 5)
                if s["session"] == ref]
    if sessions:
        out = sessions[0]
    else:
        out = {"session": ref, "on": None,
               "practice": {"decided_by": "code", "skills": []},
               "lesson_checkins": {"decided_by": "bede", "skills": []},
               "recitation": {"decided_by": "educator", "proposals_only": True, "observations": []}}
    out["essay"] = {"decided_by": "educator",
                    **await _essay(db, student_name, since, datetime.now(timezone.utc))}
    return out
