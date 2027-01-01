import re
from pydantic import model_validator, field_validator, BaseModel, EmailStr, Field
from typing import Dict, List, Optional, Literal
from enum import Enum
from datetime import date
from uuid import uuid4

from core.grades import UPPER_SCHOOL_GRADES


class GradeStage(str, Enum):
    foundations = "K-2"        # Grammar stage: exploration & discovery
    core_mastery = "3-5"       # Logic stage: building knowledge
    independent = "6-8"        # Rhetoric stage: application & mastery


# Grades with grade-specific curation (catalog year plans, poetry, prayer and
# picture-study rotation). A grade outside this list still gets everything the
# stage provides; it just has no year-specific entry yet.
CURATED_GRADES = ["K", "1", "2", "3", "4", "5", "6", "7", "8"]

# Upper school: grades 9-12 are accepted everywhere (owner ruling 2026-11-19:
# Bede is K-12). They use the independent stage and the exact grade in the tutor
# prompt. The diagnostic skill map, year plans and DIBELS stay K-8 because they
# ARE K-8 instruments or content, so every one of those paths keys on this
# tuple and declines for these grades rather than reporting K-8 results as
# high-school mastery (see services/demo_upper_school.py).
DEMO_UPPER_GRADES = UPPER_SCHOOL_GRADES  # one source: core/grades.py

# Valid grade values a visitor or family can pick, in display order — mirrors
# services/ai_service.py's _GRADE_DESCRIPTORS keys.
VALID_GRADES = [*CURATED_GRADES, *DEMO_UPPER_GRADES]
VALID_DEMO_GRADES = list(VALID_GRADES)

# Bible translations a parent can pick for SessionConfig.bible_translation,
# in display order — deliberately spans both Protestant and Catholic
# editions (see docs/CONSTITUTION.md's non-negotiable rule that Bede never
# rules on a family's beliefs), same reasoning behind Subject.scripture
# existing as a sibling to Subject.saints rather than one Bible-content
# module assuming a single tradition's preferred text. Mirrored in
# homeschool-tutor/src/pages/ParentSetup.tsx's own copy of this list, same
# duplication convention as VALID_GRADES/DEMO_GRADES above.
BIBLE_TRANSLATIONS = [
    "KJV", "NKJV", "ESV", "NIV", "NASB", "NLT", "CSB",
    "RSV-CE", "NABRE", "NRSV-CE", "Douay-Rheims",
]

# Of BIBLE_TRANSLATIONS above, these two are the ones actually in the public
# domain: KJV (in the US and virtually every jurisdiction that matters here)
# and the Challoner-revision Douay-Rheims (predates any modern copyright).
# Every other option — NKJV, ESV, NIV, NASB, NLT, CSB, RSV-CE, NABRE, NRSV-CE
# — is a modern, actively copyrighted translation owned by its own publisher
# (Crossway, Biblica, the Lockman Foundation, Tyndale, Holman, the USCCB for
# NABRE, and so on). Bede was never given a verified, licensed copy of any of
# those texts to quote from — only whatever it happened to learn during
# training, which is neither guaranteed accurate nor something this app has
# a license to reproduce at length. services/ai_service.py's
# _bible_translation_note treats the two groups differently for exactly that
# reason: freely favor wording for a public-domain translation, but default
# to paraphrase (never presenting invented or uncertain wording as an exact
# quotation) for a copyrighted one — the same "never fabricate certainty"
# rule the constitution already states, applied here to text Bede cannot
# verify it has permission or accurate memory to reproduce.
PUBLIC_DOMAIN_BIBLE_TRANSLATIONS = {"KJV", "Douay-Rheims"}

# The church-tradition dropdown's choices for SessionConfig.faith_tradition
# (owner direction 2026-11-29: a dropdown of broad families, not a free-text
# box). These are the values stored and sent; each screen translates the
# label. "Prefer not to say" is the empty value (the field stays unset). The
# field itself still accepts any short text, so a value saved before the
# dropdown (e.g. "Baptist") keeps working and is shown as its own choice.
# Groups outside the historic Christian consensus are deliberately not
# offered (see ai_service._OUTSIDE_HISTORIC_CHRISTIAN_SCOPE). Mirrored in
# homeschool-tutor/src/types/index.ts and demo/src/api.ts.
FAITH_TRADITIONS = ["Catholic", "Orthodox", "Protestant", "Non-denominational Christian"]

# What actually HELPS a particular child, in the parent's own words — never
# what is "wrong" with them. Quick-pick suggestions only; a family's own
# wording outside this list is kept exactly as typed (see
# SessionConfig.learning_support).
#
# Every entry names a change to HOW a lesson is delivered, never to WHAT is
# taught or the standard the work is held to. That distinction is the whole
# design: an accommodation removes an obstacle between a child and the
# material, and a lowered expectation removes the material. See
# services/ai_service.py's _learning_support_note.
LEARNING_SUPPORT_SUGGESTIONS = [
    # Ordered by the kind of obstacle each removes, because the first eight
    # were all one kind. Every entry names something for Bede to DO — a list
    # that reads as a deficit checklist would teach the parent the wrong
    # frame before Bede ever speaks, which
    # test_every_suggestion_describes_a_delivery_change_not_a_deficit scans
    # for. Not a closed list; a parent's own wording is kept as typed.

    # Pace and modality — the original eight.
    "More time to answer",
    "Shorter passages at a time",
    "Answer out loud instead of writing",
    "Read the passage aloud to them",
    "Break tasks into one step at a time",
    "Frequent short breaks",
    "Repeat instructions before starting",
    "Say numbers and letters clearly, one at a time",

    # Predictability. A child who knows what is coming spends less of
    # themselves bracing for it.
    "Say what's coming next before starting",
    "Keep the same routine each session",

    # Ambiguity. An open Socratic question is the whole method here, and it
    # is also the hardest shape to answer for a child who needs to know what
    # is being asked for.
    "Ask one direct question rather than an open one",
    "Say what a good answer would include",

    # Processing time — distinct from "more time to answer", which is about
    # how long a child may take once they have started.
    "Give the question, then quiet time to think",

    # Regulation.
    "Offer a movement break partway through",

    # Narration, the central act of this pedagogy and the hardest thing to
    # accommodate on instinct — see request_narration's own tool
    # description for the routes these two reach.
    "Let them look back at the book while telling it back",

    # Working memory.
    "Recap what was just covered before asking about it",
]

# Curriculum publishers commonly used alongside Bede by classical/Christian
# homeschool families, offered as quick-pick suggestions for
# SessionConfig.curriculum_resources — NOT a closed enum (a family's own
# entry outside this list is kept as-is, same "suggestion, not allowlist"
# treatment as faith_tradition). Deliberately spans several different
# subjects rather than one (Memoria Press/Classical Academic Press: Latin
# & classical method; Well-Trained Mind Press: general classical method;
# Institute for Excellence in Writing: writing; RightStart Mathematics:
# math; Logic of English: phonics/spelling) since a family may already use
# several of these for different subjects at once. Mirrored in
# homeschool-tutor/src/types/index.ts, same duplication convention as
# BIBLE_TRANSLATIONS above.
CURRICULUM_RESOURCE_SUGGESTIONS = [
    "Memoria Press", "Classical Academic Press", "Well-Trained Mind Press",
    "Institute for Excellence in Writing", "RightStart Mathematics", "Logic of English",
]

# Character-virtue quick-pick suggestions for SessionConfig.character_virtues
# — NOT a closed enum, same "suggestion, not allowlist" treatment as
# CURRICULUM_RESOURCE_SUGGESTIONS/faith_tradition above; a family's or
# school's own entry outside this list is kept exactly as typed. This
# particular eight-virtue list and order was supplied by a parent from
# their own charter-school character-formation program; kept general here
# (courage, humility, wonder, honesty, gratitude, perseverance, and
# kindness recur across many classical/character-education frameworks, not
# proprietary to any one program) so any family can use these quick-picks
# regardless of which school, co-op, or program they belong to. See
# services/ai_service.py's _character_virtues_note for the framing rules —
# occasional, natural, and never a rating of the child, the same standing
# refusal that keeps LearnerBehaviorCheck's counters from ever becoming a
# measure of a child's faith engagement, applied here to character.
CHARACTER_VIRTUE_SUGGESTIONS = [
    "Courage", "Humility", "Wonder", "Attentiveness",
    "Honesty", "Gratitude", "Perseverance", "Kindness",
]


def grade_to_stage(grade: str) -> GradeStage:
    """Maps a grade string to its Mater Amabilis-aligned stage (see
    services/ai_service.py's _STAGE_GUIDANCE for what each stage means for
    narration pacing). Unrecognized input defaults to foundations — the
    gentlest, least presumptuous stage — rather than raising, since this
    only ever drives tone/pacing, never a security-relevant decision."""
    g = grade.strip().upper()
    if g in ("K", "0", "1", "2"):
        return GradeStage.foundations
    if g in ("3", "4", "5"):
        return GradeStage.core_mastery
    if g in ("6", "7", "8", "9", "10", "11", "12"):
        return GradeStage.independent
    return GradeStage.foundations


def demo_grade_to_stage(grade: str) -> GradeStage:
    """Use the existing older-learner UI envelope, not a new skill registry.

    Upper-school teaching complexity comes from the exact grade in the
    tutor prompt. This does not certify a 9-12 diagnostic or full-year course.
    """
    if grade.strip() in DEMO_UPPER_GRADES:
        return GradeStage.independent
    return grade_to_stage(grade)


class TermSchedule(str, Enum):
    """Mater Amabilis is organized around a 3-term (trimester) year; some
    families run a 4-quarter year instead. The schedule choice drives the
    poetry/term rotation length and how term outcomes are framed."""
    trimester = "trimester"   # 3 terms per year (Mater Amabilis default)
    quarterly = "quarterly"   # 4 quarters per year


class CompanionMode(str, Enum):
    """A parent-chosen starting point at setup (ParentSetup.tsx's preset
    picker) for how much of the day Bede should drive versus defer to the
    family's own physical books and materials — meant for families new to
    homeschooling, or easing into AI deliberately, who want a lighter
    footprint than the full subject rotation. full_plan is the default and
    matches every config saved before this field existed: it changes
    nothing (see services/ai_service.py's _companion_mode_note, which
    returns "" for full_plan, keeping today's prompt byte-for-byte
    unchanged for anyone who never touches this setting)."""
    book_companion = "book_companion"   # lightest touch — anchors on the family's own books
    guided = "guided"                   # middle ground — book-based, with more structure
    full_plan = "full_plan"             # today's default — Bede drives the full rotation


# Foundational core areas the parent tracks term-by-term. Every learner is
# expected to be EXPOSED to all of a term's topics and to reach MASTERY of
# the parent's chosen topics (up to 3 per area per term) — see
# SessionConfig.term_mastery_topics and services/ai_service.py's
# _term_outcomes_note.
#
# Mastery-cycle window (SessionConfig.mastery_cycle_days). The default is
# four ACTUAL weeks — calendar days, not days school happened — which is
# also what the learner's guarantee is written against. TRAVEL_* bound the
# range a travelling family may widen it to; a family not travelling gets
# the default and no choice to make.
DEFAULT_MASTERY_CYCLE_DAYS = 28
TRAVEL_MASTERY_CYCLE_MIN_DAYS = 21   # 3 weeks
TRAVEL_MASTERY_CYCLE_MAX_DAYS = 42   # 6 weeks

