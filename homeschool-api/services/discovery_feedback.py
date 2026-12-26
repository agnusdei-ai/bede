"""What Bede owes a child's answer, and the lines the app says itself.

When code can check the answer (services/answer_check.py): a right answer is
acknowledged before the model speaks and can never draw a hint card. A wrong
verdict exists only for a bare sum answered with a bare number, and then
nothing is celebrated. Otherwise the model judges, with a note saying what each outcome is owed. The note
rides on the child's message, never in the system prompt or the tool list,
so a local server keeps what it has already read. Praise records nothing:
mastery and hint history are decided where they always were.
"""
from __future__ import annotations

from typing import Optional

from services.answer_check import Verdict

_FROM_APP = "\n\n[Note from the app, not from the child: "

_LINES = {
    "en": {
        "right": "Yes, {said} is right.",
        "celebrate": "✨ You didn't just find it, you explained how you got there.",
        "why": "How did you work it out?",
        "support": "🔍 Tell me a little more. What are you noticing?",
    },
    "es": {
        "right": "Sí, {said} es correcto.",
        "celebrate": "✨ No solo lo encontraste: explicaste cómo llegaste.",
        "why": "¿Cómo lo resolviste?",
        "support": "🔍 Cuéntame un poco más. ¿Qué estás notando?",
    },
}


def line(name: str, locale: str, **values: str) -> str:
    return _LINES.get(locale, _LINES["en"])[name].format(**values)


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


def turn_note(verdict: Optional[Verdict], *, no_answer: bool = False,
              celebrated_recently: bool = False) -> str:
    """The note to add to a child's answer or request."""
    if no_answer:
        text = NO_ANSWER_NOTE
    elif verdict is None:
        text = ("if this is an answer, judge it first. " + CELEBRATE_RARELY + " "
                "Right but not explained: say it is right, then ask how they know. "
                "Offer a hint only if it is wrong or incomplete, or they are stuck or ask for help.")
        if celebrated_recently:
            text += " " + CELEBRATED_RECENTLY
    elif not verdict.correct:
        text = (f"the app checked this answer and {verdict.said} is not correct. Do not say it is right or "
                "celebrate it. Help them find it, with offer_socratic_hint.")
    elif verdict.explained:
        text = (f"the app checked this answer: {verdict.said} is correct, and the child has just been told so. "
                "Do not repeat that or give a hint. They explained how they got it: call celebrate_discovery, "
                "naming the step they took.")
    else:
        text = (f"the app checked this answer: {verdict.said} is correct, and the child has just been told so. "
                "Do not repeat that or give a hint. Ask how they worked it out.")
    return _FROM_APP + text + "]"
