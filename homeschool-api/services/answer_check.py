"""Whether a child's arithmetic answer is right, worked out by code.

Narrow on purpose. It reads the tutor's last message for exactly one problem
of a known shape, and the child's message for one clearly stated number. Any
doubt (a second number in the question, two different answers, a question
about something else) returns None and the model judges as before. A wrong
verdict would tell a child a right answer is wrong, so None is the safe side.

"Not correct" is said, and the model's own judgment overruled, only when both
sides are bare: Bede's whole turn is nothing but the sum, in a small closed set
of English and Spanish wordings, and the child's whole message is nothing but a
number ("7", "it's 7"). The one other case is a whole turn that is exactly one of
a few English problems (the area of a rectangle, rounding, which of two unit
fractions is larger) answered by a number that opens the child's message. A
child who states a sum wrongly ("7 x 8 is 54") is also caught (false_sum).
Anything else is left to the model. Bede's turn runs
back to the child's last message that was nothing but a number; an instruction
given before that is not seen. Giving praise from a verdict records nothing about mastery. Pure: no I/O.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional


@dataclass(frozen=True)
class Verdict:
    correct: bool
    said: str        # the child's number, as digits
    explained: bool  # they also said how they got it
    strict: bool = False  # bare question and bare answer: may overrule the model


_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "cero": 0, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
    "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
    "dieciséis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
}
_SPANISH = re.compile(r"[¿¡áéíóúñ]|\b(cu[aá]nt|porque|son|grupos|cada|mitad)", re.IGNORECASE)
# A whole number or a decimal, never a piece of a longer one ("7" in "7.5") or
# of a fraction ("1" in "1/2").
_N = r"(?<![\d./])(\d+(?:\.\d+)?)(?![./]?\d)"
# A number that is only part of what was said: "two hundred", "7 and a half",
# "1/2", "three point five", "twenty one". No verdict on any of these.
_COMPOUND = re.compile(
    r"\d\s*/\s*\d|\d\s+\d|\b(?:and a half|y medio|y media)\b|\d\s+(?:point|punto)\b"
    r"|\d\s+(?:hundred|thousand|million|dozen|half|halves|quarters?|thirds?|fourths?|fifths?"
    r"|cientos?|mil|millones|docenas?|medios?|cuartos?|tercios?)\b"
    r"|\d\s*,\s*\d")  # a list, as in skip counting: "4, 8, 12"
_QUESTION_WORDS = re.compile(r"\b(what(?: is|'s)|how much|how many|cu[aá]nto|cu[aá]ntos|cu[aá]ntas|cu[aá]l es)\b")

# A question about something other than the value of the expression beside it:
# one of its parts ("how many groups?") or a further step ("and then double it").
_ASKS_SOMETHING_ELSE = re.compile(
    r"\bhow many (?:groups|rows)\b|\bcu[aá]nt[oa]s (?:grupos|filas)\b"
    r"|\b(?:each|then|after|next|double|twice|half|more|less|fewer|left|cada|despu[eé]s|luego|doble|mitad|quedan)\b")

_EXPRESSIONS = (
    (re.compile(rf"{_N}\s*(?:×|x|\*|times|por)\s*{_N}"), lambda a, b: a * b),
    (re.compile(rf"{_N}\s*(?:\+|plus|más)\s*{_N}"), lambda a, b: a + b),
    (re.compile(rf"{_N}(?:\s+-\s+|\s*−\s*|\s+minus\s+|\s+menos\s+){_N}"), lambda a, b: a - b),
    (re.compile(rf"{_N}\s*(?:÷|divided by|dividido (?:entre|por))\s*{_N}"), lambda a, b: a / b),
    (re.compile(rf"{_N} (?:groups|rows) of {_N}"), lambda a, b: a * b),
    (re.compile(rf"{_N} (?:grupos|filas) de {_N}"), lambda a, b: a * b),
)
_ONE_NUMBER = (
    (re.compile(rf"(?:half of|la mitad de) {_N}"), lambda a: a / 2),
    (re.compile(rf"(?:double|twice|el doble de) {_N}"), lambda a: a * 2),
)
# "3 baskets with 4 apples each", "3 baskets and each basket has 4 apples".
_EACH = (
    re.compile(rf"{_N} \w+ with {_N} (\w+) (?:in )?each"),
    re.compile(rf"{_N} (\w+?)s?\b[^.?!\d]*?\beach (?:\w+ )?(?:has|holds) {_N} (\w+)"),
)
# "If one basket holds 4 apples, how many apples are in 3 baskets?"
_RATE = re.compile(
    r"(?:\b1|each|every) (\w+) (?:holds|has) (\d+) (\w+?)s?\b[^\d]*?how many \3s? (?:are |do you have |will be )?(?:there )?in (\d+) \1(?:s|es)?\s*\?")

# The closed set of turns that are nothing but the sum. Only praise and
# "now" may come first: any other sentence can change what is asked ("Round to
# the nearest ten.").
_LEAD = (r"(?:(?:(?:yes|great|good|nice|well done|good job|great job|now|next|ok|okay|s[ií]|muy bien|bien|ahora)"
         r"\s*[,.!:]|\d+ (?:is right|is correct|es correcto)\s*[.!])\s*)*")
_ASKING = (r"¿?\s*(?:what(?: is|'s)|how much is|how many (?:is|are(?: in)?)"
           r"|cu[aá]nto (?:es|son)|cu[aá]nt[oa]s son)\s+")
# The whole of a child's answer: the number, and at most a plain lead-in. No
# unit, remainder or reason, any of which can change what the number means.
_BARE_ANSWER = re.compile(
    r"(?:(?:um+|uh|so|oh|well|eh|pues)[, ]+)*"
    r"(?:(?:it'?s|it is|the answer is|i think(?: it'?s| it is| the answer is)?|i got|es|son"
    r"|creo que (?:es|son)|la respuesta es)\s+)?"
    r"\d+(?:\.\d{1,2})?\s*[.!]*")
# Counting up ("4, 8, 12") is not a claim that the answer is the first number.
_THEN = r"(?:and|then|y|luego|despu[eé]s)"
_COUNTING = re.compile(
    r"^(?:(?:um+|so|oh|well)[, ]+)*\d+(?:\.\d+)?\s*(?:,|;|…|\.+(?=\s))\s*(?:" + _THEN + r" ){0,2}"
    r"\d+(?:\.\d+)?(?=\s*(?:[,.;!…]|$|" + _THEN + r"\b))")


def _digits(text: str, *, spanish: bool) -> str:
    text = (text or "").lower().replace("’", "'")
    for word, value in _WORDS.items():
        if word == "once" and not spanish:
            continue  # "once" is eleven only in Spanish
        text = re.sub(rf"\b{word}\b", str(value), text)
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)  # 1,200 is one number


def is_bare_answer(said: str) -> bool:
    """Whether the whole message is nothing but a number ("7", "it's seven")."""
    said = said or ""
    return bool(_BARE_ANSWER.fullmatch(_digits(said, spanish=bool(_SPANISH.search(said))).strip()))


def states_a_number(said: str) -> bool:
    """Whether the message gives a number as something other than a question."""
    said = (said or "").strip()
    return not said.endswith("?") and bool(
        re.search(r"\d", _digits(said, spanish=bool(_SPANISH.search(said)))))


# After a problem, asking for the child's reason changes nothing about its answer.
_WHY = (r"(?:why|how (?:did you (?:get it|decide|work it out|figure (?:it|that) out)"
        r"|do you know))")
_END = rf"(?:\s*\?|,? and {_WHY}\s*\?)"


def _bare_sum(turn: str) -> Optional[Fraction]:
    """The answer, when Bede's whole turn is nothing but the sum."""
    text = _digits(turn, spanish=bool(_SPANISH.search(turn))).strip()
    if re.search(r"\d\.\d{3}", text):
        return None  # "1.000" is a thousand to some and one to others
    for pattern, value in (*_EXPRESSIONS, *_ONE_NUMBER):
        for asked in (_ASKING + pattern.pattern + _END, pattern.pattern + r"\s*=\s*\?"):
            found = re.fullmatch(_LEAD + asked, text)
            if found:
                try:
                    return Fraction(value(*(Fraction(n) for n in found.groups())))
                except ZeroDivisionError:
                    return None
    return None


# Whole problems, in English, with one answer each. The turn must be nothing else.
_AREA = re.compile(
    _LEAD + rf"(?:a|an|the|your) \w+ is {_N} (feet|inches|yards|meters|metres|centimeters|units) long and "
    rf"{_N} \2 wide\.\s*(?:how many square \2 is it|what is (?:its|the) area){_END}")
_ROUND = re.compile(
    _LEAD + r"(?:round (\d+) to the nearest (10|hundred|thousand)\s*[.?]"
    r"|what is (\d+) rounded to the nearest (10|hundred|thousand)" + _END + r")"
    rf"(?:\s*{_WHY}\s*\?)?")
_UNIT_FRACTIONS = re.compile(
    _LEAD + r"which is (more|bigger|larger|greater|less|smaller),? 1/([1-9]\d?) or 1/([1-9]\d?)"
    r"(?: of (?:the same|a) (?:pie|pizza|cake|whole))?" + _END)
_PLACES = {"10": 10, "hundred": 100, "thousand": 1000}
# The number that opens the child's answer, then nothing or their reason.
_OPENING = re.compile(
    r"^(?:(?:um+|uh|so|oh|well)[, ]+)*(?:(?:it'?s|it is|the answer is|i think(?: it'?s| it is)?|i got) )?"
    r"(1/\d+|\d+(?:\.\d+)?)(?: (?:square )?(?:feet|inches|yards|meters|metres|centimeters|units))?"
    r"(?=\s*[.!]*$|\s*[,.;] |\s+(?:because|since)\b)")
