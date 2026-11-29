"""
Nature Study mastery: what a child has come to KNOW and CAN DO as a young
naturalist, and deliberately never how much they love the outdoors.

Reuses MasteryProfile/DiagnosticEvidenceLog exactly as
services/diagnostic/{music,phonics,literacy,language_exposure}.py do
(subject_area="nature_study", a new row on MasteryProfile's composite key
and not a new table), with the same simple calibrated blend rather than the
full CDM/IRT/KST pipeline `skill_map.py` carries for mathematics.

Before this module Nature Study was one of the five subjects named as
"tracked toward a mastery outcome", and nothing at all measured it (owner
ruling 2026-11-29). This makes that sentence true.

## What is measured, and what never is

**Knowledge and skill are measured.** Whether a child looks closely and
describes what is there, can name the common living things around them,
keeps a record (a dated, labeled notebook entry), can compare two things
and say how they are alike and different, notices change across the
seasons and the stages of a life cycle, and can say how living things
depend on their place and on one another.

**Wonder, delight, love of nature, curiosity as a trait, and the artistic
quality of a drawing are never measured.** `recording_observations` is
about the RECORD a naturalist keeps (what was seen, a label, a date, where)
and never about whether a sketch is beautiful or skilful: the subject's own
context tells Bede "never correct the drawing", and a score for it would be
the same correction by other means. Nature Study here also reads "the book
of nature alongside the book of Scripture"; nothing about a child's faith
is ever recorded. `FORBIDDEN_DOMAIN_SUBSTRINGS` states every one of these
refusals in code, and `tests/diagnostic/test_science_and_nature_study.py` is where they
bite.

**Evidence comes from ordinary observation and conversation, never from an
activity Bede invented to produce it**, and every outdoor suggestion stays
governed by `_physical_safety_guardrails()`.

## Why the domains walk in order

Like phonics and music, and unlike composition or language exposure, these
have a real developmental order, and it is the order Charlotte Mason's
nature notebook builds: first a child learns to look, then to name what
they see, then to set it down, then to compare one find with another, then
to notice patterns that only appear over time (seasons, cycles, which
need a record kept over weeks), and last to see relationships between
living things and their place, which needs several named things to relate.
So `next_steps` walks DOMAINS and reports the first unsecured ones.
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

SUBJECT_AREA = "nature_study"

# Nature study is a weekly habit and evidence is capped at one check-in a
# session, so three observations is roughly three weeks. Kept at the light
# engines' shared threshold rather than lowered to flatter the Progress row.
CALIBRATION_THRESHOLD = 3

_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}

#: Developmental order, see the module docstring.
DOMAINS: tuple[str, ...] = (
    "observing_closely",
    "naming_living_things",
    "recording_observations",
    "comparing_and_classifying",
    "seasons_and_cycles",
    "habitats_and_relationships",
)

DOMAIN_LABELS: dict[str, str] = {
    "observing_closely": "Looking closely",
    "naming_living_things": "Naming living things",
    "recording_observations": "Keeping a nature record",
    "comparing_and_classifying": "Comparing and sorting",
    "seasons_and_cycles": "Seasons and life cycles",
    "habitats_and_relationships": "Habitats and how living things depend on each other",
}

DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "observing_closely": (
        "Describing what is really there (color, shape, size, number of petals or legs, texture) "
        "rather than a general word."
    ),
    "naming_living_things": (
        "Correctly naming a common plant, bird, insect, tree or other living thing they found or "
        "read about."
    ),
    "recording_observations": (
        "Keeping a record a naturalist could use: what was seen, a label, a date, where it was. "
        "This is about the record, never about how good a drawing looks."
    ),
    "comparing_and_classifying": (
        "Saying how two living things are alike and different, or sorting finds into sensible "
        "groups and giving the reason."
    ),
    "seasons_and_cycles": (
        "Noticing change over time: what a tree or a garden plant is doing this season compared with "
        "last, or the stages of a life cycle."
    ),
    "habitats_and_relationships": (
        "Explaining how a living thing suits its place, what it needs from it, and how it "
        "depends on other living things there."
    ),
}

#: A domain, tool field or summary key containing any of these is refused,
#: because it would score something about the child rather than something
#: they know or can do. Covers wonder, delight and love of nature,
#: curiosity as a trait, the artistic quality of a drawing, and faith.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "wonder", "awe", "delight", "enjoy", "love", "curio", "interest", "passion",
    "enthusias", "prefer", "favourite", "favorite", "like", "feeling", "emotion",
    "engage", "attitude", "motivat", "beaut", "pretty", "artist", "talent",
    "gift", "neat", "draw", "sketch",
    "faith", "spirit", "devotion", "creation", "creator", "god", "prayer",
    "worship", "reverence",
})


def new_vector() -> MasteryVector:
    """Cold start: flat 0.5 across every domain."""
    return {domain: 0.5 for domain in DOMAINS}


@dataclass
class NatureStudyUpdate:
    domain: str
    prior: float
    posterior: float
    observed_at: str


def apply_evidence(
    vector: MasteryVector,
    domain: str,
    outcome: str,
    calibration_weight: float = 1.0,
) -> tuple[MasteryVector, list[NatureStudyUpdate]]:
    """One check-in's evidence for exactly one domain, the same blend as
    every sibling engine. An unrecognised domain or outcome is a true no-op
    and never raises."""
    if domain not in DOMAINS or outcome not in _OUTCOME_SCORES:
        return dict(vector), []

    observed = _OUTCOME_SCORES[outcome]
    prior = vector.get(domain, 0.5)
    blended = max(0.0, min(1.0, prior + calibration_weight * (observed - prior)))

    updated = dict(vector)
    updated[domain] = blended
    return updated, [NatureStudyUpdate(
        domain=domain, prior=prior, posterior=blended,
        observed_at=datetime.now(timezone.utc).isoformat(),
    )]


def build_summary_view(
    vector: MasteryVector,
    student_name: str,
    evidence_count: int,
    updated_at: str,
) -> dict:
    """MasteryProfileSummary-shaped dict, the same contract as every sibling
    engine. next_steps walks DOMAINS in developmental order."""
    domains = []
    gaps = []
    for domain in DOMAINS:
        probability = vector.get(domain, 0.5)
        level = classify_level(probability)
        label = DOMAIN_LABELS[domain]
        skill_view = {
            "skill_id": f"{SUBJECT_AREA}.{domain}",
            "label": label,
            "domain": label,
            "grade_band": "",
            "probability": probability,
            "level": level,
        }
        domains.append({
            "domain": label,
            "average_probability": probability,
            "level": level,
            "skills": [skill_view],
        })
        if level == "gap":
            gaps.append(skill_view)

    next_steps = [
        d["skills"][0] for d in domains if d["skills"][0]["level"] != "secure"
    ][:3]

    return {
        "student_name": student_name,
        "subject_area": SUBJECT_AREA,
        "evidence_count": evidence_count,
        "calibration": evidence_count < CALIBRATION_THRESHOLD,
        "domains": domains,
        "gaps": gaps,
        "next_steps": next_steps,
        "updated_at": updated_at,
    }


async def process_evidence(db, student_name: str, domain: str, outcome: str) -> Optional[MasteryVector]:
    """Persistence-backed entry point, mirroring music.process_evidence's
    load/update/store shape against
    MasteryProfile(subject_area="nature_study"). Best-effort: every
    exception is caught and logged, never raised."""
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
        log.warning("Nature study mastery load failed for %s, treating as cold-start: %s", learner_ref(student_name), exc_text(exc, student_name))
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
        log.warning("Nature study mastery persist failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    return updated_vector


async def get_nature_study_summary(db, student_name: str) -> Optional[dict]:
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
        log.warning("Nature study mastery summary load failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    return build_summary_view(
        vector, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )
