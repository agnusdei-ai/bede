"""Who is signed in right now, kept on the server.

Every full sign-in (parent, child, educator) goes through ``issue()``, which
writes one row and puts its id in the token. ``core/deps.py`` refuses a token
whose row is gone. A sign-in ends only by its own sign-out, by its token
expiring, or by a rule that already ended it (a new parent password, a new or
removed child PIN, a removed device or one given to another child, a deleted learner, a changed educator
account); each of those calls ``forget()``. Nothing here treats a quiet or
closed device as finished: a sleeping tablet is still signed in.

A row can never outlast its token. ``expires_at`` is the token's own ``exp``
and is compared on the same clock with the same rule (security.now_seconds),
so a closed tab, a lost device or a sign-out that never reached the server
counts as open until that sign-in truly expires and not a second longer.

Not here: a sign-in still waiting for its second step, account recovery, and
the public demo, whose one-time code is already a server row of its own
(core/demo_code_session.py).
"""
import secrets
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import and_, delete, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core import signin_gate
from core.config import settings
from core.database import ChildPin, ClassicalEducator, OpenSession
from core.security import create_access_token, now_seconds, token_expiry

# Roles whose token must name an open session. A token without one is from
# before sign-ins were recorded, and that person signs in once more.
SESSION_ROLES = frozenset({"parent", "child", "educator"})


def device_word(user_agent: str) -> str:
    """One of a few fixed words; the browser's own description is not kept.

    Safari on an iPad says it is a Mac, so that case is not guessed at."""
    ua = user_agent or ""
    for marker, word in (("iPad", "ipad"), ("iPhone", "iphone"), ("Android", "android"),
                         ("CrOS", "chromebook"), ("Windows", "windows")):
        if marker in ua:
            return word
    if "Macintosh" in ua:
        return "mac" if "Chrome/" in ua or "Firefox/" in ua else "mac_or_ipad"
    return "linux" if "Linux" in ua else "other"


async def issue(
    db: AsyncSession, claims: dict, *, fingerprint: str, expires_delta: timedelta,
    user_agent: str = "", student_name: Optional[str] = None,
) -> str:
    """Sign a token and record its sign-in, in one transaction with the gate.

    Refused with 423 while the gate is not open; the caller has written
    nothing and handed out nothing by then."""
    sid = secrets.token_hex(16)  # never starts with "-", so a script can be given it
    token = create_access_token({**claims, "sid": sid}, fingerprint=fingerprint, expires_delta=expires_delta)
    if not await signin_gate.admit(db):
        await db.rollback()
        raise HTTPException(status_code=423, detail=signin_gate.PAUSED)
    educator = claims["role"] == "educator"
    await db.execute(insert(OpenSession).values(
        sid=sid, role=claims["role"], student_name=student_name,
        device_id=claims.get("device_id"), device=device_word(user_agent),
        educator_id=claims.get("sub") if educator else None,
        credential_version=claims.get("ev") if educator else None,
        expires_at=token_expiry(token),
    ))
    await db.commit()
    return token


async def is_open(db: AsyncSession, payload: dict) -> bool:
    """Whether this verified token's sign-in has not ended. The caller has
    already checked its expiry (security.decode_token)."""
    sid = payload.get("sid")
    if sid is None:
        return payload.get("role") not in SESSION_ROLES
    # A column, not an object, so a row already loaded in this session can
    # never answer for one deleted since.
    return (await db.execute(select(OpenSession.sid).where(OpenSession.sid == sid))).scalar_one_or_none() is not None


async def forget(db: AsyncSession, **match) -> None:
    """Delete the matching rows. The caller commits, together with whatever
    ended these sign-ins."""
    await db.execute(delete(OpenSession).filter_by(**match))


async def forget_shared_pin(db: AsyncSession, device_id: str) -> None:
    """Delete the shared-PIN child sign-ins of one tablet; the caller commits.
    Setting a child's own PIN ends their shared-PIN ones, so a row naming a
    child who has a PIN was made with it."""
    await db.execute(delete(OpenSession).where(
        OpenSession.device_id == device_id, OpenSession.role == "child",
        or_(OpenSession.student_name.is_(None),
            OpenSession.student_name.not_in(select(ChildPin.student_name)))))


async def purge_expired(db: AsyncSession) -> int:
    """Delete rows whose token is already refused. The caller commits."""
    return (await db.execute(delete(OpenSession).where(OpenSession.expires_at < now_seconds()))).rowcount or 0


async def list_open(db: AsyncSession) -> list[tuple[OpenSession, Optional[str]]]:
    """Every sign-in the server would still accept, oldest first, with the
    educator's username where there is one."""
    pilot = settings.educator_pilot_enabled
    rows = await db.execute(
        select(OpenSession, ClassicalEducator.username)
        .outerjoin(ClassicalEducator, ClassicalEducator.id == OpenSession.educator_id)
        .where(
            OpenSession.expires_at >= now_seconds(),
            # The roles core/deps.py refuses outright in this mode.
            OpenSession.role != ("child" if pilot else "educator"),
            or_(OpenSession.role != "educator",
                and_(ClassicalEducator.enabled.is_(True),
                     ClassicalEducator.credential_version == OpenSession.credential_version)),
        )
        .order_by(OpenSession.opened_at)
    )
    return [(row, username) for row, username in rows]
