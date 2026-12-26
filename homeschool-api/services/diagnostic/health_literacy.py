"""
Movement & Health Literacy (Grade 8 course): what a grade 8 learner KNOWS
about health and safe movement as the accepted Grade 8 course teaches it,
and nothing about the learner's own body.

**Owner ruling 2026-12-08: health KNOWLEDGE only.** The course
(movement_routes.json) offers adult-supervised movement, and Bede never sees
it: a conversation cannot show whether anything was done, and the course
itself says "no personal health metrics, recording ... or performance
ranking" and "do not infer actual movement, health status or fitness from
conversation or a written plan". So this engine records only what the learner
can EXPLAIN:

* the stop and pause rules, and stopping before discomfort (weeks 1, 3, 13,
  15, 25, 27);
* that rest is part of a plan, not failure, with no target to reach (weeks
  4, 16, 28);
* that an adult checks the space and the usual support first (weeks 6, 8,
  18, 20, 30, 32);
* agreed cues and signals, and sharing space (weeks 10, 11, 22, 23, 34, 35);
* how to ask a responsible adult about discomfort or an unclear instruction
  (weeks 12, 24, 36).

data/curriculum/grade8-course-scope.json cites those weeks.

## What is never recorded, and how that is enforced

Never fitness, the body, weight, shape or appearance, effort, physical
performance, speed or strength, and never anything about the learner's own
body or habits: what they eat, how they sleep, how much they exercise, any
pain, injury, condition or medication. `FORBIDDEN_DOMAIN_SUBSTRINGS` names
those words; tests/diagnostic/test_grade8_course_engines.py fails if one
appears in a domain, a label, a hint, the tool's fields or enum, the
domain lines of the check-in note, or the summary payload, and a breadth
test checks the list catches the synonyms someone would reach for. The
check-in note itself tells Bede never to ask about or record the learner's
own body, weight, eating or exercise.

Grade 8 only: any other grade records nothing. See course_engine.py.
"""
from __future__ import annotations

from typing import Optional

from services.diagnostic.course_engine import (
    CourseEngine,
    MasteryVector,
)

SUBJECT_AREA = "health_literacy"

#: The light engines' shared threshold. A weekly-or-less course subject with
#: one check-in a session at most, so three observations is about three
#: weeks; kept, not lowered, so the row does not settle early.
CALIBRATION_THRESHOLD = 3

DOMAINS: tuple[str, ...] = (
    "stop_and_pause_rules",
    "rest_and_pacing",
    "safe_space_and_support",
    "cues_and_agreed_signals",
    "asking_a_responsible_adult",
)

DOMAIN_LABELS: dict[str, str] = {
    "stop_and_pause_rules": "Stop and pause rules",
    "rest_and_pacing": "Rest as part of a plan",
    "safe_space_and_support": "A clear space and usual support",
    "cues_and_agreed_signals": "Cues and agreed signals",
    "asking_a_responsible_adult": "Asking a responsible adult",
}

DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "stop_and_pause_rules": (
        "Explaining the agreed start, pause and stop rule, and why to stop before anything "
        "becomes uncomfortable."
    ),
    "rest_and_pacing": (
        "Explaining that rest is part of the plan and not a failure, and that there is no "
        "target to reach."
    ),
    "safe_space_and_support": (
        "Explaining why an adult checks the space and the usual chair or support first, and "
        "what makes a space clear and safe to use."
    ),
    "cues_and_agreed_signals": (
        "Explaining that a cue can be words, a gesture or a sound, and why people sharing a "
        "space agree on pause signals first."
    ),
    "asking_a_responsible_adult": (
        "Explaining how and when to ask a responsible adult about discomfort or an instruction "
        "that is unclear."
    ),
}

#: A domain, label, hint, tool field or summary key containing any of these
#: is refused: each would record something about the learner's own body,
#: habits or physical performance rather than what they know.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    # fitness, the body and how it looks
    "fit", "body", "bodies", "weigh", "bmi", "appear", "look", "shape", "size",
    "slim", "fat", "muscle", "physique",
    # effort and physical performance
    "effort", "perform", "athlet", "sport", "compet", "rank", "speed", "fast",
    "quick", "strength", "strong", "endur", "stamina", "flexib", "agil", "balance",
    # the learner's own body measures and habits
    "heart", "pulse", "breath", "calori", "diet", "food", "eating", "meal",
    "nutrition", "sleep", "exercise", "workout", "habit", "active", "steps_taken",
    # pain, illness and medical facts
    "pain", "injur", "symptom", "diagnos", "medic", "illness", "disab",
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


async def get_health_literacy_summary(db, student_name: str):
    return await ENGINE.get_summary(db, student_name)
