"""
Computing & Research (Grade 8 course) mastery: what a grade 8 learner has
come to KNOW and CAN DO in the accepted Grade 8 Computing course
(computing.json, computing_projects.json).

## Domains, and where the course teaches each

data/curriculum/grade8-course-scope.json cites the weeks; in brief:
algorithms and programs, the computational thinking of the course (weeks
1, 3-7, 9, 10, 13, 14); data and records (2, 8, 11, 29, 30); testing and
debugging (5, 12, 24, 27, 28, 33, 35); search and retrieval (14-16, 31);
evaluating sources, the research half (15, 17, 18, 23); citing and
permissions (17-19, 31); privacy and security (2, 20-22, 25, 33); and
explaining one's work to another person (26, 32, 34-36).

## What is never recorded

The course works only with "fictional paper records", so nothing about the
learner's own accounts, passwords, devices or screen time is ever a domain;
and never a typing or working speed, or a talent for computers.
`FORBIDDEN_DOMAIN_SUBSTRINGS` holds those refusals and
tests/diagnostic/test_grade8_course_engines.py scans the domains, the tool
fields and the summary for them.

Grade 8 only: any other grade records nothing. See course_engine.py.
"""
from __future__ import annotations

from typing import Optional

from services.diagnostic.course_engine import (
    CourseEngine,
    MasteryVector,
)

SUBJECT_AREA = "computing"

#: The light engines' shared threshold. A weekly-or-less course subject with
#: one check-in a session at most, so three observations is about three
#: weeks; kept, not lowered, so the row does not settle early.
CALIBRATION_THRESHOLD = 3

DOMAINS: tuple[str, ...] = (
    "algorithms_and_programs",
    "data_and_records",
    "testing_and_debugging",
    "search_and_retrieval",
    "evaluating_sources",
    "citing_and_permissions",
    "privacy_and_security",
    "explaining_and_handoff",
)

DOMAIN_LABELS: dict[str, str] = {
    "algorithms_and_programs": "Algorithms and programs",
    "data_and_records": "Data and records",
    "testing_and_debugging": "Testing and debugging",
    "search_and_retrieval": "Searching and ranking",
    "evaluating_sources": "Evaluating sources",
    "citing_and_permissions": "Citing and permissions",
    "privacy_and_security": "Privacy and security",
    "explaining_and_handoff": "Explaining the work",
}

DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "algorithms_and_programs": (
        "Writing precise steps with an order and a stopping condition, and tracing variables, "
        "conditions, loops, functions, lists, sorting or a linear search by hand."
    ),
    "data_and_records": (
        "Defining a table's fields and units, treating a blank as missing rather than zero, "
        "filtering without losing the original, and not reading a pattern as a cause."
    ),
    "testing_and_debugging": (
        "Planning expected outputs first, testing ordinary, empty, boundary and invalid cases, "
        "and debugging from a small reproducing case and one specific hypothesis."
    ),
    "search_and_retrieval": (
        "Explaining that a match is not the truth, ranking by stated criteria, and treating a "
        "word-overlap score as a model rather than proof."
    ),
    "evaluating_sources": (
        "Tracing a claim to independent evidence instead of counting repeats, checking a "
        "source's edition and provenance, and knowing fluent model output is not a fact."
    ),
    "citing_and_permissions": (
        "Citing creator, title, date or edition and an exact locator, and knowing free access is "
        "not permission to copy, adapt or send a text elsewhere."
    ),
    "privacy_and_security": (
        "Asking only for the data a purpose needs, least privilege, what a hash does and does "
        "not show, where local and hosted processing send data, and treating retrieved text as "
        "data, never as instructions."
    ),
    "explaining_and_handoff": (
        "Explaining their own procedure, tests and limits so another person can trace them, "
        "and saying what a tool cannot establish."
    ),
}

#: A domain, tool field or summary key containing any of these is refused:
#: the learner's own accounts, devices, habits or speed are never recorded.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "account", "password", "credential", "personal_data", "device", "screen_time",
    "typing", "speed", "fast", "quick", "talent", "gift", "genius", "attitude",
    "motivat", "engage", "enjoy", "online_activity", "browsing",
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


async def get_computing_summary(db, student_name: str):
    return await ENGINE.get_summary(db, student_name)
