"""Whether a child's arithmetic answer is right, worked out by code.

Small on purpose. Code decides right or wrong only when both hold:

* Bede's question is one plain sum and nothing else: one +, −, × or ÷ of two
  numbers, with at most a fixed lead ("What is", "Cuánto es", a word of praise
  before it) and a fixed how-ask after it ("and how did you get it?").
* The child's whole message is one plain number, with at most punctuation and
  a fixed lead ("it's", "es").

"Bede's question" is everything Bede said since the child's last number-only
message, so an instruction in that stretch ("Round to the nearest ten.") keeps
code silent. An older instruction is not seen. Everything else returns None: no
line, no record of right or wrong, and the model judges. Code reads no story
problem, no stated equation and none of the child's reasons. Pure: no I/O.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional


@dataclass(frozen=True)
class Verdict:
    correct: bool
    said: str  # the child's number, as digits


_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "cero": 0, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
    "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
    "dieciséis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
}
_SPANISH = re.compile(r"[¿¡áéíóúñ]|\b(cu[aá]nt|son|dividido)", re.IGNORECASE)
# A whole number or a decimal, never a piece of a longer one or of a fraction.
_N = r"(?<![\d./])(\d+(?:\.\d+)?)(?![./]?\d)"

_SUMS = (
    (rf"{_N}\s*(?:×|x|\*|times|por)\s*{_N}", lambda a, b: a * b),
    (rf"{_N}\s*(?:\+|plus|más)\s*{_N}", lambda a, b: a + b),
    (rf"{_N}(?:\s+-\s+|\s*−\s*|\s+minus\s+|\s+menos\s+){_N}", lambda a, b: a - b),
    (rf"{_N}\s*(?:÷|divided by|dividido (?:entre|por))\s*{_N}", lambda a, b: a / b),
)

# Only praise and "now" may come first: any other sentence can change what is
# asked ("Round to the nearest ten.").
_LEAD = (r"(?:(?:(?:yes|great|good|nice|well done|good job|great job|now|next|ok|okay|s[ií]|muy bien|bien|ahora)"
         r"\s*[,.!:]|\d+ (?:is right|is correct|es correcto)\s*[.!])\s*)*")
_ASKING = r"¿?\s*(?:what(?: is|'s)|how much is|cu[aá]nto (?:es|son)|cu[aá]nt[oa]s son)\s+"
_HOW_EN = r"how (?:did you (?:get (?:it|that)|work (?:it|that) out|figure (?:it|that) out)|do you know)"
_HOW_ES = r"c[oó]mo (?:lo (?:sabes|resolviste|calculaste)|llegaste(?: a esa respuesta)?)"
# What may follow the sum: its question mark, with or without a how-ask.
_TAIL = (rf"(?:,?\s+and\s+{_HOW_EN}\s*\?|,?\s+y\s+{_HOW_ES}\s*\?"
         rf"|\s*\?(?:\s*{_HOW_EN}\s*\?|\s*¿?\s*{_HOW_ES}\s*\?)?)")

# The whole of a child's answer: the number, and at most a plain lead-in. No
# unit, remainder or reason, any of which can change what the number means.
_BARE_ANSWER = re.compile(
    r"¡?\s*(?:(?:um+|uh|so|oh|well|eh|pues)[, ]+)*"
    r"(?:(?:it'?s|it is|the answer is|i think(?: it'?s| it is| the answer is)?|i got|es|son"
    r"|creo que (?:es|son)|la respuesta es)\s+)?"
    r"(\d+(?:\.\d{1,2})?)\s*[.!]*")


def _digits(text: str) -> str:
    text = (text or "").lower().replace("’", "'")
    spanish = bool(_SPANISH.search(text))
    for word, value in _WORDS.items():
        if word == "once" and not spanish:
            continue  # "once" is eleven only in Spanish
        text = re.sub(rf"\b{word}\b", str(value), text)
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)  # 1,200 is one number


def is_bare_answer(said: str) -> bool:
    """Whether the whole message is nothing but a number ("7", "it's seven")."""
    return bool(_BARE_ANSWER.fullmatch(_digits(said).strip()))


def states_a_number(said: str) -> bool:
    """Whether the message gives a number as something other than a question."""
    said = (said or "").strip()
    return not said.endswith("?") and bool(re.search(r"\d", _digits(said)))


def _sum_asked(turn: str) -> Optional[Fraction]:
    """The answer, when Bede's whole turn is nothing but one plain sum."""
    # "1.000" (and "1,500" in Spanish) is a thousand to some and not to others.
    if re.search(r"\d\.\d{3}", turn) or (_SPANISH.search(turn) and re.search(r"\d,\d{3}", turn)):
        return None
    text = _digits(turn).strip()
    for pattern, value in _SUMS:
        for asked in (_ASKING + pattern + _TAIL, pattern + r"\s*=" + _TAIL):
            found = re.fullmatch(_LEAD + asked, text)
            if found:
                try:
                    return value(*(Fraction(n) for n in found.groups()))
                except ZeroDivisionError:
                    return None
    return None


def asks_plain_sum(turn: Optional[str]) -> bool:
    """Whether Bede's turn is one plain sum, so only a number can answer it."""
    return _sum_asked(turn or "") is not None


def check(turn: Optional[str], child_said: str) -> Optional[Verdict]:
    """A verdict on the child's message as an answer to Bede's turn, or None."""
    expected = _sum_asked(turn or "")
    answer = _BARE_ANSWER.fullmatch(_digits(child_said).strip())
    if expected is None or answer is None:
        return None
    correct = Fraction(answer[1]) == expected
    # "3" for 13 ÷ 4 may mean "with 1 over", so only a whole answer can be wrong.
    if not correct and expected.denominator != 1:
        return None
    return Verdict(correct=correct, said=answer[1])
