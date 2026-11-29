"""
Science mastery: what a child KNOWS and CAN DO in science, and
deliberately never how much they wondered at it.

Reuses MasteryProfile/DiagnosticEvidenceLog exactly as
services/diagnostic/{music,phonics,literacy,language_exposure}.py do
(subject_area="science", a new row on MasteryProfile's composite key and
not a new table), with the same simple calibrated blend rather than the
full CDM/IRT/KST pipeline `skill_map.py` carries for mathematics.

Before this module Science was one of the five subjects the site and the
mastery-outcome guarantee name as "tracked toward a mastery outcome", and
nothing at all measured it (owner ruling 2026-11-29). This makes that
sentence true.

## What is measured, and what never is

**Knowledge and skill are measured.** Whether a child can say what they
saw before saying what it means, can change one thing at a time and keep
the rest the same, can read a measurement off a ruler or a simple chart,
can back a claim with something they actually observed, and what they have
come to know about living things, the earth and sky, and how things move
and change. A parent deciding what to teach next is helped by knowing
which of these is secure.

**Wonder, curiosity as a trait, delight, and love of the subject are never
measured.** `_SUBJECT_CONTEXT[Subject.science]` asks Bede to invite the
child to wonder, and Bede should; but a number standing for how much a
child wondered is false precision about the part of the subject that
belongs entirely to the child, the same refusal `music.py` makes for
aesthetic response and CLAUDE.md makes for spiritual engagement. Science
lessons here also speak of "God's design in creation", and nothing about a
child's faith is ever recorded either. `FORBIDDEN_DOMAIN_SUBSTRINGS` states
both refusals in code, and `tests/diagnostic/test_science_and_nature_study.py` is where they
bite.

**Evidence comes from ordinary conversation, never from an experiment Bede
invented to produce it.** The check-in note says so, and every physical
activity stays governed by `_physical_safety_guardrails()`.

**Only what the learner's year teaches is recorded.** Each catalog year
declares its `science_scope` (the practices it has introduced and the
content strands it covers), and `taught_domains()` reads it. The check-in
note lists only those domains and `_record_science_evidence` drops anything
else, so a kindergartner is never recorded on a fair test their year has
not reached. docs/SCIENCE_SPINE.md is the year-by-year contract, and
tests/test_science_spine.py holds the scope, the plans and the books to it.

## Why next_steps is a hybrid

The first four domains are scientific PRACTICES and they do have an order:
noticing and asking precedes measuring, measuring precedes running a fair
test (you cannot keep things the same without a way to tell), and all
three precede explaining a result with evidence. That is the order the year
scopes introduce them in (observing from kindergarten, measuring from grade
2, fair tests from grade 3, explaining with evidence from grade 4; see
docs/SCIENCE_SPINE.md), so the practices are walked in DOMAINS order,
phonics' and music's rule.

The last three domains are CONTENT strands (life, earth and space,
physical) and they have no prerequisite order among themselves; a child
who knows plants well is not thereby ready or unready for magnets. So
those are ordered by probability, composition's and language exposure's
rule. `next_steps` reports the first unsecured practice, then fills the
remaining places with the weakest unsecured content strands, so a parent
sees one way of working and the knowledge most worth building next.
"""
from __future__ import annotations

from core.log_redaction import exc_text, learner_ref
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from services.diagnostic.mastery import calibration_weight_for, classify_level

log = logging.getLogger(__name__)

MasteryVector = dict[str, float]

SUBJECT_AREA = "science"

# Science is a regular block but evidence is opportunistic and capped at one
# check-in a session, so three observations is a few weeks of science. Kept
# at the light engines' shared threshold rather than lowered to flatter the
# Progress row.
CALIBRATION_THRESHOLD = 3

_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}

#: The scientific practices, in developmental order (see the docstring).
PRACTICE_DOMAINS: tuple[str, ...] = (
    "observation_and_questions",
    "measurement_and_data",
    "fair_tests",
    "explaining_with_evidence",
)

#: The content strands, which have no prerequisite order among themselves.
CONTENT_DOMAINS: tuple[str, ...] = (
    "life_science",
    "earth_and_space",
    "physical_science",
)

DOMAINS: tuple[str, ...] = PRACTICE_DOMAINS + CONTENT_DOMAINS

