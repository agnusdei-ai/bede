"""
Logic mastery: what a student KNOWS and CAN DO in reasoning, and
deliberately never what they believe, whether they agree with anything,
or how charitable or faithful they are.

Reuses MasteryProfile/DiagnosticEvidenceLog exactly as
services/diagnostic/{music,science,phonics}.py do (subject_area="logic", a
new row on MasteryProfile's composite key and not a new table), with the
same shared calibrated blend (`mastery._blend`) rather than the full
CDM/IRT/KST pipeline `skill_map.py` carries for mathematics.

Before this module Subject.logic was taught (services/logic_catalog.py) and
recorded nothing at any grade. This makes the subject's evidence real.

## The domains are the catalog's own content

Every domain is a thing services/logic_catalog.py actually teaches, and no
domain reaches beyond it:

  grades 3-5, the informal moves (`_MOVES`, oral, no vocabulary):
    reasons_and_claims      "How do you know?" and "a reason, or just saying it again?"
    generalizations         "Always, or just sometimes?"
    cause_and_sequence      "Happening after isn't the same as being caused by"
    contradiction           "Both of those can't be true"
    testing_a_claim         "What would change your mind?"
    the_other_side          "What's the best reason against?"

  grades 6-12, the formal material (`_SYLLOGISMS`, `_FALLACIES`, `_SUMMA_ARTICLES`):
    categorical_syllogisms  "All men are mortal; Socrates is a man"
    conditional_arguments   modus ponens and tollens, and the two invalid mirrors
    validity_and_truth      a valid form can still carry a false premise
    informal_fallacies      the eight named fallacies
    disputed_question_form  the five-part shape of a Summa article

The band is read from the GRADE (`grade_to_stage`), the same way
logic_catalog.py reads it: grades 3-5 the informal moves, 6-12 the formal
material. K-2 has no band at all, so nothing can ever be recorded for a K-2
learner here, the fourth place that gate holds after the config validator,
Parent Setup and the catalog.

## Why next_steps walks an order rather than sorting by probability

Both bands are taught in a developmental order: at 3-5, asking for a reason
comes before testing a claim against what would change your mind, and stating
the other side fairly is last because it needs the rest; at 6-12, a valid
form has to be recognisable before "valid is not true" means anything, and
the Summa article's shape is the crown of the band. So `next_steps` walks
the band and reports the first unsecured domains (phonics' and music's rule),
never the lowest number.

## What is never measured

**Knowledge and skill are measured**: whether a student can tell a reason
from a restatement, a valid form from an invalid one, a named fallacy from
its neighbours, the parts of a disputed question in order.

**Agreement, belief, faith, charity and character are never measured.**
Logic is the one subject where a score could quietly become a score of what
a child believes: "did they accept the argument" looks like a reasoning
measure and is not one. The Summa article is the one religious item in the
subject, and only its SHAPE is ever recorded, never whether a student found
the argument convincing (logic_catalog.py's own block forbids testing
"whether they are convinced"). Nor is how kind, humble or charitable a
student is, which the subject's guardrails govern by rule, the same refusal
CLAUDE.md makes for a child's spiritual engagement and for character
virtues. `FORBIDDEN_DOMAIN_SUBSTRINGS` states it in code and
tests/diagnostic/test_logic.py scans the domains, the tool's input schema
and the summary payload against it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from core.log_redaction import exc_text, learner_ref
from models.schemas import GradeStage, grade_to_stage
from services.diagnostic.mastery import _blend, calibration_weight_for, classify_level

log = logging.getLogger(__name__)

MasteryVector = dict[str, float]

SUBJECT_AREA = "logic"

# One fifteen-minute Logic block a week or so, at most one check-in per
# session: sparse, like music. Kept at the sibling engines' threshold rather
# than lowered to flatter the card.
CALIBRATION_THRESHOLD = 3

_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}

#: Grades 3-5, in the order they are taught. See the module docstring.
INFORMAL_DOMAINS: tuple[str, ...] = (
    "reasons_and_claims",
    "generalizations",
    "cause_and_sequence",
    "contradiction",
    "testing_a_claim",
    "the_other_side",
)

#: Grades 6-12, in the order they are taught.
FORMAL_DOMAINS: tuple[str, ...] = (
    "categorical_syllogisms",
    "conditional_arguments",
    "validity_and_truth",
    "informal_fallacies",
    "disputed_question_form",
)

ALL_DOMAINS: tuple[str, ...] = INFORMAL_DOMAINS + FORMAL_DOMAINS

#: Which catalog move each 3-5 domain is drawn from
#: (services/logic_catalog.py's `_MOVES` move_id). Every move belongs to
#: exactly one domain; tests hold the two to each other.
MOVE_DOMAIN: dict[str, str] = {
    "how_do_you_know": "reasons_and_claims",
    "reason_or_restatement": "reasons_and_claims",
    "always_or_sometimes": "generalizations",
    "after_is_not_because": "cause_and_sequence",
    "both_cant_be_true": "contradiction",
    "what_would_change": "testing_a_claim",
    "best_reason_against": "the_other_side",
}

DOMAIN_LABELS: dict[str, str] = {
    "reasons_and_claims": "Telling a reason from a claim",
    "generalizations": "Always, or just sometimes",
    "cause_and_sequence": "After is not the same as because",
    "contradiction": "Spotting two things that can't both be true",
    "testing_a_claim": "How we could check a claim",
    "the_other_side": "Stating the other side fairly",
    "categorical_syllogisms": "All-and-some arguments (syllogisms)",
    "conditional_arguments": "If-then arguments",
    "validity_and_truth": "Valid is not the same as true",
    "informal_fallacies": "Naming common mistakes in reasoning",
    "disputed_question_form": "The parts of a disputed question",
}

#: Bede-facing description of what each domain looks like in a Logic lesson,
#: threaded into the check-in note so evidence is recorded against what
#: really happened rather than the nearest label.
DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "reasons_and_claims": (
        "Asking \"how do you know?\", and telling a real reason from the same claim said again."
    ),
    "generalizations": (
        "Noticing whether something is true every time or was only seen a few times."
    ),
    "cause_and_sequence": (
        "Telling something that caused another thing from something that only happened before it."
    ),
    "contradiction": (
        "Noticing when two statements cannot both be true."
    ),
    "testing_a_claim": (
        "Saying what we would expect to see if a claim were true, and how we could check it."
    ),
    "the_other_side": (
        "Stating the best reason someone might disagree, fairly, before giving an answer."
    ),
    "categorical_syllogisms": (
        "Judging whether an all/no/some argument's conclusion really follows from its premises."
    ),
    "conditional_arguments": (
        "Telling the two safe if-then moves from affirming the consequent and denying the antecedent."
    ),
    "validity_and_truth": (
        "Seeing that a correctly built argument can still reach a false conclusion from a false premise."
    ),
    "informal_fallacies": (
        "Recognising a named fallacy from the fixed examples and explaining why it fails."
    ),
    "disputed_question_form": (
        "Knowing the five parts of a Summa article in order and what each one does. The form "
        "only, never whether the student is convinced by the argument."
    ),
}

#: A domain, tool field or summary key containing any of these is refused,
#: because it would score what a student believes or who they are rather
#: than what they know or can do. Code half of the module docstring's
#: refusal; tests/diagnostic/test_logic.py scans against it.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "agree", "belie", "convinc", "persuad", "accept", "opinion", "conviction",
    "faith", "spirit", "devotion", "god", "pray", "worship", "religio", "church",
    "piety", "pious", "creed", "doctrin",
    "charit", "kind", "humil", "humble", "virtue", "character", "moral",
    "polit", "parent", "obedien", "respect", "attitude", "motivat", "engage",
    "enjoy", "love", "prefer", "favorite", "favourite", "feeling", "emotion",
    "winning", "debate_win",
})


def band_for_grade(grade: Optional[str]) -> tuple[str, ...]:
    """The domains a learner in `grade` is taught, in order: the informal
    moves for grades 3-5, the formal material for 6-12, nothing at all for
    K-2 or an unreadable grade."""
    if not (grade or "").strip():
        return ()
    stage = grade_to_stage(grade)
    if stage == GradeStage.core_mastery:
        return INFORMAL_DOMAINS
    if stage == GradeStage.independent:
        return FORMAL_DOMAINS
    return ()


def recordable_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The domains evidence may be recorded for at this grade. The check-in
    note lists exactly these and every recorder accepts exactly these."""
    return band_for_grade(grade)


