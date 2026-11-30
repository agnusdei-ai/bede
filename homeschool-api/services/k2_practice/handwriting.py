"""Handwriting practice for K-2: letter formation, built by code
(docs/K2_PRACTICE.md §5.2).

Bede shows how a letter is made, stroke by stroke, on handwriting lines; the
child traces it, then writes it alone and compares it with the model. That is
how copywork has always been corrected, and it is the whole of the checking:
**Bede never checks, scores, marks or judges a child's handwriting.** There
is no stroke-quality check here, nothing calls a model, and the child's
writing never leaves the device (the app keeps it in the screen's memory
while the round is open and forgets it when the round closes). The only
thing the server learns is that a round was finished.

The letter shapes are the family's choice (decision 40(c), owner ruling
2026-11-29): `SessionConfig.handwriting_script`, one of SCRIPTS, default
pre-cursive. Each style is its own stroke data, drawn for this repository in
handwriting_strokes.json (written by scripts/author_handwriting_strokes.py).

Levels (spec §5.2):

    K   one letter or numeral at a time: lowercase, capitals, or 0-9
    1   three letters side by side, with the same small space between them
    2   a short word or two, with even size and even spacing

Everything is a pure function of (level, script, seed), so a lesson is never
stored. What a finished round records is the routes' business
(routers/k2_practice.py): one work-ledger row that it was done, and nothing
else.
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Optional

from services.k2_practice.phonics import LEVELS, level_for_grade  # noqa: F401  (one level vocabulary)

_DATA = json.loads((Path(__file__).with_name("handwriting_strokes.json")).read_text(encoding="utf-8"))

#: The styles a family can pick, in the order Parent Setup shows them. The
#: first is the default (owner ruling 2026-11-29). models/schemas.py's
#: HANDWRITING_SCRIPTS is asserted equal to this.
SCRIPTS: tuple[str, ...] = ("pre_cursive", "ball_and_stick", "continuous_stroke")
DEFAULT_SCRIPT = "pre_cursive"

LINES: dict[str, int] = _DATA["lines"]
MOVES: tuple[str, ...] = tuple(_DATA["moves"])
GLYPHS: dict[str, dict[str, dict]] = _DATA["scripts"]

TOGETHER_TASKS = 2
YOUR_TURN_TASKS = 3
PHASES = ("together", "your_turn")

#: The work ledger's subject area and the one entry a finished round writes.
#: This is a ledger label, like map practice's, not a diagnostic skill: no
#: mastery estimate is kept for handwriting, and no skill id is added to any
#: skill map.
LEDGER_SUBJECT_AREA = "handwriting"
LEDGER_SKILL = "letter_formation"
LEDGER_LABEL = "Letter formation"

#: Space between letters, and between words, in the data's own units (the
#: lines are 50 apart). One fixed gap is what makes the spacing even.
LETTER_GAP = 20
WORD_GAP = 50
#: Room around the ink, and the narrowest a practice area is drawn, so a thin
#: letter (an i, an l, a 1) still gets a comfortable space to write in.
PAD_X = 28
MIN_WIDTH = 130
VIEW_TOP, VIEW_HEIGHT = -18, 186

LOWER = "abcdefghijklmnopqrstuvwxyz"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGITS = "0123456789"

#: Letters taught together because they are made the same way. A lesson
#: stays inside one family, so the Watch letter shows the move the child is
#: about to practise.
FAMILIES: dict[str, str] = {
    "curve": "cadgoqes",       # back around, like a c
    "down": "litjufy",         # a straight pull down
    "branch": "rnmhbpk",       # down, then up and over
    "slant": "vwxzky",         # slanting lines
    "capital_straight": "EFHILT",
    "capital_slant": "AKMNVWXYZ",
    "capital_round": "BCDGJOPQRSU",
    "numerals": DIGITS,
}
#: Kindergarten practises single letters and numerals; grade 1 practises
#: letters in threes, so numerals are not one of its families.
LEVEL_FAMILIES: dict[str, tuple[str, ...]] = {
    "K": tuple(FAMILIES),
    "1": tuple(f for f in FAMILIES if f != "numerals"),
}

#: Grade 2's English words, authored here: everyday words with no names in them, short
#: enough to write in one go. The Watch word is always one of the three-letter
#: words, so its stroke-by-stroke description stays short enough to follow.
WORDS: tuple[str, ...] = (
    "cat", "dog", "sun", "hat", "map", "pig", "bed", "cup", "fox", "box", "jam", "net", "hop", "run",
    "frog", "fish", "ship", "milk", "nest", "jump", "duck", "tree", "kite", "cake", "rain", "moon",
    "book", "star", "wind", "leaf", "big dog", "red hat", "my cup", "hop up", "a fish", "we run",
    "The sun", "A red hat", "I can run", "We hop",
)
WATCH_WORDS: tuple[str, ...] = tuple(w for w in WORDS if len(w) == 3 and w.isalpha() and w.islower())

#: The same for a Spanish session, so a child is never asked "Escribe la
#: palabra dog". Plain everyday words, authored here, and deliberately none
#: with ñ or an accented vowel: the stroke data has the 26 unaccented letters
#: only, and a letter with no strokes cannot be shown or traced.
WORDS_ES: tuple[str, ...] = (
    "sol", "mar", "pan", "luz", "oso", "pez", "uva", "casa", "gato", "perro", "mesa", "luna",
    "flor", "pato", "rana", "taza", "dedo", "nube", "rojo", "mano", "lobo", "vaca", "sapo", "lago",
    "el sol", "mi gato", "la luna", "un pato", "una flor", "mi mano",
    "Mi casa", "El oso", "La rana", "Un pez",
)
WATCH_WORDS_ES: tuple[str, ...] = tuple(w for w in WORDS_ES if len(w) == 3 and w.isalpha() and w.islower())

#: The word lists per locale. Any other locale gets English, as every other
#: server-written line does.
LOCALE_WORDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "en": (WORDS, WATCH_WORDS),
    "es": (WORDS_ES, WATCH_WORDS_ES),
}


def words_for(locale: Optional[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(words, Watch words) for a session's locale."""
    return LOCALE_WORDS.get(locale or "en", LOCALE_WORDS["en"])


