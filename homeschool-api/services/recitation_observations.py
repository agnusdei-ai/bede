"""Recitation observations for the grown-ups (docs/DECISIONS.md entry 56).

Phase 1 of the mastery trace. When a child finishes a rehearsal in Orator's
Studio, or a "Your turn" attempt in Shakespeare practice, Bede keeps one
observation of what the server's own check showed, for the educator to read.
Nothing here moves mastery: phase 2 adds the educator's confirm, edit or
reject, and only a confirmed observation will ever count.

Everything is computed in code, with no model call:

  * marks: the passage's own words, each said, missed or swapped, plus a mark
    where the child added a word. The child's words are never kept: a swapped
    word keeps the passage's word only, and an added word is a mark with no
    word at all.
  * counts of those marks, the aids on screen (full, first letters, blanks,
    hidden), how many lines the child asked to see, and the mode (spoken or
    typed);
  * a proposed level, labelled as a proposal wherever it is shown.

Never measured: timing, speed, delivery, expression, enjoyment or talent.
Prayer and devotional Scripture never produce an observation (the caller
checks the passage's `checks` and `records` flags first).

The level cut points below are PROVISIONAL: set in code, to be reviewed with
an educator before launch (entry 56).

Retention: an observation exists so the adult can see recitation practice
across a school year and, once phase 2 is approved, decide whether to confirm
it into a mastery estimate. Each is deleted RETENTION_DAYS after it was
observed by main.py's periodic purge, or at once with the learner's data.
Turning the trace off stops new ones and deletes none.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Optional, Sequence

AREAS = ("orators_studio", "shakespeare_recitation")
#: How long an observation is kept (one school year, with room for a summer).
RETENTION_DAYS = 365
AIDS = ("full", "first_letters", "blanks", "hidden")
MODES = ("spoken", "typed")
STATUSES = ("said", "missed", "swapped", "added")
LEVELS = ("beginning", "developing", "secure_today", "held")
NEXT_STEPS = {
    "beginning": "rehearse_with_letters",
    "developing": "try_hidden",
    "secure_today": "again_another_day",
    "held": "new_passage",
}

# Provisional cut points (entry 56: reviewed with an educator before launch).
#: Share of the passage's words that may be missed, swapped or added while the
#: attempt still reads as secure, with at least MIN_ALLOWANCE words allowed.
ALLOWANCE_SHARE = 0.05
MIN_ALLOWANCE = 1
#: Below this share of words said, a hidden attempt reads as beginning.
MOST_SHARE = 0.5

#: Words no field, level or label may carry (guard 1).
FORBIDDEN_FIELD_SUBSTRINGS = (
    "time", "speed", "fast", "slow", "pace", "duration", "second", "minute",
    "delivery", "expression", "prosody", "fluency", "enjoy", "talent", "gift",
)


def marks_from_compare(result: dict) -> list[list[dict]]:
    """Orator's Studio's check result, without anything the child said."""
    out: list[list[dict]] = []
    for line in result.get("lines") or []:
        marks: list[dict] = []
        for item in line:
            status = item.get("status")
            if status == "added":
                marks.append({"s": "added"})
            elif status in ("said", "missed", "swapped"):
                marks.append({"w": str(item.get("word", "")), "s": status})
        out.append(marks)
    return out


def marks_from_recall(words: Sequence[Sequence[str]], recalled: Sequence[Sequence[bool]]) -> list[list[dict]]:
    """Shakespeare practice's recall result: each passage word said or missed."""
    out: list[list[dict]] = []
    # Lengths match by construction (recall() flags every word it counts); a
    # mismatch truncates rather than failing a child's finished attempt.
    for line_words, line_flags in zip(words, recalled, strict=False):
        out.append([{"w": str(w), "s": "said" if ok else "missed"} for w, ok in zip(line_words, line_flags, strict=False)])
    return out


