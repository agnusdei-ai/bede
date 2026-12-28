"""Tells a school's own safeguarding contact about a possible concern.

A family is never emailed about one. When a child says something worrying, or
sends a picture that may show harm, the reply (services/ai_service.py) is the
whole of what happens: no parent email, no lockout, no license change, nothing
sent to Agnus Dei. The alert that used to go to `PARENT_EMAIL` was removed by
the owner on 2026-12-28 (docs/DECISIONS.md), because the person reading it may
be the person the child is afraid of. The SAFEGUARDING audit entry is still
written, by the caller, without the child's words.

**School mode only.** A teacher-led session (the `educator` role), or any
session on a campus-licensed deployment (`BEDE_LOCATION_ID` set), emails
`SCHOOL_SAFEGUARDING_EMAIL`, the address the school designates. With none set,
no email is sent. It never falls back to `PARENT_EMAIL`.

**Duplicates.** The tutor client retries a turn whose connection dropped
(services/api.ts), so the same concern for the same learner within
`DUPLICATE_WINDOW_SECONDS` is emailed once. Only a SHA-256 digest is kept in
memory to recognize it, never the picture or the message.

**Delivery.** Each school-mode concern ends in one `SAFEGUARDING_ALERT` audit
entry saying what happened (`sent`, `duplicate`, `no_route`, `not_configured`,
`failed` or `held`), never the address.

**Second mention.** The touch patterns in services/touch_concern.py reach the
school's contact on the child's second mention, never the first (owner,
2026-12-28). The first is recorded as `held`. A mention is the child's own words
in a lesson or an essay. A resent message, another look at the same essay draft,
a passage to recite and a picture are not mentions. An earlier worrying message
of any kind counts as the first. Earlier mentions are read from this module's own
audit entries, so they last as long as those do (`AUDIT_RETENTION_DAYS`) and
survive a restart. If they cannot be read, the notice is held and says so. Bede
does not judge whether a child is telling the truth, and never questions them to
find out. Every concern that was emailed before these patterns still is, on the
first message.

None of this changes what the child was shown.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime, timezone

from core.config import settings

log = logging.getLogger(__name__)

DUPLICATE_WINDOW_SECONDS = 1800
_MAX_REMEMBERED = 2048
_recent: dict[str, float] = {}


def school_mode(role: str | None) -> bool:
    return role == "educator" or bool(settings.bede_location_id)


def _key(student_name: str, source: str) -> str:
    return hashlib.sha256(f"{student_name}\x00{source}".encode("utf-8")).hexdigest()


def _seen_recently(key: str, now: float) -> bool:
    for stale in [k for k, expires in _recent.items() if expires <= now]:
        _recent.pop(stale, None)
    if key in _recent:
        return True
    if len(_recent) >= _MAX_REMEMBERED:
        _recent.pop(min(_recent, key=_recent.get))
    _recent[key] = now + DUPLICATE_WINDOW_SECONDS
    return False


def _forget(key: str) -> None:
    _recent.pop(key, None)


#: One mention is counted and recorded at a time, so two close together are two.
_counting = asyncio.Lock()
_HELD = {"second_mention", "never"}


def _is_earlier_mention(entry: dict, student_name: str, ref: str) -> bool:
    detail = entry.get("detail") or ""
    if entry.get("event") != "safeguarding.alert_delivery" or entry.get("student") != student_name:
        return False
    if "kind=message" not in detail or "outcome=duplicate" in detail:
        return False
    return not ref or f"ref={ref}" not in detail.split()


async def _mentioned_before(student_name: str, ref: str) -> bool:
    """Whether this learner already has a recorded mention. Reads newest first."""
    from sqlalchemy import select

    from core import database
    from core.audit import _AUDIT_AAD
    from core.encryption import decrypt

    before = None
    async with database.AsyncSessionLocal() as db:
        while True:
            query = select(database.AuditLog.id, database.AuditLog.event_enc).order_by(database.AuditLog.id.desc()).limit(500)
            rows = (await db.execute(query if before is None else query.where(database.AuditLog.id < before))).all()
            for _, blob in rows:
                try:
                    entry = json.loads(decrypt(blob, _AUDIT_AAD))
                except Exception:  # one damaged row must not hide the others
                    continue
                if _is_earlier_mention(entry, student_name, ref):
                    return True
            if len(rows) < 500:
                return False
            before = rows[-1][0]
            await asyncio.sleep(0)  # a long log must not hold up other children


async def deliver(*, role: str | None, student_name: str, trigger_excerpt: str,
                  dedupe_source: str, picture: str | None = None, audit: dict | None = None,
                  display_name: str | None = None, hold: str = "", ref: str = "") -> str:
    """Email the concern to the school's route once, then audit the outcome.

    Outside school mode it does nothing at all and returns "family".

    `dedupe_source` is what identifies the same concern on a retry (the
    picture's base64, or the message). Only its digest is remembered.
    `display_name` is how the email body addresses the learner (a preferred
    name, when an adult set one); the dedupe key and the audit entry stay on
    `student_name`, the stable handle. `hold` is "second_mention" for the touch
    patterns, or "never" for one in a passage to recite. `ref` names the essay
    draft it was in, so the same draft is one mention. Returns the outcome. Never raises.
    """
    if not school_mode(role):
        return "family"
    if hold and hold not in _HELD:
        raise ValueError(f"unknown hold: {hold}")
    if hold == "second_mention":
        async with _counting:
            return await _deliver(role, student_name, trigger_excerpt, dedupe_source, picture, audit,
                                  display_name, hold, ref)
    return await _deliver(role, student_name, trigger_excerpt, dedupe_source, picture, audit, display_name, hold, ref)


async def _deliver(role, student_name, trigger_excerpt, dedupe_source, picture, audit, display_name, hold, ref) -> str:
    from core.audit import AuditEvent, log_event
    from services.email_service import email_configured, send_school_concern

    recipient = settings.school_safeguarding_email
    key = _key(student_name, dedupe_source)
    note = ""
    earlier = False
    if hold == "second_mention":
        try:
            earlier = await _mentioned_before(student_name, ref)
        except Exception as exc:
            log.warning("Earlier mentions could not be read (%s); school notice held", type(exc).__name__)
            note = " earlier=unknown"
    if _seen_recently(key, time.monotonic()):
        outcome = "duplicate"
    elif hold and not earlier:
        outcome = "held"
    elif not recipient:
        outcome = "no_route"
    elif not email_configured():
        outcome = "not_configured"
    else:
        try:
            sent = await send_school_concern(
                recipient, display_name or student_name, datetime.now(timezone.utc).isoformat(),
                trigger_excerpt, picture=picture, mentioned_before=earlier,
            )
        except Exception:  # an alert must never break the child's turn
            log.warning("Safeguarding alert send raised; recipient omitted from this log")
            sent = False
        outcome = "sent" if sent else "failed"
        if not sent:
            _forget(key)  # a retry of the same concern may try again
    try:
        await log_event(
            AuditEvent.SAFEGUARDING_ALERT,
            role=role, student_name=student_name, success=outcome in ("sent", "duplicate", "held"),
            detail=f"route=school outcome={outcome}" + (
                " kind=picture" if picture else " kind=passage" if hold == "never" else " kind=message"
            ) + (f" ref={ref}" if ref else "") + note,
            **(audit or {}),
        )
    except Exception:
        log.warning("Safeguarding alert outcome could not be audited")
    return outcome
