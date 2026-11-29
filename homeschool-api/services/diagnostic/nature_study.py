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

## Grades 9-12

Grades 9-12 are measured against their own high-school domains
(`UPPER_DOMAINS`, every id prefixed ``hs_`` so it can never collide with,
or be read as, a K-8 id), the naturalist's work at a high-school depth and
in the same kind of order: observe in the field and keep an accurate field
record, identify by diagnostic features with a guide or key, record and
explain change over time, explain the ecology of a place, and last apply
all of it to stewardship and conservation.
`hs_field_observation_and_record` is the accuracy of the record (labels,
scale, date and place, observation kept apart from inference), never the
artistry of a picture, the same line `recording_observations` draws.

**Only what the grade's courses teach is recorded.** The reviewed Grades
9-12 release delivers Nature Study through its practical arts course (nature
journaling, plant identification, garden ecology, soil, stewardship), and
the science courses carry field and observation weeks of their own
(microhabitat and biodiversity surveys, plant keys, mineral identification,
soil profiles, ecosystems, conservation).
data/curriculum/upper-observational-scope.json cites the weeks of both
that teach each domain, per grade, and `taught_domains()` reads it. If that
file cannot be read, a grade 9-12 learner records nothing rather than
everything.

The band is read from the GRADE, never from grade_stage, which files
grades 9-12 under "6-8". A K-8 vector never carries an ``hs_`` domain; a
9-12 vector holds the high-school domains its grades have taught, and any
K-8 values already stored are kept and never dropped.
"""
from __future__ import annotations

from core.log_redaction import exc_text, learner_ref
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from services.diagnostic.mastery import calibration_weight_for, classify_level
from services.diagnostic.skill_map import UPPER_SCHOOL_GRADES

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

#: Grades 9-12, in developmental order (see the module docstring).
UPPER_DOMAINS: tuple[str, ...] = (
    "hs_field_observation_and_record",
    "hs_identification",
    "hs_change_over_time",
    "hs_ecology_of_place",
    "hs_stewardship",
)

#: Every domain the tool may name. Each grade accepts only its own.
ALL_DOMAINS: tuple[str, ...] = DOMAINS + UPPER_DOMAINS

DOMAIN_LABELS: dict[str, str] = {
    "observing_closely": "Looking closely",
    "naming_living_things": "Naming living things",
    "recording_observations": "Keeping a nature record",
    "comparing_and_classifying": "Comparing and sorting",
    "seasons_and_cycles": "Seasons and life cycles",
    "habitats_and_relationships": "Habitats and how living things depend on each other",
    "hs_field_observation_and_record": "Field observation and the field record",
    "hs_identification": "Identifying by diagnostic features",
    "hs_change_over_time": "Change over time",
    "hs_ecology_of_place": "The ecology of a place",
    "hs_stewardship": "Stewardship and conservation",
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
    "hs_field_observation_and_record": (
        "Describing a find or a site exactly before naming or explaining it, keeping what was "
        "observed apart from what was inferred, and keeping an accurate dated, located, labeled "
        "record with scale. This is about the accuracy of the record, never how it looks as a "
        "picture."
    ),
    "hs_identification": (
        "Identifying a plant, organism or mineral from its diagnostic features (leaf arrangement, "
        "margin and venation, hardness, streak, cleavage) with a guide or key, and saying which "
        "features separate it from similar ones."
    ),
    "hs_change_over_time": (
        "Recording and explaining change: growth over days, how a site shifts through the seasons, "
        "why the seasons change, and reading long records of a place."
    ),
    "hs_ecology_of_place": (
        "Explaining the ecology of a real place they have surveyed or studied: microclimates and "
        "microhabitats, populations, food webs and energy flow, soil as a living system, and "
        "biodiversity."
    ),
    "hs_stewardship": (
        "Explaining what careful stewardship of land, water and soil involves, weighing a "
        "conservation or management claim against evidence, and what protecting a habitat or "
        "resource would take."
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


def is_upper_school_grade(grade: Optional[str]) -> bool:
    """Grades 9-12, read from the grade itself and never from grade_stage."""
    return (grade or "").strip() in UPPER_SCHOOL_GRADES


def taught_domains(grade: Optional[str]) -> Optional[frozenset[str]]:
    """The high-school domains a grade 9-12 learner's courses teach, read
    from catalog_service.get_upper_school_scope (the empty set, never None,
    if it cannot be read). None for K-8, where every K-8 domain is taught
    by the Nature Study lesson itself."""
    if not is_upper_school_grade(grade):
        return None
    from services.catalog_service import get_upper_school_scope

    return frozenset(get_upper_school_scope(SUBJECT_AREA, grade) or ())


def recordable_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The domains evidence may be recorded for at this grade, in order:
    every K-8 domain for K-8 (or no grade), the taught high-school domains
    for grades 9-12. The check-in note lists exactly these and the recorder
    accepts exactly these."""
    taught = taught_domains(grade)
    if taught is None:
        return DOMAINS
    return tuple(d for d in UPPER_DOMAINS if d in taught)


