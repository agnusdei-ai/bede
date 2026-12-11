"""A reading map for a Shakespeare passage: where the text itself stops, runs
on, and how long its lines are, so a learner can see how a reading fits the
actual words and practice the timing.

Everything here is worked out from the passage's own lines by simple, fixed
rules, with no model, no pronouncing dictionary and no scansion:

* PAUSES come from punctuation. A comma is a short pause. A semicolon, colon
  or dash is a medium one. A full stop, question mark or exclamation mark is a
  long one. A line that ends with no mark is "run on": there is no stop at the
  line end, so the reader keeps going into the next line.
* SYLLABLES per line are APPROXIMATE, by one documented rule (see
  approx_syllables), and always labelled approximate. They are there so a
  learner can feel that lines are about the same length, not to say how a line
  must be spoken.
* LOOK-ALIKE LINE ENDS (grades 6 and up, verse only) are lines whose last
  letters match. It is a spelling check, labelled as one, so it can miss a
  rhyme that sounds alike and can pair two that only look alike.
* PROSE (the lines are wrapped, not verse) gets sentence and clause pauses
  only: no syllable counts and no line ends.
* The PACE AID is a steady count the child sets and changes. There is no
  timer, no target speed, and nothing is measured or recorded; it never says
  a reading is too slow or too fast.

compare_help() puts the map next to what a child said or typed, only to show
where they paused and where the text does. It is help, never a verdict.
"""
from __future__ import annotations

import re
from typing import Optional

SHORT, MEDIUM, LONG, RUN_ON = "short", "medium", "long", "run_on"

_TRAIL = "\"'’”)]}"
_MARKS = {",": SHORT, ";": MEDIUM, ":": MEDIUM, "—": MEDIUM, "–": MEDIUM, "--": MEDIUM,
          ".": LONG, "?": LONG, "!": LONG}
#: A breath group never runs past this many lines.
MAX_LINES_PER_BREATH = 4
PACE_START, PACE_MIN, PACE_MAX, PACE_STEP = 60, 30, 120, 10


def _has_alnum(s: str) -> bool:
    return any(ch.isalnum() for ch in s)


def mark_of(token: str) -> Optional[str]:
    """The pause length a word's trailing punctuation asks for, or None."""
    t = token.rstrip(_TRAIL)
    for m in ("--", "—", "–"):
        if t.endswith(m):
            return MEDIUM
    return _MARKS.get(t[-1:]) if t else None


def line_marks(line: str) -> list[tuple[int, str]]:
    """(word index, pause length) for each word that is followed by a mark.
    Words are counted the same way services/orators_studio.py counts them (a
    piece of the line with a letter or digit in it), and a lone dash belongs
    to the word before it."""
    out: list[tuple[int, str]] = []
    idx = -1
    for part in line.split():
        if _has_alnum(part):
            idx += 1
            m = mark_of(part)
            if m:
                out.append((idx, m))
        elif idx >= 0 and mark_of(part) == MEDIUM:
            out.append((idx, MEDIUM))
    return out


def _word_count(line: str) -> int:
    return sum(1 for part in line.split() if _has_alnum(part))


def line_end(line: str) -> str:
    """short, medium or long when the line ends in a mark, else run_on."""
    marks = line_marks(line)
    n = _word_count(line)
    if marks and marks[-1][0] == n - 1:
        return marks[-1][1]
    return RUN_ON


def approx_syllables(line: str) -> int:
    """About how many syllables, by one fixed rule. For each word: count the
    groups of vowels (a, e, i, o, u, y); take one off a silent final "e"
    (not "le" or "ee"); take one off a final "ed" that is not "ted" or "ded";
    never fewer than one. Hyphenated words are counted piece by piece. It
    can be off by one on a word, so it is only ever shown as approximate."""
    total = 0
    for raw in re.findall(r"[A-Za-z]+", line.replace("'", "").replace("’", "")):
        w = raw.lower()
        n = len(re.findall(r"[aeiouy]+", w))
        if w.endswith("e") and not w.endswith(("le", "ee")) and n > 1:
            n -= 1
        if w.endswith("ed") and not w.endswith(("ted", "ded")) and n > 1:
            n -= 1
        total += max(n, 1)
    return total


def looks_like_prose(lines: list[str]) -> bool:
    """Prose is printed in wrapped lines that often begin in lower case; verse
    lines begin with a capital."""
    if not lines:
        return False
    return sum(1 for l in lines if l[:1].islower()) / len(lines) >= 0.3


_SKIP_ENDS = ("ing", "ed", "es", "ly", "ness", "ion", "ions")


def _end_key(line: str) -> Optional[str]:
    words = re.findall(r"[A-Za-z]+", line)
    if not words:
        return None
    w = words[-1].lower()
    if len(w) < 2 or any(w.endswith(s) and len(w) > len(s) for s in _SKIP_ENDS):
        return None
    return w[-3:] if len(w) > 3 else w[-2:]


def look_alike_ends(lines: list[str]) -> list[Optional[str]]:
    keys = [_end_key(l) for l in lines]
    letters: dict[str, str] = {}
    out: list[Optional[str]] = []
    for k in keys:
        if k is None or keys.count(k) < 2:
            out.append(None)
            continue
        if k not in letters:
            letters[k] = chr(65 + len(letters)) if len(letters) < 26 else "Z"
        out.append(letters[k])
    return out


def _band(grade: str) -> str:
    if grade in ("K", "1", "2"):
        return "stops"
    if grade in ("3", "4", "5"):
        return "count"
    return "names"


