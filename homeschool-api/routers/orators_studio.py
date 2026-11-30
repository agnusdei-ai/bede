"""Orator's Studio routes (services/orators_studio.py).

    GET  /orators-studio/{student}/status                may this learner open it, and if not why
    GET  /orators-studio/{student}/passages              the passages they may rehearse
    GET  /orators-studio/{student}/passages/{id}         one passage in full
    POST /orators-studio/{student}/compare               line an attempt up with a passage
    POST /orators-studio/{student}/rehearsals            a rehearsal was finished
    GET  /orators-studio/{student}/history               finished rehearsals (parent)

Every learner route resolves the learner through `require_learner_access`, so
a child token reaches its own learner and nothing else. Eligibility (grades
3-12, a plan with Art & Music or Language Arts) and the passages come from the
SAVED config, never the request. Nothing here calls a model.

WHAT IS KEPT. One work-ledger row per finished rehearsal of a passage that
records: which passage, and that it was rehearsed, unaided, with
source="recitation_rehearsal". Never the child's words, a recording, a time,
or anything about how the passage was said. The comparison is worked out in
memory and dropped. Prayers, Scripture and devotional poems are never
recorded (services/orators_studio.py's docstring).
"""
from __future__ import annotations

import logging
import time
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent, student_keys
from core.database import SkillActivityLog, get_db
from core.deps import require_family_data_write, require_learner_access, require_parent, require_real_user
from core.encryption import decrypt_json, student_aad
from models.schemas import SessionConfig
from services import orators_studio as studio
from services.diagnostic.activity import record_activity

log = logging.getLogger("sage.orators_studio")

router = APIRouter(prefix="/orators-studio", tags=["orators-studio"])

NOT_FOUND = "Passage not found."
#: Recorded rehearsals per passage per sign-in; later ones write nothing, so
#: a child going over the same lines cannot flood the ledger.
MAX_RECORDED_PER_SIGN_IN = 5
_SIGN_IN_TTL = 6 * 3600
_recorded: dict[tuple[str, str, str], tuple[int, float]] = {}
#: Rehearsals already recorded (or refused) in this process, so a retried
#: "finished" request does not write a second row.
_seen_rehearsals: dict[str, float] = {}


def _locale(auth: dict) -> str:
    return "es" if auth.get("locale") == "es" else "en"


async def _learner(auth: dict, student_name: str, db: AsyncSession) -> SessionConfig:
    from routers.k2_practice import _saved_config

    await require_learner_access(auth, student_name, db)
    try:
        return await _saved_config(db, student_name)
    except HTTPException:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


async def _open_learner(auth: dict, student_name: str, db: AsyncSession) -> SessionConfig:
    config = await _learner(auth, student_name, db)
    if studio.closed_reason(config) is not None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return config


def _passage(config: SessionConfig, passage_id: str, auth: dict) -> studio.StudioPassage:
    p = studio.find(config, passage_id, _locale(auth))
    if p is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return p


@router.get("/{student_name}/status")
async def status(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _learner(auth, student_name, db)
    reason = studio.closed_reason(config)
    return {"available": reason is None, "reason": reason}


@router.get("/{student_name}/passages")
async def passages(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _open_learner(auth, student_name, db)
    return {
        "suggested": studio.suggested_id(config),
        "passages": [studio.summary(p) for p in studio.library(config, _locale(auth))],
    }


@router.get("/{student_name}/passages/{passage_id}")
async def passage(
    student_name: str,
    passage_id: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _open_learner(auth, student_name, db)
    return studio.full(_passage(config, passage_id, auth))


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passage_id: str = Field(max_length=60)
    turn: int = Field(ge=0, le=500)
    text: str = Field(max_length=studio.MAX_ATTEMPT_CHARS)


@router.post("/{student_name}/compare")
async def compare(
    student_name: str,
    body: CompareRequest,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _open_learner(auth, student_name, db)
    await consent.require_collection(db, student_name)
    p = _passage(config, body.passage_id, auth)
    if not p.checks:
        # Prayer and Scripture are never checked word by word.
        raise HTTPException(status_code=409, detail={"code": "not_checked"})
    if body.turn >= len(p.turns):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    # The attempt is compared in memory and dropped; it is never logged.
    return studio.compare(p.turns[body.turn], body.text)


class RehearsalDone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passage_id: str = Field(max_length=60)
    rehearsal_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


def _sweep(now: float) -> None:
    for k, (_, at) in list(_recorded.items()):
        if now - at > _SIGN_IN_TTL:
            del _recorded[k]
    for k, at in list(_seen_rehearsals.items()):
        if now - at > _SIGN_IN_TTL:
            del _seen_rehearsals[k]


def _take_slot(student_name: str, auth: dict, passage_id: str, rehearsal_id: str) -> bool:
    from routers.k2_practice import sign_in_key

    now = time.monotonic()
    _sweep(now)
    sign_in = sign_in_key(auth)
    seen = f"{student_name}|{sign_in}|{rehearsal_id}"
    if seen in _seen_rehearsals:
        return False
    _seen_rehearsals[seen] = now
    key = (student_name, sign_in, passage_id)
    n, _ = _recorded.get(key, (0, now))
    if n >= MAX_RECORDED_PER_SIGN_IN:
        return False
    _recorded[key] = (n + 1, now)
    return True


@router.post("/{student_name}/rehearsals")
async def finish(
    student_name: str,
    body: RehearsalDone,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _open_learner(auth, student_name, db)
    await consent.require_collection(db, student_name)
    p = _passage(config, body.passage_id, auth)
    recorded = False
    if p.records and _take_slot(student_name, auth, p.id, body.rehearsal_id):
        recorded = await record_activity(
            db, student_name, studio.LEDGER_SUBJECT_AREA, f"orator.{p.id}",
            f"Rehearsed \"{p.title}\"", "correct", source=studio.LEDGER_SOURCE,
        )
    return {"recorded": recorded}


@router.get("/{student_name}/history")
async def history(
    student_name: str,
    _auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rows = (await db.execute(
        select(SkillActivityLog).where(
            SkillActivityLog.student_name == student_name,
            SkillActivityLog.subject_area == studio.LEDGER_SUBJECT_AREA,
        ).order_by(SkillActivityLog.completed_at.desc()).limit(50)
    )).scalars().all()
    if not rows:
        return {"rehearsals": []}
    key = await student_keys.get_existing(db, student_name)
    out = []
    for row in rows:
        try:
            d = decrypt_json(row.detail_enc, student_aad(
                "skill_activity_log", "detail_enc", student_name, row.subject_area, row.skill_id), key)
        except Exception:
            # A row that will not decrypt is left out; the row's content is
            # never logged.
            log.warning("orator's studio history row unreadable")
            continue
        out.append({
            "passage_id": row.skill_id.removeprefix("orator."),
            "title": str(d.get("label", "")).removeprefix("Rehearsed ").strip('"'),
            "at": row.completed_at.replace(microsecond=0).isoformat(),
        })
    return {"rehearsals": out}
