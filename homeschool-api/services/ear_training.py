"""Ear Training: a short listening round built on tones the app makes itself
(owner direction 2026-12-11).

The shape is Music Practice's: Watch one worked question, try one Together,
then three in "Your turn", every question from a fixed builder, every answer
worked out here in code, closed choices only, no model call, nothing kept
about the child's answers. What differs is what the child hears. This module
sends the screen a short list of NOTES (a name such as "E4", a length in
milliseconds, a gap); the screen's tone engine
(homeschool-tutor/src/utils/toneEngine.ts) turns them into pure tones in the
browser. No audio file, no network, no voice, and never the microphone.

A listening question is not a talent test, and nothing here scores one
(`music.py`'s standing refusal: taste, talent, response, enjoyment). So:

  * Ear Training writes NO music-knowledge estimate. A right or wrong ear
    answer is never recorded anywhere, in any form, and the lesson says
    nothing about how well anyone hears. A hint or a replay costs nothing.
  * The only record is one work-ledger row, "completed a listening round",
    written once when the child has been through all three "Your turn"
    questions, however each one went (routers/ear_training.py).
  * Every question can be written down instead. If a device makes no sound,
    is muted, or the child would rather read it, the same concept is asked of
    a drawing (two notes on a staff, two note shapes), with the same choices.

Grades 3-12: three levels, read from the saved grade like Music Practice. K-2
is not offered in this first version: its practice rounds sit on the K-2
practice framework (the per-child practice setting and its area registry),
which this round deliberately does not take on.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from typing import Optional

from services import music_practice

LEVELS = music_practice.LEVELS            # "3" (grades 3-5), "6" (6-8), "9" (9-12)
PHASES = music_practice.PHASES
YOUR_TURN_TASKS = music_practice.YOUR_TURN_TASKS
LEDGER_SUBJECT_AREA = "ear_training"
LEDGER_SKILL = "listening_round"
LEDGER_LABEL = "Listening round"
LEDGER_LABELS = {"en": "Listening round", "es": "Ronda de escucha"}

level_for_grade = music_practice.level_for_grade

# ── The tone plan ────────────────────────────────────────────────────────────
#
# Only the white keys from middle C up, as note names: "C4" through "G5", which
# a small tablet speaker plays clearly (about 262 to 784 Hz). A note is its
# distance in letter steps above C4 (`d`): C4 is 0, D4 1, ... B4 6, C5 7.

LETTERS = ("C", "D", "E", "F", "G", "A", "B")
SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SOLFEGE = music_practice.SOLFEGE
#: The treble staff's bottom line is E4, which is d = 2.
STAFF_BOTTOM_D = 2

POOL_TOP = {"3": 7, "6": 11, "9": 11}     # the highest d a level uses (C5, G5, G5)
ECHO_TOP = 6                                # echo patterns stay inside C4-B4: one octave, so no letter repeats
PITCH_MS, PITCH_GAP_MS = 600, 350
MELODY_MS, MELODY_GAP_MS = 450, 100
LONG_SHORT_MS = (225, 450, 900)             # an eighth, a quarter, a half at one quarter = 450 ms
LONG_SHORT_GAP_MS = 400
LONG_SHORT_VALUE = {225: "eighth", 450: "quarter", 900: "half"}

#: Most steps the engine may be asked to play in one question (matches the
#: engine's own MAX_SEQUENCE_STEPS, which is larger).
MAX_TONES = 4

INTERVAL_STEPS = {"second": 1, "third": 2, "fourth": 3, "fifth": 4, "octave": 7}
INTERVALS_BY_LEVEL = {
    "6": ("second", "third", "fifth", "octave"),
    "9": ("second", "third", "fourth", "fifth", "octave"),
}

KINDS_BY_LEVEL: dict[str, tuple[str, ...]] = {
    "3": ("higher_lower", "same_different", "long_short", "contour", "step_leap", "echo"),
    "6": ("higher_lower", "long_short", "contour", "step_leap", "interval", "echo"),
    "9": ("higher_lower", "long_short", "contour", "step_leap", "interval", "echo"),
}


def note_name(d: int) -> str:
    return f"{LETTERS[d % 7]}{4 + d // 7}"


def note_semitones(d: int) -> int:
    """Semitones above C4: only used to prove, in tests, that a higher d is a
    higher pitch."""
    return 12 * (d // 7) + SEMITONE[LETTERS[d % 7]]


def staff_position(d: int) -> int:
    """Steps above the treble staff's bottom line (E4 is 0; C4 is -2)."""
    return d - STAFF_BOTTOM_D


