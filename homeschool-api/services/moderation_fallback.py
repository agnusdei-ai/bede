"""The bounded fallback a tutoring turn enters when its message was not checked.

services/moderation.py fails closed: a classifier timeout, a provider error or
a reply that is not the documented shape comes back ``unavailable``, and
routers/tutor.py stops the turn before the tutor sees the message (owner
ruling 2026-12-05, docs/DECISIONS.md entry 51). This module is the rest of
that state, kept deliberately small and in memory:

* **What the child is told.** A fixed line in the session's language, never a
  model reply. The first failures ask the child to try again in a moment; once
  ``STREAK_LIMIT`` checks in a row have failed for the same learner, the line
  says checking is not working and asks the child to let a grown-up know, since
  a retry is then unlikely to help. A classified message ends the streak.

* **The unchecked message stays out of the tutor's view.** The app keeps every
  message the child sent in the conversation history it sends with the next
  turn, and only the newest message is classified. Without this, a message the
  check never saw would reach the tutor one turn later as history.
  ``note_unavailable`` remembers a SHA-256 digest of the message (never the
  text) and ``drop_unchecked`` removes matching child messages from the history
  before the tutor is called. A message later classified as sent again is
  cleared from that set.

* **Bounded.** Entries expire after ``TTL_SECONDS`` and at most ``MAX_OWNERS``
  learners are tracked (the oldest is dropped first). Single process, like
  services/turn_replay.py; a restart forgets the state, which can only shorten
  a streak, never let an unchecked message through (the check still runs on
  every new message).
"""
from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Dict, List, Sequence, TypeVar

#: Consecutive unavailable checks for one learner before the child is told to
#: fetch a grown-up instead of trying again.
STREAK_LIMIT = 3
#: How long a streak and its unchecked digests are remembered.
TTL_SECONDS = 30 * 60
#: Most learners tracked at once in this process.
MAX_OWNERS = 4096

_RETRY_RESPONSES = {
    "en": (
        "I couldn't check that message just now, so I haven't answered it yet. "
        "Please try sending it again in a moment."
    ),
    "es": (
        "No pude revisar ese mensaje ahora mismo, así que todavía no lo he "
        "contestado. Por favor, intenta enviarlo otra vez en un momento."
    ),
}

_GROWN_UP_RESPONSES = {
    "en": (
        "I still can't check messages right now, so I can't keep going yet. "
        "This isn't anything you did. Please let a grown-up know, and we can "
        "try again a little later."
    ),
    "es": (
        "Todavía no puedo revisar los mensajes, así que no puedo seguir por "
        "ahora. No es nada que hayas hecho tú. Por favor, avísale a un adulto "
        "y lo intentamos de nuevo un poco más tarde."
    ),
}


@dataclass
class _State:
    streak: int = 0
    expires: float = 0.0
    unchecked: Dict[str, float] = field(default_factory=dict)


_states: "OrderedDict[str, _State]" = OrderedDict()


def _digest(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _now() -> float:
    return time.monotonic()


def _state(owner: str, create: bool) -> _State | None:
    now = _now()
    state = _states.get(owner)
    if state is not None:
        state.unchecked = {d: t for d, t in state.unchecked.items() if t > now}
        if state.expires <= now and not state.unchecked:
            del _states[owner]
            state = None
    if state is None and create:
        state = _State()
        _states[owner] = state
        while len(_states) > MAX_OWNERS:
            _states.popitem(last=False)
    if state is not None:
        _states.move_to_end(owner)
    return state


def note_unavailable(owner: str, text: str) -> int:
    """Record one unchecked message for ``owner``; returns the new streak."""
    state = _state(owner, create=True)
    now = _now()
    if state.expires <= now:
        state.streak = 0
    state.streak += 1
    state.expires = now + TTL_SECONDS
    if text and text.strip():
        state.unchecked[_digest(text)] = now + TTL_SECONDS
    return state.streak


def note_classified(owner: str, text: str) -> None:
    """A message was checked: the streak ends and that text is no longer unchecked."""
    state = _state(owner, create=False)
    if state is None:
        return
    state.streak = 0
    state.expires = 0.0
    if text:
        state.unchecked.pop(_digest(text), None)
    _state(owner, create=False)  # drop the entry if nothing is left


def streak(owner: str) -> int:
    state = _state(owner, create=False)
    return state.streak if state is not None and state.expires > _now() else 0


M = TypeVar("M")


def drop_unchecked(owner: str, history: Sequence[M]) -> List[M]:
    """``history`` without the child messages whose check never completed.

    Messages are compared by digest of their stripped text. Only ``user``
    messages are removed; Bede's own fallback line is left in place so the
    conversation still reads in order.
    """
    state = _state(owner, create=False)
    if state is None or not state.unchecked:
        return list(history)
    kept = []
    for message in history:
        role = getattr(message, "role", None)
        content = getattr(message, "content", None)
        if role == "user" and isinstance(content, str) and _digest(content) in state.unchecked:
            continue
        kept.append(message)
    return kept


def fallback_response(locale: str, current_streak: int) -> str:
    """The fixed line for a turn whose message could not be checked."""
    table = _GROWN_UP_RESPONSES if current_streak >= STREAK_LIMIT else _RETRY_RESPONSES
    return table.get(locale, table["en"])


def reset() -> None:
    """Forget everything (tests)."""
    _states.clear()