DOMAIN_LABELS: dict[str, str] = {
    "observation_and_questions": "Observing and asking questions",
    "measurement_and_data": "Measuring and reading data",
    "fair_tests": "Fair tests (changing one thing at a time)",
    "explaining_with_evidence": "Explaining with evidence",
    "life_science": "Living things",
    "earth_and_space": "Earth and sky",
    "physical_science": "Matter, forces and energy",
}

#: Bede-facing description of what each domain looks like in an ordinary
#: science lesson, so a check-in is recorded against what really happened.
DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "observation_and_questions": (
        "Saying what they actually saw before saying what it means, and asking a question that "
        "could be answered by looking or checking."
    ),
    "measurement_and_data": (
        "Reading a measurement correctly (a ruler, a cup, a thermometer in a book) or reading a "
        "simple table, tally or chart."
    ),
    "fair_tests": (
        "Explaining how to test an idea by changing only one thing and keeping everything else the "
        "same, or spotting why a described test was not fair."
    ),
    "explaining_with_evidence": (
        "Backing a claim with something they observed or read, rather than only stating it."
    ),
    "life_science": (
        "What they know about plants, animals and the human body: parts, needs, life cycles, how "
        "living things are grouped."
    ),
    "earth_and_space": (
        "What they know about weather, rocks and soil, water, the seasons, the sun, moon and stars."
    ),
    "physical_science": (
        "What they know about materials and their properties, pushes and pulls, light, sound, heat "
        "and how things change."
    ),
}

#: A domain, tool field or summary key containing any of these is refused,
#: because it would score something about the child rather than something
#: they know or can do. Covers wonder and delight, curiosity as a trait,
#: drawing quality, and faith. A test scans DOMAINS, the tool's input
#: schema and the summary payload against it.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "wonder", "awe", "delight", "enjoy", "love", "curio", "interest", "passion",
    "enthusias", "prefer", "favourite", "favorite", "like", "feeling", "emotion",
    "engage", "attitude", "motivat", "beaut", "pretty", "artist", "talent",
    "gift", "neat", "draw", "sketch",
    "faith", "spirit", "devotion", "creation", "creator", "god", "prayer",
    "worship", "reverence",
})


def taught_domains(grade: Optional[str]) -> Optional[frozenset[str]]:
    """The domains the learner's curriculum year actually teaches, read from
    that year's `science_scope` (catalog_service.get_science_scope), or None
    when the year declares no scope.

    Evidence is only meaningful for what the year teaches: recording a fair
    test for a kindergartner whose year has not introduced one, or any domain
    a year never reaches, would be probing untaught material and reporting
    the gap to a parent as the child's. Every catalog year K-8 (Years 1-8)
    declares its scope; docs/SCIENCE_SPINE.md states it in prose. Grades
    9-12 have no catalog year, and the recorder declines them anyway."""
    from services.catalog_service import get_science_scope
    from services.curriculum_delivery import catalog_year_for_grade

    try:
        year = catalog_year_for_grade(grade or "")
    except ValueError:
        return None
    scope = get_science_scope(year)
    if scope is None:
        return None
    return frozenset(scope["practices"]) | frozenset(scope["content"])


def is_taught(grade: Optional[str], domain: str) -> bool:
    """Whether evidence for `domain` may be recorded for a learner in
    `grade`. A year with no declared scope keeps every domain open."""
    taught = taught_domains(grade)
    return taught is None or domain in taught


def new_vector() -> MasteryVector:
    """Cold start: flat 0.5 across every domain."""
    return {domain: 0.5 for domain in DOMAINS}


@dataclass
class ScienceUpdate:
    domain: str
    prior: float
    posterior: float
    observed_at: str


def apply_evidence(
    vector: MasteryVector,
    domain: str,
    outcome: str,
    calibration_weight: float = 1.0,
) -> tuple[MasteryVector, list[ScienceUpdate]]:
    """One check-in's evidence for exactly one domain, the same blend as
    every sibling engine. An unrecognised domain or outcome is a true no-op
    and never raises, so hallucinated model output cannot corrupt a vector."""
    if domain not in DOMAINS or outcome not in _OUTCOME_SCORES:
        return dict(vector), []

    observed = _OUTCOME_SCORES[outcome]
    prior = vector.get(domain, 0.5)
    blended = max(0.0, min(1.0, prior + calibration_weight * (observed - prior)))

    updated = dict(vector)
    updated[domain] = blended
    return updated, [ScienceUpdate(
        domain=domain, prior=prior, posterior=blended,
        observed_at=datetime.now(timezone.utc).isoformat(),
    )]


