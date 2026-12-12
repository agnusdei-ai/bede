"""Music Practice round, grades 3-12 (services/music_practice.py).

    GET  /music-practice/{student}/lesson                  a new lesson
    POST /music-practice/{student}/lessons/{id}/answers    check one answer

Modelled on routers/k2_practice.py, and sharing its answer rules through
`k2_practice._settle`, so the two keep one set of rules:

  * Nothing about a lesson is stored. A lesson id names the level, the focus
    domain, the seed and the day, signed for one learner under its own prefix
    (core/lesson_id.py), so the server rebuilds the same lesson to check an
    answer and a made-up id, or one minted for another learner or another
    practice, is the same 404.
  * The level comes from the learner's SAVED grade (3-5, 6-8 or 9-12; K-2
    has none) and the focus from their saved music record. The saved plan
    must include Art & Music, which every saved plan does. For grades 9-12
    the round exists only for the high-school domains the grade's course
    teaches. Nothing in a request chooses any of it.
  * Watch and Together record nothing. In "Your turn", a right first try is
    one ledger row (unaided, source "practice_round") and one music
    observation at QUIZ_EVIDENCE_WEIGHT (0.5); right on the second try, a
    row (with a hint) and an observation at 0.25; the answer shown, nothing
    at all. An observation moves the estimate by its weight alone, without
    the early-evidence boost, and stays out of the count that ends it, the
    owner's K-2 practice rulings of 2026-11-16 applied here unchanged.
  * One recorded round per sign-in (at most three answers); later rounds are
    practice only. Each question records once however often it is retried.

No call here reaches an AI provider.
"""
from __future__ import annotations

import hmac
import secrets
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent
from core import lesson_id as lesson_signing
from core.config import settings
from core.database import get_db
from core.demo_code_session import get_personalization
from core.deps import (
    require_demo_practice_preview,
    require_family_data_write,
    require_learner_access,
    require_real_user,
)
from models.schemas import GradeStage, SessionConfig, Subject
from routers import k2_practice
from services import music_practice as practice
from services.diagnostic import music as music_record
from services.diagnostic.activity import record_activity
from services.diagnostic_demo import record_work_done_demo
from services.practice.evidence import QUIZ_EVIDENCE_WEIGHT

router = APIRouter(prefix="/music-practice", tags=["music-practice"])

NOT_FOUND = "Practice is not available."
AREA = "music"
LESSON_PREFIX = "music-practice"
FIRST_TRY_WEIGHT = QUIZ_EVIDENCE_WEIGHT
SECOND_TRY_WEIGHT = QUIZ_EVIDENCE_WEIGHT / 2


def _locale(auth: dict) -> str:
    return "es" if (auth.get("locale") or settings.locale) == "es" else "en"


def _today() -> datetime:
    return lesson_signing.utc_now()


def mint_lesson_id(student_name: str, level: str, focus: str, seed: int) -> str:
    body = f"{level}-{practice.domains_for(level).index(focus)}-{seed}-{_today():%Y%m%d}"
    return f"{body}-{lesson_signing.lesson_mac(LESSON_PREFIX, student_name, body)}"


def read_lesson_id(student_name: str, lesson_id: str) -> tuple[str, str, int]:
    """(level, focus, seed) for an id this server signed for this learner,
    today or yesterday. Anything else is the same 404."""
    try:
        level, focus_index, seed, day, mac = lesson_id.split("-")
        body = f"{level}-{focus_index}-{seed}-{day}"
        if not hmac.compare_digest(mac, lesson_signing.lesson_mac(LESSON_PREFIX, student_name, body)):
            raise ValueError
        if day not in lesson_signing.valid_days(_today()) or level not in practice.LEVELS:
            raise ValueError
        return level, practice.domains_for(level)[int(focus_index)], int(seed)
    except (ValueError, IndexError):
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


async def _saved_level(db: AsyncSession, student_name: str) -> tuple[str, SessionConfig]:
    """The level from the SAVED config, and that config. 404 when there is no
    saved plan, when it is K-2 (by grade or by stage), when Art & Music is not
    in the plan the parent saved, or when the grade has nothing to practise
    (a grade 9-12 whose course teaches no domain this round asks about)."""
    config = await k2_practice._saved_config(db, student_name)
    level = practice.level_for_grade(config.grade)
    if (level is None or config.grade_stage == GradeStage.foundations
            or Subject.art_music not in config.subjects or not practice.available_domains(config.grade)):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level, config


class MusicAnswer(BaseModel):
    """One tapped choice. No other field and no free text is accepted, so
    nothing a student types is kept."""
    model_config = ConfigDict(extra="forbid")

    phase: Literal["together", "your_turn"]
    index: int = Field(ge=0, le=9)
    choice: str = Field(min_length=1, max_length=40)

    @property
    def spoken(self) -> None:
        """The shared answer rules read `spoken`; a music answer is never spoken."""
        return None


# ── The public demo (owner ruling 2026-12-10) ────────────────────────────────
#
# The same round, built and checked the same way, with the demo's own work
# record and never a mastery estimate (the demo has no learner database). The
# grade comes from the live demo session, never the request; the focus is the
# band's first domain, since the demo keeps no music record to walk. Fixed
# /demo/... paths come before the household /{student_name}/... paths, which
# would otherwise catch them.

def _demo_key(auth: dict) -> str:
    code = auth.get("code")
    if not isinstance(code, str) or not code:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return f"demo:{code}"


async def _demo_level(auth: dict) -> str:
    _demo_key(auth)
    _name, grade = await get_personalization(auth["code"])
    level = practice.level_for_grade(grade or settings.demo_grade)
    # The public demo declines grades 9-12, as every engine does.
    if level is None or level == "9":
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level


@router.get("/demo/lesson")
async def new_demo_lesson(auth: dict = Depends(require_demo_practice_preview)) -> dict:
    key = _demo_key(auth)
    level = await _demo_level(auth)
    focus = practice.domains_for(level)[0]
    seed = secrets.randbelow(1_000_000)
    lesson = practice.build_lesson(level, focus, seed, _locale(auth))
    lesson["lesson_id"] = mint_lesson_id(key, level, focus, seed)
    lesson["your_turn_tries"] = k2_practice.YOUR_TURN_TRIES
    return lesson


async def _record_demo(code: str, domain: str, first_try: bool) -> bool:
    """The demo's work record only: the household's ledger row, kept for the
    demo session (services/diagnostic_demo.py), never a mastery estimate."""
    await record_work_done_demo(
        code, music_record.SUBJECT_AREA, domain, music_record.DOMAIN_LABELS[domain],
        "correct" if first_try else "partial",
    )
    return True


@router.post("/demo/lessons/{lesson_id}/answers")
async def answer_demo(
    lesson_id: str,
    body: MusicAnswer,
    auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    key = _demo_key(auth)
    current = await _demo_level(auth)
    level, focus, seed = read_lesson_id(key, lesson_id)
    if level != current:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        task = practice.build_task(level, focus, seed, body.phase, body.index, _locale(auth))
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    return await k2_practice._settle(
        None, key, lesson_id, body, auth, task, AREA,
        lambda _text: None,
        lambda first_try: _record_demo(auth["code"], task.item.domain, first_try),
    )


@router.get("/{student_name}/lesson")
async def new_lesson(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    level, config = await _saved_level(db, student_name)
    focus = practice.focus_domain(config.grade, await music_record.load_vector(db, student_name))
    seed = secrets.randbelow(1_000_000)
    lesson = practice.build_lesson(level, focus, seed, _locale(auth))
    lesson["lesson_id"] = mint_lesson_id(student_name, level, focus, seed)
    lesson["your_turn_tries"] = k2_practice.YOUR_TURN_TRIES
    return lesson


async def _record(db: AsyncSession, student_name: str, grade: str, domain: str, first_try: bool) -> bool:
    recorded = await record_activity(
        db, student_name, music_record.SUBJECT_AREA, domain, music_record.DOMAIN_LABELS[domain],
        "correct" if first_try else "partial",
        source="practice_round",
    )
    if settings.retain_mastery_profiles:
        await music_record.process_evidence(
            db, student_name, domain, "correct", grade,
            weight=FIRST_TRY_WEIGHT if first_try else SECOND_TRY_WEIGHT,
            skip_calibration_boost=True,
            count_toward_calibration=False,
        )
    return recorded


@router.post("/{student_name}/lessons/{lesson_id}/answers")
async def answer(
    student_name: str,
    lesson_id: str,
    body: MusicAnswer,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    saved_level, config = await _saved_level(db, student_name)
    level, focus, seed = read_lesson_id(student_name, lesson_id)
    if level != saved_level or focus not in practice.available_domains(config.grade):
        # A lesson built for another band (the grade was changed since), or
        # for a domain the grade's course no longer teaches.
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        task = practice.build_task(level, focus, seed, body.phase, body.index, _locale(auth))
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    return await k2_practice._settle(
        db, student_name, lesson_id, body, auth, task, AREA,
        lambda _text: None,
        lambda first_try: _record(db, student_name, config.grade, task.item.domain, first_try),
    )
