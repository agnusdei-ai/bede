"""Where a whole play usually sits in a common reading order.

Plain guidance for a parent, never a requirement and never a gate: it does not
change which passages or scenes Bede offers (each passage's or scene's own
min_grade is still the only gate), and it says nothing about a child. A short
speech or scene from a play may be offered well before the grade at which the
whole play is usually read in full, and the note says so.

Provenance: a common reading order, owner-approved wording; not tied to any
school or program. No source is named on purpose.
"""
from __future__ import annotations

from typing import Optional

#: play -> the grade it is usually read around, as a whole play.
USUALLY_READ_AROUND_GRADE: dict[str, int] = {
    "A Midsummer Night's Dream": 5,
    "Julius Caesar": 6,
    "The Merchant of Venice": 8,
    "Macbeth": 10,
    "The Tempest": 10,
    "Henry V": 11,
}

_PLAY_ES = {
    "A Midsummer Night's Dream": "Sueño de una noche de verano",
    "Julius Caesar": "Julio César",
    "The Merchant of Venice": "El mercader de Venecia",
    "Macbeth": "Macbeth",
    "The Tempest": "La tempestad",
    "Henry V": "Enrique V",
}


def grade_for(play: str) -> Optional[int]:
    return USUALLY_READ_AROUND_GRADE.get(play)


def note(play: str, locale: str = "en") -> str:
    """One plain sentence, or "" for a play with no usual grade."""
    g = grade_for(play)
    if g is None:
        return ""
    if locale == "es":
        return (f"Suele leerse la obra completa hacia el grado {g}. Es solo una guía: "
                f"un fragmento corto puede leerse antes.")
    return (f"The whole play is usually read around grade {g}. That's only a guide: "
            f"a short piece can be read sooner.")
