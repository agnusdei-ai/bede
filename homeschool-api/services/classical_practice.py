"""
Latin and Greek practice rounds: Watch, Together, Your turn, K-12.

Every question is built from the VERBATIM catalogs and nothing else
(services/latin_catalog.py, services/greek_catalog.py). No model writes a
word, a meaning, a choice or an answer, and nothing here composes Latin or
Greek: a term, a vocabulary word, a letter or an anchor line is copied out
of the catalog exactly as stored, and the right answer is the catalog's own
meaning, name or transliteration for it. The wrong choices are other
entries' meanings from the same stage, so a choice is never invented either.

What a round asks, by band (the catalog's own stage methods):

    K-2   Greek: a letter's name (and, in English, its sound), from the
          letters taught up to this week (greek_catalog.letters_for_week).
          Latin: which meaning goes with a word the child has heard.
    3-5   Latin: word and term meanings. Greek: meanings and writing a word
          in our letters (transliteration).
    6-12  As 3-5, plus (English sessions) which English matches a line of
          the Vulgate or the Greek New Testament from the catalog.

A K-2 Greek round asks only about letters, because the alphabet is the
whole K-2 Greek curriculum and a Greek word is never put in front of a
child that age to read. Spanish sessions get meanings in Spanish
(SPANISH_GLOSSES, the catalog's English glosses in Spanish, never a Latin
or Greek word) and no line items, since no Spanish Bible text is in the
catalog to compare against; a letter's sound is English-only.

**Speech.** Each question carries `say_args`: what Bede's voice may say.
They never contain Greek script (`has_greek`), because the voice never
speaks Greek; the Greek is shown on screen, with its transliteration where
reading the letters is not the question. Latin is said as written.

Nothing about a lesson is stored. A lesson is a pure function of (language,
band, locale, salt, seed, day), so the server rebuilds it to check an answer.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from models.schemas import GradeStage
from services import greek_catalog, latin_catalog
from services.diagnostic.classical_languages import band_for_grade, is_recordable

LANGUAGES = ("latin", "greek")

#: The catalog stage each band reads. 9-12 has no catalog block of its own
#: and reads the 6-8 one, the most advanced verbatim text there is.
BAND_STAGE: dict[str, GradeStage] = {
    "K-2": GradeStage.foundations,
    "3-5": GradeStage.core_mastery,
    "6-8": GradeStage.independent,
    "9-12": GradeStage.independent,
}

TOGETHER_TASKS = 2
YOUR_TURN_TASKS = 3
CHOICES = 3

_GREEK = re.compile(r"[Ͱ-Ͽἀ-῿]")


def has_greek(text: str) -> bool:
    return bool(_GREEK.search(text or ""))


#: The catalogs' English glosses in Spanish, keyed by the catalog's own word
#: as stored. Only meanings, never a Latin or Greek word; a test fails when a
#: catalog word has no entry here, so a new word cannot reach a Spanish round
#: with an English meaning.
SPANISH_GLOSSES: dict[str, dict[str, str]] = {
    "latin": {
        "Fides": "fe", "Spes": "esperanza", "Caritas": "amor, caridad", "Sapientia": "sabiduría",
        "Veritas": "verdad", "Ora et Labora": "ora y trabaja",
        "Deus": "Dios", "Amen": "en verdad, así sea", "Lux": "luz", "Pax": "paz", "Aqua": "agua",
        "Terra": "tierra", "Verbum": "palabra", "Gratia": "gracia, gracias", "Gloria": "gloria",
        "Vita": "vida", "Via": "camino", "Caelum": "cielo", "Credo": "creo",
        "Misericordia": "misericordia", "Justitia": "justicia", "Humilitas": "humildad",
        "Testamentum": "alianza, testamento", "Evangelium": "evangelio, buena noticia",
    },
    "greek": {
        "πίστις": "fe", "ἐλπίς": "esperanza", "ἀγάπη": "amor", "σοφία": "sabiduría",
        "ἀλήθεια": "verdad", "λόγος": "palabra, razón",
        "Ἀμήν": "en verdad, así sea", "Θεός": "Dios", "Χριστός": "ungido, Cristo", "φῶς": "luz",
        "εἰρήνη": "paz", "χάρις": "gracia", "ζωή": "vida", "ὁδός": "camino", "δόξα": "gloria",
        "εὐαγγέλιον": "buena noticia, evangelio", "ἐκκλησία": "asamblea, iglesia",
        "κοινωνία": "comunión, compartir", "μετάνοια": "cambio de mente, arrepentimiento",
        "μαρτυρία": "testimonio", "βασιλεία": "reino",
    },
}


@dataclass(frozen=True)
class Entry:
    """One catalog item a question can be built from."""
    kind: str          # "letter", "term", "word", "line"
    shown: str         # what is displayed, exactly as the catalog stores it
    translit: str      # Greek's transliteration ("" for Latin and letters)
    meaning: str       # the right answer in the session's language
    name: str = ""     # a letter's name
    sound: str = ""    # a letter's sound (English)
    ref: str = ""      # a line's reference


@dataclass
class Task:
    kind: str          # "letter_name", "letter_sound", "meaning", "transliteration", "line"
    domain: str        # the engine domain a right "Your turn" answer records
    shown: str
    translit: str
    ref: str
    answer: str
    choices: list[str]
    prompt_key: str
    say_args: dict = field(default_factory=dict)

    def is_right(self, choice: str) -> bool:
        return choice == self.answer

    def reveal(self) -> dict:
        return {"choice": self.answer}

    def payload(self, *, with_answer: bool) -> dict:
        out = {
            "kind": self.kind, "shown": self.shown, "translit": self.translit, "ref": self.ref,
            "choices": list(self.choices), "prompt": {"key": self.prompt_key, "args": dict(self.say_args)},
        }
        if with_answer:
            out["answer"] = {"choice": self.answer}
        return out


def _meaning(language: str, shown: str, english: str, locale: str) -> Optional[str]:
    if locale == "es":
        return SPANISH_GLOSSES[language].get(shown)
    return english


def _entries(language: str, band: str, locale: str, salt: int, day: date) -> dict[str, list[Entry]]:
    """The catalog entries a round at this band may ask about, by kind."""
    stage = BAND_STAGE[band]
    out: dict[str, list[Entry]] = {"letter": [], "term": [], "word": [], "line": []}
    if language == "latin":
        cat = latin_catalog
        for t in cat._terms_for(stage):
            m = _meaning(language, t["latin"], t["english"], locale)
            if m:
                out["term"].append(Entry("term", t["latin"], "", m))
        for latin, english, _pron in cat.vocabulary_for(stage):
            m = _meaning(language, latin, english, locale)
            if m:
                out["word"].append(Entry("word", latin, "", m))
        if stage == GradeStage.independent and locale == "en":
            seen = set()
            for t in cat._TERMS:
                if t["anchor_ref"] not in seen:
                    seen.add(t["anchor_ref"])
                    out["line"].append(Entry("line", t["anchor_latin"], "", t["anchor_english"], ref=t["anchor_ref"]))
            gc = cat.GREAT_COMMANDMENT
            out["line"].append(Entry("line", gc["first_latin"], "", gc["first_english"], ref="Matthew 22:37"))
            out["line"].append(Entry("line", gc["second_latin"], "", gc["second_english"], ref="Matthew 22:39"))
        return out

    cat = greek_catalog
    if stage == GradeStage.foundations:
        week_letters = cat.letters_for_week(stage, salt, day)
        last = cat.ALPHABET.index(week_letters[-1]) + 1 if week_letters else 6
        taught = cat.ALPHABET[:max(last, 6)]
        for upper, lower, name, sound in taught:
            out["letter"].append(Entry("letter", f"{upper} {lower}", "", name, name=name, sound=sound))
        return out
    for t in cat._terms_for(stage):
        m = _meaning(language, t["greek"], t["english"], locale)
        if m:
            out["term"].append(Entry("term", t["greek"], t["transliteration"], m))
    for greek, translit, english, _pron in cat.vocabulary_for(stage):
        m = _meaning(language, greek, english, locale)
        if m:
            out["word"].append(Entry("word", greek, translit, m))
    if stage == GradeStage.independent and locale == "en":
        seen = set()
        for t in cat._TERMS:
            if t["anchor_ref"] not in seen:
                seen.add(t["anchor_ref"])
                out["line"].append(Entry("line", t["anchor_greek"], "", t["anchor_english"], ref=t["anchor_ref"]))
        gc = cat.GREAT_COMMANDMENT
        out["line"].append(Entry("line", gc["first_greek"], "", gc["first_english"], ref="Matthew 22:37"))
        out["line"].append(Entry("line", gc["second_greek"], "", gc["second_english"], ref="Matthew 22:39"))
    return out


def _kinds(language: str, band: str, locale: str, entries: dict) -> list[str]:
    """The question kinds this round draws from, each paired with its
    domain, only where the grade may record that domain."""
    kinds: list[str] = []
    if entries["letter"]:
        kinds.append("letter_name")
        if locale == "en":
            kinds.append("letter_sound")
    if len(entries["term"]) + len(entries["word"]) >= CHOICES:
        kinds.append("meaning")
    if language == "greek" and len(entries["term"]) + len(entries["word"]) >= CHOICES and band != "K-2":
        kinds.append("transliteration")
    if len(entries["line"]) >= CHOICES:
        kinds.append("line")
    return kinds


_KIND_DOMAIN = {
    "letter_name": "alphabet",
    "letter_sound": "alphabet",
    "transliteration": "transliteration",
    "line": "translation",
}


def _distinct_choices(rng: random.Random, right: str, pool: list[str]) -> list[str]:
    others = sorted({p for p in pool if p != right})
    picked = rng.sample(others, CHOICES - 1)
    choices = picked + [right]
    rng.shuffle(choices)
    return choices


def _build(kind: str, language: str, entries: dict, rng: random.Random) -> Task:
    if kind in ("letter_name", "letter_sound"):
        pool = entries["letter"]
        e = rng.choice(pool)
        field_ = "name" if kind == "letter_name" else "sound"
        right = getattr(e, field_)
        choices = _distinct_choices(rng, right, [getattr(x, field_) for x in pool])
        say = {"name": e.name} if kind == "letter_sound" else {}
        return Task(kind, "alphabet", e.shown, "", "", right, choices,
                    f"{kind}", say)
    if kind in ("meaning", "transliteration"):
        pool = entries["term"] + entries["word"]
        e = rng.choice(pool)
        domain = "foundational_terms" if e.kind == "term" else "vocabulary"
        if kind == "transliteration":
            right = e.translit
            choices = _distinct_choices(rng, right, [x.translit for x in pool])
            return Task(kind, "transliteration", e.shown, "", "", right, choices,
                        "transliteration_greek", {})
        right = e.meaning
        choices = _distinct_choices(rng, right, [x.meaning for x in pool])
        if language == "latin":
            return Task(kind, domain, e.shown, "", "", right, choices, "meaning_latin", {"word": e.shown})
        # Greek: the voice says the transliteration, never the Greek letters.
        return Task(kind, domain, e.shown, e.translit, "", right, choices, "meaning_greek",
                    {"word": e.translit})
    # line
    pool = entries["line"]
    e = rng.choice(pool)
    right = e.meaning
    choices = _distinct_choices(rng, right, [x.meaning for x in pool])
    return Task(kind, "translation", e.shown, "", e.ref, right, choices, f"line_{language}", {"ref": e.ref})


def build_lesson(language: str, band: str, locale: str, salt: int, seed: int, day: date) -> dict:
    """The whole round: one Watch, two Together, three Your turn. Raises
    ValueError for anything this module cannot build."""
    if language not in LANGUAGES or band not in BAND_STAGE or locale not in ("en", "es"):
        raise ValueError("no such round")
    entries = _entries(language, band, locale, salt, day)
    grade_for_band = {"K-2": "1", "3-5": "4", "6-8": "7", "9-12": "10"}[band]
    kinds = [k for k in _kinds(language, band, locale, entries)
             if is_recordable(language, grade_for_band, _KIND_DOMAIN.get(k, "vocabulary"))]
    if not kinds:
        raise ValueError("no questions for this band")
    rng = random.Random(f"{language}|{band}|{locale}|{salt}|{seed}|{day.isoformat()}")
    tasks: list[Task] = []
    seen: set[tuple[str, str]] = set()
    attempts = 0
    while len(tasks) < 1 + TOGETHER_TASKS + YOUR_TURN_TASKS:
        attempts += 1
        kind = kinds[len(tasks) % len(kinds)] if attempts < 200 else rng.choice(kinds)
        task = _build(kind, language, entries, rng)
        key = (task.kind, task.shown)
        if key in seen and attempts < 200:
            continue
        seen.add(key)
        tasks.append(task)
    return {
        "language": language,
        "band": band,
        "watch": tasks[0],
        "together": tasks[1:1 + TOGETHER_TASKS],
        "your_turn": tasks[1 + TOGETHER_TASKS:],
    }


def build_task(language: str, band: str, locale: str, salt: int, seed: int, day: date,
               phase: str, index: int) -> Task:
    lesson = build_lesson(language, band, locale, salt, seed, day)
    if phase not in ("together", "your_turn"):
        raise ValueError("no such phase")
    tasks = lesson[phase]
    if not 0 <= index < len(tasks):
        raise ValueError("no such question")
    return tasks[index]


def lesson_payload(lesson: dict) -> dict:
    return {
        "language": lesson["language"],
        "band": lesson["band"],
        "watch": lesson["watch"].payload(with_answer=True),
        "together": [t.payload(with_answer=False) for t in lesson["together"]],
        "your_turn": [t.payload(with_answer=False) for t in lesson["your_turn"]],
    }


def band_for(grade: Optional[str]) -> Optional[str]:
    return band_for_grade(grade)


def _normalize(text: str) -> str:
    import unicodedata
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", plain).split())


def _readings(choice: str) -> set[str]:
    """A choice as it may be said: the whole of it, or any one of its
    comma-separated meanings ("love, charity" may be said as "charity")."""
    parts = {_normalize(p) for p in choice.split(",")}
    return {p for p in parts | {_normalize(choice)} if p}


def match_spoken(task: Task, spoken: str) -> Optional[str]:
    """A spoken answer counts only when it names exactly one choice, by its
    words (accents and case set aside). Letter names, sounds, meanings and
    transliterations can be said; a whole line cannot, so a line question
    takes a tap only."""
    if task.kind == "line":
        return None
    said = _normalize(spoken)
    if not said:
        return None
    hits = [c for c in task.choices if said in _readings(c)]
    return hits[0] if len(hits) == 1 else None
