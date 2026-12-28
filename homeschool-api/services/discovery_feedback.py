"""What Bede owes a child's answer, and the lines the app says itself.

The answer is judged before the reply is written: by code for a bare sum
(services/answer_check.py), else by the model asked for nothing but a verdict
(services/answer_judge.py). The app then says right or wrong itself, a right
answer can never draw a hint card, a wrong one is never celebrated, and an
opening sentence that contradicts the verdict is dropped (OpeningGuard). The note
rides on the child's message, never in the system prompt or the tool list,
so a local server keeps what it has already read. Praise records nothing:
mastery and hint history are decided where they always were.
"""
from __future__ import annotations

import random
import re
from typing import Optional

from services import answer_judge
from services.answer_check import Verdict

_FROM_APP = "\n\n[Note from the app, not from the child: "

_LINES = {
    "en": {
        "right": "Yes, {said} is right.",
        "judged_right": ("Yes, that's right.", "That's right.", "You're right."),
        "wrong": ("I don't think that's it yet. Let's test it together.", "Not there yet. Let's look at it again.",
                  "Something doesn't fit yet. Let's find it."),
        "celebrate": "✨ You didn't just find it, you explained how you got there.",
        "why": "How did you work it out?",
        "judged_why": "How do you know?",
        "support": "🔍 Tell me a little more. What are you noticing?",
    },
    "es": {
        "right": "Sí, {said} es correcto.",
        "judged_right": ("Sí, es correcto.", "Eso es correcto.", "Tienes razón."),
        "wrong": ("Creo que todavía no es eso. Vamos a probarlo juntos.", "Todavía no. Mirémoslo otra vez.",
                  "Algo no encaja todavía. Vamos a encontrarlo."),
        "celebrate": "✨ No solo lo encontraste: explicaste cómo llegaste.",
        "why": "¿Cómo lo resolviste?",
        "judged_why": "¿Cómo lo sabes?",
        "support": "🔍 Cuéntame un poco más. ¿Qué estás notando?",
    },
}


def line(name: str, locale: str, **values: str) -> str:
    found = _LINES.get(locale, _LINES["en"])[name]
    return (found if isinstance(found, str) else random.choice(found)).format(**values)


def opening(verdict: Verdict, locale: str) -> str:
    """What the app says before the model speaks, once an answer is judged."""
    if not verdict.correct:
        return line("wrong", locale)
    return line("right", locale, said=verdict.said) if verdict.said else line("judged_right", locale)


_AGREES = re.compile(
    r"\W*(?:(?:yes|yep|yeah|right|correct|exactly|absolutely|perfect|excellent|well done|"
    r"(?:great|good|nice) (?:job|work)|bravo|s[ií]|correcto|exacto|perfecto|excelente|muy bien|bien hecho)\b(?! (?:idea|track|thought|now))"
    r"|(?:great|wonderful|brilliant|awesome|genial)[!.]"
    r"|(?:that(?:['’]s| is)|you(?:['’]re| are)|it(?:['’]s| is)) (?:absolutely |exactly |quite )?(?:right|correct)\b"
    r"|you(?:['’]ve)? got it\b|(?:eso )?es correcto\b|tienes raz[oó]n\b)", re.IGNORECASE)
_DISAGREES = re.compile(
    r"\W*(?:not (?:quite|exactly)\b|(?:that(?:['’]s| is)|it(?:['’]s| is)) (?:not|incorrect|wrong)\b"
    r"|that isn['’]t\b|incorrect\b|todav[ií]a no\b|no es correcto\b)", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?…]+[\"'”’)*]*(?=\s)|\n")
_LONGEST_OPENING = 300
_BARE_YES = 30  # "Correct!" straight after the app has said so


class OpeningGuard:
    """Holds the start of the reply until its first sentence is whole, and
    drops opening sentences that contradict the verdict, or only repeat that it
    is right. Everything after the
    first sentence that does not is passed straight through."""

    def __init__(self, verdict: Optional[Verdict]) -> None:
        self._correct = verdict is not None and verdict.correct
        self._against = None if verdict is None else _DISAGREES if verdict.correct else _AGREES
        self._held = ""

    def feed(self, text: str) -> str:
        if self._against is None:
            return text
        self._held += text
        while True:
            start = self._held.lstrip()
            end = _SENTENCE_END.search(start)
            if end is None:
                return self.finish() if len(start) > _LONGEST_OPENING else ""
            again = self._correct and end.end() <= _BARE_YES and _AGREES.match(start)
            if not again and not self._against.match(start):
                return self.finish()
            self._held = start[end.end():]

    def finish(self) -> str:
        """What is still held, when the reply ends or a card is about to show."""
        held, against = self._held, self._against
        self._held = ""
        if held.strip():
            self._against = None
            if against is not None and against.match(held.lstrip()):
                return ""
        return held


