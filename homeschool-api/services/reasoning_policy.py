"""How hard Bede thinks about one lesson reply, chosen before the reply is made.

Precedence, highest first:

1. A sitting whose replies have been slow stays at low (services/lesson_pace.py).
2. The parent's "think longer" switch: every reply at medium.
3. Automatic, from this turn alone: low for an opener, a greeting, moving
   about or a plain acknowledgment; medium for everything else (an answer,
   a child who is stuck, a drawing, any other substantive talk).

Only a local reasoning model reads the level. Pure: no I/O, and the child's
words are read here but never kept or logged.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

LOW, MEDIUM = "low", "medium"


@dataclass(frozen=True)
class Choice:
    level: str
    reason: str


def _any_of(words: str) -> "re.Pattern[str]":
    """A message that is nothing but one or more of these phrases."""
    return re.compile(rf"(?:(?:{words}|bede)[\s,.!¡?¿]*)+", re.IGNORECASE)


_GREETING = _any_of(r"hi|hello|hey|good (?:morning|afternoon|evening)|hola|buenos d[ií]as|buenas(?: tardes| noches)?")
_MOVING = _any_of(
    r"next(?: one| please)?|let'?s (?:move on|go|start|begin)|i'?m done|(?:good ?)?bye|can we stop|stop"
    r"|siguiente|vamos|empecemos|ya termin[eé]|adi[oó]s")
_ACKNOWLEDGING = _any_of(
    r"ok(?:ay)?|thanks|thank you|got it|cool|great|sounds good|(?:i'?m )?ready|please|gracias|vale|listo|lista|entendido")
_YES = _any_of(r"yes|yeah|yep|sure|s[ií]|claro")
_ASKS_IF_READY = re.compile(
    r"\b(ready|shall we|do you want to (?:begin|start)|list[oa]|empezamos|comenzamos)\b[^.?!]*\?", re.IGNORECASE)


def choose(
    child_message: str, last_tutor_message: Optional[str], *,
    has_drawing: bool = False, needs_help: bool = False,
    parent_medium: bool = False, slow_sitting: bool = False,
) -> Choice:
    if slow_sitting:
        return Choice(LOW, "slow_sitting")
    if parent_medium:
        return Choice(MEDIUM, "parent_setting")
    said = (child_message or "").strip()
    if said in ("[START]", "[CONTINUE]"):
        return Choice(LOW, "opener")
    if has_drawing:
        return Choice(MEDIUM, "drawing")
    if needs_help:
        return Choice(MEDIUM, "support")
    if _GREETING.fullmatch(said):
        return Choice(LOW, "greeting")
    if _MOVING.fullmatch(said):
        return Choice(LOW, "navigation")
    if _ACKNOWLEDGING.fullmatch(said):
        return Choice(LOW, "acknowledgment")
    # "Yes" answers a question; only "are you ready?" makes it mere consent.
    if _YES.fullmatch(said) and _ASKS_IF_READY.search(last_tutor_message or ""):
        return Choice(LOW, "acknowledgment")
    if last_tutor_message:
        return Choice(MEDIUM, "answer")
    return Choice(MEDIUM, "substantive")