def counts(marks: Iterable[Iterable[dict]]) -> dict:
    tally = {s: 0 for s in STATUSES}
    for line in marks:
        for m in line:
            if m.get("s") in tally:
                tally[m["s"]] += 1
    tally["total"] = tally["said"] + tally["missed"] + tally["swapped"]
    return tally


def allowance(total: int) -> int:
    return max(MIN_ALLOWANCE, math.ceil(ALLOWANCE_SHARE * total))


def proposed_level(tally: dict, aid: str, lines_shown: int) -> str:
    """Beginning, developing or secure today. Held needs a later day and is
    worked out when observations are read (`with_retention`)."""
    total = tally.get("total", 0)
    if total <= 0:
        return "beginning"
    said_share = tally["said"] / total
    errors = tally["missed"] + tally["swapped"] + tally["added"]
    if aid in ("full", "first_letters"):
        return "beginning"
    if aid == "hidden" and lines_shown == 0 and errors <= allowance(total):
        return "secure_today"
    if aid == "hidden" and said_share < MOST_SHARE:
        return "beginning"
    return "developing"


@dataclass(frozen=True)
class Observation:
    area: str
    passage_id: str
    title: str
    turn: int
    marks: list
    aid: str
    lines_shown: int
    mode: str
    checked_all: bool
    session_ref: Optional[str] = None

    def detail(self) -> dict:
        tally = counts(self.marks)
        return {
            "title": self.title,
            "turn": self.turn,
            "lines": self.marks,
            "counts": tally,
            "aid": self.aid if self.aid in AIDS else "full",
            "lines_shown": max(0, int(self.lines_shown)),
            "mode": self.mode if self.mode in MODES else "typed",
            "checked_all": bool(self.checked_all),
            "proposed_level": proposed_level(tally, self.aid, self.lines_shown),
            **({"session_ref": self.session_ref} if self.session_ref else {}),
        }


def with_retention(rows: list[dict]) -> list[dict]:
    """Adds, to each observation (oldest first in, newest first out), whether
    it is held and what it showed about retention.

    Retention: an unaided attempt (hidden, no lines shown) on a passage that
    was observed on an earlier day. Held: secure today, and also secure on an
    earlier day. Each row needs "area", "passage_id", "on" (a date) and its
    detail fields."""
    seen_secure: dict[tuple, list[date]] = {}
    seen_any: dict[tuple, list[date]] = {}
    out = []
    for row in sorted(rows, key=lambda r: r["on"]):
        key = (row["area"], row["passage_id"])
        earlier_any = [d for d in seen_any.get(key, []) if d < row["on"]]
        earlier_secure = [d for d in seen_secure.get(key, []) if d < row["on"]]
        level = row["proposed_level"]
        unaided = row["aid"] == "hidden" and row["lines_shown"] == 0
        item = dict(row)
        item["retention"] = ({"since": max(earlier_any).isoformat(),
                              "said": row["counts"]["said"], "total": row["counts"]["total"]}
                             if earlier_any and unaided else None)
        if level == "secure_today" and earlier_secure:
            item["proposed_level"] = "held"
        item["next_step"] = NEXT_STEPS[item["proposed_level"]]
        out.append(item)
        seen_any.setdefault(key, []).append(row["on"])
        if level == "secure_today":
            seen_secure.setdefault(key, []).append(row["on"])
    return list(reversed(out))


# ── Storage ──────────────────────────────────────────────────────────────────
# Kept apart from the pure functions above. Encrypted with the student's own
# key, the row bound to its id. With RETAIN_MASTERY_PROFILES off, observations
# are kept in memory for the sign-in only and never written (entry 56).

import logging  # noqa: E402
import time  # noqa: E402
import uuid  # noqa: E402

log = logging.getLogger(__name__)

_SESSION_ONLY: dict[str, list[dict]] = {}
_SESSION_ONLY_AT: dict[str, float] = {}
_SESSION_ONLY_TTL_SECONDS = 6 * 3600
_SESSION_ONLY_MAX_STUDENTS = 500
_MAX_READ = 100


