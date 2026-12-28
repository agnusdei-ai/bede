"""When lesson replies run slow, Bede thinks less for the rest of that sitting.

Two replies in a row that take more than SLOW_SECONDS to start move that session to low, whether medium came from
the turn itself or from the parent's choice (services/reasoning_policy.py). It shifts back up on its own: once
FAST_IN_A_ROW replies in a row start within FAST_SECONDS, the computer has room again and the turn-by-turn choice
returns. The gap between the two thresholds keeps it from flipping back and forth. A subject's opening turn is
not counted: it is slow because the model has not read the subject yet, which
thinking less does not change. Held in memory only, nothing about the child.
Only a local reasoning model reads the result.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Optional

SLOW_SECONDS = 8.0
SLOW_IN_A_ROW = 2
FAST_SECONDS = 4.0
FAST_IN_A_ROW = 3
_MAX_SESSIONS = 500
_slow: "OrderedDict[str, int]" = OrderedDict()
_fast: "dict[str, int]" = {}
_excused: "OrderedDict[str, float]" = OrderedDict()


def excuse(session_id: Optional[str], seconds: float) -> None:
    """Time before this turn's reply that thinking less would not shorten (the
    answer judgment, services/answer_judge.py), so it is not counted."""
    if not session_id:
        return
    _excused[session_id] = seconds
    while len(_excused) > _MAX_SESSIONS:
        _excused.popitem(last=False)


def note(session_id: Optional[str], seconds: float) -> None:
    """Record how long one reply took to start."""
    if not session_id:
        return
    seconds -= _excused.pop(session_id, 0.0)
    if quick(session_id):
        _fast[session_id] = _fast.get(session_id, 0) + 1 if seconds <= FAST_SECONDS else 0
        if _fast[session_id] >= FAST_IN_A_ROW:
            _slow[session_id] = 0
            _fast.pop(session_id, None)
        return
    _slow[session_id] = _slow.pop(session_id, 0) + 1 if seconds > SLOW_SECONDS else 0
    while len(_slow) > _MAX_SESSIONS:
        gone, _ = _slow.popitem(last=False)
        _fast.pop(gone, None)


def quick(session_id: Optional[str]) -> bool:
    return _slow.get(session_id or "", 0) >= SLOW_IN_A_ROW