NO_ANSWER_NOTE = (
    "this message does not answer anything: it is a stray letter, a sound the microphone picked up, or "
    "nothing at all. The child has said nothing yet. Do not praise it, do not celebrate it, and never say "
    "what they remembered, noticed or meant. Meet it with a light, kind bit of wit about the mix-up "
    "(never at the child's expense), then ask your question again, more simply.")


CELEBRATE_RARELY = (
    "Call celebrate_discovery only for a real discovery: a connection they made, a reason they worked out, "
    "or an idea of their own. An opinion, a favourite, a fact they remembered or a short reply is answered "
    "warmly in your own words, with no card.")
CELEBRATED_RECENTLY = "You celebrated a moment ago, so do not call celebrate_discovery this turn."


GRAVE = ("If it is about something grave (a death, a cruelty, a sin), do not celebrate: stay with it soberly and "
         "ask what they make of it.")

_JUDGED = {
    answer_judge.PARTIAL: (
        "this answer has been checked and it is only partly right. Say which part is right. Do not say or "
        "suggest that all of it is, and do not celebrate it. Then ask one question that helps them mend or "
        "finish the rest."),
    answer_judge.OPEN: (
        "this question has no single right answer, so do not call the child's answer right or wrong. Take "
        "their thought seriously and ask for the reason behind it, or offer another side to weigh. If they "
        "state something as a fact and it is false, put that one fact right kindly. " + GRAVE + " "),
    answer_judge.UNSURE: (
        "nobody could tell whether this answer is right. Do not call it right or wrong and do not celebrate "
        "it. Say you would like to look at it together, and ask them to show you how they got there."),
}


def turn_note(verdict: Optional[Verdict], *, no_answer: bool = False,
              celebrated_recently: bool = False, judged: Optional[str] = None) -> str:
    """The note to add to a child's answer or request. judged is the model's
    own verdict, for the outcomes that are neither right nor wrong."""
    rarely = CELEBRATE_RARELY + (" " + CELEBRATED_RECENTLY if celebrated_recently else "")
    if no_answer:
        text = NO_ANSWER_NOTE
    elif verdict is None and judged in _JUDGED:
        text = _JUDGED[judged] + (rarely if judged == answer_judge.OPEN else "")
    elif verdict is None:
        text = ("if this is an answer, judge it first: work out the right answer yourself before you reply "
                "and compare the two. Say or agree that it is right only when they match. If they do not, "
                "never call it right or repeat it as true. If you are not sure, say neither and ask them to "
                "show you how. " + CELEBRATE_RARELY + " "
                "Right but not explained: say it is right, then ask how they know. "
                "Offer a hint only if it is wrong or incomplete, or they are stuck or ask for help.")
        if celebrated_recently:
            text += " " + CELEBRATED_RECENTLY
    elif not verdict.correct:
        what = f"{verdict.said} is" if verdict.said else "it is"
        text = (f"the app checked this answer and {what} not correct, and the child has just been told so. "
                "That is settled: do not repeat it, do not say or suggest the answer is right, do not state it "
                "as if it were true, and do not celebrate it. Treat their answer as something the two of you can "
                "test, as a Socratic teacher would: with offer_socratic_hint, ask one question about this very "
                "question that lets them see for themselves where the answer does not fit, such as a fact they "
                "know, a case to try, or what would follow if it were true. Do not name the right answer.")
    elif not verdict.said:
        text = ("the app checked this answer and it is correct, and the child has just been told so. That is "
                "settled: do not repeat it, do not correct the answer, and do not give a hint. " + rarely + " "
                "If they gave no reason, ask how they know. If they did, take the idea one step further. " + GRAVE)
    elif verdict.explained:
        text = (f"the app checked this answer: {verdict.said} is correct, and the child has just been told so. "
                "Do not repeat that or give a hint. They explained how they got it: call celebrate_discovery, "
                "naming the step they took.")
    else:
        text = (f"the app checked this answer: {verdict.said} is correct, and the child has just been told so. "
                "Do not repeat that or give a hint. Ask how they worked it out.")
    return _FROM_APP + text + "]"
