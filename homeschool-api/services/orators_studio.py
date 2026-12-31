"""
Orator's Studio (docs/PARENT_SETUP.md §5, docs/CHILD_GUIDE.md): a student in
grades 3-12 rehearses a passage to say aloud, by heart: a poem, a Scripture
passage, a speech, or a scene with several speakers, where the child takes one
part and Bede reads the others in Bede's own voice.

Pure functions, no I/O. Nothing here calls a model.

THE PASSAGES. Only sourced, verbatim text is offered, never anything written
for the occasion:
  * Shakespeare speeches and songs (services/shakespeare_catalog.py) and
    scenes with several speakers (services/shakespeare_scenes.py);
  * the poetry catalog (services/poetry_catalog.py), in English sessions,
    as Morning Time uses it;
  * the prayer catalog (services/prayer_catalog.py), in the session's
    language;
  * the Great Commandment (Matthew 22:37, 39) in the Douay-Rheims, a
    public-domain translation, and in the Vulgate Latin for a student who
    takes Latin (services/latin_catalog.py);
  * passages a parent pastes in Parent Setup (SessionConfig.orator_passages).
Greek is not offered: a word comparison needs the child's words in Greek
letters, and neither speech transcription nor a child's keyboard gives them.

THE COMPARISON. `compare` lines a child's attempt up with a passage word by
word (an edit-distance alignment) and marks each word of the passage as said,
missed or swapped, and each extra word as added. It is shown to the child
only, to help them learn the passage, and nothing about it is kept: there is
no count, no percentage, no score, and nothing about how the passage was
spoken. Speech transcription is imperfect, so a marked word may be one the
child said correctly, and the screen says so.

PRAYER AND SCRIPTURE ARE NOT CHECKED OR RECORDED. Bede's constitution never
measures a child's faith, and the prayer catalog's own rule is that prayer is
"worship, not a memorization drill ... never something you score or measure".
Three flags say what may happen with each passage:
  * `checks`: the word comparison is offered. Never for a prayer or Scripture.
  * `records`: a finished rehearsal is written to the work ledger. Never for
    anything devotional (prayer, Scripture, or the poetry catalog's devotional
    verse, which is prayers and hymn-texts).
  * `aids`: the memorization aids (first letters, blanks, hidden, "Show a
    line") and the count-up timer are offered. NOT for a prayer, which is
    shown in full for the child to pray with Bede reading along, never turned
    into a drill. Scripture keeps the aids, since memory verses are part of the
    Scripture subject, but is still never checked or recorded.
A parent's own passage marked "prayer or Scripture" counts as a prayer here,
since nothing in the text says which of the two it is.

WHAT IS KEPT. One work-ledger row per finished rehearsal of a passage that
records (routers/orators_studio.py): which passage, and that it was rehearsed.
Never the child's words, never a recording, never a time.
"""
from __future__ import annotations

from core.constitution_gate import exempt
import asyncio
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from itertools import product
from typing import Iterable, Literal, Optional, Sequence

from core.config import settings
from models.schemas import VALID_GRADES, SessionConfig, Subject
from services import reading_map, recitation, shakespeare_catalog, shakespeare_guided, shakespeare_reading_order, shakespeare_scenes, shakespeare_sources

#: The lessons Bede may invite the studio from, and the plan must include one.
STUDIO_SUBJECTS = (Subject.art_music, Subject.language_arts)
#: The first grade the studio serves.
FIRST_GRADE = "3"
#: The card's prefix, the same in every locale, so the once-a-session scan of
#: the conversation keys on it rather than on translated words.
CARD_PREFIX = "\U0001F3AD "  # performing arts
#: Its own work-ledger area and source.
LEDGER_SUBJECT_AREA = "orators_studio"
LEDGER_SOURCE = "recitation_rehearsal"

MAX_ATTEMPT_CHARS = 4000
#: The comparison is an alignment costing passage words x attempt words, so
#: both sides are capped, and so is the number of edition readings tried
#: (variants multiply). Past the passage cap the rest of the turn is not
#: checked and the result says so (`checked_all`); past the readings cap only
#: the base reading is tried. tests/test_orators_studio.py bounds the worst case.
MAX_COMPARE_WORDS = 400
MAX_READINGS = 16
MAX_PARENT_PASSAGES = 6
MAX_PARENT_TITLE = 80
MAX_PARENT_TEXT = 4000
MAX_PARENT_LINES = 80

Kind = Literal["shakespeare", "scene", "poem", "prayer", "scripture", "parent", "own"]
Status = Literal["said", "missed", "swapped", "added"]

#: A speaker every part speaks with (Shakespeare's "ALL").
ALL = shakespeare_scenes.ALL
_ALL_NAMES = {"all", "todos", "todas", "omnes"}


# ── Who may use it ───────────────────────────────────────────────────────────

def grade_allows(grade: str) -> bool:
    return grade in VALID_GRADES and VALID_GRADES.index(grade) >= VALID_GRADES.index(FIRST_GRADE)


def closed_reason(config: SessionConfig, subject: Optional[Subject] = None) -> Optional[str]:
    """Why the studio is closed to this student, or None when it is open.

    "grade": it opens in grade 3. "subject": the plan has neither Art & Music
    nor Language Arts, or (when a lesson subject is given for Bede's
    invitation) the lesson is neither of them."""
    if not grade_allows(config.grade):
        return "grade"
    if not any(s in config.subjects for s in STUDIO_SUBJECTS):
        return "subject"
    if subject is not None and subject not in STUDIO_SUBJECTS:
        return "subject"
    return None


# ── The passages ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Turn:
    speaker: Optional[str]          # None for a passage with one speaker
    lines: tuple[str, ...]
    variants: dict[int, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class StudioPassage:
    id: str
    title: str
    source: str
    kind: Kind
    lang: str                       # "en", "es" or "la"
    turns: tuple[Turn, ...]
    checks: bool                    # the word comparison is offered
    records: bool                   # a finished rehearsal is written to the ledger
    note: str = ""
    aids: bool = True               # memorization aids and the timer are offered
    # Open texts the passage can be read in full (Shakespeare only).
    links: tuple[tuple[str, str], ...] = ()
    # Three short weekly steps into the passage, in the session's language
    # (services/shakespeare_guided.py). Never scored or recorded.
    guided: tuple[str, ...] = ()
    # Guidance only (services/shakespeare_reading_order.py): the grade the whole
    # play is usually read around, and one plain sentence saying so.
    usually_read_around_grade: Optional[int] = None
    reading_order_note: str = ""
    # One reading map per turn (services/reading_map.py): pauses from the
    # punctuation, run-on lines, approximate syllables, a pace aid. Help only.
    maps: tuple[dict, ...] = ()

    @property
    def parts(self) -> tuple[str, ...]:
        seen: list[str] = []
        for t in self.turns:
            if t.speaker and t.speaker != ALL and t.speaker not in seen:
                seen.append(t.speaker)
        return tuple(seen) if len(seen) > 1 else ()


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")[:40] or "passage"


def _lines(text: str) -> tuple[str, ...]:
    return tuple(line.strip() for line in text.splitlines() if line.strip())


def _sentences(text: str) -> tuple[str, ...]:
    """A prayer printed as one paragraph, shown a sentence at a time."""
    return tuple(s.strip() for s in re.split(r"(?<=[.;])\s+", text.strip()) if s.strip())


#: The prayer catalog's titles in Spanish. A test keeps one for every prayer,
#: so a new prayer cannot reach a Spanish session with an English title.
PRAYER_TITLES_ES = {
    "Sign of the Cross": "La señal de la cruz",
    "The Lord's Prayer (Our Father)": "El Padrenuestro",
    "Hail Mary": "El Avemaría",
    "Glory Be (Doxology)": "Gloria al Padre",
    "Grace Before Meals": "Bendición de los alimentos",
    "Grace After Meals": "Acción de gracias después de comer",
    "Morning Offering": "Ofrecimiento de obras",
    "Prayer to St. Michael the Archangel": "Oración a San Miguel Arcángel",
    "The Memorare": "El Acordaos",
}

_SOURCE_LABELS = {
    "en": {
        "shakespeare": "{play}, Act {act}, Scene {scene}, spoken by {speaker}",
        "scene": "{play}, Act {act}, Scene {scene}",
        "sonnet": "Shakespeare's Sonnets, Sonnet {number}",
        "prayer": "A traditional prayer",
        "commandment": "Matthew 22:37, 39 (Douay-Rheims)",
        "commandment_la": "Matthew 22:37, 39 (Vulgate)",
        "parent": "Chosen for you at home",
        "own": "Your own passage",
    },
    "es": {
        "shakespeare": "{play}, acto {act}, escena {scene}, lo dice {speaker}",
        "scene": "{play}, acto {act}, escena {scene}",
        "sonnet": "Sonetos de Shakespeare, soneto {number}",
        "prayer": "Una oración tradicional",
        "commandment": "Mateo 22, 37 y 39 (Douay-Rheims, en inglés)",
        "commandment_la": "Mateo 22, 37 y 39 (Vulgata)",
        "parent": "Elegido para ti en casa",
        "own": "Tu propio pasaje",
    },
}


def _labels(locale: str) -> dict:
    return _SOURCE_LABELS["es" if locale == "es" else "en"]


def _maps(turns, grade: str, locale: str) -> tuple[dict, ...]:
    """A reading map for each turn; prose is judged over the whole passage."""
    everything = [l for lines, _ in turns for l in lines]
    prose = reading_map.looks_like_prose(everything)
    return tuple(reading_map.build(list(lines), prose, grade, locale) for lines, _ in turns)


def _shakespeare(grade: str, locale: str) -> list[StudioPassage]:
    out = []
    for p in shakespeare_catalog.passages_for_grade(grade):
        label = (_labels(locale)["sonnet"].format(number=p.scene) if p.kind == "sonnet" else
                 _labels(locale)["shakespeare"].format(play=p.play, act=p.act, scene=p.scene, speaker=p.speaker))
        out.append(StudioPassage(
            id=f"shakespeare.{p.id}", title=p.title, kind="shakespeare", lang="en", source=label,
            turns=(Turn(None, p.lines, dict(p.variants)),), checks=True, records=True, note=p.note,
            links=tuple((r["name"], r["url"]) for r in p.sources),
            usually_read_around_grade=shakespeare_reading_order.grade_for(p.play),
            reading_order_note=shakespeare_reading_order.note(p.play, locale),
            maps=_maps(((p.lines, p.variants),), grade, locale),
        ))
    for s in shakespeare_scenes.scenes_for_grade(grade):
        out.append(StudioPassage(
            id=f"scene.{s.id}", title=s.title, kind="scene", lang="en",
            source=_labels(locale)["scene"].format(play=s.play, act=s.act, scene=s.scene),
            turns=tuple(Turn(t.speaker, t.lines, dict(t.variants)) for t in s.turns),
            checks=True, records=True, note=s.note,
            links=tuple((r["name"], r["url"]) for r in shakespeare_sources.references(
                s.play, s.act, s.scene, s.first_line)),
            guided=shakespeare_guided.steps(f"scene.{s.id}", locale),
            usually_read_around_grade=shakespeare_reading_order.grade_for(s.play),
            reading_order_note=shakespeare_reading_order.note(s.play, locale),
            maps=_maps(tuple((t.lines, t.variants) for t in s.turns), grade, locale),
        ))
    return out


def _poems(config: SessionConfig, locale: str) -> list[StudioPassage]:
    if locale != "en":
        # As Morning Time: the poetry catalog is English, and a Spanish
        # session does not quote an English poem.
        return []
    from services import poetry_catalog

    return [StudioPassage(
        id=f"poem.{_slug(e['title'])}", title=e["title"], kind="poem", lang="en",
        source=f"{e['poet']}, {e['source']}", turns=(Turn(None, _lines(e["text"])),),
        # Devotional verse: the words may be compared, to help, but no
        # rehearsal of a prayer or hymn-text is ever recorded.
        checks=True, records=False,
    ) for e in poetry_catalog._entries_for(config.grade, config.grade_stage)]


def _prayers(config: SessionConfig, locale: str) -> list[StudioPassage]:
    from services import prayer_catalog

    es = locale == "es"
    out = []
    for e in prayer_catalog._entries_for(config.grade, config.grade_stage):
        out.append(StudioPassage(
            id=f"prayer.{_slug(e['title'])}", title=PRAYER_TITLES_ES[e["title"]] if es else e["title"],
            kind="prayer", lang="es" if es else "en", source=_labels(locale)["prayer"],
            turns=(Turn(None, _sentences(e["text_es"] if es else e["text_en"])),),
            checks=False, records=False, aids=False,
        ))
    return out


def _scripture(config: SessionConfig, locale: str) -> list[StudioPassage]:
    from services.latin_catalog import GREAT_COMMANDMENT as gc

    out = []
    if locale != "es":
        out.append(StudioPassage(
            id="scripture.great_commandment", title="The Great Commandment", kind="scripture", lang="en",
            source=_labels(locale)["commandment"],
            turns=(Turn(None, (gc["first_english"], gc["second_english"])),), checks=False, records=False,
        ))
    if Subject.latin in config.subjects:
        out.append(StudioPassage(
            id="scripture.great_commandment_latin",
            title="El gran mandamiento (latín)" if locale == "es" else "The Great Commandment (Latin)",
            kind="scripture", lang="la", source=_labels(locale)["commandment_la"],
            turns=(Turn(None, (gc["first_latin"], gc["second_latin"])),), checks=False, records=False,
        ))
    return out


def parent_passage_id(title: str, text: str) -> str:
    return "parent." + hashlib.sha256(f"{title}\n{text}".encode()).hexdigest()[:12]


def _parent(config: SessionConfig, locale: str) -> list[StudioPassage]:
    out = []
    for p in config.orator_passages:
        faith = p.kind == "prayer_or_scripture"
        out.append(StudioPassage(
            id=parent_passage_id(p.title, p.text), title=p.title, kind="parent", lang="es" if locale == "es" else "en",
            source=_labels(locale)["parent"], turns=parse_turns(p.text),
            checks=not faith, records=not faith, aids=not faith,
        ))
    return out


# ── The student's own passage ───────────────────────────────────────────────
# Typed, pasted, or read from a file the student added (routers/orators_studio
# .py's /own-passage routes, which check and scan every file first). Cleaned
# exactly as a parent's passage is, held only by the student's own screen and
# sent back with each check, and never stored, never recorded and never put in
# a prompt.

OWN_PREFIX = "own."
#: Words of the first line that name an untitled passage.
_OWN_TITLE_WORDS = 6


#: A student's own prayer or Scripture: shown in full, never checked, as a
#: parent's passage marked so is.
OWN_FAITH_PREFIX = OWN_PREFIX + "p."


def own_passage(text: object, locale: str = "en", faith: bool = False) -> Optional[StudioPassage]:
    """The student's own passage, or None when nothing is left once cleaned.
    Marked as a prayer or Scripture, it is shown in full, with no aids and no
    word check, like a parent's passage marked so."""
    cleaned = clean_text(text)
    if not cleaned:
        return None
    first = cleaned.split("\n", 1)[0]
    hit = _speaker_of(first)
    words = (hit[1] if hit else first).split()
    title = clean_title(" ".join(words[:_OWN_TITLE_WORDS]) + ("…" if len(words) > _OWN_TITLE_WORDS else ""))
    return StudioPassage(
        id=(OWN_FAITH_PREFIX if faith else OWN_PREFIX) + hashlib.sha256(cleaned.encode()).hexdigest()[:12],
        title=title or _labels(locale)["own"], kind="own", lang="es" if locale == "es" else "en",
        source=_labels(locale)["own"], turns=parse_turns(cleaned),
        checks=not faith, records=False, aids=not faith,
    )


#: How long reading a photo's text may take.
READ_TIMEOUT_SECONDS = 45


async def read_page_text(client, png_b64: str) -> tuple[str, bool]:
    """The words on a photographed page, and whether any were left out for
    length (`clean_and_cut`), copied out as plain text for the
    student to check before practicing. Only ever called with a picture that
    has already been checked, scanned, rebuilt and through the content check
    (routers/orators_studio.py). Nothing is logged: the picture and its words
    are the student's."""
    from services.practice.extract import _text_of

    with exempt("page_reader"):
        response = await asyncio.wait_for(client.messages.create(
            model=settings.tutor_model,
            max_tokens=1500,
            temperature=0,
            system=("Copy out the words of the passage on this page exactly as written, line by line, as plain "
                    "text. Keep a speaker's name at the start of a line when the page shows one. Leave out any "
                    "person's own name, school, teacher, class or date. Reply with the text only."),
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": png_b64}},
                {"type": "text", "text": "The page."},
            ]}],
        ), timeout=READ_TIMEOUT_SECONDS)
    text, cut = clean_and_cut(_text_of(response))
    return text, cut or getattr(response, "stop_reason", None) == "max_tokens"


