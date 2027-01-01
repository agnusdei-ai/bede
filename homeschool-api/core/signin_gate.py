"""The pause on new sign-ins while Bede is being updated.

One database row, so it holds across processes and restarts. Every sign-in
updates that row in the same transaction that records the session
(``admit``), and ``close`` updates the same row first. The database lets only
one of them have it at a time, which settles a sign-in and a closing that
start together:

- the sign-in is first: ``close`` waits for it to commit, then counts it;
- ``close`` is first: the sign-in finds the gate shut and is refused.

``close`` never ends anyone's sign-in. It shuts the gate, looks for open
sign-ins, then for work still running, and opens the gate again if there is
any. The order matters: with no other sign-in left and none allowed, nobody
else can start work, so the count includes all of theirs, even a reply that
began just before its sign-in expired.

The named adult is still signed in and can start work after "closed". So can
a page that needs no sign-in. An updater must therefore go in this order:

1. ``close``;
2. stop the web entrance (caddy), so nothing new can reach the API;
3. ask ``running`` until it answers ``idle``;
4. stop the API, back up and replace.

Stopping the API any earlier can cut off that adult's own save.

If ``close`` itself dies half-way, its check lapses within CHECK_SECONDS and
sign-in works again. Once closed, only ``reopen`` with the same update's id,
or restoring a backup, opens it: a restart must not let a family in to a
half-finished update.
"""
import asyncio
import secrets
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

from sqlalchemy import and_, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import DemoCodeSession, SignInGate
from core.security import now_seconds

PAUSED = (
    "Bede is being updated. Please wait a few minutes, then try again. "
    "Work Bede has already saved is still there."
)

# How long a closing may take to look for sign-ins and running work. If it
# dies first, the gate opens by itself after this.
CHECK_SECONDS = 60
# How long a closing waits for running work to finish before it gives up.
FINISH_SECONDS = 20
_POLL_SECONDS = 0.5
# The row may be made or change between looking and taking it.
_ADMIT_TRIES = 10


def _checking_lapsed(now: int):
    # The second half covers a clock moved back: a check never lasts longer
    # than CHECK_SECONDS, so a deadline further away than that is not real.
    return and_(SignInGate.state == "checking",
                or_(SignInGate.check_until < now, SignInGate.check_until > now + CHECK_SECONDS))


async def admit(db: AsyncSession) -> bool:
    """Take the gate row for this sign-in. True holds the row until the caller
    commits; False means sign-in is paused."""
    now = now_seconds()
    for _ in range(_ADMIT_TRIES):
        taken = await db.execute(
            update(SignInGate)
            .where(SignInGate.id == 1, or_(SignInGate.state == "open", _checking_lapsed(now)))
            .values(state="open", update_id=None, check_until=None))
        if taken.rowcount:
            return True
        if (await _read(db))[0] != "open":
            return False
        if await db.scalar(select(SignInGate.id).where(SignInGate.id == 1)) is not None:
            continue  # made or opened by someone else since the update looked
        try:
            await db.execute(insert(SignInGate).values(id=1, state="open"))
            return True
        except IntegrityError:  # another first sign-in, or a closing, made it
            await db.rollback()
    return False


async def _read(db: AsyncSession) -> tuple[str, Optional[str]]:
    """(state, update id), with a lapsed check read as open."""
    now = now_seconds()
    row = (await db.execute(
        select(SignInGate.state, SignInGate.update_id)
        .where(SignInGate.id == 1, SignInGate.state != "open", ~_checking_lapsed(now)))).first()
    return (row[0], row[1]) if row else ("open", None)


async def is_paused(db: AsyncSession) -> bool:
    return (await _read(db))[0] != "open"


async def is_current(db: AsyncSession, update_id: str) -> bool:
    """Whether this is the closing now under way: it may ask what is running."""
    state, current = await _read(db)
    return state != "open" and current is not None and secrets.compare_digest(
        current.encode(), update_id.encode())


@dataclass
class Closing:
    """``result`` is closed, in_use, not_adult, no_answer or already_closed."""
    result: str
    update_id: Optional[str] = None
    sessions: list = field(default_factory=list)
    running: int = 0


