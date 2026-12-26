"""
Picture-study knowledge: what a child has come to KNOW about the pictures
and sculptures they have looked at, and deliberately never how they
RESPONDED to them.

The sibling of services/diagnostic/music.py, built the same way: a new row
on MasteryProfile (subject_area="picture_study"), the same simple calibrated
blend every light engine shares, and a silent tool gated to Art & Music.
Before this module composer study had an engine and picture study, the
other half of the same subject, had none: a child could look at a painter's
work every week for a year and nothing held what they had come to know.

## The line this module is built on

Mater Amabilis picture study is the contemplation of something beautiful:
look closely, put the picture away, tell back what was there. Two different
things could be measured, and only one is ours to touch.

**Knowledge is measured.** What the picture actually shows, who made it and
something of their life, how it was made (paint, fresco, bronze, marble; how
the light falls, how the figures are arranged), when and where it was made,
and how one work compares with another. A child either has these or is
still gathering them, and a parent deciding what to teach next is helped by
knowing which.

**A child's response is never measured.** Whether a child found a picture
beautiful, liked it, preferred it to last week's, was moved by it, or has
"taste" is not Bede's to score, and a number for it would be false precision
about the part of the subject that belongs entirely to the child. Neither is
the child's own drawing: how well a child draws is not knowledge of a work,
and the subject context already tells Bede never to correct a child's
picture. Nor is anything about faith, though many of these works are sacred
art. `FORBIDDEN_DOMAIN_SUBSTRINGS` states every refusal in code, and
tests/diagnostic/test_picture_study.py is where it bites. The check-in note
still tells Bede to delight in the picture with the child; it simply never
writes that down.

## Why the domains walk in order

Looking comes first: a child who cannot yet say what is in the picture is not
helped by being pointed at its period. The story of the artist is told from
the first lessons; how a work was made is seen before it can be placed in
time; and comparing works needs several held in memory. So `next_steps`
walks DOMAINS in this order, phonics' and music's rule, rather than sorting
by probability.

## Grades 9-12

Grades 9-12 are measured against their own high-school domains
(`UPPER_DOMAINS`, every id prefixed ``hs_``), drawn from the visual-art half
of the reviewed 36-week fine arts courses
(data/curriculum/upper-student/g9..g12-fine_arts.json): design principles
and world art in grade 9, medieval to Baroque in 10, Neoclassical to early
photography in 11, and modernism to the present in 12.
data/curriculum/upper-observational-scope.json cites the weeks that teach
each domain per grade and `taught_domains()` reads it. The student's own
drawing studies, portfolio and exhibition weeks are cited by no domain,
for the reason above. If the scope cannot be read, a grade 9-12 learner
records nothing rather than everything.

The band is read from the GRADE (`is_upper_school_grade`), never from
grade_stage, which files grades 9-12 under "6-8". A K-8 vector never carries
an ``hs_`` domain; a 9-12 vector holds the high-school domains its grades
have taught, and any K-8 values stored at an earlier grade are kept. The
public demo declines grades 9-12.

## A family can switch it off

Picture study is a newer, Bede-estimated evidence engine, so it sits behind
core.config's shared `new_evidence_engines_enabled` setting
(`NEW_EVIDENCE_ENGINES_ENABLED`), on by default (owner ruling 2026-12-10).
Switched off: no check-in note, the tool is refused at dispatch, nothing is
written, no read-back, and no summary or Progress row.
"""
from __future__ import annotations

from core.log_redaction import exc_text, learner_ref
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from core.grades import is_upper_school_grade
from services.diagnostic.mastery import _blend, calibration_weight_for, classify_level

log = logging.getLogger(__name__)

MasteryVector = dict[str, float]

SUBJECT_AREA = "picture_study"

# One picture-study lesson a week inside Art & Music, at most one check-in a
# session: three observations is roughly three weeks. Kept at music's
# threshold rather than lowered to flatter the Progress row.
CALIBRATION_THRESHOLD = 3

_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}

#: Developmental order, see the module docstring.
DOMAINS: tuple[str, ...] = (
    "what_the_picture_shows",
    "artist_and_life",
    "medium_and_technique",
    "period_and_place",
    "comparing_works",
)

#: Grades 9-12, in developmental order.
UPPER_DOMAINS: tuple[str, ...] = (
    "hs_visual_analysis",
    "hs_media_and_technique",
    "hs_movements_and_periods",
    "hs_art_in_context",
    "hs_comparing_works",
)

#: Every domain the tool may name. Each grade accepts only its own.
ALL_DOMAINS: tuple[str, ...] = DOMAINS + UPPER_DOMAINS

DOMAIN_LABELS: dict[str, str] = {
    "what_the_picture_shows": "What the picture shows",
    "artist_and_life": "The artist and their life",
    "medium_and_technique": "How it was made",
    "period_and_place": "When and where it was made",
    "comparing_works": "Comparing works",
    "hs_visual_analysis": "Visual analysis: line, light, color and arrangement",
    "hs_media_and_technique": "Media and technique",
    "hs_movements_and_periods": "Movements and periods in art",
    "hs_art_in_context": "Art in its time and place",
    "hs_comparing_works": "Comparing works and interpretations",
}

DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "what_the_picture_shows": (
        "Telling back what is really in the picture or sculpture after looking: the people, "
        "animals, objects, setting and what is happening, in the right places."
    ),
    "artist_and_life": (
        "Recalling who made the work, roughly when they lived, where they worked, and something "
        "true of their life."
    ),
    "medium_and_technique": (
        "Saying how the work was made: paint, fresco, a drawing or print, bronze or marble; "
        "where the light falls, what is near and far, how the figures are arranged."
    ),
    "period_and_place": (
        "Placing the work in its time and place, with a real reason rather than a guess."
    ),
    "comparing_works": (
        "Saying how two works (by the same artist, or by two) are alike and different, and "
        "giving the reason from what is actually in each."
    ),
    "hs_visual_analysis": (
        "Naming and explaining line, shape, color, light and shadow, perspective, proportion and "
        "balance in a real work, and what each is doing there."
    ),
    "hs_media_and_technique": (
        "Explaining how a work was made and what its medium allows: illumination, fresco, oil, "
        "relief and free-standing sculpture, architecture, photography, chance methods."
    ),
    "hs_movements_and_periods": (
        "Placing a work in its movement or period (Gothic, Renaissance, Baroque, Neoclassical, "
        "Romantic, Impressionism, Cubism, Expressionism, later movements) from visible features."
    ),
    "hs_art_in_context": (
        "Connecting a work to the culture, patrons, beliefs and history around it: manuscripts, "
        "humanism, iconography and symbols, portraiture, art in public life."
    ),
    "hs_comparing_works": (
        "Comparing two works or two readings of one work, and supporting each point with "
        "evidence from the works themselves."
    ),
}

#: A domain, tool field, label or summary key containing any of these is
#: refused, because it would score the child's response, taste, preference,
#: drawing or faith rather than anything they know. A test scans DOMAINS,
#: the labels, the tool's input schema and the summary payload against it,
#: and a second test checks it catches the synonyms someone would reach for.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "enjoy", "prefer", "taste", "favourite", "favorite", "like", "emotion",
    "feeling", "appreciat", "engage", "love", "beaut", "pretty", "aesthetic",
    "reaction", "response", "opinion", "moved", "wonder", "delight",
    "talent", "gift", "artistic", "draw", "sketch",
    "faith", "spirit", "devotion", "prayer", "worship", "reverence",
})


def enabled() -> bool:
    """Whether picture study records at all: core.config's shared
    `new_evidence_engines_enabled` flag, read at call time so a test or a
    restart with a changed .env takes effect. On by default, and a family
    can switch it off;
    see the module docstring and docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md
    §13.11."""
    from core.config import settings
    return bool(settings.new_evidence_engines_enabled)


def taught_domains(grade: Optional[str]) -> Optional[frozenset[str]]:
    """The high-school domains a grade 9-12 learner's fine arts course
    teaches, read from catalog_service.get_upper_school_scope (the empty
    set, never None, if it cannot be read). None for K-8, where every K-8
    domain is taught by the picture-study lesson itself."""
    if not is_upper_school_grade(grade):
        return None
    from services.catalog_service import get_upper_school_scope

    return frozenset(get_upper_school_scope(SUBJECT_AREA, grade) or ())


def recordable_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The domains evidence may be recorded for at this grade, in order:
    every K-8 domain for K-8 (or no grade), the taught high-school domains
    for grades 9-12. The check-in note lists exactly these and the recorder
    accepts exactly these.

    The whole engine is one of the newer evidence engines and records only
    while `NEW_EVIDENCE_ENGINES_ENABLED` is on (the default): switched off,
    no grade records anything."""
    if not enabled():
        return ()
    taught = taught_domains(grade)
    if taught is None:
        return DOMAINS
    return tuple(d for d in UPPER_DOMAINS if d in taught)


def is_taught(grade: Optional[str], domain: str) -> bool:
    """Whether evidence for `domain` may be recorded at this grade."""
    return domain in recordable_domains(grade)


def new_vector(grade: Optional[str] = None) -> MasteryVector:
    """Cold start: flat 0.5. K-8 (or no grade): every K-8 domain. Grades
    9-12: the high-school domains that grade's course teaches, never a K-8
    domain."""
    return {domain: 0.5 for domain in recordable_domains(grade)}


@dataclass
class PictureStudyUpdate:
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
) -> tuple[MasteryVector, list[PictureStudyUpdate]]:
    """One check-in's evidence for exactly one domain, the same blend as
    every sibling engine. An unrecognised domain or outcome, or one outside
    `allowed` (the K-8 domains unless the caller passes a 9-12 grade's), is
    a true no-op and never raises, so hallucinated model output cannot
    corrupt a vector or give a K-8 vector a high-school domain."""
    if domain not in allowed or outcome not in _OUTCOME_SCORES:
        return dict(vector), []

    observed = _OUTCOME_SCORES[outcome]
    prior = vector.get(domain, 0.5)
    blended = _blend(prior, observed, calibration_weight)

    updated = dict(vector)
    updated[domain] = blended
    return updated, [PictureStudyUpdate(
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
    engine. next_steps walks the domains in developmental order.

    A vector carrying any high-school domain shows, and walks, the
    high-school domains it holds; any other vector shows the K-8 domains."""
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
    MasteryProfile(subject_area="picture_study"). Best-effort: every
    exception is caught and logged, never raised.

    `grade` picks the band. Omitted or K-8, only the K-8 domains are
    accepted. Grades 9-12 accept only the high-school domains that grade's
    course teaches, and a 9-12 write adds those domains to a vector stored
    at an earlier grade, keeping every value already there."""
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
        log.warning("Picture study mastery load failed for %s, treating as cold-start: %s", learner_ref(student_name), exc_text(exc, student_name))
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
        log.warning("Picture study mastery persist failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    return updated_vector


async def get_picture_study_summary(db, student_name: str) -> Optional[dict]:
    """Render-only parent summary, the same defensive load/None-on-missing
    contract as every sibling engine's get_*_summary. None while the engine
    is switched off, so nothing is shown even if a row was written while it
    was on."""
    if not enabled():
        return None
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
        log.warning("Picture study mastery summary load failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    return build_summary_view(
        vector, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )
