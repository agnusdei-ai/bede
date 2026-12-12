"""Instrument Practice round, kindergarten to grade 12 (services/instrument_practice.py).

    GET  /instrument-practice/{student}/lesson                  a new lesson
    POST /instrument-practice/{student}/lessons/{id}/answers    check one phrase

Modelled on routers/music_practice.py and sharing its answer rules through
`k2_practice._settle_checked`, so the practice rounds keep one set of rules:

  * Nothing about a lesson is stored. A lesson id names the level, the seed
    and the day, signed for one learner under its own prefix
    (core/lesson_id.py), so the server rebuilds the same lesson to check an
    answer, and a made-up id, or one minted for another learner or another
    practice, is the same 404.
  * The level comes from the learner's SAVED grade; nothing in a request
    chooses it. The saved plan must include Art & Music. For kindergarten to
    grade 2 the per-child practice setting must be "todays_subjects", as for
    every K-2 round. For grades 9-12 the round exists only for a grade whose
    fine arts course teaches notation.
  * An answer is the list of keys the child played, in order, and nothing
    else: no clock, no duration, no free text. It is right if it is exactly
    the phrase's keys. "Your turn" allows two tries; the second miss shows the
    keys. Watch and Together record nothing.
  * **Recorded: the work ledger only.** A right "Your turn" phrase is one
    ledger row (source "practice_round", unaided on the first try, with a
    hint on the second). No mastery estimate is written and no accuracy is
    kept: the owner does not want playing scored.
  * One recorded round per sign-in, at most three phrases; later rounds are
    practice only.

No call here reaches an AI provider, and nothing here touches a microphone.
"""
from __future__ import annotations

import hmac
import secrets
from datetime import datetime
from typing import Annotated, Literal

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
from models.schemas import SessionConfig, Subject
from routers import k2_practice
from services import instrument_practice as practice
from services.diagnostic.activity import record_activity
from services.diagnostic_demo import record_work_done_demo

router = APIRouter(prefix="/instrument-practice", tags=["instrument-practice"])

NOT_FOUND = "Practice is not available."
AREA = "instrument"
LESSON_PREFIX = "instrument-practice"


def _locale(auth: dict) -> str:
    return "es" if (auth.get("locale") or settings.locale) == "es" else "en"


def _today() -> datetime:
    return lesson_signing.utc_now()


def mint_lesson_id(student_name: str, level: str, seed: int) -> str:
    body = f"{level}-{seed}-{_today():%Y%m%d}"
    return f"{body}-{lesson_signing.lesson_mac(LESSON_PREFIX, student_name, body)}"


def read_lesson_id(student_name: str, lesson_id: str) -> tuple[str, int]:
    """(level, seed) for an id this server signed for this learner, today or
    yesterday. Anything else is the same 404."""
    try:
        level, seed, day, mac = lesson_id.split("-")
        body = f"{level}-{seed}-{day}"
        if not hmac.compare_digest(mac, lesson_signing.lesson_mac(LESSON_PREFIX, student_name, body)):
            raise ValueError
        if day not in lesson_signing.valid_days(_today()) or level not in practice.LEVELS:
            raise ValueError
        return level, int(seed)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


async def _saved_level(db: AsyncSession, student_name: str) -> tuple[str, SessionConfig]:
    """The level from the SAVED config, and that config. 404 when there is no
    saved plan, when Art & Music is not in it, when a kindergarten to grade 2
    child's practice setting is not "todays_subjects", or when the grade has
    no round (a grade 9-12 whose course teaches no notation)."""
    config = await k2_practice._saved_config(db, student_name)
    level = practice.level_for_grade(config.grade)
    if level is None or Subject.art_music not in config.subjects or not practice.available(config.grade):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if level == "K" and config.practice_offers != "todays_subjects":
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level, config


class InstrumentAnswer(BaseModel):
    """The keys one phrase was played with, in order. No other field is
    accepted: nothing about when, how long or how fast a key was pressed,
    and no free text."""
    model_config = ConfigDict(extra="forbid")

    phase: Literal["together", "your_turn"]
    index: int = Field(ge=0, le=9)
    keys: list[Annotated[str, Field(min_length=2, max_length=4)]] = Field(min_length=1, max_length=practice.MAX_PHRASE)


async def _check(db, student_name: str, lesson_id: str, auth: dict, body: InstrumentAnswer,
                 level: str, seed: int, record) -> dict:
    try:
        task = practice.build_task(level, seed, body.phase, body.index, _locale(auth))
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    if not task.accepts(body.keys):
        raise HTTPException(status_code=422, detail="That is not a key on this keyboard.")
    return await k2_practice._settle_checked(
        student_name, lesson_id, body.phase, body.index, auth,
        task.is_right(body.keys), task.reveal(), AREA, record,
    )


# ── The public demo ──────────────────────────────────────────────────────────
#
# The same round, built and checked the same way, with the demo's own work
# record and never anything else. The grade comes from the live demo session,
# never the request. Fixed /demo/... paths come before the household
# /{student_name}/... paths, which would otherwise catch them.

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
    seed = secrets.randbelow(1_000_000)
    lesson = practice.build_lesson(level, seed, _locale(auth))
    lesson["lesson_id"] = mint_lesson_id(key, level, seed)
    lesson["your_turn_tries"] = k2_practice.YOUR_TURN_TRIES
    return lesson


async def _record_demo(code: str, first_try: bool) -> bool:
    """The demo's work record only (services/diagnostic_demo.py)."""
    await record_work_done_demo(
        code, practice.LEDGER_SUBJECT_AREA, practice.LEDGER_SKILL, practice.LEDGER_LABEL,
        "correct" if first_try else "partial",
    )
    return True


@router.post("/demo/lessons/{lesson_id}/answers")
async def answer_demo(
    lesson_id: str,
    body: InstrumentAnswer,
    auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    key = _demo_key(auth)
    current = await _demo_level(auth)
    level, seed = read_lesson_id(key, lesson_id)
    if level != current:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return await _check(None, key, lesson_id, auth, body, level, seed,
                        lambda first_try: _record_demo(auth["code"], first_try))


# ── A family's learner ───────────────────────────────────────────────────────

@router.get("/{student_name}/lesson")
async def new_lesson(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    level, _config = await _saved_level(db, student_name)
    seed = secrets.randbelow(1_000_000)
    lesson = practice.build_lesson(level, seed, _locale(auth))
    lesson["lesson_id"] = mint_lesson_id(student_name, level, seed)
    lesson["your_turn_tries"] = k2_practice.YOUR_TURN_TRIES
    return lesson


async def _record(db: AsyncSession, student_name: str, first_try: bool) -> bool:
    """One phrase played through: a work-ledger row and nothing more. There
    is deliberately no mastery estimate, no weight and no accuracy figure."""
    return await record_activity(
        db, student_name, practice.LEDGER_SUBJECT_AREA, practice.LEDGER_SKILL, practice.LEDGER_LABEL,
        "correct" if first_try else "partial",
        source="practice_round",
    )


@router.post("/{student_name}/lessons/{lesson_id}/answers")
async def answer(
    student_name: str,
    lesson_id: str,
    body: InstrumentAnswer,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    saved_level, _config = await _saved_level(db, student_name)
    level, seed = read_lesson_id(student_name, lesson_id)
    if level != saved_level:
        # A lesson built for another band (the grade was changed since).
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return await _check(db, student_name, lesson_id, auth, body, level, seed,
                        lambda first_try: _record(db, student_name, first_try))
