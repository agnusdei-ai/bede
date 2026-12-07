"""The grown-ups' per-sign-in summary (docs/DECISIONS.md entry 56, phase 1).

One entry per sign-in (not per day, and not across devices: a sign-in on
another tablet is its own entry), organised around mastery goals rather than
time. What each record is comes from services/evidence_contract.py, and each
piece says who decided it, as in the scoring matrix:

  * practice: code-checked answers (Sound Time, Number Time, Map Practice),
    counted right on the first try, after a hint, and with help, kept apart.
    The work ledger never records a missed or shown answer, and neither does
    this summary (owner ruling 2026-12-07); the view says so in words.
  * marked_quizzes: questions the teacher marked right on a quiz the adult
    confirmed, under the adult's confirming sign-in. Decided by an adult.
  * lesson_checkins: skills Bede noted during a lesson. They move mastery on
    Bede's judgment alone, the one recorded exception to "no mastery change
    from model output alone", and are labelled so. Decided by Bede.
  * recitation: the sign-in's recitation observations, passage comparison
    only, each a proposal for the educator. Nothing moves mastery in phase 1.
  * essay: Essay Studio drafts linked to this sign-in by its reference, and,
    for drafts with no such link, drafts matched by time and labelled so.
    Activity, not a measure of writing. Readings awaiting the educator.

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
from services import evidence_contract as contract
from services import recitation_observations as observations

log = logging.getLogger(__name__)

_MAX_LEDGER_ROWS = 400
MAX_SESSIONS = 10

SummaryFor = Callable[[str], Awaitable[Optional[dict]]]


def kind_of(subject_area: str, detail: dict) -> Optional[str]:
    """Which section a ledger row belongs to (practice, marked_quizzes,
    lesson_checkins), or None for a row the summary leaves out."""
    return contract.section_of(subject_area, detail)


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
                                         "practice": {}, "marked_quizzes": {}, "lesson_checkins": {},
                                         "recitation": []})

    def stretch(s: dict, when: datetime) -> None:
        s["first"] = when if s["first"] is None or when < s["first"] else s["first"]
        s["last"] = when if s["last"] is None or when > s["last"] else s["last"]

    for row in ledger:
        d = row["detail"]
        ref = d.get("session_ref")
        if contract.ref_of(ref) is None:
            continue
        kind = kind_of(row["subject_area"], d)
        if kind is None:
            continue
        s = entry(ref)
        stretch(s, row["at"])
        key = (row["subject_area"], row["skill_id"])
        item = s[kind].setdefault(key, {
            "subject_area": row["subject_area"], "skill_id": row["skill_id"],
            "label": d.get("label") or row["skill_id"],
            "first_try": 0, "after_hint": 0, "with_help": 0, "not_recorded": 0,
        })
        # Kept apart, and never guessed: a row that does not say how it went
        # is counted as not recorded, not as first try.
        item[contract.attempt_of(d.get("assistance")) or "not_recorded"] += 1
    for obs in recitation:
        ref = obs.get("session_ref")
        if contract.ref_of(ref) is None:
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


#: How many sign-in links one draft keeps (the newest). Past that the oldest
#: link is dropped and counted, and a draft with dropped links never claims
#: its links are complete.
MAX_DRAFT_SIGN_INS = 20


async def _essay_drafts(db, student_name: str) -> list[dict]:
    """Saved drafts: status, last update, and the sign-in links kept in each
    draft's encrypted detail. The text is decrypted with the rest of the
    detail and dropped here; nothing the student wrote leaves this function."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import EssayDraft
    from core.encryption import decrypt_json, student_aad

    rows = (await db.execute(select(EssayDraft).where(EssayDraft.student_name == student_name))).scalars().all()
    if not rows:
        return []
    key = await student_keys.get_existing(db, student_name)
    out = []
    for row in rows:
        links: list = []
        dropped = 0
        try:
            d = decrypt_json(row.detail_enc, student_aad("essay_drafts", "detail_enc", student_name, row.id), key)
            links = [r for r in (d.get("sign_ins") or []) if contract.ref_of(r)]
            dropped = int(d.get("sign_ins_dropped") or 0)
        except Exception:
            log.warning("session summary: an essay draft was unreadable for %s", learner_ref(student_name))
        out.append({"status": row.status, "at": _aware(row.updated_at), "links": set(links), "dropped": dropped})
    return out