def _rng(seed: int, salt: str) -> random.Random:
    digest = hashlib.sha256(f"ear-training|{seed}|{salt}".encode()).hexdigest()
    return random.Random(digest)


@dataclass(frozen=True)
class Item:
    kind: str
    notes: tuple[int, ...]            # d for each tone, in order
    ms: tuple[int, ...]               # each tone's length
    gap_ms: int
    answer: str
    choices: tuple[str, ...]          # ids, in the order shown
    meta: tuple = ()                  # facts the explanation reads (never sent as such)

    @property
    def tones(self) -> list[dict]:
        return [
            {"note": note_name(d), "ms": ms, "gap_ms": self.gap_ms if i < len(self.notes) - 1 else 0}
            for i, (d, ms) in enumerate(zip(self.notes, self.ms, strict=True))
        ]


# ── Builders: each returns one Item for (level, rng) ─────────────────────────

def _two(rng: random.Random, level: str, min_gap: int) -> tuple[int, int]:
    top = POOL_TOP[level]
    while True:
        a, b = rng.randint(0, top), rng.randint(0, top)
        if abs(a - b) >= min_gap:
            return a, b


def _higher_lower(level: str, rng: random.Random) -> Item:
    a, b = _two(rng, level, 3 if level == "3" else 2)
    return Item("higher_lower", (a, b), (PITCH_MS, PITCH_MS), PITCH_GAP_MS,
                "first" if a > b else "second", ("first", "second"), (a, b))


def _same_different(level: str, rng: random.Random) -> Item:
    if rng.random() < 0.5:
        a = rng.randint(0, POOL_TOP[level])
        return Item("same_different", (a, a), (PITCH_MS, PITCH_MS), PITCH_GAP_MS, "same", ("same", "different"), (a, a))
    a, b = _two(rng, level, 3)
    return Item("same_different", (a, b), (PITCH_MS, PITCH_MS), PITCH_GAP_MS, "different", ("same", "different"), (a, b))


def _long_short(level: str, rng: random.Random) -> Item:
    d = rng.randint(0, POOL_TOP[level])
    first, second = rng.sample(LONG_SHORT_MS, 2)
    return Item("long_short", (d, d), (first, second), LONG_SHORT_GAP_MS,
                "first" if first > second else "second", ("first", "second"), (d, first, second))


def _step_leap(level: str, rng: random.Random) -> Item:
    top = POOL_TOP[level]
    if rng.random() < 0.5:
        a = rng.randint(0, top)
        b = a + 1 if a < top and (a == 0 or rng.random() < 0.5) else a - 1
        return Item("step_leap", (a, b), (PITCH_MS, PITCH_MS), PITCH_GAP_MS, "step", ("step", "leap"), (a, b))
    while True:
        a = rng.randint(0, top)
        jump = rng.randint(3, 5) * rng.choice((-1, 1))
        if 0 <= a + jump <= top:
            return Item("step_leap", (a, a + jump), (PITCH_MS, PITCH_MS), PITCH_GAP_MS, "leap", ("step", "leap"), (a, a + jump))


def _contour(level: str, rng: random.Random) -> Item:
    top = POOL_TOP[level]
    if level == "3":
        shapes, count = ("up", "down", "same"), 3
    else:
        shapes, count = ("up", "down", "same", "bump"), 4
    shape = rng.choice(shapes)
    while True:
        if shape == "same":
            start = rng.randint(1, top - 1)
            notes = [start] * count
        elif shape in ("up", "down"):
            start = rng.randint(0, top - 2 * (count - 1))
            notes = [start]
            for _ in range(count - 1):
                notes.append(notes[-1] + rng.randint(1, 2))
            if shape == "down":
                notes.reverse()
        else:                                  # bump: rise, rise, fall (four tones)
            start = rng.randint(0, top - 5)
            n1 = start + rng.randint(1, 2)
            n2 = n1 + rng.randint(1, 2)
            n3 = n2 - rng.randint(2, 3)
            notes = [start, n1, n2, n3]
        if all(0 <= n <= top for n in notes):
            return Item("contour", tuple(notes), (MELODY_MS,) * count, MELODY_GAP_MS, shape, shapes, tuple(notes))