def is_recordable(grade: Optional[str], domain: str) -> bool:
    return domain in recordable_domains(grade)


def new_vector(grade: Optional[str] = None) -> MasteryVector:
    """Cold start: flat 0.5 across the grade's own band only. A 3-5 vector
    never carries a formal domain, so a parent is never shown syllogisms
    "developing" for a child who has not met one."""
    return {domain: 0.5 for domain in band_for_grade(grade)}


@dataclass
class LogicUpdate:
    domain: str
    prior: float
    posterior: float
    observed_at: str


def apply_evidence(
    vector: MasteryVector,
    domain: str,
    outcome: str,
    calibration_weight: float = 1.0,
    allowed: tuple[str, ...] = ALL_DOMAINS,
) -> tuple[MasteryVector, list[LogicUpdate]]:
    """One observation for exactly one domain, the shared blend every
    sibling engine uses. Anything unrecognised, or outside `allowed`, is a
    true no-op and never raises."""
    if domain not in allowed or outcome not in _OUTCOME_SCORES:
        return dict(vector), []
    observed = _OUTCOME_SCORES[outcome]
    prior = vector.get(domain, 0.5)
    blended = _blend(prior, observed, calibration_weight)
    updated = dict(vector)
    updated[domain] = blended
    return updated, [LogicUpdate(
        domain=domain, prior=prior, posterior=blended,
        observed_at=datetime.now(timezone.utc).isoformat(),
    )]