async def _demo_visitors(db: AsyncSession) -> int:
    from core.demo_code_session import _cutoff
    return await db.scalar(select(func.count()).select_from(DemoCodeSession).where(
        DemoCodeSession.redeemed.is_(True), DemoCodeSession.created_at >= _cutoff())) or 0


async def close(
    running: Callable[[str], Awaitable[Optional[int]]], adult: Optional[str] = None,
) -> Closing:
    """Pause sign-in if nobody but the named adult is signed in and nothing is
    running. ``adult`` is that adult's own session id; it is not ended.
    ``running(update_id)`` counts work in the API, or None if it cannot say."""
    from core import open_sessions
    from core.database import AsyncSessionLocal

    update_id = secrets.token_hex(16)  # never starts with "-": see open_sessions.issue
    async with AsyncSessionLocal() as db:
        # Makes sure the row exists; harmless otherwise.
        await admit(db)
        await db.commit()
        now = now_seconds()
        taken = await db.execute(
            update(SignInGate)
            .where(SignInGate.id == 1, or_(SignInGate.state == "open", _checking_lapsed(now)))
            .values(state="checking", update_id=update_id, check_until=now + CHECK_SECONDS))
        await db.commit()
        if not taken.rowcount:
            return Closing("already_closed", (await _read(db))[1])
    closed = False
    try:
        async with AsyncSessionLocal() as db:
            # Expired rows go now, so no later change of clock revives one.
            await open_sessions.purge_expired(db)
            await db.commit()
            found = await open_sessions.list_open(db)
            visitors = await _demo_visitors(db)
        if adult is not None and not any(s.sid == adult and s.role == "parent" for s, _ in found):
            return Closing("not_adult")
        others = [(s, name) for s, name in found if s.sid != adult]
        if others or visitors:
            return Closing("in_use", sessions=others, running=visitors)

        loop = asyncio.get_running_loop()
        give_up = loop.time() + FINISH_SECONDS
        while (left := await running(update_id)) != 0:
            if left is None:
                return Closing("no_answer")
            if loop.time() >= give_up:
                return Closing("in_use", running=left)
            await asyncio.sleep(_POLL_SECONDS)

        async with AsyncSessionLocal() as db:
            done = await db.execute(
                update(SignInGate)
                .where(SignInGate.id == 1, SignInGate.state == "checking",
                       SignInGate.update_id == update_id, ~_checking_lapsed(now_seconds()))
                .values(state="closed", check_until=None))
            await db.commit()
        closed = bool(done.rowcount)
        return Closing("closed", update_id) if closed else Closing("in_use")
    finally:
        if not closed:
            await reopen(update_id)


async def is_closed_by(update_id: str) -> bool:
    """Whether this update has the gate closed (not merely being checked)."""
    from core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        return await _read(db) == ("closed", update_id)


async def reopen(update_id: str) -> bool:
    """Open the gate this update closed. True if sign-in is open afterwards,
    so it is safe to repeat; False if a different update has it closed."""
    from core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await db.execute(
            update(SignInGate).where(SignInGate.id == 1, SignInGate.update_id == update_id)
            .values(state="open", update_id=None, check_until=None))
        await db.commit()
        return not await is_paused(db)


async def status(updater_alive: bool) -> tuple[str, Optional[str]]:
    """``open``, ``updating`` or ``abandoned``, with the update's id.

    The database cannot see whether the updater is still working, and elapsed
    time does not show it, so the caller says: it must test the lock the
    updater holds for as long as it lives, which the computer itself releases
    when that program ends, crashes or loses power."""
    from core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        state, update_id = await _read(db)
    if state == "open":
        return "open", None
    return ("updating" if updater_alive else "abandoned"), update_id


async def after_restore() -> None:
    """A restored backup brings back the gate and sign-ins of the day it was
    made. Neither is true now. A backup holding neither is left as it is."""
    from core import open_sessions
    from core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await open_sessions.forget(db)
        await db.execute(update(SignInGate).where(SignInGate.state != "open")
                         .values(state="open", update_id=None, check_until=None))
        await db.commit()