def _skill_view(domain: str, probability: float) -> dict:
    return {
        "skill_id": f"{SUBJECT_AREA}.{domain}",
        "label": DOMAIN_LABELS[domain],
        "domain": DOMAIN_LABELS[domain],
        "grade_band": "",
        "probability": probability,
        "level": classify_level(probability),
    }


def build_summary_view(
    vector: MasteryVector,
    student_name: str,
    evidence_count: int,
    updated_at: str,
) -> dict:
    """MasteryProfileSummary-shaped dict, the same contract as every sibling
    engine. next_steps is the hybrid the module docstring explains: the
    first unsecured practice in developmental order, then the weakest
    unsecured content strands."""
    domains = []
    gaps = []
    views: dict[str, dict] = {}
    for domain in DOMAINS:
        probability = vector.get(domain, 0.5)
        view = _skill_view(domain, probability)
        views[domain] = view
        domains.append({
            "domain": view["label"],
            "average_probability": probability,
            "level": view["level"],
            "skills": [view],
        })
        if view["level"] == "gap":
            gaps.append(view)

    next_steps: list[dict] = []
    first_practice = next(
        (views[d] for d in PRACTICE_DOMAINS if views[d]["level"] != "secure"), None,
    )
    if first_practice is not None:
        next_steps.append(first_practice)
    content = sorted(
        (views[d] for d in CONTENT_DOMAINS if views[d]["level"] != "secure"),
        key=lambda v: v["probability"],
    )
    next_steps.extend(content)
    # Still room: the later unsecured practices, in order.
    next_steps.extend(
        views[d] for d in PRACTICE_DOMAINS
        if views[d]["level"] != "secure" and views[d] is not first_practice
    )

    return {
        "student_name": student_name,
        "subject_area": SUBJECT_AREA,
        "evidence_count": evidence_count,
        "calibration": evidence_count < CALIBRATION_THRESHOLD,
        "domains": domains,
        "gaps": gaps,
        "next_steps": next_steps[:3],
        "updated_at": updated_at,
    }


async def process_evidence(db, student_name: str, domain: str, outcome: str) -> Optional[MasteryVector]:
    """Persistence-backed entry point, mirroring music.process_evidence's
    load/update/store shape against MasteryProfile(subject_area="science").
    Best-effort: every exception is caught and logged, never raised."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, encrypt_json, student_aad

    row = None
    vector_is_cold_start = False
    aad = student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA)

    try:
        result = await db.execute(
            select(MasteryProfile).where(
                MasteryProfile.student_name == student_name,
                MasteryProfile.subject_area == SUBJECT_AREA,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            vector = new_vector()
            vector_is_cold_start = True
        else:
            vector = decrypt_json(
                row.profile_enc, aad, await student_keys.get_existing(db, student_name),
            )
    except Exception as exc:
        log.warning("Science mastery load failed for %s, treating as cold-start: %s", learner_ref(student_name), exc_text(exc, student_name))
        vector = new_vector()
        vector_is_cold_start = True

    evidence_count_before = 0 if vector_is_cold_start else row.evidence_count
    updated_vector, updates = apply_evidence(
        vector, domain, outcome,
        calibration_weight=calibration_weight_for(evidence_count_before, CALIBRATION_THRESHOLD),
    )

    if not updates:
        await db.rollback()
        return None

    try:
        profile_enc = encrypt_json(
            updated_vector, aad, await student_keys.get_or_create(db, student_name),
        )
        if row is None:
            db.add(MasteryProfile(
                student_name=student_name,
                subject_area=SUBJECT_AREA,
                evidence_count=1,
                profile_enc=profile_enc,
            ))
        else:
            row.profile_enc = profile_enc
            row.evidence_count += 1
        await db.commit()
    except Exception as exc:
        await db.rollback()
        log.warning("Science mastery persist failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    return updated_vector


async def get_science_summary(db, student_name: str) -> Optional[dict]:
    """Render-only parent summary, the same defensive load/None-on-missing
    contract as every sibling engine's get_*_summary."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, student_aad

    try:
        result = await db.execute(
            select(MasteryProfile).where(
                MasteryProfile.student_name == student_name,
                MasteryProfile.subject_area == SUBJECT_AREA,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        vector = decrypt_json(
            row.profile_enc,
            student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
            await student_keys.get_existing(db, student_name),
        )
    except Exception as exc:
        log.warning("Science mastery summary load failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    return build_summary_view(
        vector, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )
