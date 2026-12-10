"""
Geography mastery for grades 3-12: the map skills a child has shown in
Map Practice, measured by code and never by a model.

Reuses MasteryProfile exactly as services/diagnostic/{phonics,science,
nature_study}.py do (subject_area="geography", a new row on MasteryProfile's
composite key and not a new table), with the same shared calibrated blend
(`mastery._blend`).

Before this module geography recorded nothing after grade 2: Map Practice
was K-2 only and wrote ledger rows with no estimate behind them (owner
direction 2026-12-08). Grades 3-12 now practise the map skills their grades
are ready for (services/map_practice.py's levels 3, 6 and 9), and a right
"Your turn" answer there is evidence for that skill.

## Where the evidence comes from

**Only from Map Practice, where every map is drawn by code and every answer
is computed by code.** There is deliberately no model-called
`record_geography_evidence` tool: the map skills here have exact answers, so
the honest instrument is the one that checks them exactly. History's own
lesson check-in (services/diagnostic/history.py) records how a child thinks
about the past, places included; this records whether they can read a map.

## The domains are the map skills

DOMAINS is services/map_practice.py's UPPER_SKILLS, one domain per skill,
banded by the practice level: grades 3-5 (level 3), 6-8 (level 6) and 9-12
(level 9). A grade records only its own band's skills
(`recordable_domains`), the level the routes already read from the SAVED
grade. A learner promoted to a new band keeps every value already stored
and gains the new band's skills; nothing is dropped. K-2 has no geography
estimate at all: its Map Practice stays a work-ledger event only, as it
always was.

## Weights

Map Practice records under the K-2 practice rounds' rules (decision 40(b),
owner ruling 2026-11-16, product defaults): right on the first try is an
observation at weight 0.5, on the second try 0.25, never the early-evidence
boost, one recorded round of at most three answers per sign-in. So from a
fresh record no single practice answer makes a skill secure; two right
first tries can.

**One deliberate difference from K-2 phonics and math.** There, practice
does not advance `evidence_count`, so Bede's own in-lesson check-ins keep
the early boost and the summary stays "calibrating" until enough of those
exist. Geography has no in-lesson check-in at all (see above): every
observation it will ever have is a code-checked practice answer. Keeping
them out of the count would leave the row "calibrating" forever. So each
recorded answer counts, and the threshold is two full rounds
(CALIBRATION_THRESHOLD, six answers) rather than the light engines' three.
The summary reports `practice_answers` as 0: every observation in
`evidence_count` already is a practice answer, and the Progress row would
otherwise count each one twice ("N check-ins, plus N practice answers").

## What is never measured

Where a child lives, their home, street or town; how much they like maps;
anything about their country, patriotism or faith. `FORBIDDEN_DOMAIN_SUBSTRINGS`
states it in code and tests/diagnostic/test_history_and_geography.py bites.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from core.log_redaction import exc_text, learner_ref
from services import map_practice as maps
from services.diagnostic.mastery import _blend, classify_level

log = logging.getLogger(__name__)

MasteryVector = dict[str, float]

SUBJECT_AREA = maps.UPPER_LEDGER_SUBJECT_AREA

#: Two full practice rounds (MAX_RECORDED_ANSWERS is three a round, one
#: round a sign-in), so at least two separate sittings, before the parent's
#: row stops saying "still getting to know your learner".
CALIBRATION_THRESHOLD = 6

_OUTCOME_SCORES: dict[str, float] = {"correct": 1.0, "partial": 0.65, "hint_dependent": 0.35, "incorrect": 0.0}

#: Every grades 3-12 map skill, in teaching order.
DOMAINS: tuple[str, ...] = maps.UPPER_SKILLS

DOMAIN_LABELS: dict[str, str] = {d: maps.SKILL_LABELS[d] for d in DOMAINS}

#: A domain or summary key containing any of these is refused: where the
#: child lives, how they feel about maps or their country, and faith.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "home", "live", "address", "street", "town", "neighbo", "school",
    "patriot", "loyal", "pride", "nation", "country",
    "love", "enjoy", "like", "feel", "interest", "engage", "attitude",
    "faith", "god", "prayer", "spirit",
})


def recordable_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The skills a grade records: its practice level's own, and nothing
    for K-2 (ledger only) or an unknown grade."""
    level = maps.level_for_grade(grade or "")
    if not maps.is_upper_level(level):
        return ()
    return maps.SKILLS[level]


def new_vector(grade: Optional[str] = None) -> MasteryVector:
    return {d: 0.5 for d in recordable_domains(grade)}


@dataclass
class GeographyUpdate:
    domain: str
    prior: float
    posterior: float
    observed_at: str


