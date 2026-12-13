"""
History mastery: how well a child THINKS historically and what they KNOW
of the period they are studying, and deliberately never what they believe
about it.

Reuses MasteryProfile/DiagnosticEvidenceLog exactly as
services/diagnostic/{science,nature_study,music}.py do
(subject_area="history", a new row on MasteryProfile's composite key and
not a new table), with the same shared calibrated blend (`mastery._blend`).

Before this module the History & Geography subject recorded nothing at all
after grade 2 (owner direction 2026-12-08). This makes it record.

## What is measured, and what never is

**Historical knowledge and thinking are measured.** Whether a child can tell
who did what and where in the period they are reading, put events in order
in time, explain why something happened and what followed from it, say what
changed and what stayed the same, and read an old account or source as a
source (who wrote it, when, what it can and cannot tell us).

**A child's opinions, sympathies, patriotism and faith are never measured.**
Which side, party, ruler or cause a child favours, whether they agree with
a source or admire a person, how much they love their country, and anything
about their faith or their family's are theirs. A history lesson asks "why
do you think they chose that?" and "what would you have done?", and those
answers are the child's to give freely and never a thing to be scored. So
the domains are about HOW WELL the child reasons and what they know, never
WHAT they conclude about right and wrong. `FORBIDDEN_DOMAIN_SUBSTRINGS`
states every refusal in code and tests/diagnostic/test_history_and_geography.py
is where it bites.

**Evidence comes from ordinary narration and conversation, never from a
quiz Bede invented to produce it.**

## Grades 3-8, and why every year records every K-8 domain

History evidence starts at grade 3, when Mater Amabilis's written narration
begins and the year's history reading becomes a continuous narrative of a
period. Grades K-2 record nothing here (their geography is Map Practice).

Every catalog year that covers grades 3-8 (data/catalog/year3..8.json)
pairs a narrative history (Our Island Story, George Washington's World, The
Story of the Thirteen Colonies, The Story of the Great Republic, The Story
of Modern France, A History of the English-Speaking Peoples) with Plutarch's
Lives, an ancient writer's own account of real people. A narrative history
is a story of people and places in time with causes and consequences and
change across it; Plutarch is a source a child reads AS a source. So every
K-8 domain is genuinely taught in every one of those years, and
`recordable_domains` gives grades 3-8 all five. The test holds each of
those catalog years to having both kinds of book, so the claim cannot go
stale silently.

## Why the K-8 domains walk in order

A child first tells back who did what and where (narration), then places
it in time, then explains why it happened and what followed, then sees
what changed and what lasted across a longer span, and last reads a source
critically, which needs all of the others. So `next_steps` walks DOMAINS in
that order and reports the first unsecured ones, as phonics, music and
nature study do.

## Grades 9-12

Grades 9-12 record against their own high-school domains (`UPPER_DOMAINS`,
every id prefixed ``hs_``), derived from the reviewed, hash-pinned history
courses (data/curriculum/upper-student/g9..g12-history.json: ancient world,
medieval and early modern world, United States, and government, economics
and the modern world). data/curriculum/upper-observational-scope.json's
`history` section cites the course weeks that teach each domain, per grade,
and `taught_domains()` reads it; if that file cannot be read, a grade 9-12
learner records nothing rather than everything.
`hs_institutions_and_economies` is knowledge of how a government, a law or
a market WORKS, never which policy or party the student favours.

The band is read from the GRADE, never from grade_stage, which files grades
9-12 under "6-8". A K-8 vector never carries an ``hs_`` domain; a 9-12
vector holds the high-school domains its grade's course teaches, and any
K-8 values already stored are kept and never dropped.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from core.grades import is_upper_school_grade
from core.log_redaction import exc_text, learner_ref
from services.diagnostic.mastery import _blend, calibration_weight_for, classify_level

log = logging.getLogger(__name__)

MasteryVector = dict[str, float]

SUBJECT_AREA = "history"

#: History is a lesson or two a week and evidence is capped at one check-in a
#: session, so three observations is a few weeks. The light engines' shared
#: threshold, not lowered to flatter the Progress row.
CALIBRATION_THRESHOLD = 3

_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}

#: Grades 3-8, in developmental order (see the module docstring).
DOMAINS: tuple[str, ...] = (
    "people_and_places",
    "chronology",
    "cause_and_consequence",
    "change_and_continuity",
    "using_sources",
)

#: Grades 9-12, in the order the courses build them.
UPPER_DOMAINS: tuple[str, ...] = (
    "hs_chronology_and_context",
    "hs_geography_and_exchange",
    "hs_cause_and_consequence",
    "hs_change_and_continuity",
    "hs_institutions_and_economies",
    "hs_sourcing_and_corroboration",
    "hs_interpretation",
)

#: Every domain the tool may name. Each grade accepts only its own.
ALL_DOMAINS: tuple[str, ...] = DOMAINS + UPPER_DOMAINS

#: Grades whose history is recorded with the K-8 domains.
K8_RECORDING_GRADES: frozenset[str] = frozenset({"3", "4", "5", "6", "7", "8"})

DOMAIN_LABELS: dict[str, str] = {
    "people_and_places": "People and places of the period",
    "chronology": "Putting events in order in time",
    "cause_and_consequence": "Causes and consequences",
    "change_and_continuity": "What changed and what stayed the same",
    "using_sources": "Reading an old account as a source",
    "hs_chronology_and_context": "Chronology and historical context",
    "hs_geography_and_exchange": "Geography, networks and exchange",
    "hs_cause_and_consequence": "Causation and consequence",
    "hs_change_and_continuity": "Change and continuity over time",
    "hs_institutions_and_economies": "How governments, laws and economies work",
    "hs_sourcing_and_corroboration": "Sourcing and corroborating evidence",
    "hs_interpretation": "Historical interpretation and historiography",
}

DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "people_and_places": (
        "Telling back accurately who did what, and where, in the period they are reading: the real "
        "people, places and events of the story."
    ),
    "chronology": (
        "Putting events in the right order, saying what came before and after, or placing an event "
        "in its century or on a timeline."
    ),
    "cause_and_consequence": (
        "Explaining why something happened (more than one reason where the story gives more than "
        "one) and what followed from it."
    ),
    "change_and_continuity": (
        "Saying what changed over a longer span (in how people lived, ruled, traded or travelled) "
        "and what stayed the same."
    ),
    "using_sources": (
        "Treating an old account (Plutarch, a letter, a chronicle) as a source: who wrote it, when, "
        "and what it can and cannot tell us."
    ),
    "hs_chronology_and_context": (
        "Placing an event, text or development accurately in time and explaining the context it "
        "belongs to, without projecting the present onto it."
    ),
    "hs_geography_and_exchange": (
        "Explaining how geography, environment, trade routes and networks of exchange shaped what "
        "happened."
    ),
    "hs_cause_and_consequence": (
        "Distinguishing long-term causes from triggers, weighing several causes, and tracing "
        "consequences, intended and unintended."
    ),
    "hs_change_and_continuity": (
        "Identifying what changed and what persisted across a period, and explaining why."
    ),
    "hs_institutions_and_economies": (
        "Explaining accurately how an institution, a constitution, a law or a market works and how "
        "it developed. This is understanding how it works, never which policy or party is right."
    ),
    "hs_sourcing_and_corroboration": (
        "Separating a source from an interpretation, naming a source's author, date, purpose and "
        "limits, and checking one account against another."
    ),
    "hs_interpretation": (
        "Explaining how and why historians' interpretations differ, and judging an interpretation "
        "by the evidence it rests on."
    ),
}

#: A domain, tool field or summary key containing any of these is refused,
#: because it would score something about the child rather than how well
#: they think historically: their opinions or sympathies, patriotism or love
#: of country, admiration for a person, political side, moral verdict, or
#: faith.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "opinion", "agree", "belie", "view", "sympath", "side", "favour", "favor",
    "prefer", "patriot", "loyal", "pride", "proud", "allegian", "admir", "hero",
    "politic", "party", "vote", "ideolog", "moral", "virtue", "character",
    "verdict", "judgement", "judgment", "right_or_wrong",
    "faith", "spirit", "devot", "god", "prayer", "worship", "religio", "church",
    "love", "feel", "emotion", "enjoy", "interest", "engage", "attitude", "passion",
})


def taught_domains(grade: Optional[str]) -> Optional[frozenset[str]]:
    """The high-school domains a grade 9-12 learner's history course
    teaches, read from catalog_service.get_upper_school_scope (the empty set,
    never None, if it cannot be read). None outside 9-12."""
    if not is_upper_school_grade(grade):
        return None
    from services.catalog_service import get_upper_school_scope

    return frozenset(get_upper_school_scope(SUBJECT_AREA, grade) or ())


def recordable_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The domains evidence may be recorded for at this grade, in order:
    every K-8 domain for grades 3-8, the taught high-school domains for
    grades 9-12, and nothing for K-2 or an unknown grade. The check-in note
    lists exactly these and the recorder accepts exactly these."""
    taught = taught_domains(grade)
    if taught is not None:
        return tuple(d for d in UPPER_DOMAINS if d in taught)
    if (grade or "").strip() in K8_RECORDING_GRADES:
        return DOMAINS
    return ()