CORE_AREAS = {
    "phonics_language":    "Phonics & Language",
    "mathematics":         "Math",
    "reading_literature":  "Reading & Literature",
    "science":             "Science",
    "writing_composition": "Writing & Composition",
}

# Which subjects gauge which core areas — a subject's sessions produce the
# narration evidence that feeds that area's term-mastery picture.
SUBJECT_CORE_AREAS = {}  # populated after Subject is defined below


class Subject(str, Enum):
    morning_time = "morning_time"       # Bible, hymn, poetry, prayer
    living_books = "living_books"       # Mater Amabilis literature
    mathematics = "mathematics"         # Discovery-based math
    nature_study = "nature_study"       # Observation, nature journal
    history = "history"                 # Story-based history & geography
    language_arts = "language_arts"     # Narration, copywork, grammar
    science = "science"                 # Botany, zoology, earth science
    art_music = "art_music"             # Composer & artist study
    saints = "saints"                   # Saints, catechism, virtue formation (Catholic-tradition module)
    scripture = "scripture"             # Bible heroes, memory verses, doctrine — denominationally-configurable
    latin = "latin"                     # Latin rooted in the shared Christian vocabulary — see services/latin_catalog.py
    greek = "greek"                     # Koine Greek, the New Testament's own language — see services/greek_catalog.py
    logic = "logic"                     # Reasoning — 3-5 informal, 6-8 formal; NEVER K-2, see services/logic_catalog.py
    free_study = "free_study"           # Child-directed exploration
    spanish = "spanish"                 # Explicit modern-language instruction
    computing = "computing"             # Computing and source-critical research
    movement_health = "movement_health" # Adapted movement and health literacy


# The subjects with a tracked mastery outcome: the five the learning
# guarantee names and the site's curriculum lists as "Tracked toward a
# mastery outcome". Only these are ever offered as mastery "in progress" to
# pick up again (owner direction 2026-11-29: Morning Time does not
# constitute mastery, and neither do the faith subjects, which are never
# scored). Mirrored in demo/src/api.ts and checked by
# tests/test_site_subject_facts.py and tests/test_demo_parent_setup.py.
MASTERY_SUBJECTS = frozenset({
    Subject.mathematics, Subject.language_arts, Subject.living_books,
    Subject.science, Subject.nature_study,
})


SUBJECT_DURATIONS = {
    Subject.morning_time: 20,
    Subject.living_books: 25,
    Subject.mathematics: 20,
    Subject.nature_study: 20,
    Subject.history: 20,
    Subject.language_arts: 15,
    Subject.science: 20,
    Subject.art_music: 15,
    Subject.saints: 15,
    Subject.scripture: 15,
    # Deliberately the shortest block in the curriculum. A Latin session is
    # a handful of words met properly, not a class period — and at K-2 it
    # is purely oral (see services/latin_catalog.py's _STAGE_METHOD), where
    # ten minutes is already generous.
    Subject.latin: 10,
    # Same 10 minutes as Latin, and for the same reason — a few words or
    # letters met properly, not a class period. A family running both gets
    # 20 minutes of classical language a day, which is already more than
    # most K-12 homeschool days give it.
    Subject.greek: 10,
    # Longer than the language blocks: a single argument judged properly
    # needs the student to reason out loud, be wrong, and be walked back
    # through it. That doesn't compress the way a vocabulary word does.
    Subject.logic: 15,
    Subject.free_study: 20,
    Subject.spanish: 20,
    Subject.computing: 20,
    Subject.movement_health: 20,
}

SUBJECT_LABELS = {
    Subject.morning_time: "Morning Time",
    Subject.living_books: "Living Books",
    Subject.mathematics: "Mathematics",
    Subject.nature_study: "Nature Study",
    Subject.history: "History & Geography",
    Subject.language_arts: "Language Arts",
    Subject.science: "Science",
    Subject.art_music: "Art & Music",
    Subject.saints: "Saints & Catechism",
    Subject.scripture: "Scripture & Bible Study",
    Subject.latin: "Latin & Christian Foundations",
    Subject.greek: "Greek & New Testament Foundations",
    Subject.logic: "Logic",
    Subject.free_study: "Free Study",
    Subject.spanish: "Spanish",
    Subject.computing: "Computing & Research",
    Subject.movement_health: "Movement & Health Literacy",
}


# The name Bede SAYS OUT LOUD, per locale.
#
# SUBJECT_LABELS above is English and reaches the prompt as
# "CURRENT SUBJECT: Morning Time" (services/ai_service.py's
# _build_subject_prompt). In a Spanish session the model read that as the
# subject's name and echoed it verbatim mid-sentence — a real reported
# defect: the picker said "Tiempo Matutino" and Bede said "Hoy en Morning
# Time vamos a comenzar juntos". Native-language generation cannot fix what
# it was handed in English.
#
# So the prompt gets the name in the session's own language and there is no
# English string left for the model to echo. Keyed by locale; a locale with
# no entry falls back to English, which is the honest default rather than a
# machine translation invented at request time.
SUBJECT_LABELS_BY_LOCALE: Dict[str, Dict[Subject, str]] = {
    "es": {
        Subject.morning_time: "Tiempo Matutino",
        Subject.living_books: "Libros Vivos",
        Subject.mathematics: "Matemáticas",
        Subject.nature_study: "Estudio de la Naturaleza",
        Subject.history: "Historia y Geografía",
        Subject.language_arts: "Artes del Lenguaje",
        Subject.science: "Ciencias",
        Subject.art_music: "Arte y Música",
        Subject.saints: "Santos y Catecismo",
        Subject.scripture: "Escritura y Estudio Bíblico",
        Subject.latin: "Latín y Fundamentos Cristianos",
        Subject.greek: "Griego y Fundamentos del Nuevo Testamento",
        Subject.logic: "Lógica",
        Subject.free_study: "Estudio Libre",
        Subject.spanish: "Español",
        Subject.computing: "Informática e Investigación",
        Subject.movement_health: "Movimiento y Educación para la Salud",
    },
}


def subject_label(subject: Subject, locale: str = "en") -> str:
    """The subject's name in the language of the session it appears in."""
    return SUBJECT_LABELS_BY_LOCALE.get(locale, {}).get(subject, SUBJECT_LABELS[subject])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class LessonResume(BaseModel):
    """
    One subject's "pick up where we left off" note, written by the parent
    before the day's session — the curriculum director telling Bede exactly
    where they and the child stopped, so the subject resumes mid-thread
    instead of opening as though the material were new.

    `subject` is a Subject enum member, which is the whole enforcement of
    "if it isn't a subject Bede teaches, it can't be introduced": a note can
    only ever attach to one of the subjects in the curriculum, never to
    an arbitrary parent-invented topic. SessionConfig's validator narrows
    that further to subjects actually scheduled for this student today.

    The free-text fields are parent-supplied context, so they take the same
    route every other parent field does — services/ai_service.py's
    _sanitize_parent_field (HTML, injection phrasing, credential shapes) on
    the way into the prompt, and no authority over Bede's rules once there
    (see _lesson_resume_note).
    """
    subject: Subject
    # Where the last lesson actually stopped — the one required field; a
    # resume note with nothing to resume from is just noise in the prompt.
    stopped_at: str = Field(..., min_length=1, max_length=300)
    # What the parent wants taken up next, if they have something specific
    # in mind. Left unset, Bede decides the next step itself.
    next_step: Optional[str] = Field(default=None, max_length=300)
    # Where the child struggled last time, so Bede can slow down there
    # rather than rediscovering the difficulty from scratch.
    sticking_point: Optional[str] = Field(default=None, max_length=300)
    # ISO date (YYYY-MM-DD) of the lesson being resumed, so Bede can tell a
    # thread picked up this morning from one dropped three weeks ago. Kept a
    # string rather than a date so config dicts stay JSON-serializable for
    # encrypt_json (core/encryption.py).
    recorded_on: Optional[str] = Field(default=None, max_length=10)


SUBJECT_CORE_AREAS.update({
    Subject.language_arts: ["phonics_language", "writing_composition"],
    Subject.mathematics:   ["mathematics"],
    Subject.living_books:  ["reading_literature", "writing_composition"],
    Subject.science:       ["science"],
    Subject.nature_study:  ["science"],
})


def clean_display_name(value: str) -> str:
    """A first name or nickname for display, never a key. Clean, never reject:
    markup and prompt-structure characters and control characters are dropped,
    whitespace is collapsed, and anything left past the cap is cut."""
    spaced = "".join(" " if ch.isspace() else ch for ch in str(value or ""))  # a newline separates words
    kept = "".join(ch for ch in spaced if ch.isprintable() and ch not in '<>{}[]`\\')
    return " ".join(kept.split())[:50]


#: The longest name respelling kept (voice-service/server.py's MAX_SAY_CHARS).
NAME_PRONUNCIATION_MAX_CHARS = 60


def clean_name_pronunciation(value) -> str:
    """How to say a name, as a plain respelling ("JAH-nee"). Clean, never
    reject: only letters, hyphens between syllables, spaces between words and
    an apostrophe are kept; anything else is dropped, runs of hyphens or
    spaces are joined, and anything past the cap is cut."""
    kept = "".join(ch if (ch.isalpha() or ch in "-'’") else " " if ch.isspace() else ""
                   for ch in str(value or ""))
    words = [re.sub(r"-{2,}", "-", w).strip("-'’") for w in kept.split()]
    return " ".join(w for w in words if w)[:NAME_PRONUNCIATION_MAX_CHARS].strip(" -'’")


#: The learning sprint lengths an adult can pick (mirrored in gradeTimer.ts).
SPRINT_MINUTES_OPTIONS = (20, 30, 60)

#: K-2 handwriting practice (docs/K2_PRACTICE.md §5.2): the letter shapes a
#: family teaches, so Bede never shows a different form from the one used at
#: home (decision 40(c), owner ruling 2026-11-29). The first is the default:
#: pre-cursive, an italic-style print that leads into cursive. Each style is
#: its own stroke data (services/k2_practice/handwriting_strokes.json), and
#: services/k2_practice/handwriting.py's SCRIPTS is asserted equal to this.
HANDWRITING_SCRIPTS = ("pre_cursive", "ball_and_stick", "continuous_stroke")
DEFAULT_HANDWRITING_SCRIPT = HANDWRITING_SCRIPTS[0]


class Grade8CurriculumSelection(BaseModel):
    """Adult-selected instructional position, never inferred mastery."""
    model_config = {"extra": "forbid"}
    release_id: Literal["bede-grade8-2026-accepted"] = "bede-grade8-2026-accepted"
    week: int = Field(ge=1, le=36, strict=True)
    pathway: Literal["foundations", "algebra"]
    lesson_id: Optional[str] = Field(default=None, min_length=1, max_length=120)


class UpperCurriculumSelection(BaseModel):
    """Adult-selected Grades 9-12 week (grade comes from the learner plan), never inferred mastery."""
    model_config = {"extra": "forbid"}
    release_id: Literal["bede-upper-2026-reviewed"] = "bede-upper-2026-reviewed"
    week: int = Field(ge=1, le=36, strict=True)
    lesson_id: Optional[str] = Field(default=None, min_length=1, max_length=120)


class OratorPassage(BaseModel):
    """A passage a parent pastes for Orator's Studio (services/orators_studio.py).
    Shown to the child only; it never reaches a prompt. `kind` says whether a
    rehearsal of it is checked word by word and recorded ("recitation") or
    neither ("prayer_or_scripture": Bede never measures a child's faith)."""
    model_config = {"extra": "ignore"}
    title: str = ""
    text: str = ""
    kind: Literal["recitation", "prayer_or_scripture"] = "recitation"

    @field_validator("kind", mode="before")
    @classmethod
    def _clean_kind(cls, value):
        return value if value in ("recitation", "prayer_or_scripture") else "recitation"


# ── Today's plan ─────────────────────────────────────────────────────────────
# A dated, optional change to one day: subjects in today's order, a focus line
# per subject, the parent's own off-screen activities and a note the child
# reads. It is stored inside the learner's saved plan and only applies on its
# own date. It never changes the parent's time limit, and nothing about it is
# scored or recorded. Activities and the note never reach a prompt.
TODAY_MAX_ITEMS = 16
TODAY_TITLE_MAX = 120
TODAY_FOCUS_MAX = 300
TODAY_NOTE_MAX = 500
TODAY_MIN_MINUTES, TODAY_MAX_MINUTES = 5, 60
TODAY_ACTIVITY_MINUTES = 15
# Subjects and activities together; breaks are extra. The route refuses more.
TODAY_MAX_TOTAL_MINUTES = 150
_TODAY_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
_TODAY_COURSE_SUBJECTS = (Subject.spanish, Subject.computing, Subject.movement_health)


def _clean_today_text(value, cap: int) -> str:
    """Clean, never reject (the same shape as clean_display_name)."""
    spaced = "".join(" " if ch.isspace() else ch for ch in str(value or ""))
    kept = "".join(ch for ch in spaced if ch.isprintable() and ch not in "<>{}[]`\\")
    return " ".join(kept.split())[:cap].strip()


def _clean_today_items(value) -> list[dict]:
    items: list[dict] = []
    subjects: set[Subject] = set()
    ids: set[str] = set()

    def minutes(raw, default: int) -> int:
        if not isinstance(raw, int) or isinstance(raw, bool):
            raw = default
        return min(TODAY_MAX_MINUTES, max(TODAY_MIN_MINUTES, raw))

    for raw in value if isinstance(value, list) else []:
        if isinstance(raw, BaseModel):
            raw = raw.model_dump()
        if not isinstance(raw, dict):
            continue
        if raw.get("kind") == "subject":
            try:
                subject = Subject(raw.get("subject"))
            except ValueError:
                continue
            if subject in subjects:
                continue
            subjects.add(subject)
            items.append({
                "kind": "subject", "subject": subject,
                "focus": _clean_today_text(raw.get("focus"), TODAY_FOCUS_MAX),
                "minutes": minutes(raw.get("minutes"), SUBJECT_DURATIONS.get(subject, TODAY_ACTIVITY_MINUTES)),
            })
        elif raw.get("kind") == "activity":
            title = _clean_today_text(raw.get("title"), TODAY_TITLE_MAX)
            if not title:
                continue
            item_id = raw.get("id")
            if not isinstance(item_id, str) or not _TODAY_ID.fullmatch(item_id) or item_id in ids:
                item_id = uuid4().hex[:12]
            ids.add(item_id)
            items.append({
                "kind": "activity", "title": title, "id": item_id,
                "minutes": minutes(raw.get("minutes"), TODAY_ACTIVITY_MINUTES),
            })
    items = items[:TODAY_MAX_ITEMS]
    # Art & Music is part of every day (the same owner ruling as a saved plan).
    if not any(i.get("subject") == Subject.art_music for i in items):
        items = items[:TODAY_MAX_ITEMS - 1] + [{
            "kind": "subject", "subject": Subject.art_music, "focus": "",
            "minutes": TODAY_ACTIVITY_MINUTES,
        }]
    return items


class TodayItem(BaseModel):
    model_config = {"extra": "ignore"}
    kind: Literal["subject", "activity"]
    subject: Optional[Subject] = None   # subject items only
    focus: str = ""                     # subject items only; the child sees it
    title: str = ""                     # activity items only
    id: str = ""                        # activity items only; key for the device tick
    minutes: int = TODAY_ACTIVITY_MINUTES


class TodayPlan(BaseModel):
    model_config = {"extra": "ignore"}
    date: str                           # "YYYY-MM-DD", the parent's device date
    items: List[TodayItem] = Field(default_factory=list, validate_default=True)
    child_note: str = ""

    @field_validator("date", mode="before")
    @classmethod
    def _iso_date(cls, value):
        return date.fromisoformat(str(value)).isoformat()

    @field_validator("items", mode="before")
    @classmethod
    def _clean_items(cls, value):
        return _clean_today_items(value)

    @field_validator("child_note", mode="before")
    @classmethod
    def _clean_note(cls, value):
        return _clean_today_text(value, TODAY_NOTE_MAX)


class TodayPlanRequest(BaseModel):
    date: date                 # a malformed date may 422; it is not free text
    items: list = Field(default_factory=list)   # cleaned through TodayPlan
    child_note: str = ""


class SessionConfig(BaseModel):
    student_name: str = Field(..., min_length=1, max_length=50)
    # What an adult wants the learner called: a corrected spelling or a
    # nickname. Optional and never required. It is a DISPLAY value only:
    # student_name stays the stable handle every stored record, route and
    # cache is keyed by, so setting or changing this moves no data.
    preferred_name: str = Field(default="", max_length=50)

    @field_validator("preferred_name", mode="before")
    @classmethod
    def _clean_preferred_name(cls, v):
        return clean_display_name(v)

    @property
    def display_name(self) -> str:
        """How the learner is addressed in greetings, lessons, feedback and
        summaries: the preferred name when an adult set one, else student_name."""
        return self.preferred_name or self.student_name

    # How Bede's VOICE should say the learner's name, as a plain respelling an
    # adult types ("JAH-nee"). Optional, cleaned never rejected. Used only
    # by the voice when it speaks that name (the app sends it with each
    # /tutor/speak line); it never reaches a prompt or anything stored about
    # the child beyond this saved plan. See docs/VOICE_SETUP.md.
    name_pronunciation: str = Field(default="", max_length=NAME_PRONUNCIATION_MAX_CHARS)
    # How long Bede thinks before each reply (services/reasoning_policy.py),
    # read only by a local reasoning model and never above medium. "auto"
    # chooses turn by turn; "quicker" is low for every reply; "deeper" is
    # medium for every reply, except that a sitting whose replies run slow
    # drops to low until they are quick again. deeper_replies is the earlier
    # on/off form of "deeper" and is kept in step with it.
    reply_depth: Literal["auto", "quicker", "deeper"] = "auto"
    deeper_replies: bool = False
    # Whether the learner may choose "Answer faster" or "Think longer" for
    # their own sitting, which then outranks reply_depth. On by default.
    student_reply_choice: bool = True

    @field_validator("reply_depth", mode="before")
    @classmethod
    def _clean_reply_depth(cls, v):
        return v if v in ("auto", "quicker", "deeper") else "auto"

    @model_validator(mode="after")
    def _sync_deeper_replies(self):
        if self.deeper_replies and self.reply_depth == "auto":
            self.reply_depth = "deeper"
        self.deeper_replies = self.reply_depth == "deeper"
        return self

    @field_validator("name_pronunciation", mode="before")
    @classmethod
    def _clean_name_pronunciation(cls, v):
        return clean_name_pronunciation(v)
    grade: str = Field(..., description="e.g. '3' or 'K'")
    grade_stage: GradeStage
    # Biological sex, not a separate "gender identity" concept — consistent
    # with Bede's classical natural-law formation (docs/CONSTITUTION.md).
    # Optional for an English-only deployment, where it's never asked for or
    # used. Required by routers/pod.py's save_pod_configs whenever LOCALE is
    # a non-English value: Spanish, Italian, and Polish all need this for
    # grammatically correct address ("bienvenido"/"bienvenida", and in
    # Polish even past-tense verb agreement) — see
    # services/ai_service.py's _locale_directive and docs/LOCALIZATION.md.
    # Every locale currently supported happens to be a grammatically
    # gendered language; a future non-gendered addition (Tagalog, from the
    # original locale list, has no grammatical gender at all) would need
    # this requirement revisited rather than assumed to still apply.
    sex: Optional[Literal["male", "female"]] = None
    subjects: List[Subject] = Field(
        default=[
            Subject.morning_time,
            Subject.living_books,
            Subject.mathematics,
            Subject.nature_study,
            Subject.history,
            Subject.language_arts,
        ]
    )
    lesson_focus: Optional[str] = None       # Parent's note for today
    faith_emphasis: Optional[str] = None     # Scripture or virtue focus
    current_unit: Optional[str] = None       # e.g. "Ancient Egypt", "Fractions"
    grade8_curriculum: Optional[Grade8CurriculumSelection] = None
    upper_curriculum: Optional[UpperCurriculumSelection] = None
    # Today's plan (see TodayPlan above). Written only by PUT/DELETE
    # /pod/today/{student}; a Setup save never writes it.
    today: Optional[TodayPlan] = None

    @field_validator("today", mode="before")
    @classmethod
    def _clean_today(cls, value):
        """A stored plan never fails to load: an unusable value is no plan."""
        if isinstance(value, TodayPlan):
            return value
        if not isinstance(value, dict):
            return None
        try:
            date.fromisoformat(str(value.get("date")))
        except ValueError:
            return None
        return value

    def today_for(self, day: Optional[date]) -> Optional[TodayPlan]:
        if day is None or self.today is None or self.today.date != day.isoformat():
            return None
        return self.today

    def today_focus(self, subject: Subject, day: Optional[date]) -> str:
        plan = self.today_for(day)
        return next((i.focus for i in plan.items if i.subject == subject), "") if plan else ""

    def for_today(self, day: Optional[date]) -> "SessionConfig":
        """This plan with today's subjects, in today's order, on today's date."""
        plan = self.today_for(day)
        subjects = [i.subject for i in plan.items if i.kind == "subject"] if plan else []
        return self.model_copy(update={"subjects": subjects}) if subjects else self

    def with_today_subjects_added(self, day: date) -> "SessionConfig":
        """The standing subjects plus any added for today, so a practice round
        opened in one of them is served. One day either way on purpose: in a
        US evening the server's UTC date is a day ahead of the family's."""
        if self.today is None or abs((date.fromisoformat(self.today.date) - day).days) > 1:
            return self
        added = [i.subject for i in self.today.items
                 if i.kind == "subject" and i.subject not in self.subjects]
        return self.model_copy(update={"subjects": [*self.subjects, *added]}) if added else self

    @model_validator(mode="after")
    def _validate_grade8_curriculum(self):
        course_subjects = {Subject.spanish, Subject.computing, Subject.movement_health}
        if self.grade8_curriculum is not None and self.upper_curriculum is not None:
            raise ValueError("Choose one curriculum release for a learner plan")
        if (course_subjects.intersection(self.subjects) and self.grade8_curriculum is None
                and self.upper_curriculum is None):
            raise ValueError("Course subjects require an explicit adult-selected curriculum")
        if self.upper_curriculum is not None:
            from services.upper_curriculum_service import validate_selection as validate_upper, lesson as upper_lesson
            validate_upper(self.upper_curriculum, self.grade)
            # A tablet's `subjects` is today's list on a today day, which may
            # leave the selected lesson's subject out; a Setup save carries no
            # `today`, so it is checked as before.
            if self.upper_curriculum.lesson_id and self.today is None:
                if upper_lesson(self.upper_curriculum.lesson_id)["subject"] not in {s.value for s in self.subjects}:
                    raise ValueError("Enable the selected lesson's subject in the adult plan")
        if self.grade8_curriculum is not None:
            from services.grade8_curriculum_service import validate_selection, load, STRAND_SUBJECT
            validate_selection(self.grade8_curriculum, self.grade)
            if self.grade8_curriculum.lesson_id and self.today is None:
                lesson = load()["lessons"][self.grade8_curriculum.lesson_id]
                if STRAND_SUBJECT[lesson["strand"]] not in {s.value for s in self.subjects}:
                    raise ValueError("Enable the selected lesson's subject in the adult plan")
        return self
    # Optional, short label for the family's own church tradition (e.g.
    # "Baptist", "Non-denominational", "Catholic", "Eastern Orthodox") — sets
    # framing guidance for Scripture & Bible Study / Saints & Catechism
    # content (see services/ai_service.py's _faith_tradition_note), never a
    # basis to rule on the family's beliefs (docs/CONSTITUTION.md). A real
    # parent sets this directly in ParentSetup.tsx's optional "session
    # context" panel, shown only once Scripture or Saints is enabled for
    # that student — their own subject selection already signals which
    # module applies, this just refines the framing within it. The public
    # demo populates it via its own optional intake note instead (see
    # DemoCodeRequest.faith_tradition and CLAUDE.md's "Continuing Mastery
    # (demo)" section), since the demo shows both faith subjects to every
    # visitor regardless of background.
    faith_tradition: Optional[str] = Field(default=None, max_length=60)
    # Parent's preferred Bible translation (see BIBLE_TRANSLATIONS above),
    # so Bede's own quoting/paraphrasing of Scripture in Scripture & Bible
    # Study, Saints & Catechism, and Morning Time aligns with the wording
    # the family already reads at home, rather than defaulting to whichever
    # translation Bede's own training happens to favor. Set alongside
    # faith_tradition in ParentSetup.tsx's optional "session context" panel
    # (see services/ai_service.py's _bible_translation_note). Not a closed
    # enum here — an unrecognized value is simply not one of the picker's
    # options, and the field is free enough to still be forward-compatible
    # with a translation added to BIBLE_TRANSLATIONS later without a schema
    # change.
    bible_translation: Optional[str] = Field(default=None, max_length=40)
    # Curriculum publishers/resources the family already uses alongside
    # Bede (see CURRICULUM_RESOURCE_SUGGESTIONS above) — up to 6 short
    # entries, cleaned/deduped by _validate_curriculum_resources below, same
    # "cap + clean, never reject" convention term_mastery_topics already
    # uses. Framing guidance only (see services/ai_service.py's
    # _curriculum_resources_note): Bede aligns terminology/approach where
    # it naturally overlaps with a named resource's own known method, but
    # never claims to reproduce that publisher's specific proprietary
    # lesson content — unlike data/catechism/faith_and_life.json, there is
    # no sourced, verified scope-and-sequence backing these names, so
    # treating them as anything beyond a name to align tone with would risk
    # fabricating claims about content Bede was never actually given.
    curriculum_resources: List[str] = Field(default_factory=list)
    # A family's or school's own character-formation framework — the
    # virtues they want Bede to notice and weave into ordinary subject
    # dialogue (see CHARACTER_VIRTUE_SUGGESTIONS above and
    # services/ai_service.py's _character_virtues_note). Framing guidance
    # only, like curriculum_resources — and, like learning_support, never
    # a metric: see _character_virtues_note for why Bede never scores,
    # tracks, or tells a child which virtue they did or didn't show in a
    # moment. Same "clean, never reject" convention as
    # curriculum_resources/learning_support above; capped higher (12)
    # since a family may list both a school's own named program (commonly
    # six to eight virtues) and a few of their own.
    character_virtues: List[str] = Field(default_factory=list)
    # What helps THIS child, stated by the parent — never inferred by Bede,
    # and never a diagnosis. See LEARNING_SUPPORT_SUGGESTIONS above and
    # services/ai_service.py's _learning_support_note for the governing
    # rules; docs/PARENT_SETUP.md for how it is put to a parent.
    #
    # WHY PARENT-DECLARED AND NOT INFERRED. Deciding a child needs support
    # is a judgment about that child, and the two ways to reach it are a
    # qualified evaluator or the parent who lives with them. Bede is
    # neither. It can notice a pattern and say so (see the reading-strands
    # observation in docs/PARENT_SETUP.md), but the standing decision about
    # what a child needs is not one this software makes — the same
    # authority_order the constitution states, where the parent is the
    # child's primary educator.
    #
    # Same "clean, never reject" convention as curriculum_resources above.
    learning_support: List[str] = Field(default_factory=list)
    voice_required: bool = True              # False for mute students (PIN-only auth)

    # The session's hard stop, in minutes — on by default and there by
    # design: the session concludes automatically when it's reached. 2-hour
    # default; a parent (behind the parent password) may raise it, but the
    # schema ceiling means no stored value can ever exceed 4 hours. Configs
    # saved before this field existed load as the 2-hour default. A
    # mandatory 10-minute break runs after every hour of session time
    # regardless of this value (frontend gradeTimer.ts).
    session_cap_minutes: int = Field(default=120, ge=30, le=240)
    # Parent-set cap on total on-screen tutoring minutes before a mandatory
    # eye-rest break is inserted, independent of the grade-based block/break
    # cycle. None = no additional cap.
    screen_time_limit_minutes: Optional[int] = Field(default=None, ge=15, le=480)
    # Length of the mandatory break once the cap is reached. 30-minute floor
    # enforced here so a weaker value can never be saved, even if the client
    # is bypassed.
    eye_rest_break_minutes: int = Field(default=30, ge=30, le=120)
    # Remembers the child's own last choice for Bede's spoken narration (the
    # mute/unmute button in SocraticChat.tsx) — distinct from voice_required
    # above, which is about login voice-biometric verification, not TTS
    # output. Updated via PATCH /pod/configs/{student_name}/voice-narration
    # (routers/pod.py), reachable by the child themselves, not just the parent.
    voice_narration_enabled: bool = True
    # Parent-side lock on the chat appearance picker (background theme +
    # bubble color). When True, the child's session hides the picker
    # entirely — whatever look the device already has stays put. For
    # children who find open-ended customization a distraction magnet
    # (ADD/ADHD tendencies especially), choice happens with the parent,
    # not mid-lesson. A parent-role session still sees the picker.
    appearance_locked: bool = False

    # ── How the text itself is presented ─────────────────────────────────
    #
    # SessionConfig.learning_support reaches the PROMPT and nothing else — it
    # changes what Bede SAYS. It cannot change what the screen looks like, so
    # a parent who typed "bigger text with more space between the letters" got
    # nothing at all. For a child whose obstacle is decoding the text rather
    # than understanding the lesson, that is most of the accommodation
    # missing. These three fields are that half, and they are deliberately
    # NOT a "dyslexia mode": naming a setting after a condition would make
    # this software hold a diagnosis, which _learning_support_note's own
    # rules forbid, and it would fit two children with the same diagnosis
    # equally badly. See docs/ACCESSIBILITY_RESEARCH.md for what each of
    # these is and is not supported by.
    #
    # Parent-set and per-student, unlike useChatTheme's background/bubble
    # colours — those are the CHILD's own choice, per-device, for fun. These
    # travel with the student to whatever tablet they sit at.

    #: Extra space between LETTERS. The best-evidenced of the three by a
    #: wide margin (Zorzi et al. 2012, PNAS: doubled accuracy and >20% faster
    #: reading in dyslexic 8-14 year olds, replicated across Italian and
    #: French) — and note the published critique of it argues the benefit may
    #: belong to poor readers generally rather than to dyslexia specifically,
    #: which is an argument FOR offering it as a plain setting rather than
    #: behind a diagnosis. "normal" is today's rendering, byte for byte.
    letter_spacing: Literal["normal", "wide", "wider"] = "normal"

    #: Space between LINES. Weaker evidence than letter spacing and honestly
    #: labelled as such — general readability guidance rather than a measured
    #: effect for this population.
    line_spacing: Literal["normal", "relaxed", "loose"] = "normal"

    #: There is deliberately NO text-size field here. `useTextScale`/
    #: `TextSizeControl` already offer it in both the app and the demo, as a
    #: floating control on every screen scaling the ROOT font size 87.5%-200%
    #: (WCAG 2.1 SC 1.4.4) — which scales every rem-based size in the product,
    #: not the handful of elements a per-student setting could reach. One
    #: shipped here in #486 without checking for the control that already
    #: existed, and was removed rather than left as a weaker duplicate. See
    #: decision register entry 24.


    #: Offer the optional 20-minute break rhythm regardless of grade.
    #: utils/gradeTimer.ts's getSuggestedBreak gates that rhythm on K-3, so a
    #: twelve-year-old whose parent knows they need it structurally could not
    #: have it. This REMOVES AN AGE GATE ON A PARENT'S CHOICE — it is not a
    #: claim that more breaks improve attention, which the ADHD literature
    #: does not straightforwardly support (see docs/ACCESSIBILITY_RESEARCH.md
    #: §5). Cannot shorten, skip, delay, or extend past the mandatory hourly
    #: break; it only makes the existing suggestion reachable.
    frequent_break_offers: bool = False
    #: The learning sprint chosen for this learner, in minutes: 20, 30 or 60
    #: (docs/GLOSSARY.md). None keeps the usual rhythm for the grade. The app
    #: offers a pause at the end of each sprint; a 60-minute sprint offers
    #: none, since the required hourly break already ends it. It cannot
    #: shorten, skip or delay that break, and it never reaches a prompt:
    #: Bede does not time or hurry a child.
    sprint_minutes: Optional[int] = None

    @field_validator("sprint_minutes", mode="before")
    @classmethod
    def _clean_sprint_minutes(cls, value):
        """Clean, never reject: anything but 20, 30 or 60 means "not set"."""
        if isinstance(value, bool):
            return None
        return value if value in SPRINT_MINUTES_OPTIONS else None

    #: Essay Studio (docs/ESSAY_STUDIO.md): the grade at which this student's
    #: rhetoric stage begins; grades below it are the logic stage, which
    #: decides which essay exercises they may start. Classical schools draw
    #: this line differently, so it is a parent setting with a conservative
    #: default (None means grade 9). Never reaches a prompt as a label.
    essay_rhetoric_from_grade: Optional[int] = None
    # Art & Music's Shakespeare recitation: the passage the parent picked
    # (services/shakespeare_catalog.py). Cleaned, never rejected: an unknown
    # id, or one not offered for this grade, becomes None, and None means the
    # catalog's default for the grade.
    recitation_passage: Optional[str] = None
    #: Orator's Studio: passages the parent pastes for this student to rehearse
    #: aloud (services/orators_studio.py). Cleaned, never rejected: markup and
    #: control characters are dropped, an entry with no text is dropped, an
    #: untitled one is named by its first words, and the list is capped at
    #: six. Shown to the child only; never part of a prompt.
    orator_passages: List[OratorPassage] = Field(default_factory=list)

    #: Essay Studio's readiness gate for grades 3-5 (docs/ESSAY_STUDIO.md,
    #: "Grades 3-5"): the parent confirms the student tells a piece back
    #: fluently, writes comfortably, and spells well enough to be understood.
    #: Until then the student keeps to narration in the ordinary lessons.
    #: Grades 6-12 are unaffected by it.
    essay_ready_to_write: bool = False

    #: Keep this child's lesson conversations for the parent's own review
    #: (routers/transcripts.py, docs/DATA_RETENTION.md). Off by default for
    #: every student, new and existing: nothing is saved unless a parent
    #: turns this on. The server reads the SAVED value on every save, never
    #: the copy a tablet sent, and a saved conversation is deleted after
    #: routers/transcripts.RETENTION_DAYS (90) days. Turning it off stops new
    #: saves; it does not delete what was already saved.
    save_lesson_conversations: bool = False

    @field_validator("orator_passages", mode="before")
    @classmethod
    def _clean_orator_passages(cls, value):
        """Clean, never reject (see the field's comment)."""
        from services import orators_studio as studio

        if not isinstance(value, list):
            return []
        out, seen = [], set()
        for entry in value:
            if isinstance(entry, OratorPassage):
                entry = entry.model_dump()
            if not isinstance(entry, dict):
                continue
            text = studio.clean_text(entry.get("text"))
            if not text:
                continue
            title = studio.clean_title(entry.get("title")) or " ".join(text.split()[:6])[:studio.MAX_PARENT_TITLE]
            ident = studio.parent_passage_id(title, text)
            if ident in seen:
                continue
            seen.add(ident)
            out.append({"title": title, "text": text, "kind": entry.get("kind")})
            if len(out) >= studio.MAX_PARENT_PASSAGES:
                break
        return out

    @field_validator("essay_rhetoric_from_grade", mode="before")
    @classmethod
    def _clean_essay_rhetoric_from_grade(cls, value):
        """Clean, never reject: anything but a whole grade 6-12 means "not set"."""
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value if 6 <= value <= 12 else None

    #: K-2 practice (docs/K2_PRACTICE.md §4): which practice rounds Bede may
    #: offer this child. "off": none. "approved_only": only practice sets the
    #: parent approved (Practice Coach), so Bede never chooses on its own.
    #: "todays_subjects": Bede may also offer a round from authored content in
    #: a subject already in today's routine. The default is the owner's ruling
    #: of 2026-11-16 (docs/DECISIONS.md entry 40(a)). Parent-set only; it is
    #: checked when the prompt is built and again when the tool runs
    #: (services/ai_service.py's _practice_allowed). Uploaded-quiz practice
    #: still needs the parent's approval whatever this says.
    practice_offers: Literal["off", "approved_only", "todays_subjects"] = "todays_subjects"
    #: The handwriting style Letter Time teaches this child (K-2 only; see
    #: HANDWRITING_SCRIPTS). Parent-set; the practice routes read the SAVED
    #: value, never a tablet's copy. It never reaches a prompt.
    handwriting_script: Literal["pre_cursive", "ball_and_stick", "continuous_stroke"] = DEFAULT_HANDWRITING_SCRIPT

    @field_validator("handwriting_script", mode="before")
    @classmethod
    def _clean_handwriting_script(cls, value):
        """Clean, never reject: anything but a known style means the default."""
        return value if value in HANDWRITING_SCRIPTS else DEFAULT_HANDWRITING_SCRIPT
    # Parent's chosen starting point (see CompanionMode) — how much Bede
    # drives the day versus defers to the family's own books. Purely a
    # behavioral framing layered into the prompt (_companion_mode_note);
    # does NOT itself constrain which subjects can be selected above.
    companion_mode: CompanionMode = CompanionMode.full_plan

    # ── Term schedule & outcomes ──────────────────────────────────────────
    # Mater Amabilis default is a 3-term year; quarterly gives 4. current_term
    # is 1-based and capped by the schedule (validated below).
    term_schedule: TermSchedule = TermSchedule.trimester
    current_term: int = Field(default=1, ge=1, le=4)
    # Parent's chosen mastery outcomes for the current term: up to 3 topics
    # per core area (keys from CORE_AREAS). Exposure to every listed topic is
    # expected across the term; mastery of these named topics is the outcome.
    # Bede steers sessions toward them and records per-topic evidence via
    # assess_narration's term_topic fields.
    term_mastery_topics: dict[str, list[str]] = Field(default_factory=dict)

    # ── Mastery cycle — how often the parent gets an honest read ──────────
    # A term (9-12 weeks) is too coarse to answer "is this on track?", and
    # the learner's guarantee is written in 30 days, so there was nothing
    # between today's session summary and the whole term. This is that
    # middle cadence.
    #
    # It bounds the LOOKING, never the child's work. Deliberately a ROLLING
    # window rather than a numbered sprint with a start date: there is no
    # boundary to hit, nothing resets, nothing rolls over, and no velocity
    # can be computed across cycles. "In the last N days, did this move" is
    # the only question it can answer — which is the question a parent
    # actually has, and is safe to ask about a child in a way "did they
    # finish on time" is not. Nothing here is ever shown to a child (see
    # Progress.tsx, parent-only, same posture as the work ledger).
    #
    # 28 ACTUAL days — calendar days, not days school happened. A family
    # that travels can't fit the usual evidence into 28 calendar days, so
    # travel_mode unlocks a longer window (3-6 weeks) to let the same
    # evidence accumulate. It lengthens the window; it does not pause a
    # clock, and it does not change one thing about how the child is taught.
    travel_mode: bool = False
    mastery_cycle_days: int = Field(default=DEFAULT_MASTERY_CYCLE_DAYS)

    # ── "Meet me where I am" — resuming an interrupted lesson ─────────────
    # At most one note per subject (later duplicates win; see the validator),
    # and only for subjects actually scheduled for this student today —
    # anything else is dropped rather than rejected, so a parent trimming
    # today's subject list never gets a save error over a stale note.
    lesson_resume: List[LessonResume] = Field(default_factory=list, max_length=len(Subject))

    @model_validator(mode="after")
    def _validate_term(self):
        max_term = 3 if self.term_schedule == TermSchedule.trimester else 4
        if self.current_term > max_term:
            self.current_term = max_term
        cleaned: dict[str, list[str]] = {}
        for area, topics in (self.term_mastery_topics or {}).items():
            if area not in CORE_AREAS:
                continue
            kept = [t.strip()[:120] for t in topics if t and t.strip()][:3]
            if kept:
                cleaned[area] = kept
        self.term_mastery_topics = cleaned

        # Mastery-cycle window, same "clean, never reject" shape as above.
        # Travel mode is what UNLOCKS the choice — with it off there is only
        # one honest answer (28 actual days, what the guarantee is written
        # against), so a stale or hand-crafted value is corrected rather
        # than 422'd. With it on the parent picks, and we clamp to 3-6
        # weeks: under three there isn't room for evidence to accumulate,
        # over six it stops being a cadence and becomes the term again.
        if not self.travel_mode:
            self.mastery_cycle_days = DEFAULT_MASTERY_CYCLE_DAYS
        else:
            self.mastery_cycle_days = max(
                TRAVEL_MASTERY_CYCLE_MIN_DAYS,
                min(TRAVEL_MASTERY_CYCLE_MAX_DAYS, self.mastery_cycle_days),
            )
        return self

    @model_validator(mode="after")
    def _validate_curriculum_resources(self):
        """Trims, drops empties, dedupes case-insensitively (keeping the
        first-seen casing), and caps at 6 — the same "clean, never reject"
        shape _validate_term applies to term_mastery_topics, so a client
        sending a slightly malformed list never gets a 422 over a field
        this low-stakes."""
        seen: dict[str, str] = {}
        for entry in self.curriculum_resources or []:
            cleaned = entry.strip()[:60] if entry else ""
            if cleaned and cleaned.lower() not in seen:
                seen[cleaned.lower()] = cleaned
        self.curriculum_resources = list(seen.values())[:6]
        return self

    @model_validator(mode="after")
    def _validate_character_virtues(self):
        """Same clean-never-reject shape as _validate_curriculum_resources
        above — capped at 12 rather than 6, since a family may list both a
        school's own named program (commonly six to eight virtues) and a
        few of their own."""
        seen: dict[str, str] = {}
        for entry in self.character_virtues or []:
            cleaned = entry.strip()[:40] if entry else ""
            if cleaned and cleaned.lower() not in seen:
                seen[cleaned.lower()] = cleaned
        self.character_virtues = list(seen.values())[:12]
        return self

    @model_validator(mode="after")
    def _validate_learning_support(self):
        """Same clean-never-reject shape as _validate_curriculum_resources
        above, and for a sharper reason: a parent describing what helps
        their child is the last person who should meet a 422 over
        whitespace."""
        seen: dict[str, str] = {}
        for entry in self.learning_support or []:
            cleaned = entry.strip()[:80] if entry else ""
            if cleaned and cleaned.lower() not in seen:
                seen[cleaned.lower()] = cleaned
        # Raised from 8 to 10 when the suggestion list above roughly
        # doubled. A child with more than one kind of need should not have
        # to drop a real accommodation to add another. It stays a low
        # number on purpose: _learning_support_note tells Bede to FOLLOW
        # these, and a list long enough to dilute each one is worse than a
        # short list that is actually held.
        self.learning_support = list(seen.values())[:10]
        return self

    @model_validator(mode="after")
    def _validate_recitation_passage(self):
        """Keep only a passage the catalog offers for this grade. Clean,
        never reject: anything else falls back to the grade's default."""
        if self.recitation_passage is not None:
            from services import shakespeare_catalog
            p = shakespeare_catalog.get(self.recitation_passage)
            if p is None or p not in shakespeare_catalog.passages_for_grade(self.grade):
                self.recitation_passage = None
        return self

    @model_validator(mode="after")
    def _validate_logic_stage(self):
        """Logic is not a K-2 subject, and this is where that is actually
        enforced rather than assumed.

        Formal reasoning before the Logic stage is the premature
        abstraction classical education specifically warns against — a
        Grammar-stage child is gathering the world, not auditing it. The UI
        never offers the card to a K-2 student and services/logic_catalog.py
        renders nothing for that stage, but neither of those is a
        server-side guarantee: a hand-rolled request, a saved config from
        before a student's stage was corrected downward, or a future client
        bug would all sail past them.

        "Clean, never reject" — the same shape _validate_term and
        _validate_curriculum_resources use. A parent who somehow submits
        this gets a config without it, not a 422 they can't act on. It runs
        BEFORE _validate_lesson_resume deliberately, so a resume note
        attached to the dropped subject is filtered out by that validator
        in the same pass rather than surviving as an orphan.

        Dropping this can in principle leave `subjects` empty (a K-2 config
        naming logic and nothing else). That is a state the UI cannot
        produce and the parent can immediately fix by picking subjects —
        strictly better than honoring a subject the child shouldn't be
        sitting.
        """
        if self.grade_stage == GradeStage.foundations and Subject.logic in self.subjects:
            self.subjects = [s for s in self.subjects if s != Subject.logic]
        return self

    @model_validator(mode="after")
    def _validate_today_subjects(self):
        """Today's plan keeps to what this learner can be taught: no Logic in
        K-2, course subjects only where the usual plan has them, and a course
        learner can reorder, shorten and focus today but not add a subject
        (clearing the plan mid-lesson would otherwise strand them in one)."""
        if self.today is None:
            return self
        course_learner = self.grade8_curriculum is not None or self.upper_curriculum is not None

        def allowed(item: TodayItem) -> bool:
            s = item.subject
            if s is None:
                return True
            if s == Subject.logic and self.grade_stage == GradeStage.foundations:
                return False
            return s in self.subjects or not (course_learner or s in _TODAY_COURSE_SUBJECTS)

        kept = [i for i in self.today.items if allowed(i)]
        if len(kept) != len(self.today.items):
            self.today = self.today.model_copy(update={"items": kept})
        return self

    @model_validator(mode="after")
    def _validate_lesson_resume(self):
        """One resume note per scheduled subject.

        A note for a subject the child isn't doing today can only confuse
        Bede's opener (it would never be read) or, worse, smuggle context
        into a subject the parent has since dropped — so those are filtered
        out here rather than trusted from the client. Duplicates collapse to
        the last one given, which is what a form that appends edits produces.
        """
        scheduled = set(self.subjects)
        by_subject: dict[Subject, LessonResume] = {}
        for entry in self.lesson_resume:
            if entry.subject in scheduled:
                by_subject[entry.subject] = entry
        self.lesson_resume = list(by_subject.values())
        return self


class VoiceNarrationPreferenceRequest(BaseModel):
    voice_narration_enabled: bool


class PodConfigsRequest(BaseModel):
    configs: List[SessionConfig] = Field(..., min_length=1, max_length=10)
    # Optional parental-consent acknowledgement made at save time. When present
    # it must equal the current notice hash (409 notice_changed otherwise), and
    # consent is recorded for the students being saved. Absent: no change.
    consent_notice_hash: Optional[str] = Field(default=None, max_length=128)
    parent_label: str = Field(default="Parent", min_length=1, max_length=50)
    # The change check (routers/pod.py): for every student this save names
    # that the server already holds, the `config_version` the client read
    # with GET /pod/configs. A student whose stored plan has changed since
    # (another tab or device saved it, the child changed a setting, it was
    # deleted) refuses the whole save with 409 config_changed_elsewhere. A
    # brand-new student has no entry. Absent altogether (an older client):
    # saved as before, with no check, and logged.
    config_versions: Optional[Dict[str, str]] = Field(default=None)

    @field_validator("configs", mode="before")
    @classmethod
    def _setup_never_carries_today(cls, value):
        """Setup never writes today's plan, so it is dropped before the plan
        is checked (the selected-lesson check runs as it always has)."""
        if not isinstance(value, list):
            return value
        return [{**c, "today": None} if isinstance(c, dict) else c for c in value]

    @field_validator("config_versions")
    @classmethod
    def _bound_config_versions(cls, v):
        if v is None:
            return v
        if len(v) > 10:
            raise ValueError("at most 10 config versions")
        for name, token in v.items():
            if not (0 < len(name) <= 50) or not (0 < len(token) <= 64):
                raise ValueError("malformed config version")
        return v


class StoredSessionConfig(SessionConfig):
    """A saved plan as GET /pod/configs returns it: the config plus the
    token the change check compares (routers/pod.py's `config_version`)."""
    config_version: str


#: The most one chat message from a child may hold. It holds a five-minute
#: spoken answer (useHybridVoiceInput.ts's MAX_RECORDING_MS): fast speech is
#: about 200 words a minute, so 1,000 words, at about 5.5 characters a word
#: with its space and punctuation, is about 5,500 characters. Text read out of
#: a narration file goes into the same message, so services/
#: document_extraction.py uses this too. SocraticChat.tsx's
#: MAX_CHILD_MESSAGE_CHARS mirrors it and a test fails if the two disagree.
MAX_CHILD_MESSAGE_CHARS = 6000


class TutorRequest(BaseModel):
    session_config: SessionConfig
    current_subject: Subject
    conversation_history: List[ChatMessage] = []
    child_message: str = Field(..., min_length=1, max_length=MAX_CHILD_MESSAGE_CHARS)
    # Base64 PNG (no "data:image/..." prefix) from the handwriting canvas, sent to
    # Claude as an image so Bede reads the child's actual work instead of a text
    # placeholder. ~8MB base64 ceiling comfortably covers a canvas drawing.
    drawing_image: Optional[str] = Field(default=None, max_length=8_000_000)
    # The child's device clock at login, bucketed client-side (see
    # sessionStore.ts's deriveTimeOfDay) — the server has no reliable way to
    # know the child's timezone otherwise. None for older clients / the
    # sandbox, in which case Bede just doesn't adjust its greeting/prayer
    # framing for time of day.
    local_time_of_day: Optional[Literal["morning", "afternoon", "evening"]] = None
    # The device clock's hour (0-23) at the START of the session, read once
    # alongside local_time_of_day (sessionStore.ts's deriveLocalHour). Only
    # services/devotions_catalog.py reads it, to tell the traditional Angelus
    # hours (about 6, 12 and 18) apart from the three coarse buckets above,
    # and only for a family that named a Catholic tradition. Never the
    # server's clock. None for older clients and the sandbox: nothing changes.
    local_hour: Optional[int] = Field(default=None, ge=0, le=23)
    # The child's device calendar date at login (see sessionStore.ts's
    # deriveLocalDate) — used so the weekly poetry/prayer rotation
    # (services/poetry_catalog.py, services/prayer_catalog.py) picks the
    # week the child's own calendar is actually on, not the server's
    # (which could disagree near a Sunday/Monday boundary if the server
    # runs in a different timezone, e.g. UTC). None for older clients /
    # the sandbox, in which case the catalogs fall back to date.today().
    local_date: Optional[date] = None
    # Minted client-side at startSession() (sessionStore.ts) and sent with
    # every turn. Used ONLY as the key for a session-scoped mastery
    # estimate when settings.retain_mastery_profiles is False — see
    # services/diagnostic_session.py for why the key must be the session
    # rather than the student. Absent from older clients and the sandbox,
    # in which case there is simply nothing to accumulate into.
    session_id: Optional[str] = Field(default=None, max_length=64)
    # The learner's own choice for this sitting: "quicker" or "deeper" (never
    # above medium). Ignored unless the saved plan allows it
    # (SessionConfig.student_reply_choice). Anything else reads as no choice.
    reply_depth: Optional[str] = Field(default=None, max_length=16)

    @field_validator("reply_depth", mode="before")
    @classmethod
    def _clean_child_reply_depth(cls, v):
        return v if v in ("quicker", "deeper") else None
    # Minted client-side once per child turn (services/api.ts's
    # streamTutorChat) and reused by every retry of that same turn, so the
    # server lets exactly one attempt record the child's work — see
    # services/turn_replay.py. Absent from older clients, the sandbox and the
    # demo, in which case every attempt records, as before.
    turn_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    # Seconds left in THIS subject's study block, from the child's own
    # running timer (gradeTimer.ts's getPhase().remainingSecs, which
    # TutorSession.tsx already computes every second to paint the
    # countdown). The server has no clock of its own for this: it never
    # learns when the session started, and SUBJECT_DURATIONS is a planned
    # length rather than a live one.
    #
    # Two consumers, one graceful and one enforcing — services/
    # ai_service.py's _time_remaining_note asks Bede not to start a task
    # the block cannot hold, and services/action_governance.py refuses one
    # if it proposes it anyway. Both treat None as "no budget known" and do
    # nothing, so an older client or the sandbox behaves exactly as before.
    #
    # Advisory, never authoritative: it is a number the client supplies, so
    # it can only ever make Bede MORE conservative about starting long
    # tasks. Nothing security-relevant reads it, and a child sending a
    # dishonest value can at most decline themselves a narration
    # invitation. Clamped non-negative; an absurd value is harmless because
    # every rule keyed on it is a floor rather than a ceiling.
    time_remaining_seconds: Optional[int] = Field(default=None, ge=0, le=86_400)
    # The subject the child was on immediately before this one, in this same
    # sitting. Each subject's conversation history starts empty, so without
    # this Bede cannot know the child has just come from somewhere else: it
    # greeted them afresh ("Good evening!") at every subject and opened each
    # new one as though the lesson were only beginning. None means this is
    # the first subject of the sitting, or an older client that does not
    # send it; both keep today's behaviour of greeting the child.
    previous_subject: Optional[Subject] = None


class NarrationUploadRequest(BaseModel):
    """A narration file exported from a smart pen/notebook app (e.g. inq) —
    see POST /tutor/extract-narration and services/document_extraction.py.
    No file is stored; extraction happens in memory for one request only."""
    filename: str = Field(..., min_length=1, max_length=200)
    content_base64: str = Field(..., min_length=1, max_length=7_000_000)


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    # The learner's name and how the voice should say it (the saved plan's
    # display name and name_pronunciation). Optional; both are cleaned, never
    # rejected, and passed only to the local voice for this one line.
    name: str = Field(default="", max_length=200)
    name_pronunciation: str = Field(default="", max_length=200)

    @field_validator("name", mode="before")
    @classmethod
    def _clean_name(cls, v):
        return clean_display_name(v)

    @field_validator("name_pronunciation", mode="before")
    @classmethod
    def _clean_say(cls, v):
        return clean_name_pronunciation(v)


SANDBOX_PAGE_TEXT_MAX = 24_000


class SandboxChatRequest(BaseModel):
    """
    Parent-only, direct-answer chat for testing/exploring Bede's behavior —
    see routers/sandbox.py. Nothing here is ever persisted: no DB writes, no
    narration assessments, no audit-logged content. sandbox_pin is checked
    on every request rather than once at login, since this doesn't have its
    own session/token — it rides on the parent's existing auth instead.
    """
    sandbox_pin: str = Field(..., min_length=1, max_length=100)
    conversation_history: List[ChatMessage] = []
    message: str = Field(..., min_length=1, max_length=4000)
    # The parent's own live-edited context/instructions for this conversation
    # only — never written to the real per-subject prompts or catalog files
    # that actually drive a child's tutoring session.
    custom_instructions: str = Field(default="", max_length=4000)
    # Text copied from pages the parent uploaded (POST /sandbox/pages). While it
    # is present the reply comes from the same place the pages were read: the
    # local model, or the one cloud provider the parent agreed to.
    page_text: Optional[str] = Field(default=None, max_length=SANDBOX_PAGE_TEXT_MAX)
    route: Optional[Literal["local", "cloud"]] = None
    cloud_consent: bool = False


class SandboxPage(BaseModel):
    # Base64 without a "data:" prefix, as Practice Coach sends a page.
    data: str = Field(..., min_length=8, max_length=35_000_000)


class SandboxPagesRequest(BaseModel):
    """A parent's pages for Ask Bede. Read through Practice Coach's upload path;
    nothing is stored."""
    sandbox_pin: str = Field(..., min_length=1, max_length=100)
    pages: List[SandboxPage] = Field(..., min_length=1, max_length=6)
    route: Optional[Literal["local", "cloud"]] = None
    cloud_consent: bool = False


class ReportSectionsRequest(BaseModel):
    """The weekly report's sections, in order (core/report_settings.py)."""
    sections: List[str] = Field(..., max_length=12)


