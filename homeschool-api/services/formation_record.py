"""
The formation record: which days the formation ROUTINE was held, and which
fixed catalog items were part of Bede's lesson on those days. A record of
the routine, never of the child.

WHY IT EXISTS. Bede offers classical formation (Morning Time, Scripture &
Bible Study, Saints & Catechism, and the Latin and Greek foundations) and
rightly never scores it. That left a parent with no record that the routine
happened at all: subject_coverage.py knows only the LAST day a subject was
taught, and the work ledger records completed work, which formation is not.
This module answers "on which days was Morning Time held this month, and
which prayers and poems were in it" and nothing else.

WHAT IS RECORDED, AND FROM WHERE. At the moment the server builds a real
(parent or child, never demo) lesson's subject prompt, record_from_prompt()
writes one row for (student, the child's local date, subject):

  * that the subject was held, for the five FORMATION_SUBJECTS;
  * the fixed catalog items that prompt actually carried: the day's opening
    or closing prayer (services/prayer_catalog.py's daily rotation), the
    week's Morning Time prayer and poem, the week's Latin or Greek term, and
    St. Thomas Aquinas in his feast week, when the Saints block opens with him.

Each item is recomputed with the same catalog selector and the same
arguments the prompt builder uses, and is then kept only if its exact
rendered marker is present in the prompt text that was sent. So an item is
recorded only if it really went to the model, and nothing here reads the
model's reply: what Bede said, and anything the child said or did, are
outside this record by construction.

WHAT IS REFUSED, AND ENFORCED BY tests/test_formation_record.py. No
participation flag, no "the child prayed", no response, no time spent, no
count of the child's turns, nothing a model judged; no ranking across
siblings, no streaks, no goals. FORBIDDEN_FIELD_SUBSTRINGS names the words
someone would reach for, and the tests fail if any field name, payload key,
the payload's note or the parent card's copy contains one. The same refusal
CLAUDE.md makes for a child's spiritual engagement ("Bede's Constitution"),
applied to the one record that sits closest to it.

Nothing here reaches a prompt. services/ai_service.py imports only
record_from_prompt; the read side is reached only by the parent route.

Parent-only, like the coverage card it sits beside.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from core.log_redaction import exc_text, learner_ref
from models.schemas import SUBJECT_LABELS, SessionConfig, Subject

log = logging.getLogger(__name__)

#: The subjects whose days are recorded as "held". Prayer items can also come
#: from another subject (the day's opening prayer opens whichever subject is
#: first), and those are recorded under that subject without counting it as
#: a formation day.
FORMATION_SUBJECTS: tuple[Subject, ...] = (
    Subject.morning_time,
    Subject.scripture,
    Subject.saints,
    Subject.latin,
    Subject.greek,
)

#: The closed vocabulary of item kinds.
ITEM_KINDS = (
    "opening_prayer",
    "closing_prayer",
    "weekly_prayer",
    "poem",
    "latin_term",
    "greek_term",
    "saint",
)

#: Words a field, key or sentence in this record must never contain. Wide on
#: purpose: a guard with a narrow vocabulary passes while the thing it forbids
#: arrives under another name (services/diagnostic/music.py's lesson).
FORBIDDEN_FIELD_SUBSTRINGS = (
    "engag", "particip", "score", "rating", "grade_of", "devot", "devout",
    "piety", "pious", "faithful", "attentive", "attention", "focus",
    "effort", "respon", "reacti", "enjoy", "interest", "prayed",
    "recited", "memoriz", "streak", "goal", "rank", "consisten", "minutes",
    "duration", "time_on", "turn_count", "turns", "progress", "level",
    "percent", "compliance", "habit", "growth", "spiritual",
)

DEFAULT_DAYS = 30
MAX_DAYS = 90


def _local_iso(today: Optional[date]) -> str:
    return (today or date.today()).isoformat()


def presented_items(
    config: SessionConfig,
    subject: Subject,
    prompt_text: str,
    locale: str = "en",
    today: Optional[date] = None,
) -> list[dict]:
    """The fixed catalog items this subject prompt actually carried.

    Pure. Recomputes each candidate with the prompt builder's own selector
    and arguments, then keeps it only if its exact rendered marker appears in
    `prompt_text`, so a candidate the builder did not send (a non-English
    poem slot, an upper-grade prompt with no catalogs, a Saints block outside
    the feast week) is never recorded.
    """
    from services import greek_catalog, latin_catalog, poetry_catalog, prayer_catalog
    from services.aquinas_catalog import _in_feast_week

    salt = config.current_term
    items: list[dict] = []

    def keep(kind: str, title: str, marker: str) -> None:
        if marker and marker in prompt_text:
            items.append({"kind": kind, "title": title})

    if config.subjects and subject == config.subjects[0]:
        entry = prayer_catalog.daily_prayer_for("opening", salt, today)
        if entry:
            keep("opening_prayer", entry["title"],
                 f'Today\'s opening prayer is the "{entry["title"]}"')
    if config.subjects and subject == config.subjects[-1]:
        entry = prayer_catalog.daily_prayer_for("closing", salt, today)
        if entry:
            keep("closing_prayer", entry["title"],
                 f'Today\'s closing prayer is the "{entry["title"]}"')

    if subject == Subject.morning_time:
        entry = prayer_catalog.prayer_for_week(config.grade, config.grade_stage, salt, today)
        if entry:
            keep("weekly_prayer", entry["title"],
                 f'This week\'s prayer for Morning Time is the "{entry["title"]}"')
    if subject in (Subject.morning_time, Subject.living_books):
        entry = poetry_catalog.poem_for_week(config.grade, config.grade_stage, salt, today)
        if entry:
            keep("poem", f'{entry["title"]}, by {entry["poet"]}',
                 f'This week\'s poem is "{entry["title"]}" by {entry["poet"]}')
    if subject == Subject.latin:
        term = latin_catalog.term_for_week(config.grade, config.grade_stage, salt, today)
        if term:
            keep("latin_term", f'{term["latin"]} ({term["english"]})',
                 f"THIS WEEK'S TERM: {term['latin']} ")
    if subject == Subject.greek:
        term = greek_catalog.term_for_week(config.grade, config.grade_stage, salt, today)
        if term:
            keep("greek_term", f'{term["greek"]} ({term["transliteration"]}, {term["english"]})',
                 f"THIS WEEK'S TERM: {term['greek']} ({term['transliteration']})")
    if subject == Subject.saints and _in_feast_week(today):
        keep("saint", "St. Thomas Aquinas", "<saint_thomas_aquinas>")
    return items


def _aad(student_name: str, local_date: str, subject: str) -> bytes:
    from core.encryption import student_aad
    return student_aad("formation_records", "items_enc", student_name, local_date, subject)


async def record_from_prompt(
    db,
    config: SessionConfig,
    subject: Subject,
    prompt_text: str,
    locale: str = "en",
    today: Optional[date] = None,
) -> bool:
    """Write today's row for this subject, once. Returns True if written.

    Best-effort: a failure is logged and swallowed, never raised into the
    child's turn. A subject outside FORMATION_SUBJECTS with no catalog item
    writes nothing. The caller is responsible for calling this only on a
    real (parent or child) lesson; the demo and the sandbox never do.
    """
    if db is None:
        return False
    items = presented_items(config, subject, prompt_text, locale, today)
    if subject not in FORMATION_SUBJECTS and not items:
        return False

    from sqlalchemy import select

    from core import student_keys
    from core.database import FormationRecord
    from core.encryption import encrypt_json

    student_name = config.student_name
    local_iso = _local_iso(today)
    try:
        existing = (await db.execute(
            select(FormationRecord.subject).where(
                FormationRecord.student_name == student_name,
                FormationRecord.local_date == local_iso,
                FormationRecord.subject == subject.value,
            )
        )).first()
        if existing is not None:
            return False
        key = await student_keys.get_or_create(db, student_name)
        db.add(FormationRecord(
            student_name=student_name,
            local_date=local_iso,
            subject=subject.value,
            items_enc=encrypt_json({"items": items}, _aad(student_name, local_iso, subject.value), key),
        ))
        await db.commit()
        return True
    except Exception as exc:
        # A concurrent turn for the same subject and day loses on the primary
        # key and lands here, which is the once-per-day guarantee working.
        await db.rollback()
        log.warning("Formation-record write failed for %s: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        return False


async def summarize(db, student_name: str, since_days: int = DEFAULT_DAYS) -> dict:
    """Counts and dates for one student over the window. Never a score."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import FormationRecord
    from core.encryption import decrypt_json

    since_days = max(1, min(int(since_days), MAX_DAYS))
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=since_days)).isoformat()
    try:
        rows = (await db.execute(
            select(FormationRecord).where(
                FormationRecord.student_name == student_name,
                FormationRecord.local_date > cutoff,
            )
        )).scalars().all()
    except Exception as exc:
        log.warning("Formation-record read failed for %s: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        rows = []

    key = await student_keys.get_existing(db, student_name) if rows else None
    dates_by_subject: dict[str, set[str]] = {}
    items_out: list[dict] = []
    for row in rows:
        if row.subject in {s.value for s in FORMATION_SUBJECTS}:
            dates_by_subject.setdefault(row.subject, set()).add(row.local_date)
        try:
            detail = decrypt_json(row.items_enc, _aad(student_name, row.local_date, row.subject), key)
        except Exception:
            log.warning("Skipped a formation-record row that could not be read")
            continue
        for item in detail.get("items", []):
            if item.get("kind") in ITEM_KINDS and isinstance(item.get("title"), str):
                items_out.append({
                    "date": row.local_date,
                    "subject": row.subject,
                    "kind": item["kind"],
                    "title": item["title"],
                })
    return to_payload(since_days, dates_by_subject, items_out)


def to_payload(since_days: int, dates_by_subject: dict, items: list[dict]) -> dict:
    """The API shape. Subjects in their fixed order, never sorted by count."""
    subjects = []
    for s in FORMATION_SUBJECTS:
        dates = sorted(dates_by_subject.get(s.value, ()), reverse=True)
        if not dates:
            continue
        subjects.append({
            "subject": s.value,
            "label": SUBJECT_LABELS.get(s, s.value),
            "days_held": len(dates),
            "dates": dates,
        })
    kind_order = {k: i for i, k in enumerate(ITEM_KINDS)}
    items = sorted(items, key=lambda i: (i["date"], -kind_order[i["kind"]]), reverse=True)
    return {
        "since_days": since_days,
        "subjects": subjects,
        "items": items,
        "note": (
            "This lists the days each part of the formation routine was held "
            "and the prayers, poems and words that were part of Bede's lesson "
            "on those days. It records nothing about your child."
        ),
    }
