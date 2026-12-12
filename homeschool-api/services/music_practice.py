"""Music Practice round, grades 3-12 (routers/music_practice.py).

A short round an Art & Music lesson can open (`invite_music_practice`):
Watch one worked question, try one Together, then three on your own. It is
Logic Practice's shape (services/logic_practice.py), with the same rules:

  * **Every question is built from fixed tables in this file.** Note values
    and rests, time signatures, tempo and dynamics words, staff positions,
    letter names, intervals, key signatures and the standard names of a few
    forms. Nothing is generated and no call reaches an AI provider.
  * **Every answer is worked out in code.** Beats are summed with
    `fractions.Fraction`, a note's letter name from its staff position, an
    interval from the letters it spans, a key signature from the order of
    sharps and flats. The answer is never typed beside the question; tests
    recompute each kind a second way.
  * **Only closed choices.** A student taps one of the question's own
    choices; no free text is accepted or kept.

## What it asks, and what it never asks

It asks only what can be KNOWN about written music: reading notation, the
meaning of a tempo or dynamic word, how a form is built. It never plays a
sound, never asks a student to listen, tap a rhythm or sing, and never asks
how they felt about anything: services/diagnostic/music.py's refusal (taste,
enjoyment, beauty, talent, response, faith are never scored) holds here, and
tests/test_music_practice.py scans this round against that module's own
`FORBIDDEN_DOMAIN_SUBSTRINGS`. There is no timing anywhere in it, so nothing
in it can measure motor skill or a tablet's touch delay.

Every question belongs to exactly ONE existing domain id of music.py. No new
id exists. Grades 3-8 file notation under `musical_elements`; grades 9-12
use `hs_notation_and_theory` and `hs_musical_form`, and only those the
grade's fine arts course teaches (`music.recordable_domains`, read from the
scope file; fail closed to no round if it cannot be read).

## Sources

The tables below are standard, textbook music theory. They were NOT checked
against an opened source when written (the build environment could not
reach one), and no educator has reviewed them: `SOURCES` says so for every
table, and the pull request lists each as unverified. A reviewer should check
each against a published music-theory text before this ships to a family.
The period names and composer facts of the catalog are deliberately not used.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional

from core.grades import is_upper_school_grade
from services.diagnostic import music as music_record

LEVELS = ("3", "6", "9")          # grades 3-5, grades 6-8, grades 9-12
PHASES = ("watch", "together", "your_turn")
YOUR_TURN_TASKS = 3
LEDGER_SUBJECT_AREA = music_record.SUBJECT_AREA

#: The domains each level can ask about. Each is an existing music.py id.
LEVEL_DOMAINS: dict[str, tuple[str, ...]] = {
    "3": ("musical_elements",),
    "6": ("musical_elements",),
    "9": ("hs_notation_and_theory", "hs_musical_form"),
}

SOURCES: dict[str, str] = {
    "note_values": "Standard note and rest values (whole 4, half 2, quarter 1, eighth 1/2, sixteenth 1/4 "
                   "quarter-note beats; a dot adds half again). Not verified against an opened source; review owed.",
    "time_signatures": "Standard simple time: the top number counts the beats in a bar, the bottom number names "
                       "the note that gets one beat (2 half, 4 quarter, 8 eighth). Not verified; review owed.",
    "terms": "Standard Italian tempo and dynamic words with their ordinary meanings. Not verified; review owed.",
    "staff": "Treble clef lines E G B D F and spaces F A C E; bass clef lines G B D F A and spaces A C E G; "
             "middle C one ledger line below the treble staff and above the bass staff. Not verified; review owed.",
    "keys": "Order of sharps F C G D A E B and of flats B E A D G C F, and the rules for naming the major key "
            "from them. Not verified; review owed.",
    "intervals": "An interval's generic size counted in letter names, first letter as one. Not verified; review owed.",
    "forms": "Binary AB, ternary ABA, rondo ABACA, theme and variations, and the order exposition, development, "
             "recapitulation of a sonata-form movement. Not verified; review owed.",
    "spanish": "Spanish note, rest and term wording, and the do-re-mi names shown beside letter names. "
               "Not checked by a Spanish-speaking music teacher; review owed.",
}


# ── The tables ───────────────────────────────────────────────────────────────

#: Length in quarter-note beats. A quarter note is one beat throughout.
NOTE_VALUES: dict[str, Fraction] = {
    "whole": Fraction(4),
    "dotted_half": Fraction(3),
    "half": Fraction(2),
    "dotted_quarter": Fraction(3, 2),
    "quarter": Fraction(1),
    "eighth": Fraction(1, 2),
    "sixteenth": Fraction(1, 4),
}
#: Rests take the same lengths as notes of the same name.
REST_VALUES: dict[str, Fraction] = {k: NOTE_VALUES[k] for k in ("whole", "half", "quarter", "eighth")}

#: (beats in the bar written as a count of quarter-note beats). 6/8 is
#: counted by the length of its notes: six eighths make three quarter beats.
BAR_LENGTH: dict[str, Fraction] = {
    "2/4": Fraction(2), "3/4": Fraction(3), "4/4": Fraction(4), "6/8": Fraction(3),
}

#: What the bottom number of a time signature names.
BEAT_NOTE_FOR_BOTTOM = {2: "half", 4: "quarter", 8: "eighth"}

#: (id, group, English meaning). Choices are always from the same group.
TERMS: tuple[tuple[str, str], ...] = (
    ("largo", "tempo"), ("andante", "tempo"), ("allegro", "tempo"), ("presto", "tempo"),
    ("piano", "dynamics"), ("forte", "dynamics"), ("crescendo", "dynamics"), ("diminuendo", "dynamics"),
)
TERM_GROUP = dict(TERMS)

LETTERS = ("C", "D", "E", "F", "G", "A", "B")
#: The letter on the bottom line of each clef.
CLEF_BOTTOM_LINE = {"treble": "E", "bass": "G"}
#: Do-re-mi (fixed do), shown beside the letter in Spanish only.
SOLFEGE = {"C": "do", "D": "re", "E": "mi", "F": "fa", "G": "sol", "A": "la", "B": "si"}

ORDER_OF_SHARPS = ("F", "C", "G", "D", "A", "E", "B")
ORDER_OF_FLATS = ("B", "E", "A", "D", "G", "C", "F")

INTERVAL_NAMES = ("unison", "second", "third", "fourth", "fifth", "sixth", "seventh", "octave")

#: Form diagrams: id -> section letters (a prime marks a changed return).
FORM_DIAGRAMS: dict[str, tuple[str, ...]] = {
    "binary": ("A", "B"),
    "ternary": ("A", "B", "A"),
    "rondo": ("A", "B", "A", "C", "A"),
    "variations": ("A", "A′", "A″", "A‴"),
}
SONATA_ORDER = ("exposition", "development", "recapitulation")

_TOKEN = {"w": "whole", "dh": "dotted_half", "h": "half", "dq": "dotted_quarter", "q": "quarter",
          "e": "eighth", "s": "sixteenth"}
_TOKEN_OF = {name: token for token, name in _TOKEN.items()}

#: Bars written as tokens: q = quarter, h = half, w = whole, e = eighth,
#: s = sixteenth, d. = dotted (dh, dq); a leading r is a rest of that value.
_LEVEL3_BARS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("4/4", ("q", "q", "h")),
    ("4/4", ("q", "q", "q")),
    ("4/4", ("h", "h")),
    ("4/4", ("h", "h", "q")),
    ("4/4", ("q", "q", "q", "q")),
    ("4/4", ("w",)),
    ("4/4", ("q", "q", "q", "q", "q")),
    ("4/4", ("h", "q")),
    ("4/4", ("q", "rq", "h")),
    ("4/4", ("e", "e", "q", "h")),
    ("4/4", ("e", "e", "e", "e", "h")),
    ("4/4", ("e", "e", "q", "q", "e")),
)
_LEVEL6_BARS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("3/4", ("q", "q", "q")),
    ("3/4", ("h", "q")),
    ("3/4", ("dh",)),
    ("3/4", ("q", "q")),
    ("3/4", ("h", "q", "q")),
    ("2/4", ("q", "q")),
    ("2/4", ("h",)),
    ("2/4", ("q", "e", "e")),
    ("2/4", ("q", "q", "q")),
    ("4/4", ("dh", "q")),
    ("4/4", ("dq", "e", "h")),
    ("4/4", ("q", "q", "rq", "q")),
    ("4/4", ("dq", "e", "q")),
    ("6/8", ("e", "e", "e", "e", "e", "e")),
    ("6/8", ("dq", "dq")),
    ("6/8", ("dq", "e", "e")),
    ("6/8", ("q", "e", "dq", "e")),
)

#: Bars shown without their last item: (time signature, items shown). The
#: missing item is worked out as the bar's length minus what is shown.
_COMPLETE_BARS_3: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("4/4", ("q", "q")), ("4/4", ("h",)), ("4/4", ("q", "q", "q")), ("4/4", ("h", "q")),
    ("4/4", ("q", "h")), ("4/4", ("q", "q", "q", "e")), ("4/4", ("e", "e", "q")),
)
_COMPLETE_BARS_6: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("3/4", ("q", "q")), ("3/4", ("h",)), ("3/4", ("q",)), ("2/4", ("q",)), ("2/4", ("e", "e")),
    ("2/4", ("e", "e", "e")), ("4/4", ("dh",)), ("4/4", ("dq", "e")), ("3/4", ("dq",)),
    ("6/8", ("dq",)), ("6/8", ("q", "e")),
)


def _value(token: str) -> tuple[bool, str]:
    rest = token.startswith("r") and token != "r"
    key = token[1:] if rest else token
    return rest, _TOKEN[key]


def bar_total(tokens: tuple[str, ...]) -> Fraction:
    total = Fraction(0)
    for token in tokens:
        _rest, name = _value(token)
        total += NOTE_VALUES[name]
    return total


# ── Note names and keys, worked out ──────────────────────────────────────────

def letter_at(clef: str, position: int) -> str:
    """The letter name of a note `position` steps above the bottom line of
    the clef (each line and each space is one step; negative is below)."""
    return LETTERS[(LETTERS.index(CLEF_BOTTOM_LINE[clef]) + position) % 7]


def interval_name(lower: str, upper: str, octave_up: bool = False) -> str:
    """The generic size of an interval counted in letter names, first letter
    as one: C up to E is a third. The same letter an octave up is an octave."""
    steps = (LETTERS.index(upper) - LETTERS.index(lower)) % 7
    if steps == 0:
        return "octave" if octave_up else "unison"
    return INTERVAL_NAMES[steps]


def major_key_for(count: int, kind: str) -> tuple[str, str]:
    """(letter, accidental) of the major key with `count` sharps or flats.
    Sharps: the tonic is the letter just above the last sharp, and it is
    itself sharp when that letter is among the earlier sharps. Flats: the
    tonic is the second-to-last flat (F for one flat), and it is flat when
    named among the flats."""
    if count == 0:
        return "C", ""
    if kind == "sharp":
        last = ORDER_OF_SHARPS[count - 1]
        tonic = LETTERS[(LETTERS.index(last) + 1) % 7]
        return tonic, "♯" if tonic in ORDER_OF_SHARPS[:count - 1] else ""
    if count == 1:
        return "F", ""
    tonic = ORDER_OF_FLATS[count - 2]
    return tonic, "♭" if tonic in ORDER_OF_FLATS[:count] else ""


def signature_for(letter: str, accidental: str) -> tuple[int, str]:
    """(how many, 'sharp' or 'flat') for a major key, found by trying every
    count; the inverse of `major_key_for`."""
    if (letter, accidental) == ("C", ""):
        return 0, "none"
    for kind in ("sharp", "flat"):
        for count in range(1, 8):
            if major_key_for(count, kind) == (letter, accidental):
                return count, kind
    raise ValueError("not a major key")


#: The keys the round asks about: tonics with up to five sharps or flats.
KEYS_ASKED: tuple[tuple[str, str], ...] = (
    ("C", ""), ("G", ""), ("D", ""), ("A", ""), ("E", ""),
    ("F", ""), ("B", "♭"), ("E", "♭"), ("A", "♭"), ("D", "♭"),
)


# ── Items ────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Item:
    kind: str
    key: str            # identifies the question inside its kind, parseable
    domain: str

    @property
    def source_id(self) -> str:
        return f"{self.kind}:{self.key}"


def level_for_grade(grade: Optional[str]) -> Optional[str]:
    """The level for a SAVED grade: 3-5, 6-8, or 9-12 (read from the grade
    with is_upper_school_grade, never grade_stage, which files 9-12 under
    "6-8"). None for K-2 or an unreadable grade."""
    value = (grade or "").strip()
    if value in ("3", "4", "5"):
        return "3"
    if value in ("6", "7", "8"):
        return "6"
    if is_upper_school_grade(value):
        return "9"
    return None


def domains_for(level: str) -> tuple[str, ...]:
    return LEVEL_DOMAINS[level]


def available_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The focus domains this saved grade can practise now, in order: the
    one K-8 domain for grades 3-8; for 9-12 only the high-school domains the
    grade's course teaches (music.recordable_domains, which fails closed to
    nothing when its scope cannot be read or the evidence switch is off)."""
    level = level_for_grade(grade)
    if level is None:
        return ()
    if level != "9":
        return LEVEL_DOMAINS[level]
    taught = music_record.recordable_domains(grade)
    return tuple(d for d in LEVEL_DOMAINS["9"] if d in taught)


