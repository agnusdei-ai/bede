"""How many children can be in a lesson at once on this Bede.

One Mac runs the model for the whole household, and every child at once adds
to one GPU's queue: on 2026-12-17 lessons stalled for most turns at six, ten
and twelve children, and on 2026-12-19 two to four children at once had about
80% of turns answered against 28% at six (core/config.py, max_children_at_once,
4 by default). This module
keeps the next child from making it worse. A child takes a seat with their
first turn and keeps it while they keep talking; a seat left quiet for SEAT_HOLD_SECONDS is
free again. When every seat is taken, a new child is asked to wait a moment
instead of joining a lesson that would stall for everyone.

Admitted children are not simultaneous model generations: a seat is held
between turns too. Four is the most that was measured, not a promise of more;
a household licence still covers up to six learners, who take turns.

Only a child takes a seat (seat_key): a parent working beside a child, an
educator, and a public-demo visitor never do. A child is identified by their
`student_name`, the household's own key for that child (StudentConfig's
primary key), which routers/tutor.py's require_learner_access has already
checked against what the sign-in proved (the child's own PIN, or the tablet's
learner binding) before the seat is asked for. So the same child in several
tabs or on two devices is one seat, and two children who go by the same name
(`preferred_name`, the display name) are two.

Seats live in this process only (the API runs one worker by design, see the
Dockerfile): a restart frees them all, which is the safe direction. Nothing is
kept but the key.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Mapping, Optional

from core.config import settings

# A lesson turn arrives every minute or two; a child who has been quiet this
# long has most likely stopped, and holding their seat would keep a sibling out.
SEAT_HOLD_SECONDS = 10 * 60

_seats: Dict[str, float] = {}
_lock = threading.Lock()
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


def seat_key(auth: Mapping[str, object], student_name: Optional[str]) -> Optional[str]:
    """The seat this turn needs, or None when it needs none (not a child).

    Call only after require_learner_access(auth, student_name, ...) passed."""
    if auth.get("role") != "child" or not student_name:
        return None
    return f"child:{student_name}"


def take(seat: str) -> bool:
    """True when `seat` holds a seat for this turn (taking one if free)."""
    cap = limit()
    with _lock:
        now = _clock()
        for key, seen in list(_seats.items()):
            if now - seen > SEAT_HOLD_SECONDS:
                del _seats[key]
        if cap <= 0 or seat in _seats or len(_seats) < cap:
            _seats[seat] = now
            return True
        return False


def in_use() -> int:
    with _lock:
        return len(_seats)


def _reset() -> None:  # tests only
    with _lock:
        _seats.clear()