def is_taught(grade: Optional[str], domain: str) -> bool:
    """Whether evidence for `domain` may be recorded at this grade."""
    return domain in recordable_domains(grade)


def new_vector(grade: Optional[str] = None) -> MasteryVector:
    """Cold start: flat 0.5. K-8 (or no grade): every K-8 domain, exactly as
    before grades 9-12 were measured. Grades 9-12: the high-school domains
    that grade's courses teach, never a K-8 domain."""
    return {domain: 0.5 for domain in recordable_domains(grade)}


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
    allowed: tuple[str, ...] = DOMAINS,
) -> tuple[MasteryVector, list[NatureStudyUpdate]]:
    """One check-in's evidence for exactly one domain, the same blend as
    every sibling engine. An unrecognised domain or outcome, or one outside
    `allowed` (the K-8 domains unless the caller passes a 9-12 grade's), is
    a true no-op and never raises."""
    if domain not in allowed or outcome not in _OUTCOME_SCORES:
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
    engine. next_steps walks DOMAINS in developmental order.

    A vector carrying any high-school domain shows, and walks, the
    high-school domains it holds; any other vector renders exactly as it
    did before grades 9-12 were measured."""
    if any(d in vector for d in UPPER_DOMAINS):
        shown = tuple(d for d in UPPER_DOMAINS if d in vector)
    else:
        shown = DOMAINS
    domains = []
    gaps = []
    for domain in shown:
        probability = vector.get(domain, 0.5)
        level = classify_level(probability)
        label = DOMAIN_LABELS[domain]
        skill_view = {
            "skill_id": f"{SUBJECT_AREA}.{domain}",
            "label": label,
            "domain": label,
            "grade_band": "9-12" if domain in UPPER_DOMAINS else "",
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


async def process_evidence(
    db, student_name: str, domain: str, outcome: str, grade: Optional[str] = None,
) -> Optional[MasteryVector]:
    """Persistence-backed entry point, mirroring music.process_evidence's
    load/update/store shape against
    MasteryProfile(subject_area="nature_study"). Best-effort: every
    exception is caught and logged, never raised.

    `grade` picks the band. Omitted or K-8, only the K-8 domains are
    accepted, exactly as before grades 9-12 were measured. Grades 9-12
    accept only the high-school domains that grade's courses teach, and a
    9-12 write adds those domains to a vector stored at an earlier grade,
    keeping every value already there."""
    upper = is_upper_school_grade(grade)
    allowed = recordable_domains(grade)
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
            vector = new_vector(grade)
            vector_is_cold_start = True
        else:
            vector = decrypt_json(
                row.profile_enc, aad, await student_keys.get_existing(db, student_name),
            )
            if upper:
                for d in allowed:
                    vector.setdefault(d, 0.5)
    except Exception as exc:
        log.warning("Nature study mastery load failed for %s, treating as cold-start: %s", learner_ref(student_name), exc_text(exc, student_name))
        vector = new_vector(grade)
        vector_is_cold_start = True

    evidence_count_before = 0 if vector_is_cold_start else row.evidence_count
    updated_vector, updates = apply_evidence(
        vector, domain, outcome,
        calibration_weight=calibration_weight_for(evidence_count_before, CALIBRATION_THRESHOLD),
        allowed=allowed,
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