def _aad(student_name: str, row_id: str) -> bytes:
    from core.encryption import student_aad
    return student_aad("recitation_observations", "detail_enc", student_name, row_id)


def _sweep(now: float) -> None:
    for k in [k for k, at in _SESSION_ONLY_AT.items() if now - at > _SESSION_ONLY_TTL_SECONDS]:
        _SESSION_ONLY.pop(k, None)
        _SESSION_ONLY_AT.pop(k, None)
    while len(_SESSION_ONLY) > _SESSION_ONLY_MAX_STUDENTS:
        oldest = min(_SESSION_ONLY_AT, key=_SESSION_ONLY_AT.get)
        _SESSION_ONLY.pop(oldest, None)
        _SESSION_ONLY_AT.pop(oldest, None)


async def store(db, student_name: str, obs: Observation) -> bool:
    """Keep one observation. Returns True when it was kept. Best-effort: a
    failure is logged without content and never reaches the child's turn."""
    from core.config import settings
    from core.log_redaction import exc_summary, learner_ref

    from core import trace_state

    if not trace_state.enabled() or obs.area not in AREAS:
        return False
    detail = obs.detail()
    if not settings.retain_mastery_profiles:
        now = time.monotonic()
        _sweep(now)
        _SESSION_ONLY.setdefault(student_name, []).append(
            {"area": obs.area, "passage_id": obs.passage_id, "on": date.today(), **detail})
        _SESSION_ONLY_AT[student_name] = now
        return True
    from core import student_keys
    from core.database import RecitationObservation
    from core.encryption import encrypt_json

    try:
        key = await student_keys.get_or_create(db, student_name)
        row_id = str(uuid.uuid4())
        db.add(RecitationObservation(
            id=row_id, student_name=student_name, area=obs.area, passage_id=obs.passage_id,
            detail_enc=encrypt_json(detail, _aad(student_name, row_id), key),
        ))
        await db.commit()
        return True
    except Exception as exc:
        await db.rollback()
        log.warning("Recitation observation not kept for %s: %s", learner_ref(student_name), exc_summary(exc))
        return False


async def read(db, student_name: str) -> list[dict]:
    """The student's observations, newest first, with retention and held
    worked out. Rows that will not decrypt are left out without content."""
    from sqlalchemy import select

    from core.config import settings

    if not settings.retain_mastery_profiles:
        rows = list(_SESSION_ONLY.get(student_name, []))
        return with_retention(rows)
    from core import student_keys
    from core.database import RecitationObservation
    from core.encryption import decrypt_json

    found = (await db.execute(
        select(RecitationObservation).where(RecitationObservation.student_name == student_name)
        .order_by(RecitationObservation.observed_at.desc()).limit(_MAX_READ)
    )).scalars().all()
    if not found:
        return []
    key = await student_keys.get_existing(db, student_name)
    rows = []
    for r in found:
        try:
            d = decrypt_json(r.detail_enc, _aad(student_name, r.id), key)
        except Exception:
            log.warning("recitation observation row unreadable")
            continue
        rows.append({"id": r.id, "area": r.area, "passage_id": r.passage_id,
                     "observed_at": r.observed_at.replace(microsecond=0).isoformat(),
                     "on": r.observed_at.date(), **d})
    return with_retention(rows)


def view(row: dict) -> dict:
    """What an adult is shown: never the child's attempt (it was never kept)."""
    return {k: (v.isoformat() if isinstance(v, date) else v)
            for k, v in row.items() if k != "session_ref"}


async def purge_expired(db, now=None) -> int:
    """Delete observations older than RETENTION_DAYS. Called by main.py's
    periodic purge. Returns how many rows were deleted."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import delete

    from core.database import RecitationObservation

    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
    result = await db.execute(delete(RecitationObservation).where(RecitationObservation.observed_at < cutoff))
    await db.commit()
    return result.rowcount or 0
