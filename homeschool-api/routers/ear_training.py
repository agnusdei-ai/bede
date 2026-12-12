"""Ear Training round, grades 3-12 (services/ear_training.py).

    GET  /ear-training/{student}/lesson                  a new lesson
    POST /ear-training/{student}/lessons/{id}/answers    check one answer
    POST /ear-training/{student}/lessons/{id}/done       the round was finished

Built like routers/music_practice.py, and sharing its answer rules through
`k2_practice._settle_checked`, with ONE deliberate difference: nothing a child
answers is ever recorded. A listening question is not a talent test (the
standing refusal in services/diagnostic/music.py: never score taste, talent,
response or enjoyment), so no answer, right or wrong, first try or second,
reaches the music-knowledge estimate or the work ledger, and there is no
accuracy anywhere. The one record is a single work-ledger row, "listening
round", written by `/done` once the sign-in's first round has been walked to
its end (all three "Your turn" questions settled, however they went), and
nothing else.

  * The lesson id names the level, the seed and the day, signed for one
    learner under its own prefix, so a made-up id, or one minted for another
    learner or another practice, is the same 404.
  * The level comes from the learner's SAVED grade (3-5, 6-8 or 9-12; K-2 has
    none) and the saved plan must include Art & Music. Nothing in a request
    chooses either.
  * The screen is sent note names and lengths; the browser makes the tones
    (homeschool-tutor/src/utils/toneEngine.ts). No call here reaches an AI
    provider, an audio file or the network.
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
from core.log_redaction import learner_ref
from models.schemas import GradeStage, SessionConfig, Subject
from routers import k2_practice
from services import ear_training as ear
from services.diagnostic.activity import record_activity
from services.diagnostic_demo import record_work_done_demo

import logging

log = logging.getLogger(__name__)

router = APIRouter(prefix="/ear-training", tags=["ear-training"])

NOT_FOUND = "Practice is not available."
#: Answers and the finished round are separate areas in the shared per-sign-in tables.
AREA = "ear"
DONE_AREA = "ear_done"
LESSON_PREFIX = "ear-training"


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
        if day not in lesson_signing.valid_days(_today()) or level not in ear.LEVELS:
            raise ValueError
        return level, int(seed)
    except (ValueError, IndexError):
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


async def _saved_level(db: AsyncSession, student_name: str) -> str:
    """The level from the SAVED config. 404 when there is no saved plan, when
    it is K-2 (by grade or by stage), or when Art & Music is not in the plan."""
    config: SessionConfig = await k2_practice._saved_config(db, student_name)
    level = ear.level_for_grade(config.grade)
    if level is None or config.grade_stage == GradeStage.foundations or Subject.art_music not in config.subjects:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level


class EarAnswer(BaseModel):
    """One tapped choice. No other field and no free text is accepted."""
    model_config = ConfigDict(extra="forbid")

    phase: Literal["together", "your_turn"]
    index: int = Field(ge=0, le=9)
    choice: str = Field(min_length=1, max_length=40)

    @property
    def spoken(self) -> None:
        return None


class EarDone(BaseModel):
    """The round was walked to its end. Carries nothing about any answer."""
    model_config = ConfigDict(extra="forbid")


async def _nothing_recorded(_first_try: bool) -> bool:
    """The record callback of an answer: Ear Training records no answer."""
    return False


def _finished(student_name: str, lesson_id: str) -> bool:
    """Whether all three "Your turn" questions of this lesson have been
    settled (right, or the answer shown), per the server's own count."""
    return set(range(ear.YOUR_TURN_TASKS)) <= k2_practice._state(student_name, lesson_id)["done"]


# ── The public demo ──────────────────────────────────────────────────────────
# The same round, with the demo's own work record only. The grade comes from the
# live demo session; the public demo declines grades 9-12, as every engine does.
# Fixed /demo/... paths come before the household /{student_name}/... paths.

def _demo_key(auth: dict) -> str:
    code = auth.get("code")
    if not isinstance(code, str) or not code:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return f"demo:{code}"


async def _demo_level(auth: dict) -> str:
    _demo_key(auth)
    _name, grade = await get_personalization(auth["code"])
    level = ear.level_for_grade(grade or settings.demo_grade)
    if level is None or level == "9":
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level


@router.get("/demo/lesson")
async def new_demo_lesson(auth: dict = Depends(require_demo_practice_preview)) -> dict:
    key = _demo_key(auth)
    level = await _demo_level(auth)
    seed = secrets.randbelow(1_000_000)
    lesson = ear.build_lesson(level, seed, _locale(auth))
    lesson["lesson_id"] = mint_lesson_id(key, level, seed)
    lesson["your_turn_tries"] = k2_practice.YOUR_TURN_TRIES
    return lesson