def library(config: SessionConfig, locale: str = "en") -> list[StudioPassage]:
    """Every passage this student may rehearse, the parent's own first."""
    if not grade_allows(config.grade):
        return []
    return [*_parent(config, locale), *_shakespeare(config.grade, locale), *_poems(config, locale),
            *_prayers(config, locale), *_scripture(config, locale)]


def find(config: SessionConfig, passage_id: str, locale: str = "en") -> Optional[StudioPassage]:
    return next((p for p in library(config, locale) if p.id == passage_id), None)


def suggested_id(config: SessionConfig) -> Optional[str]:
    """The Shakespeare passage the parent picked for Art & Music, if any."""
    if config.recitation_passage and grade_allows(config.grade):
        return f"shakespeare.{shakespeare_catalog.chosen(config.recitation_passage, config.grade).id}"
    return None


def summary(p: StudioPassage) -> dict:
    return {"id": p.id, "title": p.title, "source": p.source, "kind": p.kind, "lang": p.lang,
            "parts": list(p.parts), "checks": p.checks, "aids": p.aids,
            "lines": sum(len(t.lines) for t in p.turns)}


def full(p: StudioPassage) -> dict:
    return {**summary(p), "note": p.note, "guided": list(p.guided),
            "usually_read_around_grade": p.usually_read_around_grade,
            "reading_order_note": p.reading_order_note,
            "sources": [{"name": n, "url": u} for n, u in p.links],
            "turns": [{"speaker": t.speaker, "lines": list(t.lines),
                       **({"map": p.maps[i]} if i < len(p.maps) else {})}
                      for i, t in enumerate(p.turns)]}