def focus_domain(grade: Optional[str], vector: Optional[dict] = None) -> Optional[str]:
    """The first available domain the record does not show as secure, walked
    in taught order; with no record, the first. None when the grade has no
    round. The focus comes from the SAVED record, never from a request."""
    from services.diagnostic.mastery import classify_level

    band = available_domains(grade)
    for domain in band:
        if vector is None or classify_level(vector.get(domain, 0.5)) != "secure":
            return domain
    return band[0] if band else None


def _staff_positions(level: str) -> range:
    if level == "6":
        return range(-2, 11)       # the staff, and up to one ledger line each side
    return range(-4, 13)           # grades 9-12: up to two ledger lines each side


def items_for(level: str, domain: Optional[str] = None) -> list[Item]:
    """Every question the level can ask about one domain. Each is built the
    same way every time from its key."""
    out: list[Item] = []
    if level in ("3", "6"):
        d = "musical_elements"
        values = ("whole", "half", "quarter", "eighth") if level == "3" else tuple(NOTE_VALUES)
        out += [Item("note_beats", v, d) for v in values]
        out += [Item("rest_beats", v, d) for v in REST_VALUES]
        out += [Item("note_longer", f"{a}>{b}", d)
                for a in values for b in values if NOTE_VALUES[a] != NOTE_VALUES[b]]
        bars = _LEVEL3_BARS if level == "3" else _LEVEL3_BARS[:6] + _LEVEL6_BARS
        out += [Item("bar_check", f"{ts}|{' '.join(t)}", d) for ts, t in bars]
        out += [Item("bar_complete", f"{ts}|{' '.join(t)}", d)
                for ts, t in (_COMPLETE_BARS_3 if level == "3" else _COMPLETE_BARS_6)]
        out += [Item("term", t, d) for t, _g in TERMS]
        if level == "6":
            out += [Item("term_word", t, d) for t, _g in TERMS]
            out += [Item("time_top", ts, d) for ts in ("2/4", "3/4", "4/4")]
            out += [Item("time_bottom", ts, d) for ts in ("2/2", "3/4", "3/8")]
            for clef in ("treble", "bass"):
                out += [Item("staff_note", f"{clef}:{p}", d) for p in _staff_positions("6")]
            out += [Item("key_name", str(i), d) for i in range(7)]
    else:
        notation, form = "hs_notation_and_theory", "hs_musical_form"
        for clef in ("treble", "bass"):
            out += [Item("staff_note", f"{clef}:{p}", notation) for p in _staff_positions("9")]
        out += [Item("key_name", str(i), notation) for i in range(7)]
        out += [Item("interval", f"{a}>{b}", notation)
                for a in LETTERS for b in LETTERS if a != b]
        out += [Item("sig_count", f"{k}{a}", notation) for k, a in KEYS_ASKED]
        out += [Item("sig_key", f"{k}{a}", notation) for k, a in KEYS_ASKED if (k, a) != ("C", "")]
        out += [Item("bar_check", f"{ts}|{' '.join(t)}", notation) for ts, t in _LEVEL6_BARS]
        out += [Item("form_name", f, form) for f in FORM_DIAGRAMS]
        out += [Item("form_diagram", f, form) for f in FORM_DIAGRAMS]
        out += [Item("sonata_order", k, form) for k in ("first", "after_exposition", "after_development", "last")]
    if domain is not None:
        out = [i for i in out if i.domain == domain]
    return out