@router.post("/demo/lessons/{lesson_id}/answers")
async def answer_demo(
    lesson_id: str, body: EarAnswer, auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    key = _demo_key(auth)
    current = await _demo_level(auth)
    level, seed = read_lesson_id(key, lesson_id)
    if level != current:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        task = ear.build_task(level, seed, body.phase, body.index, _locale(auth))
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    if body.choice not in task.choices:
        raise HTTPException(status_code=422, detail="That is not one of the choices.")
    return await k2_practice._settle_checked(
        key, lesson_id, body.phase, body.index, auth, task.is_right(body.choice), task.reveal(),
        AREA, _nothing_recorded,
    )


@router.post("/demo/lessons/{lesson_id}/done")
async def finish_demo(
    lesson_id: str, _body: EarDone, auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    key = _demo_key(auth)
    current = await _demo_level(auth)
    level, _seed = read_lesson_id(key, lesson_id)
    if level != current:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if not _finished(key, lesson_id):
        raise HTTPException(status_code=422, detail="The round is not finished.")
    entry = k2_practice._round(key, auth, DONE_AREA)
    if entry["lesson_id"] is None:
        entry["lesson_id"] = lesson_id
    if entry["lesson_id"] != lesson_id:
        return {"recorded": False, "practice_only": True}
    if entry["count"] >= 1:
        return {"recorded": False}
    entry["count"] = 1
    await record_work_done_demo(
        auth["code"], ear.LEDGER_SUBJECT_AREA, ear.LEDGER_SKILL, ear.LEDGER_LABELS[_locale(auth)], "correct",
    )
    return {"recorded": True}


# ── The household ────────────────────────────────────────────────────────────

@router.get("/{student_name}/lesson")
async def new_lesson(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    level = await _saved_level(db, student_name)
    seed = secrets.randbelow(1_000_000)
    lesson = ear.build_lesson(level, seed, _locale(auth))
    lesson["lesson_id"] = mint_lesson_id(student_name, level, seed)
    lesson["your_turn_tries"] = k2_practice.YOUR_TURN_TRIES
    return lesson


@router.post("/{student_name}/lessons/{lesson_id}/answers")
async def answer(
    student_name: str,
    lesson_id: str,
    body: EarAnswer,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Check one tapped choice. Nothing is recorded, ever (see the module
    docstring): the reply says whether it was right, how many tries are left,
    and on the second miss shows the answer and why."""
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    saved_level = await _saved_level(db, student_name)
    level, seed = read_lesson_id(student_name, lesson_id)
    if level != saved_level:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        task = ear.build_task(level, seed, body.phase, body.index, _locale(auth))
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    if body.choice not in task.choices:
        raise HTTPException(status_code=422, detail="That is not one of the choices.")
    return await k2_practice._settle_checked(
        student_name, lesson_id, body.phase, body.index, auth, task.is_right(body.choice), task.reveal(),
        AREA, _nothing_recorded,
    )


@router.post("/{student_name}/lessons/{lesson_id}/done")
async def finish(
    student_name: str,
    lesson_id: str,
    _body: EarDone,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Record that a listening round was finished: one work-ledger row, once
    per sign-in (the first finished round; a retry or a later round writes
    nothing). The row says only that a round was completed. It carries no
    answer, no count of right answers, no first-try or second-try, and no
    mastery estimate is touched."""
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    saved_level = await _saved_level(db, student_name)
    level, _seed = read_lesson_id(student_name, lesson_id)
    if level != saved_level:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if not _finished(student_name, lesson_id):
        raise HTTPException(status_code=422, detail="The round is not finished.")
    entry = k2_practice._round(student_name, auth, DONE_AREA)
    if entry["lesson_id"] is None:
        entry["lesson_id"] = lesson_id
    if entry["lesson_id"] != lesson_id:
        return {"recorded": False, "practice_only": True}
    if entry["count"] >= 1:
        return {"recorded": False}
    entry["count"] = 1
    recorded = await record_activity(
        db, student_name, ear.LEDGER_SUBJECT_AREA, ear.LEDGER_SKILL, ear.LEDGER_LABELS[_locale(auth)],
        "correct", source="practice_round",
    )
    if not recorded:
        log.info("Ear Training round not recorded for %s", learner_ref(student_name))
    return {"recorded": recorded}