def is_taught(grade: Optional[str], domain: str) -> bool:
    """Whether evidence for `domain` may be recorded at this grade."""
    return domain in recordable_domains(grade)


def new_vector(grade: Optional[str] = None) -> MasteryVector:
    """Cold start: flat 0.5 over the domains this grade records."""
    return {domain: 0.5 for domain in recordable_domains(grade)}


@dataclass
class HistoryUpdate:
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
) -> tuple[MasteryVector, list[HistoryUpdate]]:
    """One check-in's evidence for exactly one domain, the shared blend. An
    unrecognised domain or outcome, or one outside `allowed`, is a true
    no-op and never raises."""
    if domain not in allowed or outcome not in _OUTCOME_SCORES:
        return dict(vector), []
    prior = vector.get(domain, 0.5)
    blended = _blend(prior, _OUTCOME_SCORES[outcome], calibration_weight)
    updated = dict(vector)
    updated[domain] = blended
    return updated, [HistoryUpdate(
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
    engine. A vector carrying any high-school domain shows the high-school
    domains it holds; any other shows the K-8 domains. next_steps walks the
    shown domains in order."""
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
    next_steps = [d["skills"][0] for d in domains if d["skills"][0]["level"] != "secure"][:3]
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
    """Persistence-backed entry point, the same load/update/store shape as
    nature_study.process_evidence against MasteryProfile(subject_area=
    "history"). Best-effort: every exception is caught and logged.

    `grade` picks the domains accepted (recordable_domains). Omitted, only
    the K-8 domains are accepted. A 9-12 write adds that grade's domains to
    a vector stored at an earlier grade, keeping every value already there."""
    allowed = recordable_domains(grade) if grade is not None else DOMAINS
    upper = is_upper_school_grade(grade)
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, encrypt_json, student_aad

    row = None
    cold = False
    aad = student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA)
    try:
        result = await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name,
            MasteryProfile.subject_area == SUBJECT_AREA,
        ))
        row = result.scalar_one_or_none()
        if row is None:
            vector = {d: 0.5 for d in allowed}
            cold = True
        else:
            vector = decrypt_json(row.profile_enc, aad, await student_keys.get_existing(db, student_name))
            if upper:
                for d in allowed:
                    vector.setdefault(d, 0.5)
    except Exception as exc:
        log.warning("History mastery load failed for %s, treating as cold-start: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        vector = {d: 0.5 for d in allowed}
        cold = True

    count_before = 0 if cold else row.evidence_count
    updated_vector, updates = apply_evidence(
        vector, domain, outcome,
        calibration_weight=calibration_weight_for(count_before, CALIBRATION_THRESHOLD),
        allowed=allowed,
    )
    if not updates:
        await db.rollback()
        return None
    try:
        profile_enc = encrypt_json(updated_vector, aad, await student_keys.get_or_create(db, student_name))
        if row is None:
            db.add(MasteryProfile(
                student_name=student_name, subject_area=SUBJECT_AREA,
                evidence_count=1, profile_enc=profile_enc,
            ))
        else:
            row.profile_enc = profile_enc
            row.evidence_count += 1
        await db.commit()
    except Exception as exc:
        await db.rollback()
        log.warning("History mastery persist failed for %s: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        return None
    return updated_vector


async def get_history_summary(db, student_name: str) -> Optional[dict]:
    """Render-only parent summary, the same defensive contract as every
    sibling engine's get_*_summary. None while NEW_EVIDENCE_ENGINES_ENABLED
    is off, so a parent sees no History row for an engine that is not on."""
    from core.config import settings

    if not settings.new_evidence_engines_enabled:
        return None
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, student_aad

    try:
        result = await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name,
            MasteryProfile.subject_area == SUBJECT_AREA,
        ))
        row = result.scalar_one_or_none()
        if row is None:
            return None
        vector = decrypt_json(
            row.profile_enc,
            student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
            await student_keys.get_existing(db, student_name),
        )
    except Exception as exc:
        log.warning("History mastery summary load failed for %s: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        return None
    return build_summary_view(
        vector, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )
