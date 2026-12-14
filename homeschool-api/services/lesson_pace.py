"""When lesson replies run slow, Bede thinks less for the rest of that sitting.

Two replies in a row that take more than SLOW_SECONDS to start keep that session at low from then on, whether medium
came from the turn itself or from the parent's switch (services/reasoning_policy.py). A subject's opening turn is
not counted: it is slow because the model has not read the subject yet, which
thinking less does not change. Held in memory only, nothing about the child.
Only a local reasoning model reads the result.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Optional

SLOW_SECONDS = 8.0
SLOW_IN_A_ROW = 2
_MAX_SESSIONS = 500
_slow: "OrderedDict[str, int]" = OrderedDict()


def note(session_id: Optional[str], seconds: float) -> None:
    """Record how long one reply took to start."""
    if not session_id or quick(session_id):
        return
    _slow[session_id] = _slow.pop(session_id, 0) + 1 if seconds > SLOW_SECONDS else 0
    while len(_slow) > _MAX_SESSIONS:
        _slow.popitem(last=False)


def quick(session_id: Optional[str]) -> bool:
    return _slow.get(session_id or "", 0) >= SLOW_IN_A_ROW
