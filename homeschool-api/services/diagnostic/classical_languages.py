"""
Latin and Greek mastery: what a student KNOWS and CAN DO in the two
classical-language subjects, K-12, and deliberately never anything about
their faith.

Before this module the two subjects recorded one number each: the
`latin` and `greek` rows of services/diagnostic/language_exposure.py,
which exists for a single word met in passing in History, Saints or Art &
Music. That is the right instrument for a passing word and the wrong one
for a subject a child studies every week from kindergarten to grade 12:
it cannot tell a parent whether their child reads the Greek alphabet,
recognises the endings, or can put a known Vulgate line into English. This
module is the real engine; language_exposure keeps doing exactly what it
did for the opportunistic moments, untouched.

## One module, two subject areas (and why)

Each language is its own MasteryProfile row (subject_area "latin" and
"greek"), so its own Progress row and its own summary: families choose the
two subjects independently, and a child taking both should see two honest
pictures rather than one blended one. Both are served by THIS module rather
than two near-copies because the rules are the same rules: the domain
order, the band gating, the refusals, the blend and the practice weights.
Two modules would be two places for those to drift apart, which is the
failure this repository keeps a list of.

## What is measured

Knowledge and skill in the language itself: hearing and saying the words,
the Greek alphabet and transliteration, what the words mean, the English
words that grew from them, how the endings show a word's job, and putting a
known line into English. At grades 9-12, parsing a known sentence fully and
comparing printed translations of it.

## What is never measured

Anything about the child's faith. The two subjects are built on Christian
texts (the Vulgate, the Greek New Testament, the Great Commandment), and a
child who can parse `Diliges Dominum Deum tuum` has shown something about
Latin, never something about their love of God. Recording "devotion",
"belief", "piety" or a child's response to Scripture would be the spiritual
engagement metric CLAUDE.md forbids, collected through a language lesson.
`FORBIDDEN_DOMAIN_SUBSTRINGS` states that refusal in code, and
tests/diagnostic/test_classical_languages.py scans the domains, labels,
hints, the tool's input schema and the rendered summary for it.

## Why the domains walk in order, by band

Both catalogs teach in the classical order (services/latin_catalog.py and
greek_catalog.py, `_STAGE_METHOD`): ear before eye, eye before grammar,
grammar before translation. K-2 is heard and said (and, in Greek, the
letters); 3-5 adds roots and, in Latin, noticing endings, and in Greek
reading and transliterating; 6-8 reads whole phrases; 9-12 parses and
compares translations. `DOMAIN_MIN_BAND` encodes exactly that, so a
kindergartner is never recorded on translation and a fifth grader never on
full parsing, and `next_steps` walks the domains in that order (phonics'
rule) rather than sorting by probability.

The band is read from the GRADE: grades 9-12 are their own band even
though grade_to_stage files them under "6-8". There is no 9-12 catalog
block, and no high-school domain invents Latin or Greek: parsing and
comparing translations are measured on the sentences the student actually
met.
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

#: The two subject areas this module serves, one MasteryProfile row each.
SUBJECT_AREAS = ("latin", "greek")
LANGUAGES: tuple[str, ...] = SUBJECT_AREAS

#: A weekly subject with one check-in a session at most, the light engines'
#: shared threshold rather than one lowered to flatter the Progress row.
CALIBRATION_THRESHOLD = 3

_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}

#: The grade bands, youngest first.
BANDS: tuple[str, ...] = ("K-2", "3-5", "6-8", "9-12")

#: Each language's domains in developmental order (see the docstring).
DOMAINS: dict[str, tuple[str, ...]] = {
    "latin": (
        "pronunciation",
        "vocabulary",
        "foundational_terms",
        "derivatives",
        "grammar_forms",
        "translation",
        "hs_parsing",
        "hs_translation_comparison",
    ),
    "greek": (
        "alphabet",
        "pronunciation",
        "vocabulary",
        "foundational_terms",
        "transliteration",
        "derivatives",
        "grammar_forms",
        "translation",
        "hs_parsing",
        "hs_translation_comparison",
    ),
}

#: Every domain id either language uses, for the tool's enum.
ALL_DOMAINS: tuple[str, ...] = tuple(dict.fromkeys(DOMAINS["greek"] + DOMAINS["latin"]))

#: The youngest band each domain may be recorded for. Read from the
#: catalogs' own stage methods: Latin notices endings from grade 3, Greek
#: from grade 6 (its 3-5 stage is reading and transliterating); neither
#: translates before grade 6; parsing and comparing translations are 9-12.
DOMAIN_MIN_BAND: dict[str, dict[str, str]] = {
    "latin": {
        "pronunciation": "K-2",
        "vocabulary": "K-2",
        "foundational_terms": "K-2",
        "derivatives": "3-5",
        "grammar_forms": "3-5",
        "translation": "6-8",
        "hs_parsing": "9-12",
        "hs_translation_comparison": "9-12",
    },
    "greek": {
        "alphabet": "K-2",
        "pronunciation": "K-2",
        "vocabulary": "K-2",
        "foundational_terms": "K-2",
        "transliteration": "3-5",
        "derivatives": "3-5",
        "grammar_forms": "6-8",
        "translation": "6-8",
        "hs_parsing": "9-12",
        "hs_translation_comparison": "9-12",
    },
}

DOMAIN_LABELS: dict[str, str] = {
    "alphabet": "The Greek alphabet",
    "pronunciation": "Saying the words aloud",
    "vocabulary": "Word meanings",
    "foundational_terms": "The six foundational words",
    "transliteration": "Writing Greek in our letters",
    "derivatives": "Words that grew from these roots",
    "grammar_forms": "Forms and endings",
    "translation": "Translating a known line",
    "hs_parsing": "Parsing a known sentence",
    "hs_translation_comparison": "Comparing translations",
}

#: What each domain looks like in a lesson, threaded into the check-in note
#: so evidence is recorded against what actually happened.
DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "alphabet": "Naming a Greek letter, or giving its sound, from the letters taught so far.",
    "pronunciation": "Saying a word from this block aloud the way it was taught.",
    "vocabulary": "Recalling what one of this stage's words means.",
    "foundational_terms": "Recalling what this week's foundational word means, or where it comes from.",
    "transliteration": "Turning a short Greek word into our letters, or back again.",
    "derivatives": "Naming a word in their own language that grew from one of these roots.",
    "grammar_forms": "Noticing what a changed ending does to a word's job in the sentence.",
    "translation": "Putting a line from this block into their own words, in their own language.",
    "hs_parsing": "Giving each word's case, number, person or tense in a sentence met in this subject.",
    "hs_translation_comparison": "Explaining why two printed translations of a line met here differ.",
}

#: A domain id, label or hint containing any of these is refused: it would
#: be a measure of the child's faith (or their feelings about the text)
#: rather than of the language. See the module docstring.
FORBIDDEN_DOMAIN_SUBSTRINGS: frozenset[str] = frozenset({
    "faith", "belie", "devot", "piet", "pious", "pray", "worship", "spiritual",
    "reveren", "holiness", "sanctity", "conscience", "conversion", "virtue",
    "love", "enjoy", "delight", "wonder", "feeling", "emotion", "engage",
    "sincer", "obedien", "soul", "grace",
})


def band_for_grade(grade: Optional[str]) -> Optional[str]:
    """The band from the GRADE (9-12 is its own band). None for a grade
    this module does not know, which records nothing."""
    g = (grade or "").strip().upper()
    if is_upper_school_grade(g):
        return "9-12"
    if g in ("K", "0", "1", "2"):
        return "K-2"
    if g in ("3", "4", "5"):
        return "3-5"
    if g in ("6", "7", "8"):
        return "6-8"
    return None


def recordable_domains(language: str, grade: Optional[str]) -> tuple[str, ...]:
    """The domains a learner at this grade may be recorded on, in order.
    Empty for an unknown language or grade."""
    band = band_for_grade(grade)
    if language not in DOMAINS or band is None:
        return ()
    reach = BANDS.index(band)
    return tuple(d for d in DOMAINS[language] if BANDS.index(DOMAIN_MIN_BAND[language][d]) <= reach)


def is_recordable(language: str, grade: Optional[str], domain: str) -> bool:
    return domain in recordable_domains(language, grade)


def new_vector(language: str, grade: Optional[str]) -> MasteryVector:
    """Cold start: 0.5 across the domains this grade may record."""
    return {domain: 0.5 for domain in recordable_domains(language, grade)}


def complete_for_grade(vector: MasteryVector, language: str, grade: Optional[str]) -> MasteryVector:
    """Add, at 0.5, any domain the grade now reaches that the stored vector
    lacks (a promoted learner), and keep every value already stored."""
    out = dict(vector)
    for domain in recordable_domains(language, grade):
        out.setdefault(domain, 0.5)
    return out


@dataclass
class ClassicalUpdate:
    domain: str
    prior: float
    posterior: float
    observed_at: str


def apply_evidence(
    vector: MasteryVector,
    language: str,
    domain: str,
    outcome: str,
    calibration_weight: float = 1.0,
) -> tuple[MasteryVector, list[ClassicalUpdate]]:
    """One observation of one domain, through the shared blend. An unknown
    language, domain or outcome is a true no-op and never raises."""
    if language not in DOMAINS or domain not in DOMAINS[language] or outcome not in _OUTCOME_SCORES:
        return dict(vector), []
    prior = vector.get(domain, 0.5)
    posterior = _blend(prior, _OUTCOME_SCORES[outcome], calibration_weight)
    updated = dict(vector)
    updated[domain] = posterior
    return updated, [ClassicalUpdate(
        domain=domain, prior=prior, posterior=posterior,
        observed_at=datetime.now(timezone.utc).isoformat(),
    )]


def build_summary_view(
    vector: MasteryVector,
    language: str,
    student_name: str,
    evidence_count: int,
    updated_at: str,
) -> dict:
    """MasteryProfileSummary-shaped dict, the same contract every sibling
    engine returns. Domains appear in developmental order and only those the
    vector holds; next_steps walks that order (phonics' rule)."""
    domains = []
    gaps = []
    for domain in DOMAINS[language]:
        if domain not in vector:
            continue
        probability = vector[domain]
        level = classify_level(probability)
        label = DOMAIN_LABELS[domain]
        skill_view = {
            "skill_id": f"{language}.{domain}",
            "label": label,
            "domain": label,
            "grade_band": "9-12" if domain.startswith("hs_") else "",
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
        "subject_area": language,
        "evidence_count": evidence_count,
        "calibration": evidence_count < CALIBRATION_THRESHOLD,
        "domains": domains,
        "gaps": gaps,
        "next_steps": next_steps,
        "updated_at": updated_at,
    }


async def process_evidence(
    db,
    student_name: str,
    language: str,
    domain: str,
    outcome: str,
    grade: Optional[str],
    *,
    weight: float = 1.0,
    skip_calibration_boost: bool = False,
    count_toward_calibration: bool = True,
) -> Optional[MasteryVector]:
    """Load, update and store MasteryProfile(subject_area=language).

    A domain the grade may not record is refused before anything is read.
    `weight`, `skip_calibration_boost` and `count_toward_calibration` mean
    exactly what they mean in phonics.process_evidence: a lesson check-in
    passes none of them; a practice round's answer passes its weight
    (0.5 first try, 0.25 second), skips the early boost and is kept out of
    evidence_count (the K-2 practice rules, owner rulings 2026-11-16).
    Best-effort: every failure is logged and None is returned, never raised.
    """
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, encrypt_json, student_aad

    if not is_recordable(language, grade, domain) or outcome not in _OUTCOME_SCORES:
        return None
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0.0 < weight <= 1.0:
        return None

    aad = student_aad("mastery_profiles", "profile_enc", student_name, language)
    row = None
    cold = False
    try:
        row = (await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name,
            MasteryProfile.subject_area == language,
        ))).scalar_one_or_none()
        if row is None:
            vector, cold = new_vector(language, grade), True
        else:
            vector = complete_for_grade(
                decrypt_json(row.profile_enc, aad, await student_keys.get_existing(db, student_name)),
                language, grade,
            )
    except Exception as exc:
        log.warning("%s mastery load failed for %s, treating as cold-start: %s",
                    language, learner_ref(student_name), exc_text(exc, student_name))
        vector, cold = new_vector(language, grade), True

    count_before = 0 if cold or row is None else row.evidence_count
    boost = 1.0 if skip_calibration_boost else calibration_weight_for(count_before, CALIBRATION_THRESHOLD)
    updated, updates = apply_evidence(vector, language, domain, outcome, calibration_weight=weight * boost)
    if not updates:
        await db.rollback()
        return None

    try:
        profile_enc = encrypt_json(updated, aad, await student_keys.get_or_create(db, student_name))
        increment = 1 if count_toward_calibration else 0
        if row is None:
            db.add(MasteryProfile(
                student_name=student_name, subject_area=language,
                evidence_count=increment, profile_enc=profile_enc,
            ))
        else:
            row.profile_enc = profile_enc
            row.evidence_count += increment
        await db.commit()
    except Exception as exc:
        await db.rollback()
        log.warning("%s mastery persist failed for %s: %s",
                    language, learner_ref(student_name), exc_text(exc, student_name))
        return None
    return updated


async def _get_summary(db, student_name: str, language: str) -> Optional[dict]:
    from sqlalchemy import select

    from core import student_keys
    from core.database import MasteryProfile
    from core.encryption import decrypt_json, student_aad

    try:
        row = (await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name,
            MasteryProfile.subject_area == language,
        ))).scalar_one_or_none()
        if row is None:
            return None
        vector = decrypt_json(
            row.profile_enc,
            student_aad("mastery_profiles", "profile_enc", student_name, language),
            await student_keys.get_existing(db, student_name),
        )
    except Exception as exc:
        log.warning("%s mastery summary load failed for %s: %s",
                    language, learner_ref(student_name), exc_text(exc, student_name))
        return None
    return build_summary_view(
        vector, language, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )


async def get_latin_summary(db, student_name: str) -> Optional[dict]:
    return await _get_summary(db, student_name, "latin")


async def get_greek_summary(db, student_name: str) -> Optional[dict]:
    return await _get_summary(db, student_name, "greek")
