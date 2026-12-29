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
`failed` or `not_emailed`), never the address. It is marked successful only for
`sent` and for `duplicate`, a repeat of a concern whose email was sent
or is being sent at that moment (that send can still fail).

**Not emailed.** The touch patterns in services/touch_concern.py are recorded and
not emailed (`hold`). Nothing is queued, sent later or waiting for anyone's
review. Whether and when a school should be told of them is a separate decision
(docs/DECISIONS.md entry 70). Every concern that was emailed before still is.

None of this changes what the child was shown.
"""
from __future__ import annotations

import hashlib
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


async def deliver(*, role: str | None, student_name: str, trigger_excerpt: str,
                  dedupe_source: str, picture: str | None = None, audit: dict | None = None,
                  display_name: str | None = None, hold: bool = False) -> str:
    """Email the concern to the school's route once, then audit the outcome.

    Outside school mode it does nothing at all and returns "family".

    `dedupe_source` is what identifies the same concern on a retry (the
    picture's base64, or the message). Only its digest is remembered.
    `display_name` is how the email body addresses the learner (a preferred
    name, when an adult set one); the dedupe key and the audit entry stay on
    `student_name`, the stable handle. Returns the outcome. Never raises.
    """
    if not school_mode(role):
        return "family"

    from core.audit import AuditEvent, log_event
    from services.email_service import email_configured, send_school_concern

    recipient = settings.school_safeguarding_email
    key = _key(student_name, dedupe_source)
    if hold:
        outcome = "not_emailed"
    elif _seen_recently(key, time.monotonic()):
        outcome = "duplicate"
    elif not recipient:
        outcome = "no_route"
        _forget(key)  # nothing was sent, so a repeat is not a duplicate
    elif not email_configured():
        outcome = "not_configured"
        _forget(key)
    else:
        try:
            sent = await send_school_concern(
                recipient, display_name or student_name, datetime.now(timezone.utc).isoformat(),
                trigger_excerpt, picture=picture,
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
            role=role, student_name=student_name, success=outcome in ("sent", "duplicate"),
            detail=f"route=school outcome={outcome}" + (" kind=picture" if picture else " kind=message"),
            **(audit or {}),
        )
    except Exception:
        log.warning("Safeguarding alert outcome could not be audited")
    return outcome