async def _essay(db, student_name: str, ref: Optional[str], first: Optional[datetime],
                 last: Optional[datetime]) -> dict:
    """Drafts linked to this sign-in by its reference, and drafts with no link
    to it that were last saved within its span, labelled as matched by time.
    A link records that the draft was worked on in this sign-in, not that all
    of it was, nor that the child worked alone. Readings awaiting the adult."""
    from sqlalchemy import func, select

    from core.database import EssayProposal

    linked: list[str] = []
    by_time: list[str] = []
    incomplete = False
    for draft in await _essay_drafts(db, student_name):
        if ref is not None and ref in draft["links"]:
            linked.append(draft["status"])
            incomplete = incomplete or draft["dropped"] > 0
        elif first is not None and last is not None and first <= draft["at"] <= last:
            by_time.append(draft["status"])
            incomplete = incomplete or draft["dropped"] > 0
    pending = (await db.execute(
        select(func.count()).select_from(EssayProposal).where(
            EssayProposal.student_name == student_name, EssayProposal.status == "pending")
    )).scalar_one()
    return {"decided_by": "educator", "activity_only": True,
            "drafts_linked": sorted(linked), "drafts_matched_by_time": sorted(by_time),
            "links_incomplete": incomplete, "readings_awaiting_you": int(pending)}


async def essay_decisions(db, student_name: str, limit: int = MAX_SESSIONS) -> list[dict]:
    """The adult's accepted or edited essay readings, newest first, as adult
    decisions on Bede's reading (never as an independently reviewed rubric).
    Ratings in words only, never the writing."""
    from routers.essay_studio import _proposals

    items = []
    for p in await _proposals(db, student_name):
        item = contract.from_essay_decision(student_name, p)
        if item is not None:
            items.append({"on": (item["at"] or "")[:10] or None, "exercise": item["skill_id"].split(".", 1)[1],
                          "decision": item["decision"], "ratings": item["result"],
                          "method": item["method"], "judged_by": item["judged_by"]})
    items.sort(key=lambda i: i["on"] or "", reverse=True)
    return items[:limit]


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
        "practice": {"decided_by": "code", "answers_shown_recorded": False,
                     "skills": await items(s["practice"])},
        "marked_quizzes": {"decided_by": "adult", "skills": await items(s["marked_quizzes"])},
        "lesson_checkins": {"decided_by": "bede", "skills": await items(s["lesson_checkins"])},
        "recitation": {"decided_by": "educator", "proposals_only": True, "method": "passage_comparison",
                       "observations": s["recitation"]},
        "essay": await _essay(db, student_name, s["session"], s["first"], s["last"]),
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
                  summary_for: SummaryFor, plan_subjects: Optional[list[str]] = None) -> dict:
    """One sign-in, for the end-of-session summary: the sign-in `ref`, with
    essay work matched by time from `since` (the sign-in's own start), and
    the mastery-tracked subjects in today's plan with no checked work listed
    as not assessed in this sign-in (which is not "not yet mastered")."""
    sessions = [s for s in await recent(db, student_name, summary_for, limit=MAX_SESSIONS * 5)
                if s["session"] == ref]
    if sessions:
        out = sessions[0]
    else:
        out = {"session": ref, "on": None,
               "practice": {"decided_by": "code", "answers_shown_recorded": False, "skills": []},
               "marked_quizzes": {"decided_by": "adult", "skills": []},
               "lesson_checkins": {"decided_by": "bede", "skills": []},
               "recitation": {"decided_by": "educator", "proposals_only": True,
                              "method": "passage_comparison", "observations": []}}
    out["essay"] = await _essay(db, student_name, ref, since, datetime.now(timezone.utc))
    out["not_assessed"] = not_assessed(out, plan_subjects or [])
    return out


def not_assessed(entry: dict, plan_subjects: list[str]) -> list[str]:
    """Mastery-tracked subjects in the plan with no checked work or lesson
    check-in in this sign-in. Says nothing about mastery."""
    seen = {item["subject_area"] for section in ("practice", "marked_quizzes", "lesson_checkins")
            for item in entry.get(section, {}).get("skills", [])}
    return [subject for subject in plan_subjects
            if subject in contract.SUBJECT_AREAS and not seen & set(contract.SUBJECT_AREAS[subject])]