def _interval(level: str, rng: random.Random) -> Item:
    names = INTERVALS_BY_LEVEL[level]
    name = rng.choice(names)
    steps = INTERVAL_STEPS[name]
    low = rng.randint(0, POOL_TOP[level] - steps)
    return Item("interval", (low, low + steps), (PITCH_MS + 50, PITCH_MS + 50), PITCH_GAP_MS, name, names, (low, low + steps))


def _echo(level: str, rng: random.Random) -> Item:
    top = 4 if level == "3" else ECHO_TOP
    while True:
        base = tuple(rng.randint(0, top) for _ in range(3))
        if base[0] != base[1] or base[1] != base[2]:
            break
    options = {base}
    attempts = 0
    while len(options) < 3 and attempts < 200:
        attempts += 1
        changed = list(base)
        slot = rng.choice((0, 1, 2))
        changed[slot] = max(0, min(top, changed[slot] + rng.choice((-2, -1, 1, 2))))
        options.add(tuple(changed))
    for v in range(top + 1):                  # a guaranteed fill, so three choices always exist
        if len(options) >= 3:
            break
        options.add((v, base[1], base[2]))
    ordered = sorted(options)
    rng.shuffle(ordered)
    ids = tuple("-".join(note_name(d) for d in pattern) for pattern in ordered)
    answer = "-".join(note_name(d) for d in base)
    return Item("echo", base, (MELODY_MS,) * 3, MELODY_GAP_MS, answer, ids, base)


_BUILDERS = {
    "higher_lower": _higher_lower, "same_different": _same_different, "long_short": _long_short,
    "step_leap": _step_leap, "contour": _contour, "interval": _interval, "echo": _echo,
}


def items_for(level: str, seed: int) -> dict[str, list[Item]]:
    """The lesson's five questions: three "Your turn", one "Together", one
    "Watch". Kinds are different from one another first, then repeat, so a
    lesson is never five of the same question."""
    kinds = list(KINDS_BY_LEVEL[level])
    _rng(seed, "kinds").shuffle(kinds)
    chosen: list[str] = []
    while len(chosen) < YOUR_TURN_TASKS + 2:
        chosen.extend(kinds)
    chosen = chosen[:YOUR_TURN_TASKS + 2]
    built = [_BUILDERS[kind](level, _rng(seed, f"q{i}")) for i, kind in enumerate(chosen)]
    return {"your_turn": built[:YOUR_TURN_TASKS], "together": [built[YOUR_TURN_TASKS]],
            "watch": [built[YOUR_TURN_TASKS + 1]]}


# ── Wording (Spanish for every English string) ───────────────────────────────