def _skill_view(domain: str, probability: float) -> dict:
    return {
        "skill_id": f"{SUBJECT_AREA}.{domain}",
        "label": DOMAIN_LABELS[domain],
        "domain": DOMAIN_LABELS[domain],
        "grade_band": "3-5" if domain in INFORMAL_DOMAINS else "6-12",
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
    engine. A vector holding any formal domain shows the formal band (the
    student is measured there now; their 3-5 values are kept in the record
    but no longer shown); otherwise the informal band. next_steps walks the
    shown band in its taught order."""
    if any(d in vector for d in FORMAL_DOMAINS):
        shown = tuple(d for d in FORMAL_DOMAINS if d in vector)
    else:
        shown = tuple(d for d in INFORMAL_DOMAINS if d in vector)
    domains, gaps, views = [], [], []
    for domain in shown:
        view = _skill_view(domain, vector.get(domain, 0.5))
        views.append(view)
        domains.append({
            "domain": view["label"],
            "average_probability": view["probability"],
            "level": view["level"],
            "skills": [view],
        })
        if view["level"] == "gap":
            gaps.append(view)
    return {
        "student_name": student_name,
        "subject_area": SUBJECT_AREA,
        "evidence_count": evidence_count,
        "calibration": evidence_count < CALIBRATION_THRESHOLD,
        "domains": domains,
        "gaps": gaps,
        "next_steps": [v for v in views if v["level"] != "secure"][:3],
        "updated_at": updated_at,
    }


def focus_domain(grade: Optional[str], vector: Optional[dict] = None) -> Optional[str]:
    """The first domain of the grade's band the record does not show as
    secure, walked in taught order; with no record, the band's first. None
    outside grades 3-12. The practice round's focus comes from here, from
    the SAVED record, never from a request."""
    band = band_for_grade(grade)
    for domain in band:
        if vector is None or classify_level(vector.get(domain, 0.5)) != "secure":
            return domain
    return band[0] if band else None


async def process_evidence(
    db, student_name: str, domain: str, outcome: str, grade: Optional[str],
    *, weight: float = 1.0, skip_calibration_boost: bool = False,
    count_toward_calibration: bool = True,
) -> Optional[MasteryVector]:
    """Persistence-backed entry point, the load/update/store shape every
    sibling engine uses, against MasteryProfile(subject_area="logic").
    Best-effort: every exception is caught and logged, never raised.

    `grade` picks the band and is required: a domain outside the grade's
    band is a no-op, so K-2 records nothing. A write at a new band adds that
    band's domains to a stored vector, keeping every value already there.

    `weight`, `skip_calibration_boost` and `count_toward_calibration` follow
    phonics.process_evidence exactly and only the practice round passes
    them: its answers move the estimate by their weight alone (0.5 first
    try, 0.25 second) and stay out of the count that ends the early boost
    and the "still getting to know your learner" line.
    """
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0.0 < weight <= 1.0:
        return None
    allowed = recordable_domains(grade)
    if domain not in allowed:
        return None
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
            for d in allowed:
                vector.setdefault(d, 0.5)
    except Exception as exc:
        log.warning("Logic mastery load failed for %s, treating as cold-start: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        vector = new_vector(grade)
        vector_is_cold_start = True

    evidence_count_before = 0 if vector_is_cold_start else row.evidence_count
    boost = 1.0 if skip_calibration_boost else calibration_weight_for(
        evidence_count_before, CALIBRATION_THRESHOLD)
    updated_vector, updates = apply_evidence(
        vector, domain, outcome, calibration_weight=boost * weight, allowed=allowed,
    )
    if not updates:
        await db.rollback()
        return None

    try:
        profile_enc = encrypt_json(
            updated_vector, aad, await student_keys.get_or_create(db, student_name),
        )
        counted = 1 if count_toward_calibration else 0
        if row is None:
            db.add(MasteryProfile(
                student_name=student_name,
                subject_area=SUBJECT_AREA,
                evidence_count=counted,
                profile_enc=profile_enc,
            ))
        else:
            row.profile_enc = profile_enc
            row.evidence_count += counted
        await db.commit()
    except Exception as exc:
        await db.rollback()
        log.warning("Logic mastery persist failed for %s: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        return None
    return updated_vector


async def load_vector(db, student_name: str) -> Optional[dict]:
    """The stored vector, or None. Read-only."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, student_aad

    try:
        row = (await db.execute(
            select(MasteryProfile).where(
                MasteryProfile.student_name == student_name,
                MasteryProfile.subject_area == SUBJECT_AREA,
            )
        )).scalar_one_or_none()
        if row is None:
            return None
        return decrypt_json(
            row.profile_enc,
            student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
            await student_keys.get_existing(db, student_name),
        )
    except Exception as exc:
        log.warning("Logic mastery load failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None


async def get_logic_summary(db, student_name: str) -> Optional[dict]:
    """Render-only parent summary, the same defensive load/None-on-missing
    contract as every sibling engine's get_*_summary, plus the count of
    practice-round answers kept apart from Bede's own check-ins (phonics'
    `practice_answers`)."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, student_aad
    from services.diagnostic.activity import count_from_source

    try:
        row = (await db.execute(
            select(MasteryProfile).where(
                MasteryProfile.student_name == student_name,
                MasteryProfile.subject_area == SUBJECT_AREA,
            )
        )).scalar_one_or_none()
        if row is None:
            return None
        vector = decrypt_json(
            row.profile_enc,
            student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
            await student_keys.get_existing(db, student_name),
        )
    except Exception as exc:
        log.warning("Logic mastery summary load failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None
    view = build_summary_view(
        vector, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )
    view["practice_answers"] = await count_from_source(db, student_name, SUBJECT_AREA, "practice_round")
    return view
