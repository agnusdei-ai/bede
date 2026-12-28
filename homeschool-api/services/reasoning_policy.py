"""How hard Bede thinks about one lesson reply, chosen before the reply is made.

Precedence, highest first:

1. The learner's own choice for this sitting ("Answer faster" or "Think
   longer"), when the parent allows it: they feel the wait, so they decide.
2. The parent's "Quicker" choice: every reply at low.
3. A sitting whose replies have been slow stays at low until they are quick
   again (services/lesson_pace.py).
4. The parent's "Deeper" choice: every reply at medium.
5. Automatic, from this turn alone: low for an opener, a greeting, moving
   about or a plain acknowledgment; medium for everything else (an answer,
   a child who is stuck, a drawing, any other substantive talk).

Medium is the ceiling: no choice by anyone reaches a higher level. Only a
local reasoning model reads the level. Pure: no I/O, and the child's
words are read here but never kept or logged.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

LOW, MEDIUM = "low", "medium"
#: What a learner or parent may pick. Automatic is the default for both.
QUICKER, DEEPER, AUTO = "quicker", "deeper", "auto"
_CHOSEN = {QUICKER: LOW, DEEPER: MEDIUM}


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
# Sounds a microphone turns into text, and the noise a stray key makes: no
# answer is in them. A number is never one of these ("7" answers a sum).
_FILLER = r"u+m+|u+h+|h+m+|m+|e+r+m*|e+h+|a+h+|o+h+"


def _words(said: str) -> list[str]:
    return [w for w in (part.strip("'") for part in re.split(r"[^\w']+", (said or "").lower())) if w]


def is_single_letter(said: str) -> bool:
    """One letter, or one comparison or operation sign, and nothing else but
    filler sounds. Code can't tell whether that answers Bede's question ("a",
    "I", "B", "<"), so it is never decided here: the model is told both cases."""
    if re.fullmatch(r"\s*[<>=+\-−×÷]\s*", said or ""):
        return True
    words = _words(said)
    real = [w for w in words if not re.fullmatch(_FILLER, w)] or words
    return len(real) == 1 and len(real[0]) == 1 and real[0].isalpha()


def is_not_an_answer(said: str) -> bool:
    """True when the message holds nothing that could answer any question: a
    filler sound or punctuation alone. A single letter is not decided here
    (is_single_letter)."""
    text = (said or "").strip()
    if not text or text in ("[START]", "[CONTINUE]") or any(ch.isdigit() for ch in text):
        return False
    if is_single_letter(text):
        return False
    real = [w for w in _words(text) if not re.fullmatch(_FILLER, w)]
    return sum(len(w) for w in real) < 2


def may_hold_an_answer(said: str, last_tutor_message: Optional[str], *, has_drawing: bool = False) -> bool:
    """False only for what plainly holds no answer: an opener, a filler sound,
    a greeting, moving about or a plain acknowledgment. A picture may."""
    if has_drawing:
        return True
    if (said or "").strip() in ("[START]", "[CONTINUE]") or is_not_an_answer(said):
        return False
    return choose(said, last_tutor_message).reason not in ("greeting", "navigation", "acknowledgment")


# Only when it is the last thing asked: "Ready? Is 8 even?" asks a real question.
_ASKS_IF_READY = re.compile(
    r"\b(ready|shall we|do you want to (?:begin|start)|list[oa]|empezamos|comenzamos)\b[^.?!:]*\?\W*$",
    re.IGNORECASE)


def choose(
    child_message: str, last_tutor_message: Optional[str], *,
    has_drawing: bool = False, needs_help: bool = False,
    parent_medium: bool = False, slow_sitting: bool = False,
    parent_quicker: bool = False, child_choice: Optional[str] = None,
) -> Choice:
    if child_choice in _CHOSEN:
        return Choice(_CHOSEN[child_choice], "child_choice")
    if parent_quicker:
        return Choice(LOW, "parent_quicker")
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
    if is_not_an_answer(said):
        return Choice(LOW, "no_answer")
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