WORDING = {
    "en": {
        "lines": {
            "two": "You will hear two sounds, one after the other. Press Play as many times as you like.",
            "melody": "You will hear a short tune. Press Play as many times as you like.",
        },
        "question": {
            "higher_lower": "Which sound was higher, the first or the second?",
            "long_short": "Which sound lasted longer, the first or the second?",
            "same_different": "Were the two sounds the same, or different?",
            "step_leap": "Did the tune move to the very next note (a step), or skip over some notes (a leap)?",
            "contour": "Which way did the tune go?",
            "interval": "How far apart were the two sounds?",
            "echo": "Which pattern did you hear?",
        },
        "written": {
            "higher_lower": "Look at the two notes. Which one is higher, the first or the second?",
            "long_short": "Look at the two notes. Which one lasts longer, the first or the second?",
            "same_different": "Look at the two notes. Are they the same, or different?",
            "step_leap": "Look at the two notes. Does the tune step to the very next note, or leap over some?",
            "contour": "Look at the notes. Which way does the tune go?",
            "interval": "Look at the two notes. How far apart are they?",
            "echo": "Here is a pattern written on the staff. Which pattern is it?",
        },
        "words": {
            "first": "The first one", "second": "The second one",
            "same": "The same", "different": "Different",
            "step": "A step", "leap": "A leap",
            "up": "Up", "down": "Down", "bump": "Up, then down",
            "second_i": "A second", "third": "A third", "fourth": "A fourth", "fifth": "A fifth", "octave": "An octave",
        },
        "same_contour": "Stayed the same",
        "value": {"eighth": "an eighth note", "quarter": "a quarter note", "half": "a half note"},
        "why": {
            "higher_lower": "The {which} sound was higher. The first was {a} and the second was {b}, and a higher note is higher on the staff.",
            "long_short": "The {which} sound lasted longer. The first was {a} and the second was {b}, both on {n}.",
            "same_different_same": "The two sounds were the same note, {a}.",
            "same_different_different": "The two sounds were different: {a}, then {b}.",
            "step_leap_step": "That was a step: {a} to {b} are next-door notes.",
            "step_leap_leap": "That was a leap: {a} to {b} skips some notes in between.",
            "contour": "The tune went {shape}: {notes}.",
            "interval": "That was {size}: {a} to {b}, counting {a} as one.",
            "echo": "The pattern was {notes}.",
        },
        "shape": {"up": "up", "down": "down", "same": "nowhere (the same note again)", "bump": "up and then down"},
        "size": {"second": "a second", "third": "a third", "fourth": "a fourth", "fifth": "a fifth", "octave": "an octave"},
        "ordinal": {"first": "first", "second": "second"},
    },
    "es": {
        "lines": {
            "two": "Vas a oír dos sonidos, uno después del otro. Toca Escuchar las veces que quieras.",
            "melody": "Vas a oír una melodía corta. Toca Escuchar las veces que quieras.",
        },
        "question": {
            "higher_lower": "¿Qué sonido fue más agudo, el primero o el segundo?",
            "long_short": "¿Qué sonido duró más, el primero o el segundo?",
            "same_different": "¿Los dos sonidos eran iguales o distintos?",
            "step_leap": "¿La melodía pasó a la nota de al lado (un paso) o se saltó algunas notas (un salto)?",
            "contour": "¿Hacia dónde fue la melodía?",
            "interval": "¿Qué tan separados estaban los dos sonidos?",
            "echo": "¿Qué patrón oíste?",
        },
        "written": {
            "higher_lower": "Mira las dos notas. ¿Cuál es más aguda, la primera o la segunda?",
            "long_short": "Mira las dos notas. ¿Cuál dura más, la primera o la segunda?",
            "same_different": "Mira las dos notas. ¿Son iguales o distintas?",
            "step_leap": "Mira las dos notas. ¿La melodía pasa a la nota de al lado o salta algunas?",
            "contour": "Mira las notas. ¿Hacia dónde va la melodía?",
            "interval": "Mira las dos notas. ¿Qué tan separadas están?",
            "echo": "Aquí hay un patrón escrito en el pentagrama. ¿Cuál es?",
        },
        "words": {
            "first": "El primero", "second": "El segundo",
            "same": "Iguales", "different": "Distintos",
            "step": "Un paso", "leap": "Un salto",
            "up": "Hacia arriba", "down": "Hacia abajo", "bump": "Arriba y luego abajo",
            "second_i": "Una segunda", "third": "Una tercera", "fourth": "Una cuarta", "fifth": "Una quinta", "octave": "Una octava",
        },
        "same_contour": "Se quedó igual",
        "value": {"eighth": "una corchea", "quarter": "una negra", "half": "una blanca"},
        "why": {
            "higher_lower": "El sonido {which} fue más agudo. El primero fue {a} y el segundo fue {b}, y una nota más aguda está más arriba en el pentagrama.",
            "long_short": "El sonido {which} duró más. El primero fue {a} y el segundo fue {b}, los dos en {n}.",
            "same_different_same": "Los dos sonidos eran la misma nota, {a}.",
            "same_different_different": "Los dos sonidos eran distintos: {a} y luego {b}.",
            "step_leap_step": "Fue un paso: {a} y {b} son notas vecinas.",
            "step_leap_leap": "Fue un salto: de {a} a {b} se saltan algunas notas.",
            "contour": "La melodía fue {shape}: {notes}.",
            "interval": "Fue {size}: de {a} a {b}, contando {a} como uno.",
            "echo": "El patrón fue {notes}.",
        },
        "shape": {"up": "hacia arriba", "down": "hacia abajo", "same": "a ningún lado (la misma nota otra vez)", "bump": "hacia arriba y luego hacia abajo"},
        "size": {"second": "una segunda", "third": "una tercera", "fourth": "una cuarta", "fifth": "una quinta", "octave": "una octava"},
        "ordinal": {"first": "primero", "second": "segundo"},
    },
}