def apply_evidence(
    vector: MasteryVector, domain: str, outcome: str, weight: float, allowed: tuple[str, ...],
) -> tuple[MasteryVector, list[GeographyUpdate]]:
    """One observation for one skill, the shared blend at exactly `weight`.
    A skill outside `allowed`, or an unknown outcome, is a no-op."""
    if domain not in allowed or outcome not in _OUTCOME_SCORES:
        return dict(vector), []
    prior = vector.get(domain, 0.5)
    blended = _blend(prior, _OUTCOME_SCORES[outcome], weight)
    updated = dict(vector)
    updated[domain] = blended
    return updated, [GeographyUpdate(domain, prior, blended, datetime.now(timezone.utc).isoformat())]


def build_summary_view(
    vector: MasteryVector, student_name: str, evidence_count: int, updated_at: str,
    practice_answers: int = 0,
) -> dict:
    """MasteryProfileSummary-shaped dict. Shows every skill the vector holds,
    in teaching order; next_steps walks them in that order."""
    shown = tuple(d for d in DOMAINS if d in vector)
    domains, gaps = [], []
    for domain in shown:
        probability = vector[domain]
        level = classify_level(probability)
        label = DOMAIN_LABELS[domain]
        band = {"3": "3-5", "6": "6-8", "9": "9-12"}[
            next(lv for lv in maps.UPPER_LEVELS if domain in maps.SKILLS[lv])]
        skill_view = {
            "skill_id": f"{SUBJECT_AREA}.{domain}", "label": label, "domain": label,
            "grade_band": band, "probability": probability, "level": level,
        }
        domains.append({"domain": label, "average_probability": probability, "level": level,
                        "skills": [skill_view]})
        if level == "gap":
            gaps.append(skill_view)
    next_steps = [d["skills"][0] for d in domains if d["skills"][0]["level"] != "secure"][:3]
    return {
        "student_name": student_name,
        "subject_area": SUBJECT_AREA,
        "evidence_count": evidence_count,
        "calibration": evidence_count < CALIBRATION_THRESHOLD,
        "practice_answers": practice_answers,
        "domains": domains,
        "gaps": gaps,
        "next_steps": next_steps,
        "updated_at": updated_at,
    }


async def process_evidence(
    db, student_name: str, domain: str, outcome: str, grade: Optional[str],
    weight: float, *, count_toward_calibration: bool = True,
) -> Optional[MasteryVector]:
    """One Map Practice observation, persisted. `weight` (0 < weight <= 1)
    is how far it moves the estimate, with no early-evidence boost; anything
    outside that range is refused rather than clamped. Each observation
    advances evidence_count (see the module docstring for why geography
    differs from K-2 practice here). Best-effort: every exception is caught
    and logged."""
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0.0 < weight <= 1.0:
        return None
    allowed = recordable_domains(grade)
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, encrypt_json, student_aad

    aad = student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA)
    row = None
    try:
        result = await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name, MasteryProfile.subject_area == SUBJECT_AREA))
        row = result.scalar_one_or_none()
        if row is None:
            vector = new_vector(grade)
        else:
            vector = decrypt_json(row.profile_enc, aad, await student_keys.get_existing(db, student_name))
            for d in allowed:
                vector.setdefault(d, 0.5)
    except Exception as exc:
        log.warning("Geography mastery load failed for %s, treating as cold-start: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        vector = new_vector(grade)

    updated_vector, updates = apply_evidence(vector, domain, outcome, weight, allowed)
    if not updates:
        await db.rollback()
        return None
    try:
        profile_enc = encrypt_json(updated_vector, aad, await student_keys.get_or_create(db, student_name))
        if row is None:
            db.add(MasteryProfile(student_name=student_name, subject_area=SUBJECT_AREA,
                                  evidence_count=1 if count_toward_calibration else 0,
                                  profile_enc=profile_enc))
        else:
            row.profile_enc = profile_enc
            if count_toward_calibration:
                row.evidence_count += 1
        await db.commit()
    except Exception as exc:
        await db.rollback()
        log.warning("Geography mastery persist failed for %s: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        return None
    return updated_vector


async def get_geography_summary(db, student_name: str) -> Optional[dict]:
    """Render-only parent summary, the same defensive contract as every
    sibling engine's."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, student_aad

    try:
        row = (await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name, MasteryProfile.subject_area == SUBJECT_AREA,
        ))).scalar_one_or_none()
        if row is None:
            return None
        vector = decrypt_json(
            row.profile_enc,
            student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
            await student_keys.get_existing(db, student_name),
        )
    except Exception as exc:
        log.warning("Geography mastery summary load failed for %s: %s",
                    learner_ref(student_name), exc_text(exc, student_name))
        return None
    return build_summary_view(
        vector, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )
