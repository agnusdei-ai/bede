"""
Spanish (Grade 8 course) mastery: what a grade 8 learner has come to KNOW
and CAN DO in the accepted Grade 8 Spanish course.

subject_area is "spanish_course", deliberately distinct from
language_exposure's "spanish" language id: language exposure records a
single word met in passing in History or Art & Music; this records the
explicit course (spanish.json, spanish_interaction.json).

## Domains, and where the course teaches each

data/curriculum/grade8-course-scope.json cites the weeks; in brief:
vocabulary and meaning (weeks 1, 2, 8, 14, 16, 18), sounds and spelling
(3, 14, 25), grammar and agreement (4, 5, 7, 8, 19-22, 29, 30), verbs and
tenses (6, 9-12, 15-17, 23-28), listening (32 and every interaction week),
speaking and interaction (13, 33 and every interaction week), reading (31
and the interaction scripts), writing (34, 35 and the interaction
exchanges). The course itself keeps the four modes apart ("Hearing,
reading, copying and speaking are different evidence routes"), so the
engine does too: a read script is never recorded as listening, and a
written exchange never as speaking.

## What is never recorded

Never the learner's background or identity (whether Spanish is spoken at
home, where a family is from), never an accent preference or a speed (the
course sets "no accent preference or speed requirement"), and never how
much they like the language. `FORBIDDEN_DOMAIN_SUBSTRINGS` holds those
refusals and tests/diagnostic/test_grade8_course_engines.py scans the
domains, the tool fields and the summary for them.

Grade 8 only: any other grade records nothing. See course_engine.py.
"""
from __future__ import annotations

from typing import Optional

from services.diagnostic.course_engine import (
    CourseEngine,
    MasteryVector,
)

SUBJECT_AREA = "spanish_course"

#: The light engines' shared threshold. A weekly-or-less course subject with
#: one check-in a session at most, so three observations is about three
#: weeks; kept, not lowered, so the row does not settle early.
CALIBRATION_THRESHOLD = 3

DOMAINS: tuple[str, ...] = (
    "vocabulary_and_meaning",
    "sounds_and_spelling",
    "grammar_and_agreement",
    "verbs_and_tenses",
    "listening",
    "speaking_and_interaction",
    "reading",
    "writing",
)

DOMAIN_LABELS: dict[str, str] = {
    "vocabulary_and_meaning": "Words and meaning",
    "sounds_and_spelling": "Sounds, spelling and written accents",
    "grammar_and_agreement": "Grammar and agreement",
    "verbs_and_tenses": "Verbs and tenses",
    "listening": "Listening",
    "speaking_and_interaction": "Speaking and conversation",
    "reading": "Reading",
    "writing": "Writing",
}

DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "vocabulary_and_meaning": (
        "Using the week's words with the right meaning: greetings and respectful register, "
        "names, numbers, question words, places, telling the time."
    ),
    "sounds_and_spelling": (
        "Spelling a word correctly, knowing where a written accent goes and that it can change "
        "the word, and that ñ is its own letter."
    ),
    "grammar_and_agreement": (
        "Choosing an article and making nouns, adjectives and possessives agree in gender and "
        "number, and using the week's structure (prepositions, comparisons, object pronouns, "
        "connectors) correctly."
    ),
    "verbs_and_tenses": (
        "Choosing and forming the right verb: ser or estar, hay, regular present endings, tener, "
        "ir a, gustar, the present continuous, and the preterite or imperfect."
    ),
    "listening": (
        "Understanding a turn they actually heard spoken by the adult or a cleared recording. "
        "Reading a script is never listening."
    ),
    "speaking_and_interaction": (
        "Answering a spoken turn relevantly in Spanish, asking for repetition or clarification, "
        "and repairing a misunderstanding. A memorized script is not this."
    ),
    "reading": (
        "Reading a short text once for its purpose and again for details, and saying plainly "
        "where they are unsure of a word rather than guessing."
    ),
    "writing": (
        "Writing their own short message or exchange and revising it for meaning first, then "
        "agreement, verb forms, accents and punctuation. An adult-edited text is not theirs."
    ),
}

#: A domain, tool field or summary key containing any of these is refused:
#: it would record who the learner is or how they feel, never what they
#: know. See the module docstring.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "native", "heritage", "home_language", "family_language", "nationality", "ethnic",
    "accent_preference", "speed", "fast", "quick", "enjoy", "attitude",
    "motivat", "engage", "confiden", "talent", "gift", "favorite", "favourite",
})

ENGINE = CourseEngine(
    subject_area=SUBJECT_AREA, domains=DOMAINS, labels=DOMAIN_LABELS,
    hints=DOMAIN_CHECKIN_HINTS, forbidden=FORBIDDEN_DOMAIN_SUBSTRINGS,
    calibration_threshold=CALIBRATION_THRESHOLD,
)


def taught_domains(grade: Optional[str]) -> frozenset[str]:
    return ENGINE.taught_domains(grade)


def recordable_domains(grade: Optional[str]) -> tuple[str, ...]:
    return ENGINE.recordable_domains(grade)


def is_taught(grade: Optional[str], domain: str) -> bool:
    return ENGINE.is_taught(grade, domain)


def new_vector() -> MasteryVector:
    return ENGINE.new_vector()


def apply_evidence(vector, domain, outcome, calibration_weight: float = 1.0):
    return ENGINE.apply_evidence(vector, domain, outcome, calibration_weight)


def build_summary_view(vector, student_name, evidence_count, updated_at) -> dict:
    return ENGINE.build_summary_view(vector, student_name, evidence_count, updated_at)


async def process_evidence(db, student_name, domain, outcome, grade=None):
    return await ENGINE.process_evidence(db, student_name, domain, outcome, grade)


async def get_spanish_course_summary(db, student_name: str):
    return await ENGINE.get_summary(db, student_name)