def _locale(locale: str) -> str:
    return "es" if locale == "es" else "en"


def _letter(d: int, locale: str) -> str:
    letter = LETTERS[d % 7]
    return letter if locale != "es" else f"{letter} ({SOLFEGE[letter]})"


def _notes_words(notes: tuple[int, ...], locale: str) -> str:
    if locale == "es":
        return " – ".join(SOLFEGE[LETTERS[d % 7]] for d in notes)
    return " – ".join(LETTERS[d % 7] for d in notes)


def _kind_group(kind: str) -> str:
    return "melody" if kind in ("contour", "echo") else "two"


def choice_words(item: Item, choice: str, locale: str) -> str:
    words = WORDING[_locale(locale)]
    if item.kind == "echo":
        return _notes_words(tuple(LETTERS.index(part[0]) for part in choice.split("-")), _locale(locale))
    if item.kind == "contour" and choice == "same":
        return words["same_contour"]
    if choice == "second" and item.kind == "interval":
        return words["words"]["second_i"]
    return words["words"][choice]


def why_words(item: Item, locale: str) -> str:
    loc = _locale(locale)
    w = WORDING[loc]
    why = w["why"]
    k, m = item.kind, item.meta
    if k == "higher_lower":
        return why[k].format(which=w["ordinal"][item.answer], a=_letter(m[0], loc), b=_letter(m[1], loc))
    if k == "long_short":
        return why[k].format(which=w["ordinal"][item.answer], a=w["value"][LONG_SHORT_VALUE[m[1]]],
                             b=w["value"][LONG_SHORT_VALUE[m[2]]], n=_letter(m[0], loc))
    if k == "same_different":
        return why[f"{k}_{item.answer}"].format(a=_letter(m[0], loc), b=_letter(m[1], loc))
    if k == "step_leap":
        return why[f"{k}_{item.answer}"].format(a=_letter(m[0], loc), b=_letter(m[1], loc))
    if k == "contour":
        return why[k].format(shape=w["shape"][item.answer], notes=_notes_words(m, loc))
    if k == "interval":
        return why[k].format(size=w["size"][item.answer], a=_letter(m[0], loc), b=_letter(m[1], loc))
    return why[k].format(notes=_notes_words(m, loc))


def written_figure(item: Item) -> dict:
    """The same question as a drawing: note positions on a treble staff (a
    position is steps above the bottom line), or the note shapes of a rhythm
    when the question is about length. Geometry only, never a name."""
    if item.kind == "long_short":
        return {"type": "rhythm", "time": None, "items": [
            {"value": LONG_SHORT_VALUE[ms], "rest": False, "missing": False} for ms in item.ms]}
    return {"type": "notes", "clef": "treble", "positions": [staff_position(d) for d in item.notes]}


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


def build_task(level: str, seed: int, phase: str, index: int, locale: str = "en") -> Task:
    """One question, rebuilt from what a lesson id signs. ValueError for a
    phase or index the lesson does not have."""
    if level not in LEVELS or phase not in PHASES:
        raise ValueError("no such lesson")
    items = items_for(level, seed)[phase]
    if not 0 <= index < len(items):
        raise ValueError("no such question")
    item = items[index]
    return Task(item=item, choices=item.choices, answer=item.answer, why=why_words(item, locale))


def _payload(item: Item, locale: str, *, with_answer: bool) -> dict:
    w = WORDING[_locale(locale)]
    out = {
        "kind": item.kind,
        "lines": [w["lines"][_kind_group(item.kind)]],
        "question": w["question"][item.kind],
        "tones": item.tones,
        "written": {"question": w["written"][item.kind], "figure": written_figure(item)},
        "choices": [{"id": c, "words": choice_words(item, c, locale)} for c in item.choices],
    }
    if with_answer:
        out["answer"] = item.answer
        out["why"] = why_words(item, locale)
    return out


def build_lesson(level: str, seed: int, locale: str = "en") -> dict:
    """What the screen is sent. Only "Watch" names its answer and the reason;
    the tones and the written drawing are the question itself."""
    loc = _locale(locale)
    items = items_for(level, seed)
    return {
        "level": level,
        "watch": _payload(items["watch"][0], loc, with_answer=True),
        "together": [_payload(i, loc, with_answer=False) for i in items["together"]],
        "your_turn": [_payload(i, loc, with_answer=False) for i in items["your_turn"]],
    }
