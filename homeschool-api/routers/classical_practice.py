"""Latin and Greek practice rounds (services/classical_practice.py), K-12.

    GET  /classical-practice/{student}/{language}/lesson                 a new round
    POST /classical-practice/{student}/{language}/lessons/{id}/answers   check one answer

Built on the K-2 practice routes' rules, reused rather than copied
(routers/k2_practice.py): the signed lesson id, one recorded round per
language per sign-in with at most MAX_RECORDED_ANSWERS recorded answers,
two tries in "Your turn", and the weights (0.5 on the first try, 0.25 on the
second, no early-evidence boost, kept out of evidence_count). A right answer
records one work-ledger row (source "practice_round") and, when mastery
profiles are kept, one observation in that language's engine
(services/diagnostic/classical_languages.py). Watching and Together record
nothing; a shown answer records nothing.

Who may have a round: the learner's SAVED plan must include the subject
(Latin or Greek), the saved practice setting must be "todays_subjects", and
the saved grade decides the band. Nothing in a request chooses any of that.
No call here reaches an AI provider, and nothing about a lesson is stored.
"""
from __future__ import annotations

import hmac
import logging
import secrets
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent
from core import lesson_id as lesson_signing
from core.config import settings
from core.database import get_db
from core.demo_code_session import get_personalization
from core.deps import (
    require_demo_practice_preview, require_family_data_write, require_learner_access, require_real_user,
)
from models.schemas import SessionConfig, Subject
from routers.k2_practice import (
    FIRST_TRY_WEIGHT, NOT_FOUND, SECOND_TRY_WEIGHT, YOUR_TURN_TRIES, PhonicsAnswer,
    _saved_config, _settle,
)
from services import classical_practice
from services.diagnostic import classical_languages
from services.diagnostic.activity import record_activity
from services.diagnostic_demo import record_work_done_demo

log = logging.getLogger("sage.classical_practice")

router = APIRouter(prefix="/classical-practice", tags=["classical-practice"])

Language = Literal["latin", "greek"]

class ClassicalAnswer(PhonicsAnswer):
    """One answer: a tapped choice or spoken words, never anything else. A
    choice may be a whole English line, so it may be longer than a K-2
    choice; it must still be exactly one of the question's own choices."""
    choice: Optional[str] = Field(default=None, max_length=300)


#: The subject each language's round belongs to.
LANGUAGE_SUBJECT: dict[str, Subject] = {"latin": Subject.latin, "greek": Subject.greek}


def area_for(language: str) -> str:
    """The per-sign-in round key and the lesson signing area: its own per
    language, so a Latin id is a forgery to the Greek route and the two
    languages each get their own recorded round."""
    return f"classical_{language}"


def _mac(student_name: str, language: str, body: str) -> str:
    return lesson_signing.lesson_mac(f"classical-practice-{language}", student_name, body)


def mint_lesson_id(student_name: str, language: str, band: str, salt: int, seed: int, locale: str) -> str:
    body = (f"{classical_languages.BANDS.index(band)}-{salt}-{seed}-"
            f"{lesson_signing.utc_now():%Y%m%d}-{locale}")
    return f"{body}-{_mac(student_name, language, body)}"


def read_lesson_id(student_name: str, language: str, lesson_id: str):
    """(band, salt, seed, day, locale) for an id this server signed for this
    learner and language, today or yesterday. Anything else is the same 404."""
    try:
        band_i, salt, seed, day, locale, mac = lesson_id.split("-")
        body = f"{band_i}-{salt}-{seed}-{day}-{locale}"
        if not hmac.compare_digest(mac, _mac(student_name, language, body)):
            raise ValueError
        if day not in lesson_signing.valid_days(lesson_signing.utc_now()) or locale not in ("en", "es"):
            raise ValueError
        from datetime import datetime
        when = datetime.strptime(day, "%Y%m%d").date()
        return classical_languages.BANDS[int(band_i)], int(salt), int(seed), when, locale
    except (ValueError, IndexError):
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


def band_from(config: SessionConfig, language: str) -> str:
    """The band from the SAVED plan, or the same 404 when this learner has no
    round: the subject not in the plan, practice not offered, or no band."""
    band = classical_languages.band_for_grade(config.grade)
    if (band is None or LANGUAGE_SUBJECT[language] not in config.subjects
            or config.practice_offers != "todays_subjects"):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return band


def _locale(auth: dict) -> str:
    return "es" if (auth.get("locale") or settings.locale) == "es" else "en"


def _salt(config: SessionConfig) -> int:
    try:
        return int(config.current_term or 0)
    except (TypeError, ValueError):
        return 0