class ReportLayoutRequest(BaseModel):
    """A parent's request, in their own words, to rearrange the weekly report."""
    sandbox_pin: str = Field(..., min_length=1, max_length=100)
    request: str = Field(..., min_length=1, max_length=600)


class SandboxDemoChatRequest(BaseModel):
    """
    Public-demo preview of the sandbox above — same shape minus sandbox_pin,
    since the demo role's own auth (DEMO_PIN + single-active-session) is the
    gate here instead. See routers/sandbox.py's /demo-chat.
    """
    conversation_history: List[ChatMessage] = []
    message: str = Field(..., min_length=1, max_length=4000)
    custom_instructions: str = Field(default="", max_length=4000)


class ElevationRequest(BaseModel):
    """Step-up to management-plane privilege (P8, core/elevation.py).

    The parent re-presents the password they already used to log in, plus a
    TOTP code if one is enrolled. Deliberately not a second, separate
    "admin password" — one more secret for a family to lose is a worse
    trade than re-typing the one they already know."""
    password: str
    totp_code: str = ""


class ElevationResponse(BaseModel):
    elevated: bool
    expires_at: str
    # Echoed so the frontend can schedule its own re-prompt rather than
    # discovering the expiry by getting a 403 mid-action.
    ttl_seconds: int


class DeviceInfo(BaseModel):
    """One row from core/device_registry.py — see DeviceRecord's own
    docstring for what this does and does not prove."""
    device_id: str
    first_seen_at: str
    last_seen_at: str
    last_role: str
    last_user_agent: str
    revoked: bool
    revoked_at: Optional[str] = None


class OpenSessionInfo(BaseModel):
    """One sign-in the server still accepts (core/open_sessions.py)."""
    role: Literal["parent", "child", "educator"]
    name: Optional[str] = None  # a child's name or an educator's username
    device: str
    since: str
    until: str
    this_device: bool


class LoginRequest(BaseModel):
    role: Literal["parent", "child", "demo_code"]
    credential: str   # password for parent, PIN for child, generated code for demo_code
    # Chosen at the login screen itself (Login.tsx's English/Español toggle) —
    # per-login, not a per-student or deployment-wide setting. Validated
    # against core.config.SUPPORTED_LOCALES at the route (not here, to avoid
    # this module importing core.config) and embedded as a JWT claim, so the
    # rest of that session's requests carry it automatically via
    # core.deps.require_auth's returned payload. See services/ai_service.py's
    # _locale_directive and services/prayer_catalog.py for where it's read.
    locale: str = "en"
    # P9 device revocation (core/device_registry.py, docs/DEVICE_IDENTITY_
    # DESIGN.md's Option C) — a UUID the browser generates once and persists
    # in localStorage, identifying this physical device across logins.
    # Optional and parent/child-only: a caller driving the API directly (or
    # an older client) that omits this simply gets no device tracking for
    # that login, never a rejected one. Never sent for demo_code — that
    # role is anonymous and already carries its own one-time-code identity.
    # max_length matches DeviceRecord.device_id's String(64) column exactly
    # — without this, an oversized value would reach the DB unvalidated and
    # fail as an unhandled DataError (500) instead of a clean 422 here.
    device_id: Optional[str] = Field(default=None, max_length=64)
    # COPPA readiness C-23 (routers/auth.py, hosted_profile only): the
    # per-device token a parent-approved tablet presents on every child
    # sign-in after its first. Absent on self-hosted deployments.
    device_token: Optional[str] = Field(default=None, max_length=128)
    # Per-child PIN (core/child_pin.py): the learner a child is signing in
    # as. Optional and child-only. When the named learner has a PIN of its
    # own, only that PIN signs in as them; otherwise this field changes
    # nothing and the shared CHILD_PIN works exactly as before.
    student_name: Optional[str] = Field(default=None, max_length=100)


class DemoCodeRequest(BaseModel):
    """Optional personalization for a demo session — see POST /auth/demo-code.
    All fields are optional; omitting any keeps the operator's configured
    DEMO_STUDENT_NAME/DEMO_GRADE default for that field (current_unit and
    faith_tradition simply stay unset). student_name, current_unit, and
    faith_tradition are sanitized server-side (see routers/auth.py's
    create_demo_code) since they're free text an anonymous visitor can put
    in front of the model. current_unit is a short "what are we already
    covering at home" note (e.g. "reading Farmer Boy together", "our own
    Ancient Egypt unit") — see core/database.py's DemoCodeUnitNote and
    CLAUDE.md's "Continuing Mastery (demo)" section. faith_tradition is a
    short, optional label for the visiting family's own church tradition
    (e.g. "Baptist", "Catholic", "Non-denominational") — since the demo
    shows every subject, including both Scripture & Bible Study and Saints
    & Catechism, regardless of the visitor's own background (unlike a real
    family, who simply enables the module that fits their own church), this
    lets Bede frame that content consistently with the family's tradition
    rather than assuming one. See core/database.py's DemoCodeFaithNote."""
    student_name: Optional[str] = Field(None, min_length=1, max_length=50)
    grade: Optional[str] = Field(None, max_length=2)
    current_unit: Optional[str] = Field(None, max_length=200)
    faith_tradition: Optional[str] = Field(None, max_length=60)


class DemoParentConfigRequest(BaseModel):
    """The demo's own Parent Setup — see POST /auth/demo-code/config.

    Every field is optional and every one mirrors a real
    ``SessionConfig`` field a parent sets in ``ParentSetup.tsx``, so a
    visitor evaluating Bede configures the same things a family does
    rather than being shown a fixed showcase.

    **This model deliberately declares no validators of its own.** The
    endpoint builds a REAL ``SessionConfig`` from these values and lets its
    validators run — subject list, the clean-never-reject list caps on
    ``curriculum_resources``/``character_virtues``/``learning_support``,
    the K-2 Logic gate, the whole lot. A demo that accepted a configuration
    the product would refuse is a demo of something that does not exist,
    and a second, looser copy of those rules here would be exactly the
    "a fake looser than the real thing" failure this repository has already
    shipped twice.

    Free text still meets ``_sanitize_parent_field`` at prompt-build time,
    as a real parent's own fields do — these come from an anonymous public
    visitor, so that pass matters more here, not less.
    """
    subjects: Optional[List[Subject]] = None
    companion_mode: Optional[CompanionMode] = None
    lesson_focus: Optional[str] = Field(None, max_length=500)
    faith_emphasis: Optional[str] = Field(None, max_length=500)
    current_unit: Optional[str] = Field(None, max_length=200)
    grade8_curriculum: Optional[Grade8CurriculumSelection] = None
    upper_curriculum: Optional[UpperCurriculumSelection] = None
    faith_tradition: Optional[str] = Field(None, max_length=60)
    bible_translation: Optional[str] = Field(None, max_length=40)
    curriculum_resources: Optional[List[str]] = None
    character_virtues: Optional[List[str]] = None
    learning_support: Optional[List[str]] = None
    #: Grades 3-5: the visitor marks their child ready to write in Essay
    #: Studio, as a parent does in Setup (the readiness gate).
    essay_ready_to_write: Optional[bool] = None


class DemoCodeResponse(BaseModel):
    """A freshly minted, one-time 6-digit code — see POST /auth/demo-code.
    Exchanged for a JWT via POST /auth/login (role="demo_code")."""
    code: str


class DiagnosticChatRequest(BaseModel):
    """Direct-answer chat for the demo's mastery-tracking preview — same
    shape as SandboxDemoChatRequest, reachable with the same demo_code
    token the child's own session already has (no separate login). See
    routers/diagnostic.py."""
    conversation_history: List[ChatMessage] = []
    message: str = Field(..., min_length=1, max_length=4000)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    # True when this token is only a "parent_pending" stepping-stone — the
    # parent's password was correct, but an enrolled security key/TOTP code
    # is still required before the real "parent" token is issued.
    mfa_required: bool = False
    mfa_methods: List[Literal["webauthn", "totp"]] = []
    # COPPA readiness C-23: returned exactly once, on the first child sign-in
    # from a device a parent has just approved (hosted_profile only).
    device_token: Optional[str] = None


# ── Parent MFA: FIDO2 security key + TOTP ────────────────────────────────────

class WebAuthnRegisterVerifyRequest(BaseModel):
    credential: dict
    nickname: str = Field(default="", max_length=100)


class WebAuthnAuthVerifyRequest(BaseModel):
    credential: dict


class TotpConfirmRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


class TotpVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


class ChangePasswordRequest(BaseModel):
    """Requires a full parent session (not recovery) — a parent who's
    already logged in changing their password on purpose. See
    ChangePasswordRecoveryRequest for the "I'm locked out" counterpart."""
    current_password: str
    new_password: str = Field(..., min_length=1, max_length=200)


# ── Parent account recovery (routers/recovery.py) ────────────────────────────
# "≥2 of {recovery_secret, totp_code, webauthn_credential}" — exactly which
# fields are set is what determines which factors were attempted; see
# routers/recovery.py's own verify() for the counting logic. All optional
# here since a real request only ever supplies whichever 2 the parent
# actually has.

class RecoveryVerifyRequest(BaseModel):
    # Either shape of the "something you know" factor — a recovery PIN or
    # a recovery code, whichever this parent enrolled (they're mutually
    # exclusive, see services/parent_recovery.py). The backend tries both
    # verify functions; only the one that's actually enrolled can match.
    recovery_secret: Optional[str] = None
    totp_code: Optional[str] = None
    webauthn_credential: Optional[dict] = None


class RecoveryPinEnrollRequest(BaseModel):
    # 6-12 digits — the real strength/pattern check is
    # services/parent_recovery.py's enroll_recovery_pin (pin_is_strong() +
    # its own max-length check); this Field bound just rejects an obviously
    # malformed request before it reaches that logic.
    pin: str = Field(..., min_length=1, max_length=12)


class ChangePasswordRecoveryRequest(BaseModel):
    new_password: str = Field(..., min_length=1, max_length=200)


class SessionSummaryRequest(BaseModel):
    session_config: SessionConfig
    conversation_history: List[ChatMessage]
    subjects_completed: List[Subject]
    duration_minutes: int
    # Same value TutorRequest carries. Only meaningful when the deployment
    # keeps no mastery profile between sessions, where the summary is the
    # ONE moment the session's estimate is reported before being released.
    session_id: Optional[str] = Field(default=None, max_length=64)


class EmailSummaryRequest(BaseModel):
    # Used for exactly one outbound send — never persisted anywhere, not the
    # database, not the audit log. See routers/tutor.py's /email-summary.
    email: EmailStr
    session_config: SessionConfig
    conversation_history: List[ChatMessage]
    subjects_completed: List[Subject]
    duration_minutes: int


class FeedbackRequest(BaseModel):
    """
    Beta feedback from any authenticated role (parent, child, or a public
    demo visitor) routed to the operator's own inbox — see routers/feedback.py.
    Nothing here is persisted server-side beyond the outbound email itself;
    the audit log records only that feedback was submitted, never its content
    or contact_email (same "never log the address" rule as email-summary).

    "plans" reuses this exact same pipeline for a different intent: a demo
    visitor asking about the full-featured version / monthly-annual plans
    (surfaced from the diagnostic preview's quota-exceeded state) rather
    than product feedback — same operator inbox (FEEDBACK_EMAIL), same
    one-outbound-email-and-nothing-persisted contract, just a different
    category label on the email subject so it's easy to triage at a glance.

    "beta_close" is the demo's own end-of-session "help us improve" prompt
    (DemoSummaryScreen, demo/src/App.tsx) — contact_email here is opt-in and
    explicitly gated behind a parent/guardian affirmation client-side before
    the field is even shown, since unlike the rest of this endpoint's
    traffic, a volunteered email address is unambiguous personal
    information, not an anonymized signal.

    "onboarding" is a real beta family's own one-time intake prompt
    (BetaIntakeModal, homeschool-tutor/src/components) shown once, right
    after a parent completes their very first pod setup — "what are you
    hoping Bede helps with," collected before they've used the product at
    all rather than after, unlike every other category here. Same pipeline,
    same contract; just a distinct subject-line prefix (see
    services/email_service.py's _feedback_prefix) so it doesn't read like
    ordinary in-use feedback.

    "beta_survey" is the beta period's structured instrument — a whole set
    of questions rather than one remark — and is the ONE category with more
    than one delivery channel: the two hosted pages on the marketing site
    (site/survey/, site/educators/) and the in-app BetaSurveyModal all post
    under it, deliberately, so their answers pool into a single pile in the
    operator's inbox instead of three that have to be merged by hand. Which
    channel a given response came from is carried in the message body's own
    leading tag line, not in the category. The questions themselves, and
    the rules governing what a survey here may and may not ask (never rate
    a child, never ask about a child's faith), live in docs/BETA_SURVEY.md,
    which is the source of truth all three channels are checked against.
    """
    category: Literal[
        "cx", "ux", "content_quality", "plans", "other",
        "beta_close", "onboarding", "beta_survey",
    ]
    message: str = Field(..., min_length=1, max_length=2000)
    rating: Optional[int] = Field(None, ge=1, le=5)
    contact_email: Optional[EmailStr] = None


# ── Diagnostic engine (mastery profile) ──────────────────────────────────────

class MasteryLevel(str, Enum):
    gap        = "gap"          # P(mastery) < 0.4
    developing = "developing"   # 0.4 <= P < 0.8
    secure     = "secure"       # P >= 0.8

class SkillMasteryView(BaseModel):
    """One sub-skill's rolled-up view for the parent dashboard."""
    skill_id:     str
    label:        str
    domain:       str
    grade_band:   str
    probability:  float = Field(..., ge=0.0, le=1.0)
    level:        MasteryLevel

class DomainMasteryView(BaseModel):
    domain:              str
    average_probability: float = Field(..., ge=0.0, le=1.0)
    level:               MasteryLevel
    skills:              List[SkillMasteryView]

class MasteryProfileSummary(BaseModel):
    """Render-only parent summary. No raw evidence, no transcript."""
    student_name:   str
    subject_area:   str = "mathematics"
    evidence_count: int
    calibration:    bool                       # still in cold-start widening phase
    # Recorded K-2 practice answers in this area (phonics and math). They move the
    # estimate but are not counted in evidence_count; 0 everywhere else.
    practice_answers: int = 0
    domains:        List[DomainMasteryView]
    gaps:           List[SkillMasteryView]     # level == gap, worst first
    next_steps:     List[SkillMasteryView]     # KST fringe — learnable now
    updated_at:     str

class ModelUsage(BaseModel):
    """One model's token totals within a UsageSummary — see core/api_usage.py."""
    model:                  str
    input_tokens:           int
    output_tokens:          int
    cache_creation_tokens:  int
    cache_read_tokens:      int
    calls:                  int
    estimated_cost_usd:     float

class UsageSummary(BaseModel):
    """
    Best-effort Anthropic API token/cost estimate for this BYOK deployment
    — never a bill, console.anthropic.com is the authoritative source.
    student_name is None for the household-wide total (GET /admin/status);
    set to a specific student's name for the per-student breakdown
    (GET /admin/usage/{student_name}).
    """
    student_name:         Optional[str] = None
    total_input_tokens:   int
    total_output_tokens:  int
    total_calls:          int
    estimated_cost_usd:   float
    by_model:             List[ModelUsage]

class AgenticLoopStats(BaseModel):
    """
    Best-effort analytics for stream_tutor_response's bounded tool_result
    loop (services/ai_service.py's _MAX_TOOL_LOOP_ROUNDS) — how often a
    turn actually takes more than one model round-trip, and the added
    latency/cost that implies. See core/api_usage.py's get_loop_stats for
    how "which rows belong to one turn" is approximated (a timestamp-gap
    heuristic, not an exact stored value) — every field here inherits
    that same approximation, which is why this is a trend view, not a
    bill or an audit record.
    """
    window_days:                    int
    turns_analyzed:                 int
    multi_round_turns:              int
    multi_round_pct:                float
    avg_rounds_per_turn:            float
    max_rounds_seen:                int
    round_distribution:             Dict[int, int]
    avg_added_latency_seconds:      float
    max_added_latency_seconds:      float
    extra_round_estimated_cost_usd: float


# How a completed piece of work is scored. Three dimensions, all optional
# and all about the WORK PRODUCT rather than about the child — that
# distinction is the whole design (see services/diagnostic/activity.py).
# Scoring what a student produced is ordinary assessment; scoring what a
# student IS would be a claim this app has no standing to make.
#
# Every scale's floor is a real, respectable outcome. There is no "poor"
# quality and no "slow" pace, because an attempt that failed is never
# logged as completed work in the first place, and because a child who
# works deliberately is not thereby working worse.
WORK_QUALITY_LEVELS = ("adequate", "proficient", "exemplary")

# Did this piece of work go beyond the task as set? This is the dimension
# that actually surfaces initiative — a student who answered the question
# and one who answered it and then asked a better one have produced
# different work, and only this field can tell them apart.
WORK_DISTINCTION_LEVELS = ("expected", "noteworthy", "original")

# Observed pace. Deliberately non-pejorative at both ends: "deliberate" is
# a description, not a deficiency, and a child is never shown any of this.
WORK_SPEED_LEVELS = ("deliberate", "steady", "brisk")


class WorkScoreFields(BaseModel):
    """
    The three optional scoring dimensions shared by every silent evidence
    tool. Optional throughout: Bede fills them when it genuinely observed
    enough to judge, and omits them otherwise. A missing score is honest;
    an invented one is not.
    """
    quality:     Optional[Literal["adequate", "proficient", "exemplary"]] = None
    distinction: Optional[Literal["expected", "noteworthy", "original"]] = None
    speed:       Optional[Literal["deliberate", "steady", "brisk"]] = None


class RecordSkillEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_skill_evidence tool's
    input (Phase 3). Never leaves the server; not part of any response body."""
    probe_id:   str = Field(..., max_length=80)
    outcome:    Literal["correct", "partial", "incorrect", "hint_dependent"]
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

class RecordLiteracyEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_literacy_evidence tool's
    input — see services/diagnostic/literacy.py (reading and spelling,
    grades 3-8). Never leaves the server; not part of any response body.
    `domain` isn't validated against literacy.DOMAINS here for the same
    reason RecordPhonicsEvidenceInput doesn't: a Literal would require
    importing the diagnostic package into the schema module, and
    literacy.apply_evidence already degrades an unrecognized domain to a
    true no-op, so a hallucinated value is harmless — just unpersisted."""
    domain:  str = Field(..., max_length=60)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]


class RecordPhonicsEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_phonics_evidence tool's
    input — see services/diagnostic/phonics.py. Never leaves the server;
    not part of any response body. domain isn't validated against
    phonics.DOMAINS here (Literal would require importing the diagnostic
    package into the schema module); services.diagnostic.phonics.
    apply_evidence already degrades an unrecognized domain to a true no-op,
    so a hallucinated value is harmless, just unpersisted."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]

class RecordMusicEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_music_evidence tool's
    input — see services/diagnostic/music.py, and read that module's
    docstring before touching this: it records what a child KNOWS about the
    music, never how they responded to it. `domain` isn't validated against
    music.DOMAINS here for the same reason the three siblings below don't —
    a Literal would require importing the diagnostic package into the schema
    module, and music.apply_evidence already degrades an unrecognized domain
    to a true no-op."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]


class RecordPictureStudyEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_picture_study_evidence
    tool's input, see services/diagnostic/picture_study.py: what a child
    knows about a picture or sculpture, never how they responded to it, their
    taste, or their own drawing. Same unvalidated-domain reasoning as its
    siblings: apply_evidence degrades an unrecognized domain to a no-op."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]


class RecordLogicEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_logic_evidence tool's
    input, see services/diagnostic/logic.py: what a student knows and can do
    in reasoning, never whether they agree with any conclusion or anything
    about their faith or character. `domain` is checked against the grade's
    band by the recorder (logic.is_recordable), not here, for the same
    reason as its siblings."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]


class RecordScienceEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_science_evidence tool's
    input, see services/diagnostic/science.py: what a child knows and can do
    in science, never how much they wondered at it. `domain` isn't validated
    against science.DOMAINS here for the same reason as its siblings:
    apply_evidence already degrades an unrecognized domain to a no-op."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]


class RecordNatureStudyEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_nature_study_evidence
    tool's input, see services/diagnostic/nature_study.py: what a child knows
    and can do as a young naturalist, never their love of nature or the
    quality of a drawing. Same unvalidated-domain reasoning as its siblings."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]


class RecordHistoryEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_history_evidence tool's
    input, see services/diagnostic/history.py: how well a child thinks
    historically and what they know of the period, never their opinions,
    sympathies, patriotism or faith. Same unvalidated-domain reasoning as
    its siblings; the recorder refuses a domain the grade does not record."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]


class RecordClassicalLanguageEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_classical_language_evidence
    tool's input, see services/diagnostic/classical_languages.py: what a
    student knows and can do in Latin or Greek, never anything about their
    faith. The language must be the lesson's own and the domain one the
    grade's band records; ai_service's recorder checks both before any write."""
    language: Literal["latin", "greek"]
    domain:   str = Field(..., max_length=40)
    outcome:  Literal["correct", "partial", "incorrect", "hint_dependent"]
class RecordGrade8CourseEvidenceInput(WorkScoreFields):
    """Server-side validation of the three silent Grade 8 course tools
    (record_spanish_course_evidence, record_computing_evidence,
    record_health_literacy_evidence), see services/diagnostic/course_engine.py.
    The recorder refuses a domain the grade 8 course does not teach before
    either write; same unvalidated-domain reasoning as the siblings here.
    `speed` is always dropped: these tools do not offer it (an ease-or-effort
    note on health knowledge is the physical-effort judgment owner ruling
    2026-12-08 forbids, and neither language nor computing course sets a
    speed), so a value sent anyway is never stored."""
    domain:  str = Field(..., max_length=40)
    outcome: Literal["correct", "partial", "incorrect", "hint_dependent"]

    @field_validator("speed", mode="before")
    @classmethod
    def _never_speed(cls, _value):
        return None


class RecordLanguageEvidenceInput(WorkScoreFields):
    """Server-side validation of the silent record_language_evidence tool's
    input — see services/diagnostic/language_exposure.py. Never leaves the
    server; not part of any response body. language isn't validated against
    language_exposure.LANGUAGES here, same reasoning as
    RecordPhonicsEvidenceInput's domain field above: apply_evidence already
    degrades an unrecognized language to a true no-op."""
    language: str = Field(..., max_length=40)
    outcome:  Literal["correct", "partial", "incorrect", "hint_dependent"]