def _rng(seed: int, salt: str) -> random.Random:
    return random.Random(f"music-practice|{seed}|{salt}")


# ── Wording (Spanish for every English string) ───────────────────────────────

WORDING: dict[str, dict] = {
    "en": {
        "note_beats": "In 4/4 time a quarter note gets one beat. How many beats does this note get?",
        "rest_beats": "A quarter rest is one beat of quiet. How many beats of quiet does this rest last?",
        "note_longer": "Which note lasts longer?",
        "first": "The first note", "second": "The second note",
        "bar_check": "Do the notes add up to a full bar of {ts}?",
        "short": "Not enough, the bar is short", "full": "Yes, exactly a full bar", "long": "Too much, the bar is overfull",
        "bar_complete": "One note is missing at the end of this bar of {ts}. Which note fills it?",
        "term": "What does the word {term} tell the player?",
        "term_word": "Which word means “{meaning}”?",
        "time_top": "In {ts} time, how many beats are in each bar?",
        "time_bottom": "In {ts} time, which note gets one beat?",
        "staff_note": "What is the letter name of this note?",
        "key_name": "What is the letter name of the key marked on the keyboard?",
        "interval": "Count the letter names, starting with the lower one as one. From {a} up to {b}, what size is the interval?",
        "sig_count": "How many sharps or flats does the key of {key} have?",
        "sig_key": "Which major key has {count}?",
        "form_name": "What is the name of a piece built this way?",
        "form_diagram": "Which sections make a piece in {form} form?",
        "sonata_order": {
            "first": "In a sonata-form movement, which main section comes first?",
            "after_exposition": "In a sonata-form movement, which main section comes right after the exposition?",
            "after_development": "In a sonata-form movement, which main section comes right after the development?",
            "last": "In a sonata-form movement, which of the three main sections comes last?",
        },
        "beats_unit": {"one": "1 beat", "many": "{n} beats", "half": "half a beat", "one_half": "1½ beats",
                       "quarter": "a quarter of a beat"},
        "full_bar_is": "A full bar of {ts} is worth {n}.",
        "total": "The notes in this bar add up to {n}.",
        "the_missing": "The notes shown add up to {have}, and the bar needs {need}, so the missing note is worth {missing}.",
        "note_why": "{note} lasts {beats}, because a quarter note lasts one beat.",
        "rest_why": "{rest} lasts {beats}, as long as the note of the same name.",
        "longer_why": "{a} lasts {ab} and {b} lasts {bb}.",
        "term_why": "{term} means “{meaning}”.",
        "top_why": "The top number counts the beats in each bar: {ts} has {n}.",
        "bottom_why": "The bottom number names the note that gets one beat: in {ts} that is the {note}.",
        "staff_why": "With a {clef} clef, this note is {letter}.",
        "clefs": {"treble": "treble", "bass": "bass"},
        "key_why": "Counting white keys from C, this is the {nth} white key, {letter}.",
        "interval_why": "From {a} up to {b} covers {n} letter names, so it is {size}.",
        "sig_count_why": "{key} has {count}.",
        "sig_key_why": "{key} is the major key with {count}.",
        "form_name_why": "A piece with the sections {letters} is in {form} form.",
        "form_diagram_why": "A piece in {form} form has the sections {letters}.",
        "sonata_why": "The three main sections come in this order: exposition, development, recapitulation.",
        "sharps": {"one": "1 sharp", "many": "{n} sharps"}, "flats": {"one": "1 flat", "many": "{n} flats"},
        "no_accidentals": "no sharps or flats",
        "major": "{key} major",
        "interval_names": {"unison": "a unison", "second": "a second", "third": "a third", "fourth": "a fourth",
                           "fifth": "a fifth", "sixth": "a sixth", "seventh": "a seventh", "octave": "an octave"},
        "forms": {"binary": "binary", "ternary": "ternary", "rondo": "rondo", "variations": "theme and variations"},
        "sections": {"exposition": "exposition", "development": "development", "recapitulation": "recapitulation"},
        "notes": {"whole": "whole note", "dotted_half": "dotted half note", "half": "half note",
                  "dotted_quarter": "dotted quarter note", "quarter": "quarter note", "eighth": "eighth note",
                  "sixteenth": "sixteenth note"},
        "rests": {"whole": "whole rest", "half": "half rest", "quarter": "quarter rest", "eighth": "eighth rest"},
        "term_meanings": {
            "largo": "very slow and broad", "andante": "at a walking pace", "allegro": "fast and lively",
            "presto": "very fast", "piano": "soft", "forte": "loud",
            "crescendo": "gradually getting louder", "diminuendo": "gradually getting softer",
        },
        "ordinal": {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh"},
    },
    "es": {
        "note_beats": "En compás de 4/4 la negra dura un tiempo. ¿Cuántos tiempos dura esta nota?",
        "rest_beats": "El silencio de negra es un tiempo de silencio. ¿Cuántos tiempos de silencio dura este silencio?",
        "note_longer": "¿Qué nota dura más?",
        "first": "La primera nota", "second": "La segunda nota",
        "bar_check": "¿Las notas suman un compás completo de {ts}?",
        "short": "No alcanza, el compás se queda corto", "full": "Sí, justo un compás completo",
        "long": "Sobra, el compás se pasa",
        "bar_complete": "Falta una nota al final de este compás de {ts}. ¿Cuál lo completa?",
        "term": "¿Qué le dice la palabra {term} a quien toca?",
        "term_word": "¿Qué palabra significa «{meaning}»?",
        "time_top": "En compás de {ts}, ¿cuántos tiempos tiene cada compás?",
        "time_bottom": "En compás de {ts}, ¿qué nota dura un tiempo?",
        "staff_note": "¿Cómo se llama esta nota?",
        "key_name": "¿Cómo se llama la tecla marcada en el teclado?",
        "interval": "Cuenta los nombres de las letras, con la más grave como uno. De {a} hasta {b}, ¿de qué tamaño es el intervalo?",
        "sig_count": "¿Cuántos sostenidos o bemoles tiene la tonalidad de {key}?",
        "sig_key": "¿Qué tonalidad mayor tiene {count}?",
        "form_name": "¿Cómo se llama la forma de una pieza construida así?",
        "form_diagram": "¿Qué secciones forman una pieza de forma {form}?",
        "sonata_order": {
            "first": "En un movimiento en forma sonata, ¿qué sección principal va primero?",
            "after_exposition": "En un movimiento en forma sonata, ¿qué sección principal va justo después de la exposición?",
            "after_development": "En un movimiento en forma sonata, ¿qué sección principal va justo después del desarrollo?",
            "last": "En un movimiento en forma sonata, ¿cuál de las tres secciones principales va al final?",
        },
        "beats_unit": {"one": "1 tiempo", "many": "{n} tiempos", "half": "medio tiempo",
                       "one_half": "1 tiempo y medio", "quarter": "un cuarto de tiempo"},
        "full_bar_is": "Un compás completo de {ts} vale {n}.",
        "total": "Las notas de este compás suman {n}.",
        "the_missing": "Las notas que se ven suman {have}, el compás necesita {need}, así que la nota que falta vale {missing}.",
        "note_why": "{note} dura {beats}, porque la negra dura un tiempo.",
        "rest_why": "{rest} dura {beats}, igual que la nota del mismo nombre.",
        "longer_why": "{a} dura {ab} y {b} dura {bb}.",
        "term_why": "{term} significa «{meaning}».",
        "top_why": "El número de arriba cuenta los tiempos de cada compás: {ts} tiene {n}.",
        "bottom_why": "El número de abajo dice qué nota dura un tiempo: en {ts} es la {note}.",
        "staff_why": "Con {clef}, esta nota es {letter}.",
        "clefs": {"treble": "clave de sol", "bass": "clave de fa"},
        "key_why": "Contando las teclas blancas desde do, esta es la tecla blanca número {nth}, {letter}.",
        "interval_why": "De {a} hasta {b} hay {n} nombres de letras, así que es {size}.",
        "sig_count_why": "{key} tiene {count}.",
        "sig_key_why": "{key} es la tonalidad mayor con {count}.",
        "form_name_why": "Una pieza con las secciones {letters} tiene forma {form}.",
        "form_diagram_why": "Una pieza de forma {form} tiene las secciones {letters}.",
        "sonata_why": "Las tres secciones principales van en este orden: exposición, desarrollo, reexposición.",
        "sharps": {"one": "1 sostenido", "many": "{n} sostenidos"}, "flats": {"one": "1 bemol", "many": "{n} bemoles"},
        "no_accidentals": "ningún sostenido ni bemol",
        "major": "{key} mayor",
        "interval_names": {"unison": "un unísono", "second": "una segunda", "third": "una tercera",
                           "fourth": "una cuarta", "fifth": "una quinta", "sixth": "una sexta",
                           "seventh": "una séptima", "octave": "una octava"},
        "forms": {"binary": "binaria", "ternary": "ternaria", "rondo": "rondó",
                  "variations": "tema con variaciones"},
        "sections": {"exposition": "exposición", "development": "desarrollo", "recapitulation": "reexposición"},
        "notes": {"whole": "redonda", "dotted_half": "blanca con puntillo", "half": "blanca",
                  "dotted_quarter": "negra con puntillo", "quarter": "negra", "eighth": "corchea",
                  "sixteenth": "semicorchea"},
        "rests": {"whole": "silencio de redonda", "half": "silencio de blanca", "quarter": "silencio de negra",
                  "eighth": "silencio de corchea"},
        "term_meanings": {
            "largo": "muy lento y amplio", "andante": "a paso tranquilo, como caminando",
            "allegro": "rápido y alegre", "presto": "muy rápido", "piano": "suave", "forte": "fuerte",
            "crescendo": "poco a poco más fuerte", "diminuendo": "poco a poco más suave",
        },
        "ordinal": {1: "primera", 2: "segunda", 3: "tercera", 4: "cuarta", 5: "quinta", 6: "sexta", 7: "séptima"},
    },
}


def _locale(locale: str) -> str:
    return "es" if locale == "es" else "en"


def _letter_words(letter: str, accidental: str, locale: str) -> str:
    """A letter name, with do-re-mi beside it in Spanish."""
    name = f"{letter}{accidental}"
    if locale != "es":
        return name
    solfege = SOLFEGE[letter] + ({"♯": " sostenido", "♭": " bemol"}.get(accidental, ""))
    return f"{name} ({solfege})"


def _beats(value: Fraction, locale: str) -> str:
    words = WORDING[locale]["beats_unit"]
    if value == 1:
        return words["one"]
    if value == Fraction(1, 2):
        return words["half"]
    if value == Fraction(3, 2):
        return words["one_half"]
    if value == Fraction(1, 4):
        return words["quarter"]
    return words["many"].format(n=int(value))


def _quarters(value: Fraction, locale: str) -> str:
    """A length counted in quarter notes ("3½ quarter notes"). Bars are
    summed this way so a 6/8 bar is never described in "beats", whose count
    depends on how the music is felt."""
    es = locale == "es"
    if value == 1:
        return "1 negra" if es else "1 quarter note"
    if value == Fraction(1, 2):
        return "media negra" if es else "half a quarter note"
    whole, rest = divmod(value, 1)
    text = f"{int(whole)}{'½' if rest == Fraction(1, 2) else ''}"
    return f"{text} negras" if es else f"{text} quarter notes"


def _count_words(count: int, kind: str, locale: str) -> str:
    words = WORDING[locale]
    if count == 0:
        return words["no_accidentals"]
    table = words["sharps"] if kind == "sharp" else words["flats"]
    return table["one"] if count == 1 else table["many"].format(n=count)


def _key_words(letter: str, accidental: str, locale: str) -> str:
    return WORDING[locale]["major"].format(key=_letter_words(letter, accidental, locale))


def _signature_id(count: int, kind: str) -> str:
    return "none" if count == 0 else f"{kind}{count}"


def _signature_words(sig_id: str, locale: str) -> str:
    if sig_id == "none":
        return _count_words(0, "sharp", locale)
    kind = "sharp" if sig_id.startswith("sharp") else "flat"
    return _count_words(int(sig_id[len(kind):]), kind, locale)


_ACCIDENTAL_CODE = {"♯": "s", "♭": "f", "": "n"}
_ACCIDENTAL_OF = {code: sign for sign, code in _ACCIDENTAL_CODE.items()}


def _key_id(letter: str, accidental: str) -> str:
    return letter + _ACCIDENTAL_CODE[accidental]


def _key_from_id(key_id: str) -> tuple[str, str]:
    return key_id[0], _ACCIDENTAL_OF[key_id[1]]


def _article(kind: str, name: str, locale: str, capital: bool = False) -> str:
    """"a half note", "an eighth note", "una blanca", "un silencio de negra"."""
    if locale == "es":
        article = "una" if kind == "note" else "un"
    else:
        article = "an" if name[0] in "aeiou" else "a"
    phrase = f"{article} {name}"
    return phrase[0].upper() + phrase[1:] if capital else phrase


# ── Figures: what the screen draws, decided here ─────────────────────────────

def _rhythm_figure(time: Optional[str], tokens: tuple[str, ...], missing_last: bool = False) -> dict:
    items = []
    for token in tokens:
        rest, name = _value(token)
        items.append({"value": name, "rest": rest, "missing": False})
    if missing_last:
        items.append({"value": "quarter", "rest": False, "missing": True})
    return {"type": "rhythm", "time": time, "items": items}


def _parse_bar(key: str) -> tuple[str, tuple[str, ...]]:
    ts, body = key.split("|")
    return ts, tuple(body.split(" "))


# ── Choices and answers ──────────────────────────────────────────────────────

def _pick(options: list[str], answer: str, seed: int, key: str, count: int = 4) -> list[str]:
    """`count` of the options, the answer among them, in a fixed order that
    depends on the seed."""
    rng = _rng(seed, f"choices|{key}")
    others = [o for o in options if o != answer]
    rng.shuffle(others)
    chosen = others[:count - 1] + [answer]
    rng.shuffle(chosen)
    return chosen


def _staff_key(item: Item) -> tuple[str, int]:
    clef, position = item.key.split(":")
    return clef, int(position)


def answer_for(item: Item) -> str:
    """The right choice, worked out in code from the item's own key."""
    kind, key = item.kind, item.key
    if kind == "note_beats":
        return _beats_id(NOTE_VALUES[key])
    if kind == "rest_beats":
        return _beats_id(REST_VALUES[key])
    if kind == "note_longer":
        a, b = key.split(">")
        return "first" if NOTE_VALUES[a] > NOTE_VALUES[b] else "second"
    if kind == "bar_check":
        ts, tokens = _parse_bar(key)
        total = bar_total(tokens)
        return "full" if total == BAR_LENGTH[ts] else ("short" if total < BAR_LENGTH[ts] else "long")
    if kind == "bar_complete":
        ts, tokens = _parse_bar(key)
        missing = BAR_LENGTH[ts] - bar_total(tokens)
        return next(name for name, value in NOTE_VALUES.items() if value == missing)
    if kind == "term":
        return key
    if kind == "term_word":
        return key
    if kind == "time_top":
        return str(int(key.split("/")[0]))
    if kind == "time_bottom":
        return BEAT_NOTE_FOR_BOTTOM[int(key.split("/")[1])]
    if kind == "staff_note":
        clef, position = _staff_key(item)
        return letter_at(clef, position)
    if kind == "key_name":
        return LETTERS[int(key)]
    if kind == "interval":
        a, b = key.split(">")
        return interval_name(a, b)
    if kind == "sig_count":
        count, sign = signature_for(key[0], key[1:])
        return _signature_id(count, sign)
    if kind == "sig_key":
        return _key_id(key[0], key[1:])
    if kind == "form_name":
        return key
    if kind == "form_diagram":
        return key
    if kind == "sonata_order":
        position = {"first": 0, "after_exposition": 1, "after_development": 2, "last": 2}[key]
        return SONATA_ORDER[position]
    raise ValueError(kind)


def _beats_id(value: Fraction) -> str:
    return f"b{value.numerator}_{value.denominator}"


_BEAT_VALUES = [Fraction(1, 4), Fraction(1, 2), Fraction(1), Fraction(3, 2), Fraction(2), Fraction(3), Fraction(4)]


def _choice_ids(item: Item, seed: int) -> list[str]:
    kind, key = item.kind, item.key
    answer = answer_for(item)
    if kind in ("note_beats", "rest_beats"):
        ids = [_beats_id(v) for v in (Fraction(1, 2), Fraction(1), Fraction(2), Fraction(3), Fraction(4))]
        return _pick(ids, answer, seed, item.source_id)
    if kind == "note_longer":
        return ["first", "second"]
    if kind == "bar_check":
        return ["short", "full", "long"]
    if kind == "bar_complete":
        names = ["whole", "half", "quarter", "eighth"]
        if "dq" in key or "dh" in key or answer.startswith("dotted"):
            names += ["dotted_quarter", "dotted_half"]
        return _pick(names, answer, seed, item.source_id)
    if kind in ("term", "term_word"):
        return _pick([t for t, g in TERMS if g == TERM_GROUP[key]], answer, seed, item.source_id)
    if kind == "time_top":
        return _pick(["2", "3", "4", "6"], answer, seed, item.source_id)
    if kind == "time_bottom":
        return ["half", "quarter", "eighth"]
    if kind in ("staff_note", "key_name"):
        return _pick(list(LETTERS), answer, seed, item.source_id)
    if kind == "interval":
        return _pick(list(INTERVAL_NAMES[1:7]), answer, seed, item.source_id)
    if kind == "sig_count":
        pool = ["none", "sharp1", "sharp2", "sharp3", "sharp4", "flat1", "flat2", "flat3", "flat4"]
        return _pick(pool, answer, seed, item.source_id)
    if kind == "sig_key":
        pool = [_key_id(k, a) for k, a in KEYS_ASKED if (k, a) != ("C", "")]
        return _pick(pool, answer, seed, item.source_id)
    if kind in ("form_name", "form_diagram"):
        return list(FORM_DIAGRAMS)
    if kind == "sonata_order":
        return list(SONATA_ORDER)
    raise ValueError(kind)


def _choice_words(item: Item, choice: str, locale: str) -> str:
    words = WORDING[locale]
    kind = item.kind
    if kind in ("note_beats", "rest_beats"):
        n, d = choice[1:].split("_")
        return _beats(Fraction(int(n), int(d)), locale)
    if kind == "note_longer":
        return words[choice]
    if kind == "bar_check":
        return words[choice]
    if kind == "bar_complete":
        return _article("note", words["notes"][choice], locale)
    if kind == "term":
        return words["term_meanings"][choice]
    if kind == "term_word":
        return choice
    if kind == "time_top":
        return choice
    if kind == "time_bottom":
        return _article("note", words["notes"][choice], locale)
    if kind in ("staff_note", "key_name"):
        return _letter_words(choice, "", locale)
    if kind == "interval":
        return words["interval_names"][choice]
    if kind == "sig_count":
        return _signature_words(choice, locale)
    if kind == "sig_key":
        letter, accidental = _key_from_id(choice)
        return _key_words(letter, accidental, locale)
    if kind == "form_name":
        return words["forms"][choice]
    if kind == "form_diagram":
        return " ".join(FORM_DIAGRAMS[choice])
    return words["sections"][choice]


def _sentences(item: Item, locale: str) -> tuple[list[str], str, str, Optional[dict]]:
    """(lines shown, the question, why the answer is right, the figure)."""
    words = WORDING[locale]
    kind, key = item.kind, item.key
    if kind == "note_beats":
        why = words["note_why"].format(note=_article("note", words["notes"][key], locale, True),
                                       beats=_beats(NOTE_VALUES[key], locale))
        return [], words["note_beats"], why, _rhythm_figure(None, (_TOKEN_OF[key],))
    if kind == "rest_beats":
        why = words["rest_why"].format(rest=_article("rest", words["rests"][key], locale, True),
                                       beats=_beats(REST_VALUES[key], locale))
        token = "r" + _TOKEN_OF[key]
        return [], words["rest_beats"], why, _rhythm_figure(None, (token,))
    if kind == "note_longer":
        a, b = key.split(">")
        why = words["longer_why"].format(a=_article("note", words["notes"][a], locale, True),
                                         b=_article("note", words["notes"][b], locale),
                                         ab=_beats(NOTE_VALUES[a], locale), bb=_beats(NOTE_VALUES[b], locale))
        return [], words["note_longer"], why, _rhythm_figure(None, (_TOKEN_OF[a], _TOKEN_OF[b]))
    if kind == "bar_check":
        ts, tokens = _parse_bar(key)
        total = bar_total(tokens)
        why = (words["total"].format(n=_quarters(total, locale)) + " "
               + words["full_bar_is"].format(ts=ts, n=_quarters(BAR_LENGTH[ts], locale)))
        return [], words["bar_check"].format(ts=ts), why, _rhythm_figure(ts, tokens)
    if kind == "bar_complete":
        ts, tokens = _parse_bar(key)
        have, need = bar_total(tokens), BAR_LENGTH[ts]
        why = words["the_missing"].format(have=_quarters(have, locale), need=_quarters(need, locale),
                                          missing=_quarters(need - have, locale))
        return [], words["bar_complete"].format(ts=ts), why, _rhythm_figure(ts, tokens, missing_last=True)
    if kind in ("term", "term_word"):
        meaning = words["term_meanings"][key]
        why = words["term_why"].format(term=key, meaning=meaning)
        question = (words["term"].format(term=key) if kind == "term"
                    else words["term_word"].format(meaning=meaning))
        return [], question, why, None
    if kind == "time_top":
        n = int(key.split("/")[0])
        return [], words["time_top"].format(ts=key), words["top_why"].format(ts=key, n=n), None
    if kind == "time_bottom":
        bottom = int(key.split("/")[1])
        note = words["notes"][BEAT_NOTE_FOR_BOTTOM[bottom]]
        return [], words["time_bottom"].format(ts=key), words["bottom_why"].format(ts=key, note=note), None
    if kind == "staff_note":
        clef, position = _staff_key(item)
        letter = letter_at(clef, position)
        why = words["staff_why"].format(clef=words["clefs"][clef], letter=_letter_words(letter, "", locale))
        return [], words["staff_note"], why, {"type": "staff", "clef": clef, "position": position}
    if kind == "key_name":
        index = int(key)
        why = words["key_why"].format(nth=words["ordinal"][index + 1], letter=_letter_words(LETTERS[index], "", locale))
        return [], words["key_name"], why, {"type": "keyboard", "marked": index}
    if kind == "interval":
        a, b = key.split(">")
        size = words["interval_names"][interval_name(a, b)]
        steps = (LETTERS.index(b) - LETTERS.index(a)) % 7 + 1
        why = words["interval_why"].format(a=a, b=b, n=steps, size=size)
        return [], words["interval"].format(a=_letter_words(a, "", locale), b=_letter_words(b, "", locale)), why, None
    if kind == "sig_count":
        letter, accidental = key[0], key[1:]
        count, sign = signature_for(letter, accidental)
        label = _key_words(letter, accidental, locale)
        why = words["sig_count_why"].format(key=label, count=_count_words(count, sign, locale))
        return [], words["sig_count"].format(key=label), why, None
    if kind == "sig_key":
        letter, accidental = key[0], key[1:]
        count, sign = signature_for(letter, accidental)
        label = _key_words(letter, accidental, locale)
        counted = _count_words(count, sign, locale)
        return [], words["sig_key"].format(count=counted), words["sig_key_why"].format(key=label, count=counted), None
    if kind == "form_name":
        letters = list(FORM_DIAGRAMS[key])
        why = words["form_name_why"].format(letters=" ".join(letters), form=words["forms"][key])
        return [], words["form_name"], why, {"type": "sections", "letters": letters}
    if kind == "form_diagram":
        letters = " ".join(FORM_DIAGRAMS[key])
        why = words["form_diagram_why"].format(form=words["forms"][key], letters=letters)
        return [], words["form_diagram"].format(form=words["forms"][key]), why, None
    return [], words["sonata_order"][key], words["sonata_why"], None


@dataclass(frozen=True)
class Task:
    item: Item
    choices: tuple[str, ...]
    answer: str
    why: str

    def is_right(self, choice: Optional[str]) -> bool:
        return choice == self.answer

    def reveal(self) -> dict:
        return {"choice": self.answer, "why": self.why}


def _lesson_items(level: str, focus: str, seed: int) -> dict:
    """The lesson's five questions, all from the focus domain: three "Your
    turn", one "Together", one worked "Watch". Different kinds of question
    come first, and never the same question twice in a lesson."""
    pool = items_for(level, focus)
    _rng(seed, "pool").shuffle(pool)
    ordered, kinds_seen, left = [], set(), []
    for item in pool:
        if item.kind not in kinds_seen:
            kinds_seen.add(item.kind)
            ordered.append(item)
        else:
            left.append(item)
    ordered += left
    ordered = ordered[:YOUR_TURN_TASKS + 2]
    return {"your_turn": ordered[:YOUR_TURN_TASKS], "together": [ordered[YOUR_TURN_TASKS]],
            "watch": [ordered[YOUR_TURN_TASKS + 1]]}


def build_task(level: str, focus: str, seed: int, phase: str, index: int, locale: str = "en") -> Task:
    """One question, rebuilt from what a lesson id signs. ValueError for a
    phase or index the lesson does not have."""
    if level not in LEVELS or focus not in domains_for(level) or phase not in PHASES:
        raise ValueError("no such lesson")
    items = _lesson_items(level, focus, seed)[phase]
    if not 0 <= index < len(items):
        raise ValueError("no such question")
    item = items[index]
    _lines, _question, why, _figure = _sentences(item, _locale(locale))
    return Task(item=item, choices=tuple(_choice_ids(item, seed)), answer=answer_for(item), why=why)


def _payload(item: Item, seed: int, locale: str, *, with_answer: bool) -> dict:
    lines, question, why, figure = _sentences(item, locale)
    out = {
        "kind": item.kind,
        "lines": lines,
        "question": question,
        "figure": figure,
        "choices": [{"id": c, "words": _choice_words(item, c, locale)} for c in _choice_ids(item, seed)],
    }
    if with_answer:
        out["answer"] = answer_for(item)
        out["why"] = why
    return out


def build_lesson(level: str, focus: str, seed: int, locale: str = "en") -> dict:
    """What the screen is sent. Only "Watch" carries its answer and the
    reason; "Together" and "Your turn" carry the question, the picture and
    the choices and nothing that gives the answer away."""
    loc = _locale(locale)
    items = _lesson_items(level, focus, seed)
    return {
        "level": level,
        "focus": focus,
        "watch": _payload(items["watch"][0], seed, loc, with_answer=True),
        "together": [_payload(i, seed, loc, with_answer=False) for i in items["together"]],
        "your_turn": [_payload(i, seed, loc, with_answer=False) for i in items["your_turn"]],
    }