# ── The public demo (owner rulings 2026-12-10) ───────────────────────────────
#
# The same round, built and checked the same way, with the demo's own work
# record and never a mastery estimate (the demo has no learner database), as
# Logic's Reasoning Practice does. The grade comes from the live demo session,
# never the request. Fixed /demo/... paths come before the household
# /{student_name}/... paths, which would otherwise catch them.

def _demo_key(auth: dict) -> str:
    code = auth.get("code")
    if not isinstance(code, str) or not code:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return f"demo:{code}"


async def _demo_band(auth: dict) -> tuple[str, str]:
    _demo_key(auth)
    _name, grade = await get_personalization(auth["code"])
    band = classical_languages.band_for_grade(grade or settings.demo_grade)
    if band is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return band, (grade or settings.demo_grade)


@router.get("/demo/{language}/lesson")
async def new_demo_lesson(language: Language, auth: dict = Depends(require_demo_practice_preview)) -> dict:
    key = _demo_key(auth)
    band, _grade = await _demo_band(auth)
    locale = _locale(auth)
    seed = secrets.randbelow(1_000_000)
    lesson_id = mint_lesson_id(key, language, band, 0, seed, locale)
    _b, _s, _seed, day, _loc = read_lesson_id(key, language, lesson_id)
    payload = classical_practice.lesson_payload(classical_practice.build_lesson(language, band, locale, 0, seed, day))
    payload["lesson_id"] = lesson_id
    payload["your_turn_tries"] = YOUR_TURN_TRIES
    return payload


@router.post("/demo/{language}/lessons/{lesson_id}/answers")
async def answer_demo(
    language: Language,
    lesson_id: str,
    body: ClassicalAnswer,
    auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    key = _demo_key(auth)
    current, grade = await _demo_band(auth)
    band, salt, seed, day, locale = read_lesson_id(key, language, lesson_id)
    if band != current:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        task = classical_practice.build_task(language, band, locale, salt, seed, day, body.phase, body.index)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None

    async def _record_demo(first_try: bool) -> bool:
        """The demo session's work record only, never a mastery estimate."""
        await record_work_done_demo(
            auth["code"], language, task.domain, classical_languages.DOMAIN_LABELS[task.domain],
            "correct" if first_try else "partial",
        )
        return True

    return await _settle(
        None, key, lesson_id, body, auth, task, area_for(language),
        lambda text: classical_practice.match_spoken(task, text),
        _record_demo,
    )


@router.get("/{student_name}/{language}/lesson")
async def new_lesson(
    student_name: str,
    language: Language,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    config = await _saved_config(db, student_name)
    band = band_from(config, language)
    locale = _locale(auth)
    salt = _salt(config)
    seed = secrets.randbelow(1_000_000)
    lesson_id = mint_lesson_id(student_name, language, band, salt, seed, locale)
    _band, _salt_, _seed, day, _loc = read_lesson_id(student_name, language, lesson_id)
    try:
        lesson = classical_practice.build_lesson(language, band, locale, salt, seed, day)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    payload = classical_practice.lesson_payload(lesson)
    payload["lesson_id"] = lesson_id
    payload["your_turn_tries"] = YOUR_TURN_TRIES
    return payload


async def _record(db: AsyncSession, student_name: str, language: str, domain: str,
                  grade: str, first_try: bool) -> bool:
    """One completed question: a ledger row, then the weighted observation,
    both best-effort. The observation moves the estimate by its weight alone
    and does not count toward the early-evidence window."""
    recorded = await record_activity(
        db, student_name, language, domain, classical_languages.DOMAIN_LABELS[domain],
        "correct" if first_try else "partial", source="practice_round",
    )
    if settings.retain_mastery_profiles:
        await classical_languages.process_evidence(
            db, student_name, language, domain, "correct", grade,
            weight=FIRST_TRY_WEIGHT if first_try else SECOND_TRY_WEIGHT,
            skip_calibration_boost=True,
            count_toward_calibration=False,
        )
    return recorded


@router.post("/{student_name}/{language}/lessons/{lesson_id}/answers")
async def answer(
    student_name: str,
    language: Language,
    lesson_id: str,
    body: ClassicalAnswer,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    config = await _saved_config(db, student_name)
    current_band = band_from(config, language)
    band, salt, seed, day, locale = read_lesson_id(student_name, language, lesson_id)
    if band != current_band:
        # Built for a grade the learner is no longer at.
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        task = classical_practice.build_task(language, band, locale, salt, seed, day, body.phase, body.index)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    if not classical_languages.is_recordable(language, config.grade, task.domain):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return await _settle(
        db, student_name, lesson_id, body, auth, task, area_for(language),
        lambda text: classical_practice.match_spoken(task, text),
        lambda first_try: _record(db, student_name, language, task.domain, config.grade, first_try),
    )
