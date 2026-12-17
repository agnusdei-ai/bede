"""How many children can be in a lesson at once on this Bede.

One Mac runs the model for the whole household, and every child at once adds
to one GPU's queue: on 2026-12-17 lessons stalled for most turns at six, ten
and twelve children. Six is the owner's cap; this module only keeps a seventh
child from making it worse. A learner takes a seat with their first turn and
keeps it while they keep talking; a seat left quiet for SEAT_HOLD_SECONDS is
free again. When every seat is taken, a new child is asked to wait a moment
instead of joining a lesson that would stall for everyone.

Seats live in this process only: a restart frees them all, which is the
safe direction. Nothing about the child is kept but the key the router
already uses for the learner.
"""
from __future__ import annotations

import time
from typing import Callable, Dict

from core.config import settings

# A lesson turn arrives every minute or two; a child who has been quiet this
# long has most likely stopped, and holding their seat would keep a sibling out.
SEAT_HOLD_SECONDS = 10 * 60

_seats: Dict[str, float] = {}
_clock: Callable[[], float] = time.monotonic

_WAIT = {
    "en": "Bede is teaching as many children as it can right now. "
          "Please wait a few minutes and try again.",
    "es": "Bede está enseñando a todos los niños que puede en este momento. "
          "Espera unos minutos y vuelve a intentarlo.",
}


def wait_message(locale: str = "en") -> str:
    return _WAIT.get(locale, _WAIT["en"])


def limit() -> int:
    """The most children at once; 0 means no limit."""
    return int(getattr(settings, "max_children_at_once", 0) or 0)


def take(learner: str) -> bool:
    """True when `learner` holds a seat for this turn (taking one if free)."""
    cap = limit()
    now = _clock()
    for key, seen in list(_seats.items()):
        if now - seen > SEAT_HOLD_SECONDS:
            del _seats[key]
    if cap <= 0 or learner in _seats or len(_seats) < cap:
        _seats[learner] = now
        return True
    return False


def in_use() -> int:
    return len(_seats)


def _reset() -> None:  # tests only
    _seats.clear()
