"""Play It Back, grades 3-12 (services/play_back.py).

    GET  /play-back/{student}/melody                    a melody to play back
    POST /play-back/{student}/melodies/{id}/attempts    one recording, checked

The melody id names the level, the seed and the day, signed for one learner
(core/lesson_id.py), so nothing is stored. The level comes from the SAVED
grade and the plan must include Art & Music. The recording is checked as
audio (services/file_safety.py), read in memory and dropped: it is never
stored, logged or sent anywhere. Nothing is recorded about the child.

No call here reaches an AI provider.
"""
from __future__ import annotations

import asyncio
import hmac
import secrets

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent
from core import lesson_id as lesson_signing
from core.config import settings
from core.database import get_db
from core.deps import require_family_data_write, require_learner_access, require_real_user
from models.schemas import GradeStage, Subject
from routers import k2_practice
from services import file_safety, music_practice, play_back

router = APIRouter(prefix="/play-back", tags=["play-back"])

NOT_FOUND = "Play It Back is not available."
PREFIX = "play-back"
MAX_BYTES = 2 * 1024 * 1024
# Pitch tracking is CPU work: one recording at a time, off the event loop.
_one_at_a_time = asyncio.Semaphore(1)


def _locale(auth: dict) -> str:
    return "es" if (auth.get("locale") or settings.locale) == "es" else "en"


async def _level(db: AsyncSession, student_name: str) -> str:
    config = await k2_practice._saved_config(db, student_name)
    level = music_practice.level_for_grade(config.grade)
    if level is None or config.grade_stage == GradeStage.foundations or Subject.art_music not in config.subjects:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level


def mint_melody_id(student_name: str, level: str, seed: int) -> str:
    body = f"{level}-{seed}-{lesson_signing.utc_now():%Y%m%d}"
    return f"{body}-{lesson_signing.lesson_mac(PREFIX, student_name, body)}"


def read_melody_id(student_name: str, melody_id: str) -> tuple[str, int]:
    try:
        level, seed, day, mac = melody_id.split("-")
        body = f"{level}-{seed}-{day}"
        if not hmac.compare_digest(mac, lesson_signing.lesson_mac(PREFIX, student_name, body)):
            raise ValueError
        if day not in lesson_signing.valid_days(lesson_signing.utc_now()) or level not in play_back.LENGTH:
            raise ValueError
        return level, int(seed)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


@router.get("/{student_name}/melody")
async def new_melody(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    level = await _level(db, student_name)
    seed = secrets.randbelow(1_000_000)
    notes = play_back.melody(level, seed)
    return {
        "melody_id": mint_melody_id(student_name, level, seed),
        "notes": [play_back.name_of(n, _locale(auth)) for n in notes],
        "sound": play_back.melody_sound(notes),
    }


@router.post("/{student_name}/melodies/{melody_id}/attempts")
async def attempt(
    student_name: str,
    melody_id: str,
    recording: UploadFile = File(...),
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    saved_level = await _level(db, student_name)
    level, seed = read_melody_id(student_name, melody_id)
    if level != saved_level:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    raw = await recording.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="That recording is too long.")
    if file_safety.audio_kind(raw) != "wav":
        raise HTTPException(status_code=415, detail="Only a sound recording is accepted.")
    try:
        await file_safety.audio(raw)
    except file_safety.FileRejected as exc:
        raise HTTPException(status_code=415, detail="Only a sound recording is accepted.") from exc
    except (file_safety.ScannerUnavailable, file_safety.UploadBusy) as exc:
        raise HTTPException(status_code=503, detail="The recording could not be checked just now.") from exc
    async with _one_at_a_time:
        heard = await asyncio.to_thread(play_back.hear, raw)
    if heard is None:
        raise HTTPException(status_code=415, detail="That recording could not be read.")

    notes = play_back.melody(level, seed)
    locale = _locale(auth)
    count = play_back.matched(notes, heard)
    right = [n % 12 for n in heard] == [n % 12 for n in notes]
    result: dict = {"heard": bool(heard), "right": right, "matched": count}
    if right:
        result["cheer"] = play_back.cheer_sound()
    elif heard and count < len(notes):
        result["next_note"] = play_back.name_of(notes[count], locale)
    return result