_NOTES = {
    "stops": {
        "en": "Breathe at the stops. A comma is a tiny stop. A full stop is a long one.",
        "es": "Respira en las paradas. Una coma es una paradita. Un punto es una parada larga.",
    },
    "count": {
        "en": ("Breathe at the stops. A line with no mark at the end runs on: keep going into the next "
               "line. The syllable counts are approximate, so a line may be off by one. Lines are often "
               "about the same length."),
        "es": ("Respira en las paradas. Una línea sin marca al final sigue de corrido: continúa en la "
               "siguiente línea. Los números de sílabas son aproximados, así que una línea puede variar "
               "en una. Las líneas suelen tener un largo parecido."),
    },
    "names": {
        "en": ("Short, medium and long stops come from the punctuation. A run-on line has no mark at its "
               "end, so the sentence carries on. Syllable counts are approximate. Lines marked with the "
               "same letter end with matching letters; that's a spelling check, so it can miss a rhyme "
               "that sounds alike."),
        "es": ("Las paradas cortas, medias y largas vienen de la puntuación. Una línea de corrido no tiene "
               "marca al final, así que la oración sigue. Las sílabas son aproximadas. Las líneas con la "
               "misma letra terminan con letras parecidas; es una revisión de ortografía, así que puede "
               "pasar por alto una rima que suena igual."),
    },
}
_PROSE_NOTE = {
    "en": "This is prose, so there are no verse lines to count. Breathe at the commas and stops.",
    "es": "Esto es prosa, así que no hay versos que contar. Respira en las comas y en las paradas.",
}
_PACE_NOTE = {
    "en": ("Set a steady count that feels comfortable, and change it whenever you like. "
           "There's no right speed. Breathe at the end of each group."),
    "es": ("Elige un conteo constante que te resulte cómodo y cámbialo cuando quieras. "
           "No hay una velocidad correcta. Respira al final de cada grupo."),
}


def _loc(table: dict, locale: str) -> str:
    return table["es" if locale == "es" else "en"]


def _groups(ends: list[str]) -> list[list[int]]:
    """Breath groups as [first line, last line]: a group closes after a long
    stop, after a medium stop once it has two lines, or at the size limit."""
    out, start = [], 0
    for i, e in enumerate(ends):
        size = i - start + 1
        if e == LONG or (e == MEDIUM and size >= 2) or size >= MAX_LINES_PER_BREATH or i == len(ends) - 1:
            out.append([start, i])
            start = i + 1
    return out


def _segments(lines: list[str]) -> list[dict]:
    """Prose as pieces ending at a stop, for display."""
    pieces, cur = [], []
    for line in lines:
        for part in line.split():
            cur.append(part)
            m = mark_of(part) if _has_alnum(part) else None
            if m:
                pieces.append({"text": " ".join(cur), "end": m})
                cur = []
    if cur:
        pieces.append({"text": " ".join(cur), "end": RUN_ON})
    return pieces


def build(lines: list[str], prose: bool, grade: str, locale: str = "en") -> dict:
    """The reading map for one turn's lines. `prose` is decided from the whole
    passage (looks_like_prose), not from one turn."""
    band = _band(grade)
    ends = [line_end(l) for l in lines]
    like = look_alike_ends(lines) if (band == "names" and not prose) else [None] * len(lines)
    rows = []
    for i, l in enumerate(lines):
        row = {"text": l, "end": ends[i],
               "pauses": [{"after_word": w, "length": m} for w, m in line_marks(l)]}
        if band != "stops" and not prose:
            row["syllables_approx"] = approx_syllables(l)
        if like[i]:
            row["ends_like"] = like[i]
        rows.append(row)
    out = {
        "kind": "prose" if prose else "verse",
        "depth": band,
        "lines": rows,
        "note": _loc(_PROSE_NOTE, locale) if prose else _loc(_NOTES[band], locale),
        "pace": {"breath_groups": _groups(ends), "set_by": "child", "unit": "taps_per_minute",
                 "start": PACE_START, "min": PACE_MIN, "max": PACE_MAX, "step": PACE_STEP,
                 "note": _loc(_PACE_NOTE, locale)},
    }
    if prose:
        out["segments"] = _segments(lines)
    return out


def compare_help(reading: list[str], flat_index: dict[tuple[int, int], int],
                 said_texts: list[str], aligned: dict[int, int]) -> dict:
    """Where the text pauses and where the attempt did, side by side.

    `reading` is the lines the attempt was matched against, `flat_index` maps
    (line, word) to the position among the compared words, `said_texts` is the
    attempt's words as written, and `aligned` maps a compared position to the
    attempt's word it was matched with. The attempt only shows a pause where
    its own text has punctuation (typed text may; a spoken transcript often
    has little), so when it has none at all, `yours` is left out and nothing
    is implied. No count and no total is returned."""
    has_marks = any(mark_of(t) for t in said_texts)
    points = []
    for li, line in enumerate(reading):
        n = _word_count(line)
        for w, length in line_marks(line):
            pt = {"line": li, "after_word": w, "text": length}
            if has_marks:
                pos = flat_index.get((li, w))
                s = aligned.get(pos) if pos is not None else None
                if s is not None:
                    pt["yours"] = mark_of(said_texts[s]) or "none"
            points.append(pt)
        if n and line_end(line) == RUN_ON:
            pt = {"line": li, "after_word": n - 1, "text": RUN_ON}
            if has_marks:
                pos = flat_index.get((li, n - 1))
                s = aligned.get(pos) if pos is not None else None
                if s is not None:
                    pt["yours"] = mark_of(said_texts[s]) or "none"
            points.append(pt)
    return {"attempt_has_marks": has_marks, "points": points}
