"""Signing for practice lesson ids (map practice and K-2 practice).

A practice lesson is never stored: its id carries what is needed to rebuild
it, signed with SECRET_KEY and bound to one learner and one day. Each feature
signs under its own prefix (``map-practice``, ``k2-practice-phonics``,
``k2-practice-math``, ...), so an id minted for one is a forgery to another.
The routers keep their own id layouts; this module holds the shared MAC and
the "today or yesterday" window so the two cannot drift apart.
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

from core.config import settings

MAC_LENGTH = 20


def lesson_mac(prefix: str, student_name: str, body: str) -> str:
    msg = f"{prefix}|{student_name}|{body}".encode()
    return hmac.new(settings.secret_key.encode(), msg, hashlib.sha256).hexdigest()[:MAC_LENGTH]


def mac_matches(prefix: str, student_name: str, body: str, mac: str) -> bool:
    return hmac.compare_digest(mac, lesson_mac(prefix, student_name, body))


def valid_days(today: datetime) -> set[str]:
    """The day stamps an id may carry: today and yesterday (UTC)."""
    return {f"{today - timedelta(days=n):%Y%m%d}" for n in (0, 1)}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
