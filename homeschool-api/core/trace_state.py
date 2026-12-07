"""Whether the mastery trace is collecting, and who decided (docs/DECISIONS.md
entry 56).

Three sources, in this order:

  1. The public demo is always off. The demo has no trace collection.
  2. The adult's explicit in-app choice (Parent Setup), stored in the
     one-row `mastery_trace_setting` table. It wins over the installer.
  3. The installer's answer (MASTERY_TRACE_ENABLED: true or false).

Anything else is NOT CHOSEN, which is off. A missing or blank installer value
is never permission to collect, and nothing here infers a choice from the
installation having been used. Dismissing the Parent Setup card records that
the card was seen, not a choice, so the trace stays off and the switch stays
available.

The adult's choice is cached in-process (the API runs one process) and
refreshed at startup and on every change, the same pattern as
core/provider_state.py, because every checked answer asks `enabled()`.

This controls only the additional trace: observations, sign-in references and
the per-sign-in summary. The work ledger and mastery record exactly as they
did before, whatever this says.
"""
from __future__ import annotations

import threading
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings

_KEY = "household"

#: Where the effective answer came from.
SOURCE_DEMO = "public_demo"
SOURCE_ADULT = "adult"
SOURCE_INSTALLER = "installer"
SOURCE_NONE = "not_chosen"

_lock = threading.Lock()
_cached_choice: Optional[bool] = None
_cached_dismissed: bool = False


def _set_cache(choice: Optional[bool], dismissed: bool) -> None:
    global _cached_choice, _cached_dismissed
    with _lock:
        _cached_choice, _cached_dismissed = choice, dismissed


def effective() -> tuple[bool, str]:
    """(collecting, source)."""
    if settings.is_public_demo:
        return False, SOURCE_DEMO
    with _lock:
        choice = _cached_choice
    if choice is not None:
        return bool(choice), SOURCE_ADULT
    installer = settings.mastery_trace_enabled
    if installer is not None:
        return bool(installer), SOURCE_INSTALLER
    return False, SOURCE_NONE


def enabled() -> bool:
    """True only when the trace is collecting."""
    return effective()[0]


def status() -> dict:
    """The household setting as Parent Setup shows it."""
    on, source = effective()
    with _lock:
        dismissed = _cached_dismissed
    return {
        "enabled": on,
        "source": source,
        # The card asks only while nobody has chosen and it has not been
        # dismissed; the switch itself is always offered (except the demo).
        "show_card": source == SOURCE_NONE and not dismissed,
        "available": source != SOURCE_DEMO,
    }


async def refresh_from_db(db: AsyncSession) -> None:
    from core.database import MasteryTraceSetting

    row = await db.get(MasteryTraceSetting, _KEY)
    _set_cache(row.enabled if row else None, bool(row.card_dismissed) if row else False)


async def set_choice(db: AsyncSession, enabled_: bool) -> None:
    """Record the adult's explicit choice. Also dismisses the card."""
    from core.database import MasteryTraceSetting

    row = await db.get(MasteryTraceSetting, _KEY)
    if row is None:
        row = MasteryTraceSetting(key=_KEY)
        db.add(row)
    row.enabled = bool(enabled_)
    row.card_dismissed = True
    await db.commit()
    _set_cache(bool(enabled_), True)


async def dismiss_card(db: AsyncSession) -> None:
    """Hide the card without choosing. Collection stays as it was."""
    from core.database import MasteryTraceSetting

    row = await db.get(MasteryTraceSetting, _KEY)
    if row is None:
        row = MasteryTraceSetting(key=_KEY, enabled=None)
        db.add(row)
    row.card_dismissed = True
    await db.commit()
    with _lock:
        choice = _cached_choice
    _set_cache(choice, True)


def reset_cache_for_tests() -> None:
    _set_cache(None, False)
