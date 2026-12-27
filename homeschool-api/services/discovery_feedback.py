"""What Bede owes a child's answer, and the lines the app says itself.

Code checks only a bare sum answered with a bare number
(services/answer_check.py). Then the app says right or wrong itself, before the
model speaks, and the card that would contradict it is dropped. For every other
message the model judges, with a note saying so. The note rides on the child's
message, never in the system prompt or the tool list, so a local server keeps
what it has already read. Praise records nothing: mastery and hint history are
decided where they always were.
"""
from __future__ import annotations

from typing import Optional

from services.answer_check import Verdict

_FROM_APP = "\n\n[Note from the app, not from the child: "

_LINES = {
    "en": {
        "right": "Yes, {said} is right.",
        "wrong": "{said} isn't quite right.",
        "why": "How did you work it out?",
        "support": "🔍 Tell me a little more. What are you noticing?",
    },
    "es": {
        "right": "Sí, {said} es correcto.",
        "wrong": "{said} todavía no es correcto.",
        "why": "¿Cómo lo resolviste?",
        "support": "🔍 Cuéntame un poco más. ¿Qué estás notando?",
    },
}


def line(name: str, locale: str, **values: str) -> str:
    return _LINES.get(locale, _LINES["en"])[name].format(**values)


NO_ANSWER_NOTE = (
    "this message does not answer anything: it is a sound the microphone picked up, or "
    "nothing at all. The child has said nothing yet. Do not praise it, do not celebrate it, and never say "
    "what they remembered, noticed or meant. Meet it with a light, kind bit of wit about the mix-up "
    "(never at the child's expense), then ask your question again, more simply.")


# Code can't tell a stray letter from an answer, so the model is told both.
SINGLE_LETTER = (
    "this message is one letter or sign on its own. It is an answer if your question could take one (a "
    "choice, a letter or spelling, a word such as a or I, a note, a symbol). Only if your question could "
    "not take one is it no answer: then do not praise it, record nothing for it, never say what they "
    "meant, and ask again more simply. Either way, do not call celebrate_discovery this turn.")


CELEBRATE_RARELY = (
    "Call celebrate_discovery only for a real discovery: a connection they made, a reason they worked out, "
    "or an idea of their own. An opinion, a favourite, a fact they remembered or a short reply is answered "
    "warmly in your own words, with no card.")
CELEBRATED_RECENTLY = "You celebrated a moment ago, so do not call celebrate_discovery this turn."


# The judging rules, for every grade and subject. Names no tool.
JUDGE = (
    "if this message holds an answer, judge it first: work out the right answer yourself, then compare. "
    "Never praise or agree with a wrong answer, and never repeat it as true. If you are not sure, do not "
    "call it right or wrong: ask how they got it. Do not mark an opinion, a feeling, a belief or an open "
    "interpretation right or wrong, though a factual claim is still judged. In faith subjects judge only "
    "what the text or lesson says, never what anyone believes.")


def campus_note() -> str:
    """The judging note for the campus tutor, which has no tools."""
    return _FROM_APP + JUDGE + " If it is right but not explained, ask how they know.]"


def turn_note(verdict: Optional[Verdict], *, no_answer: bool = False, single_letter: bool = False,
              celebrated_recently: bool = False) -> str:
    """The note to add to a child's answer or request."""
    if no_answer:
        text = NO_ANSWER_NOTE
    elif single_letter:
        text = (SINGLE_LETTER + " And " + JUDGE + " "
                "Right but not explained: say it is right, then ask how they know.")
    elif verdict is None:
        text = (JUDGE + " " + CELEBRATE_RARELY + " "
                "Right but not explained: say it is right, then ask how they know. "
                "Offer a hint only if it is wrong or incomplete, or they are stuck or ask for help.")
        if celebrated_recently:
            text += " " + CELEBRATED_RECENTLY
    elif not verdict.correct:
        text = (f"the app checked this answer and {verdict.said} is not correct, and the child has just been "
                "told so. Do not repeat that. Do not say it is right or celebrate it. Help them find it, "
                "with offer_socratic_hint.")
    else:
        text = (f"the app checked this answer: {verdict.said} is correct, and the child has just been told so. "
                "Do not repeat that or give a hint. Ask how they worked it out.")
    return _FROM_APP + text + "]"
