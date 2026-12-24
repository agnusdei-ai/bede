"""What Bede owes a child's answer, and the lines the app says itself.

When code can check the answer (services/answer_check.py) its verdict is
final: a right answer is acknowledged before the model speaks and can never
draw a hint card, and a wrong one can never be celebrated. When code cannot,
the model judges, with a note saying what each outcome is owed. The note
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
    "what they remembered, noticed or meant. Kindly ask your question again, more simply.")


def turn_note(verdict: Optional[Verdict], *, no_answer: bool = False) -> str:
    """The note to add to a child's answer or request."""
    if no_answer:
        text = NO_ANSWER_NOTE
    elif verdict is None:
        text = ("if this is an answer, judge it first. Right and explained: call celebrate_discovery, not a hint. "
                "Right but not explained: say it is right, then ask how they know. "
                "Offer a hint only if it is wrong or incomplete, or they are stuck or ask for help.")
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