def script_for(saved: Optional[str]) -> str:
    """The saved style, or the default for anything else (clean, never reject)."""
    return saved if saved in SCRIPTS else DEFAULT_SCRIPT


def start_zone(y: float) -> str:
    """Where a stroke starts, in the words a child is taught: on a line, or
    between two of them. The spoken description is built from this."""
    if y <= 6:
        return "top"
    if y <= 25:
        return "below_top"
    if y < 44:
        return "top_gap"
    if y <= 56:
        return "middle"
    if y <= 70:
        return "below_middle"
    if y < 94:
        return "middle_gap"
    if y <= 106:
        return "base"
    return "below_base"


START_ZONES = ("top", "below_top", "top_gap", "middle", "below_middle", "middle_gap", "base", "below_base")


def _first_heading(start: list[float], first_d: str) -> list[float]:
    """The direction the pen sets off in, as a unit vector, for the arrow
    drawn at a stroke's start. Read from the first piece of path."""
    tok = first_d.split()
    sx, sy = start
    if tok[0] == "L":
        tx, ty = float(tok[1]), float(tok[2])
    else:
        tx, ty = float(tok[1]), float(tok[2])
        if math.hypot(tx - sx, ty - sy) < 0.5:
            tx, ty = float(tok[3]), float(tok[4])
    dx, dy = tx - sx, ty - sy
    n = math.hypot(dx, dy) or 1.0
    return [round(dx / n, 3), round(dy / n, 3)]


def _glyph(script: str, char: str, x: float) -> dict:
    data = GLYPHS[script][char]
    strokes = []
    for s in data["strokes"]:
        strokes.append({
            "start": s["start"],
            "d": f"M {s['start'][0]:g} {s['start'][1]:g} " + " ".join(m["d"] for m in s["moves"]),
            "heading": _first_heading(s["start"], s["moves"][0]["d"]),
            "say": {"start": start_zone(s["start"][1]), "moves": [m["go"] for m in s["moves"]]},
        })
    return {"char": char, "x": round(x, 1), "advance": data["advance"], "strokes": strokes}


def layout(script: str, text: str, letter_gap: float = LETTER_GAP) -> tuple[list[dict], float]:
    """Glyphs placed left to right with one fixed gap between letters and a
    wider one between words, and the width of the ink."""
    glyphs: list[dict] = []
    x = 0.0
    pending_space = False
    for ch in text:
        if ch == " ":
            pending_space = True
            continue
        if glyphs:
            x += WORD_GAP if pending_space else letter_gap
        glyphs.append(_glyph(script, ch, x))
        x += GLYPHS[script][ch]["advance"]
        pending_space = False
    return glyphs, x


def _prompt(level: str, text: str) -> dict:
    if level == "K":
        key = "numeral" if text in DIGITS else "capital" if text in UPPER else "letter"
        return {"key": key, "args": {"text": text}}
    if level == "1":
        return {"key": "letters", "args": {"text": ", ".join(text)}}
    return {"key": "words" if " " in text else "word", "args": {"text": text}}


def build_item(level: str, script: str, text: str, phase: Optional[str] = None,
               index: Optional[int] = None) -> dict:
    glyphs, width = layout(script, text)
    view_w = max(MIN_WIDTH, width + 2 * PAD_X)
    left = -(view_w - width) / 2
    item = {
        "text": text,
        "prompt": _prompt(level, text),
        "glyphs": glyphs,
        "view": [round(left, 1), VIEW_TOP, round(view_w, 1), VIEW_HEIGHT],
    }
    if phase is not None:
        item["phase"], item["index"] = phase, index
    return item


def _texts(level: str, seed: int, locale: Optional[str] = None) -> list[str]:
    """Six distinct things to write: the Watch item, two for Together and
    three for Your turn. Only grade 2's words depend on the locale; single
    letters and letter groups are the same in English and Spanish."""
    rng = random.Random(f"handwriting|{level}|{seed}")
    if level == "K":
        family = FAMILIES[rng.choice(LEVEL_FAMILIES["K"])]
        return rng.sample(family, 6)
    if level == "1":
        family = FAMILIES[rng.choice(LEVEL_FAMILIES["1"])]
        groups: list[str] = []
        while len(groups) < 6:
            group = "".join(rng.sample(family, 3))
            if group not in groups:
                groups.append(group)
        return groups
    words, watch_words = words_for(locale)
    watch = rng.choice(watch_words)
    rest = rng.sample([w for w in words if w != watch], 5)
    return [watch, *rest]


def build_lesson(level: str, script: str, seed: int, locale: Optional[str] = None) -> dict:
    if level not in LEVELS:
        raise ValueError(level)
    script = script_for(script)
    texts = _texts(level, seed, locale)
    return {
        "area": "handwriting",
        "level": level,
        "script": script,
        "lines": LINES,
        "watch": build_item(level, script, texts[0]),
        "together": [build_item(level, script, t, "together", i) for i, t in enumerate(texts[1:3])],
        "your_turn": [build_item(level, script, t, "your_turn", i) for i, t in enumerate(texts[3:6])],
    }


def _check_data(data: Optional[dict] = None) -> None:
    """Every glyph a level can ask for exists in every style. Checked at
    import, so a missing letter is an error at startup, not in a lesson.
    Raises rather than asserts, so `python -O` cannot skip it."""
    data = _DATA if data is None else data
    needed = set(LOWER + UPPER + DIGITS)
    for words, _watch in LOCALE_WORDS.values():
        for word in words:
            needed |= set(word.replace(" ", ""))
    for family in FAMILIES.values():
        needed |= set(family)
    if set(data["scripts"]) != set(SCRIPTS):
        raise RuntimeError(f"handwriting stroke data has styles {sorted(data['scripts'])}, expected {list(SCRIPTS)}")
    for script in SCRIPTS:
        missing = needed - set(data["scripts"][script])
        if missing:
            raise RuntimeError(f"handwriting style {script} has no strokes for {sorted(missing)}")
    for name in LEVEL_FAMILIES["K"]:
        if len(FAMILIES[name]) < 6:
            raise RuntimeError(f"handwriting family {name} has fewer than six letters")
    for locale, (words, watch_words) in LOCALE_WORDS.items():
        if len(words) < 6 or not watch_words:
            raise RuntimeError(f"handwriting words for {locale} are too few for a lesson")


_check_data()