# ── A parent's own passage ──────────────────────────────────────────────────

_MARKUP = re.compile(r"<[^>]*>")
_SPEAKER = re.compile(r"^([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’. -]{0,28}?)\s*:\s*(.+)$")
_CAPS_SPEAKER = re.compile(r"^([A-ZÀ-Þ][A-ZÀ-Þ'’ -]{1,28}?)\.\s+(.+)$")


def clean_line(value: object) -> str:
    """One line of a parent's passage. Clean, never reject: markup and
    control characters dropped, spaces collapsed."""
    text = _MARKUP.sub(" ", str(value or ""))
    kept = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(kept.split())


def clean_title(value: object) -> str:
    return clean_line(value).strip("{}[]`\\")[:MAX_PARENT_TITLE].strip()


def clean_text(value: object) -> str:
    return clean_and_cut(value)[0]


def clean_and_cut(value: object) -> tuple[str, bool]:
    """The cleaned text, and whether any words were left out for length."""
    whole = str(value or "").strip()
    raw = whole[: MAX_PARENT_TEXT * 2]
    lines = [clean_line(line) for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    kept = "\n".join(line for line in lines if line)
    out = "\n".join(kept[:MAX_PARENT_TEXT].split("\n")[:MAX_PARENT_LINES]).strip()
    return out, len(out) < len(kept) or len(raw) < len(whole)


_NAME_WORD = re.compile(r"^[A-ZÀ-Þ][A-Za-zÀ-ÿ'’.-]*$")


def _speaker_of(line: str) -> Optional[tuple[str, str]]:
    """A speaker tag: a short name of at most three capitalised words, such as
    "QUINCE", "First Witch" or "Lady Macbeth". "He said" or "The wind cried"
    is verse, not a name."""
    for rx in (_SPEAKER, _CAPS_SPEAKER):
        m = rx.match(line)
        words = m.group(1).split() if m else []
        if m and 1 <= len(words) <= 3 and len(m.group(1)) <= 24 and all(_NAME_WORD.match(w) for w in words):
            name = " ".join(words)
            if name.lower() in _ALL_NAMES:
                name = ALL
            elif name.isupper():
                name = name.title()
            return name, m.group(2).strip()
    return None


def parse_turns(text: str) -> tuple[Turn, ...]:
    """A pasted passage as turns. It is a scene only when its first line and
    most of its lines start with a speaker tag (a short capitalised name and a
    colon, or a name in capitals and a full stop) and it names two or more
    speakers; a line without a tag then continues the turn before it.
    Anything else, verse with "He said:" in it included, is one passage with
    one speaker, kept exactly as pasted."""
    lines = _lines(text)
    found = [_speaker_of(line) for line in lines]
    names = {f[0] for f in found if f and f[0] != ALL}
    tagged = sum(1 for f in found if f)
    if not lines or not found[0] or len(names) < 2 or tagged * 2 <= len(lines):
        return (Turn(None, lines),)
    turns: list[Turn] = []
    for line, hit in zip(lines, found, strict=True):
        if hit:
            turns.append(Turn(hit[0], (hit[1],)))
        else:
            last = turns[-1]
            turns[-1] = Turn(last.speaker, (*last.lines, line))
    return tuple(turns)


# ── The comparison ───────────────────────────────────────────────────────────

def _key(word: str) -> str:
    """Letters and digits only, accents and case dropped: "Señor" and
    "senor", "turn'd" and "turnd" are the same."""
    # NFKD splits "á" into "a" and a combining accent, which is not
    # alphanumeric and so is dropped with the punctuation.
    plain = unicodedata.normalize("NFKD", word)
    return "".join(ch for ch in plain.casefold() if ch.isalnum())


def _tokens(text: str) -> list[tuple[str, str]]:
    """(as written, key) for every word that has letters or digits."""
    out = []
    for part in (text or "").split():
        k = _key(part)
        if k:
            out.append((part, k))
    return out


def _join_split(said: list[tuple[str, str]], target_keys: set[str]) -> list[tuple[str, str]]:
    """'every where' said for 'everywhere' is one word, and so is 'hurly
    burly' typed for "hurlyburly's": two words join when together they are
    the passage's word or close to it (recitation._close)."""
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(said):
        joined = said[i][1] + said[i + 1][1] if i + 1 < len(said) else ""
        # An exact join as before; a close one only when neither word is a
        # passage word on its own.
        if joined and said[i][1] not in target_keys and (joined in target_keys or (
                said[i + 1][1] not in target_keys and any(
                    abs(len(k) - len(joined)) <= 2 and recitation._close(k, joined) for k in target_keys))):
            out.append((f"{said[i][0]} {said[i + 1][0]}", said[i][1] + said[i + 1][1]))
            i += 2
        else:
            out.append(said[i])
            i += 1
    return out


def _align(target: Sequence[str], said: Sequence[str]) -> tuple[int, list[tuple[str, int, int]]]:
    """Edit-distance alignment. Returns the cost and the operations, each
    ("said"|"swapped", t, s), ("missed", t, -1) or ("added", -1, s)."""
    n, m = len(target), len(said)
    close_cache: dict[tuple[str, str], bool] = {}

    def close(a: str, b: str) -> bool:
        hit = close_cache.get((a, b))
        if hit is None:
            hit = close_cache[(a, b)] = recitation._close(a, b)
        return hit

    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        dp[i][0] = i
    for j in range(m + 1):
        dp[0][j] = j
    for i in range(1, n + 1):
        ti = target[i - 1]
        row, prev = dp[i], dp[i - 1]
        for j in range(1, m + 1):
            same = 0 if close(ti, said[j - 1]) else 1
            row[j] = min(prev[j - 1] + same, prev[j] + 1, row[j - 1] + 1)
    ops: list[tuple[str, int, int]] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0:
            same = 0 if close(target[i - 1], said[j - 1]) else 1
            # A repeated word: the later copy is the one missed or added, so
            # "good night" for "good night, good night" stops at the end.
            tie = same == 0 and (dp[i][j] == dp[i - 1][j] + 1 or dp[i][j] == dp[i][j - 1] + 1)
            if dp[i][j] == dp[i - 1][j - 1] + same and not tie:
                ops.append(("said" if same == 0 else "swapped", i - 1, j - 1))
                i, j = i - 1, j - 1
                continue
        if i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            ops.append(("missed", i - 1, -1))
            i -= 1
        else:
            ops.append(("added", -1, j - 1))
            j -= 1
    ops.reverse()
    return dp[n][m], ops


def reading_count(turn: Turn) -> int:
    n = 1
    for alts in turn.variants.values():
        n *= 1 + len(alts)
    return n


def _readings(turn: Turn) -> Iterable[tuple[str, ...]]:
    if reading_count(turn) > MAX_READINGS:
        # Too many combinations to try: the base reading only.
        yield tuple(turn.lines)
        return
    keys = sorted(turn.variants)
    choices = [[turn.lines[i], *turn.variants[i]] for i in keys]
    for combo in product(*choices) if choices else [()]:
        chosen = list(turn.lines)
        for i, text in zip(keys, combo, strict=True):
            chosen[i] = text
        yield tuple(chosen)


def compare(turn: Turn, attempt: str) -> dict:
    """Line a child's attempt up with one turn of a passage, word by word.

    Returns {"lines": [[{"word", "status"[, "heard"]}, ...], ...],
    "heard_nothing": bool}, where each line holds the passage's words in order
    ("said", "missed", or "swapped" with what was heard instead) and any words
    the child added ("added"), placed where they were said. Every recorded
    reading of a line is tried (up to MAX_READINGS) and the one the attempt
    fits best is shown. Only the first MAX_COMPARE_WORDS words of the turn and
    of the attempt are lined up; `checked_all` is False when the turn was
    longer. Nothing else is returned: no count, no total, no percentage."""
    said_raw = _tokens((attempt or "")[:MAX_ATTEMPT_CHARS])[:MAX_COMPARE_WORDS]
    best = None
    checked_all = True
    for reading in _readings(turn):
        per_line, budget = [], MAX_COMPARE_WORDS
        for line in reading:
            toks = _tokens(line)
            if len(toks) > budget:
                checked_all = False
                if budget:
                    per_line.append(toks[:budget])
                break
            per_line.append(toks)
            budget -= len(toks)
        flat = [tok for line in per_line for tok in line]
        said = _join_split(said_raw, {k for _, k in flat})
        cost, ops = _align([k for _, k in flat], [k for _, k in said])
        if best is None or cost < best[0]:
            best = (cost, per_line, flat, said, ops, reading)
    _, per_line, flat, said, ops, chosen = best
    line_of = [li for li, line in enumerate(per_line) for _ in line]
    out: list[list[dict]] = [[] for _ in per_line] or [[]]
    pending: list[dict] = []
    for op, t, s in ops:
        if op == "added":
            pending.append({"word": said[s][0], "status": "added"})
            continue
        line = out[line_of[t]]
        line.extend(pending)
        pending = []
        item: dict = {"word": flat[t][0], "status": op}
        if op == "swapped":
            item["heard"] = said[s][0]
        line.append(item)
    out[-1].extend(pending)
    # Where the text pauses against where the attempt did: help, never a mark.
    flat_index, pos = {}, 0
    for li, line in enumerate(per_line):
        for wi in range(len(line)):
            flat_index[(li, wi)] = pos
            pos += 1
    aligned = {t: sj for op, t, sj in ops if op in ("said", "swapped")}
    return {"lines": out, "heard_nothing": not said_raw, "checked_all": checked_all,
            "pause_help": reading_map.compare_help(
                list(chosen[:len(per_line)]), flat_index, [w for w, _ in said], aligned)}
