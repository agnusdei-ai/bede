"""A child's explicit request to change subject, handled by the app.

A small local model rarely calls suggest_next_subject when asked (0 of 6 for
gpt-oss:20b, 2026-12-13), so the unmistakable cases are decided here. Only a
whole sentence that is nothing but the request counts; anything else goes to
the model unchanged. Pure: no I/O. The session's language decides the words,
and only today's plan decides where the lesson may go.
"""
import re
import unicodedata
from dataclasses import dataclass
from typing import List, Optional

from models.schemas import SUBJECT_LABELS, SUBJECT_LABELS_BY_LOCALE, Subject, subject_label


@dataclass(frozen=True)
class SubjectReply:
    text: str
    target: Optional[Subject] = None  # set only when the lesson should move


def _plain(text: str) -> str:
    """Lower case, no accents, one space."""
    decomposed = unicodedata.normalize("NFKD", text.lower().replace("’", "'"))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


_ALIASES = {
    Subject.mathematics: ("math", "maths", "mates", "matematica", "matematicas"),
    Subject.science: ("science", "ciencia", "ciencias"),
    Subject.history: ("history", "historia"),
    Subject.art_music: ("art", "music", "arte", "musica"),
    Subject.scripture: ("scripture", "bible", "biblia"),
    Subject.latin: ("latin",),
    Subject.greek: ("greek", "griego"),
    Subject.logic: ("logic", "logica"),
    Subject.spanish: ("spanish", "espanol"),
}

_NAMES = {}
for _labels in (SUBJECT_LABELS, *SUBJECT_LABELS_BY_LOCALE.values()):
    for _subject, _label in _labels.items():
        _NAMES[_plain(_label)] = _subject
for _subject, _words in _ALIASES.items():
    for _word in _words:
        _NAMES[_word] = _subject

_REQUEST = {
    "en": re.compile(
        r"(?:(?:ok|okay|um+|bede|so|please)[, ]+)*"
        r"(?:(?:(?:can|could|may) (?:we|i|you)(?: please)? |let's |lets |i (?:want|wanna) (?:to )?|i'd like to )"
        r"(?:please )?(?:(?:switch|change|move|go|skip)(?: me| us)?(?: over| on)? to|do|start|learn)"
        r"|(?:switch|change|move)(?: me| us)?(?: over| on)? to)"
        r" (?:the )?(?P<what>[a-z' &]+?)(?:,? (?:now|please|instead|today))*"
    ),
    "es": re.compile(
        r"(?:(?:bueno|oye|bede|por favor)[, ]+)*"
        r"(?:(?:(?:podemos|puedo|puedes|vamos a|quiero|quisiera) )(?:por favor )?"
        r"(?:cambiar(?:me|nos)? a|pasar a|ir a|hacer|empezar|aprender|estudiar)"
        r"|(?:cambiame|cambianos|cambiemos|pasemos) a)"
        r" (?:la |las |el )?(?P<what>[a-z &]+?)(?:,? (?:ahora|ya|hoy|por favor))*"
    ),
}

_UNNAMED = {
    "en": re.compile(
        r"(?:something (?:else|different)|(?:an?other|a different) subject)"
        r"|(?:can|could|may) (?:we|i)(?: please)? (?:switch|change) (?:subjects|the subject)(?: now| please)*"
    ),
    "es": re.compile(
        r"(?:otra (?:cosa|materia))"
        r"|(?:podemos|puedo) (?:por favor )?cambiar de (?:materia|tema)(?: ahora| por favor)*"
    ),
}

_LINES = {
    "en": {
        "move": "All right, let's move to {name}.",
        "ask": "Which would you like to move to: {names}? Or shall we stay with {current}?",
        "absent": "{name} isn't in today's plan, so let's stay with {current}.",
        "only": "{current} is the only subject in today's plan, so let's stay with it.",
        "or": " or ",
    },
    "es": {
        "move": "Muy bien, pasemos a {name}.",
        "ask": "¿A cuál quieres pasar: {names}? ¿O nos quedamos en {current}?",
        "absent": "{name} no está en el plan de hoy, así que sigamos con {current}.",
        "only": "{current} es la única materia del plan de hoy, así que sigamos con ella.",
        "or": " o ",
    },
}


def subject_request(
    message: str, plan: List[Subject], current: Subject, locale: str = "en",
    last_reply: Optional[str] = None,
) -> Optional[SubjectReply]:
    """What to do about `message`, or None to leave the turn to the model.

    `last_reply` is Bede's previous line: after the question below, a bare
    subject name is an answer to it.
    """
    lang = "es" if locale.startswith("es") else "en"
    if len(message) > 200:
        return None
    sentences = [s.strip(" ,;:") for s in re.split(r"[.!?¡¿…]+", _plain(message))]
    sentences = [s for s in sentences if s]
    if not sentences:
        return None
    last = sentences[-1]
    lines = _LINES[lang]
    others = [s for s in plan if s != current]

    def names(subjects: List[Subject]) -> str:
        labels = [subject_label(s, lang) for s in subjects]
        return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + lines["or"] + labels[-1]

    named = None
    match = _REQUEST[lang].fullmatch(last)
    asked_before = bool(last_reply) and last_reply.startswith(lines["ask"].split("{")[0])
    if match:
        what = match.group("what")
        if _UNNAMED[lang].fullmatch(what):
            named = "unnamed"
        else:
            named = _NAMES.get(what)
    elif _UNNAMED[lang].fullmatch(last) and "?" in message:
        named = "unnamed"
    elif asked_before:
        named = _NAMES.get(re.sub(r"^(the |la |el )|( please| por favor)$", "", last))

    if named is None or named == current:
        return None
    here = subject_label(current, lang)
    if named == "unnamed":
        if not others:
            return SubjectReply(lines["only"].format(current=here))
        return SubjectReply(lines["ask"].format(names=names(others), current=here))
    if named not in plan:
        return SubjectReply(lines["absent"].format(name=subject_label(named, lang), current=here))
    return SubjectReply(lines["move"].format(name=subject_label(named, lang)), target=named)
