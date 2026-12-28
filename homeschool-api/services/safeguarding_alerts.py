"""Who is told about a possible safety concern, once, and what happened.

`routers/tutor.py` raises a safeguarding concern when a child's message
matches a crisis pattern, or when a lesson picture is flagged as possibly
showing self-harm or sexual content (services/content_screen.py). The
SAFEGUARDING audit entry is written there, first and always. This module
decides who gets the real-time email, and records what became of it.

**Routing.** A family's session goes to the family's safety contacts
(core/safety_contacts.py; `PARENT_EMAIL` when none are set in Parent Setup). A
session in school mode does not: a teacher-led session (the `educator`
role), or any session on a campus-licensed deployment (`BEDE_LOCATION_ID`
set), goes to `SCHOOL_SAFEGUARDING_EMAIL`, the address the school designates
for safeguarding concerns. If the school has set none, no email is sent at
all. It never falls back to `PARENT_EMAIL`, which on a school deployment is
the operator's address and not the school's safeguarding route. The teacher
in the session still sees the reply, and the audit log still holds the
concern.

**A parent the child names.** In a family, a parent the child names as the
source of harm is not told; the second named parent is. If it may be either,
no one at home is told, and if it is both, access closes
(services/safeguarding_handoff.py, core/account_hold.py).

**Duplicates.** The tutor client retries a turn whose connection dropped
(services/api.ts), and a retry re-sends the same message or picture. The
same concern for the same learner within `DUPLICATE_WINDOW_SECONDS` is
emailed once. Only a SHA-256 digest is kept in memory to recognise it,
never the picture or the message.

**Delivery.** Every concern ends in one `SAFEGUARDING_ALERT` audit entry
saying where it was routed and what happened (`sent`, `duplicate`,
`no_route`, `not_configured` or `failed`), never the address. A failed send
is visible there, and it never changes what the child was shown.
"""
from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timezone

from core import safety_contacts
from core.config import settings
from services import safeguarding_handoff

log = logging.getLogger(__name__)

DUPLICATE_WINDOW_SECONDS = 1800
_MAX_REMEMBERED = 2048
_recent: dict[str, float] = {}


def school_mode(role: str | None) -> bool:
    return role == "educator" or bool(settings.bede_location_id)


def route_for(role: str | None) -> tuple[str, str]:
    """(route name, recipient address or "")."""
    if school_mode(role):
        return "school", settings.school_safeguarding_email
    return "parent", settings.parent_email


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


async def _close_account() -> None:
    from core import account_hold
    from core.database import AsyncSessionLocal

    if settings.is_demo_deployment:
        return
    try:
        async with AsyncSessionLocal() as db:
            await account_hold.close(db)
    except Exception as exc:
        log.error("The account could not be closed after a safety concern (%s)", type(exc).__name__)


_THREAT_WINDOW_SECONDS = 24 * 60 * 60
_threats: dict[str, float] = {}


def repeated_threat(student_name: str) -> bool:
    """Whether this is the learner's second life-threatening message in a day.
    One alone gets the gentle redirect; a repeat is worth an adult's time."""
    now = time.monotonic()
    earlier = _threats.get(student_name)
    if len(_threats) >= _MAX_REMEMBERED:
        _threats.clear()
    _threats[student_name] = now
    return earlier is not None and now - earlier < _THREAT_WINDOW_SECONDS


async def deliver(*, role: str | None, student_name: str, trigger_excerpt: str,
                  dedupe_source: str, picture: str | None = None, audit: dict | None = None,
                  display_name: str | None = None, dialogue: list[tuple[str, str]] | None = None) -> str:
    """Email the concern to its route once, then audit the outcome.

    `dedupe_source` is what identifies the same concern on a retry (the
    picture's base64, or the message). Only its digest is remembered.
    `display_name` is how the email body addresses the learner (a preferred
    name, when an adult set one); the dedupe key and the audit entry stay on
    `student_name`, the stable handle. Returns the outcome. Never raises.
    """
    from core.audit import AuditEvent, log_event
    from services.email_service import email_configured, send_distress_alert

    route, recipient = route_for(role)
    key = _key(student_name, dedupe_source)
    told = safeguarding_handoff.FIRST
    contacts = await safety_contacts.load() if route == "parent" else None
    if contacts is not None:
        recipient = contacts.first_email
    if _seen_recently(key, time.monotonic()):
        outcome = "duplicate"
    elif route == "parent" and picture is None and (
            told := await safeguarding_handoff.who_to_tell(dedupe_source, contacts)) in (
            safeguarding_handoff.NOBODY, safeguarding_handoff.CLOSE):
        outcome = "recorded"
        if told == safeguarding_handoff.CLOSE:
            await _close_account()
    elif not (recipient := contacts.second_email if told == safeguarding_handoff.SECOND else recipient):
        outcome = "no_route"
    elif not email_configured():
        outcome = "not_configured"
    else:
        try:
            sent = await send_distress_alert(
                display_name or student_name, datetime.now(timezone.utc).isoformat(), trigger_excerpt,
                picture=picture, to_address=recipient, dialogue=dialogue,
                only_you=told == safeguarding_handoff.SECOND,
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
            role=role, student_name=student_name, success=outcome in ("sent", "duplicate", "recorded"),
            # The household can read this log, so it never says that a parent
            # was named, or that the other one was told.
            detail=f"route={route} outcome={outcome}" + (" kind=picture" if picture else " kind=message"),
            **(audit or {}),
        )
    except Exception:
        log.warning("Safeguarding alert outcome could not be audited")
    return outcome