# Second thoughts and part answers: leave these to the model.
_UNSURE = re.compile(r"\b(?:or|no|not|wait|actually|but|remainder|and a)\b")


def _whole_problem(turn: str) -> Optional[Fraction]:
    """The answer, when Bede's whole turn is exactly one of the known problems."""
    text = _digits(turn, spanish=bool(_SPANISH.search(turn))).strip()
    found = _AREA.fullmatch(text)
    if found:
        return Fraction(found[1]) * Fraction(found[3])
    found = _ROUND.fullmatch(text)
    if found:
        number, place = int(found[1] or found[3]), _PLACES[found[2] or found[4]]
        return Fraction((number + place // 2) // place * place)
    found = _UNIT_FRACTIONS.fullmatch(text)
    if found and found[2] != found[3]:
        pick = min if found[1] in ("less", "smaller") else max
        return pick(Fraction(1, int(found[2])), Fraction(1, int(found[3])))
    return None


def _check_whole(expected: Fraction, child_said: str) -> Optional[Verdict]:
    said = _digits(child_said, spanish=False).strip()
    found = _OPENING.match(said)
    if not found or said.endswith("?"):
        return None
    written, rest = found[1], said[found.end():]
    correct = Fraction(written) == expected
    if "/" in written:
        if not correct and expected.numerator != 1:
            return None
    elif _COMPOUND.search(said):
        return None
    if not correct and (_UNSURE.search(rest) or expected in {
            Fraction(n) for n in re.findall(r"1/[1-9]\d*|\d+(?:\.\d+)?", rest)}):
        return None
    return Verdict(correct=correct, said=written, explained=bool(_EXPLAINED.search(rest)), strict=True)


_SIGNS = {"×": "x", "x": "x", "*": "x", "times": "x", "+": "+", "plus": "+",
          "-": "-", "−": "-", "minus": "-", "÷": "÷", "divided by": "÷"}
_OPERATOR = r"(×|x|\*|times|\+|plus|-|−|minus|÷|divided by)"
_STATED = re.compile(rf"{_N}\s*{_OPERATOR}\s*{_N}\s*(?:is|equals|=|makes)\s*{_N}")


def false_sum(child_said: str) -> Optional[tuple[str, str, str]]:
    """A sum the child states wrongly, as (sum, their result, the right one)."""
    said = _digits(child_said, spanish=bool(_SPANISH.search(child_said or "")))
    for found in _STATED.finditer(said):
        before, after = said[: found.start()].rstrip(), said[found.end():].lstrip()
        # Part of a longer sum, or not the whole result: leave it alone.
        if re.search(rf"(?:{_OPERATOR}|/)$", before) or re.match(
                rf"(?:{_OPERATOR}|/|r\b|remainder|more|less|than|hundred|thousand|and a)", after):
            continue
        a, sign, b, result = Fraction(found[1]), _SIGNS[found[2]], Fraction(found[3]), Fraction(found[4])
        if sign == "÷" and (b == 0 or (a / b).denominator != 1):
            continue
        right = a * b if sign == "x" else a + b if sign == "+" else a - b if sign == "-" else a / b
        if right != result and right.denominator == 1:
            return f"{found[1]} {sign} {found[3]}", found[4], str(right)
    return None


def _expected(tutor: str) -> Optional[Fraction]:
    """The one answer the tutor's last message asks for, or None."""
    text = _digits(tutor, spanish=bool(_SPANISH.search(tutor or "")))
    if "?" not in text:
        return None
    question = re.split(r"(?<=[.!?])\s+", text[: text.rindex("?") + 1])[-1]
    numbers = re.findall(_N, text)
    if not _QUESTION_WORDS.search(question):
        return None
    rate = _RATE.search(text)
    if rate and len(numbers) == (3 if re.search(r"\b1 " + rate[1], rate[0]) else 2):
        return Fraction(int(rate[2]) * int(rate[4]))
    try:
        if len(numbers) == 2:
            for pattern, value in _EXPRESSIONS:
                found = pattern.search(text)
                if found:
                    if _ASKS_SOMETHING_ELSE.search(pattern.sub("", question)):
                        return None
                    return Fraction(value(Fraction(found[1]), Fraction(found[2])))
            # A word problem counts only when it asks for the total of the items.
            for index, pattern in enumerate(_EACH):
                found = pattern.search(text)
                if found:
                    groups, size, item = (found[1], found[2], found[3]) if index == 0 else (found[1], found[3], found[4])
                    stem = item.rstrip("s")
                    asks = re.search(rf"how many {stem}s?\b.*", question)
                    if asks and not re.search(r"\b(each|more|left|fewer)\b", asks[0]):
                        return Fraction(groups) * Fraction(size)
        if len(numbers) == 1:
            for pattern, value in _ONE_NUMBER:
                found = pattern.search(question)
                if found:
                    return Fraction(value(Fraction(found[1])))
    except ZeroDivisionError:
        return None
    return None


_CLAIMS = (
    # "12." / "12 apples, because ..." / "um, 12"
    re.compile(r"^(?:(?:um+|so|oh|well)[, ]+)*(\d+(?:\.\d+)?)(?: [a-z]+)?\s*(?=[.!,;]|$| because| since| porque)"),
    # "it's 12", "the answer is 12", "I think it is 16"
    re.compile(r"\b(?:it'?s|it is|the answer is|i got|i think|creo que (?:es|son)|la respuesta es)(?: it'?s| it is| the answer is)? "
               r"(\d+(?:\.\d+)?)(?![./]?\d)(?!\s*(?:x|×|\*|\+|-|times|plus|minus|groups|rows|por|\d))"),
    # "... is 12." at the very end
    re.compile(r"\b(?:is|equals|makes|son|es)\s+(\d+(?:\.\d+)?)\s*[.!]*$"),
)
_EXPLAINED = re.compile(
    r"\b(because|since|porque|i (?:added|counted|split|multiplied|drew|made|put|did|skip)|cont[eé]|sum[eé])\b|[+×]|\d (?:groups|rows) of \d",
    re.IGNORECASE)


def _without_restatement(said: str, tutor: str) -> str:
    """The child's message without the question's own sum said back."""
    for pattern, _ in _EXPRESSIONS:
        for asked in pattern.finditer(tutor):
            said = pattern.sub(lambda found: "" if found.groups() == asked.groups() else found[0], said)
    return said


def check(tutor_said: Optional[str], child_said: str, *, turn: Optional[str] = None) -> Optional[Verdict]:
    """A verdict on the child's answer to the tutor's last question, or None.

    turn is everything Bede said since the child's last number-only answer, when
    that is more than the last message.
    """
    whole = _whole_problem(turn or tutor_said or "")
    if whole is not None:
        return _check_whole(whole, child_said)
    bare = _bare_sum(turn or tutor_said or "")
    expected = bare if bare is not None else _expected(tutor_said or "")
    if expected is None:
        return None
    said = _digits(child_said, spanish=bool(_SPANISH.search(f"{tutor_said} {child_said}")))
    said = said.strip()
    if said.endswith("?") or _COMPOUND.search(said) or _COUNTING.match(said):
        return None  # asking rather than answering, or more than one plain number
    claims = {Fraction(found): found for pattern in _CLAIMS for found in pattern.findall(said)}
    if len(claims) != 1:
        return None
    claim, written = claims.popitem()
    if claim != expected and expected in {Fraction(n) for n in re.findall(_N, said)}:
        return None  # "3 fours, so 12": the right number is there too
    reason = _without_restatement(said, _digits(tutor_said or "", spanish=bool(_SPANISH.search(tutor_said or ""))))
    strict = bare is not None and bool(_BARE_ANSWER.fullmatch(said))
    # "3" for 13 ÷ 4 may mean "with 1 over", so only a whole answer can be wrong.
    if claim != expected and not (strict and expected.denominator == 1):
        return None
    return Verdict(correct=claim == expected, said=written, explained=bool(_EXPLAINED.search(reason)), strict=strict)
