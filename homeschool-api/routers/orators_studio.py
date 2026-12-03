"""Orator's Studio routes (services/orators_studio.py).

    GET  /orators-studio/{student}/status                may this learner open it, and if not why
    GET  /orators-studio/{student}/passages              the passages they may rehearse
    GET  /orators-studio/{student}/passages/{id}         one passage in full
    POST /orators-studio/{student}/compare               line an attempt up with a passage
    POST /orators-studio/{student}/rehearsals            a rehearsal was finished
    GET  /orators-studio/{student}/history               finished rehearsals (parent)

    GET  /orators-studio/demo/status, /demo/passages, /demo/passages/{id}
    POST /orators-studio/demo/compare                     the public demo's own
        (a demo session's settings, the same library and comparison; nothing
        is read from or written to any learner's records, and no rehearsal is
        recorded)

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

import asyncio
import logging
import time
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent, student_keys
from core.database import SkillActivityLog, get_db
from core.deps import (
    require_demo_practice_preview, require_family_data_write, require_learner_access, require_parent,
    require_real_user,
)
from core.encryption import decrypt_json, student_aad
from models.schemas import SessionConfig
from services import orators_studio as studio
from services.diagnostic.activity import record_activity

log = logging.getLogger("sage.orators_studio")

router = APIRouter(prefix="/orators-studio", tags=["orators-studio"])
#: The public demo's routes. Mounted before `router` (main.py), whose leading
#: {student_name} would otherwise take /demo/... as a learner named "demo".
demo_router = APIRouter(prefix="/orators-studio/demo", tags=["orators-studio"])

NOT_FOUND = "Passage not found."
#: Recorded rehearsals per passage per sign-in; later ones write nothing, so
#: a child going over the same lines cannot flood the ledger.
MAX_RECORDED_PER_SIGN_IN = 5
_SIGN_IN_TTL = 6 * 3600
#: Each in-memory map holds at most this many entries; when one is full,
#: entries past the sign-in TTL are swept, then the oldest go (as
#: routers/k2_practice.py bounds `_rounds`).
_MAX_TRACKED = 4096
_recorded: dict[tuple[str, str, str], tuple[int, float]] = {}
#: Rehearsals recorded (or being recorded) in this process, so a retried
#: "finished" request does not write a second row.
_seen_rehearsals: dict[str, float] = {}
#: An attempt longer than this is refused outright; anything up to it is cut
#: to MAX_ATTEMPT_CHARS and checked (a long transcript is not the child's fault).
_MAX_ATTEMPT_BODY = 4 * studio.MAX_ATTEMPT_CHARS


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
    text: str = Field(max_length=_MAX_ATTEMPT_BODY)

    @field_validator("text")
    @classmethod
    def _truncate(cls, value: str) -> str:
        return value[:studio.MAX_ATTEMPT_CHARS]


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
    # The attempt is compared in memory and dropped; it is never logged. The
    # alignment runs off the event loop (the API is one worker process).
    return await asyncio.to_thread(studio.compare, p.turns[body.turn], body.text)


# ── The public demo ─────────────────────────────────────────────────────────
# On `demo_router`, mounted before the household routes. The demo visitor's
# settings are the ones its lessons use (routers/tutor.py's
# _demo_session_config): the grade they gave and every subject. The attempt
# is compared in memory and dropped, exactly as for a family, and nothing is
# recorded: a demo rehearsal writes no row anywhere.


async def _demo_config(auth: dict) -> SessionConfig:
    from routers.tutor import _demo_session_config

    code = auth.get("code")
    if not isinstance(code, str) or not code:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return await _demo_session_config(code)


async def _open_demo(auth: dict) -> SessionConfig:
    config = await _demo_config(auth)
    if studio.closed_reason(config) is not None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return config


@demo_router.get("/status")
async def demo_status(auth: dict = Depends(require_demo_practice_preview)) -> dict:
    reason = studio.closed_reason(await _demo_config(auth))
    return {"available": reason is None, "reason": reason}


@demo_router.get("/passages")
async def demo_passages(auth: dict = Depends(require_demo_practice_preview)) -> dict:
    config = await _open_demo(auth)
    return {
        "suggested": studio.suggested_id(config),
        "passages": [studio.summary(p) for p in studio.library(config, _locale(auth))],
    }


@demo_router.get("/passages/{passage_id}")
async def demo_passage(passage_id: str, auth: dict = Depends(require_demo_practice_preview)) -> dict:
    config = await _open_demo(auth)
    return studio.full(_passage(config, passage_id, auth))


@demo_router.post("/compare")
async def demo_compare(body: CompareRequest, auth: dict = Depends(require_demo_practice_preview)) -> dict:
    config = await _open_demo(auth)
    p = _passage(config, body.passage_id, auth)
    if not p.checks:
        raise HTTPException(status_code=409, detail={"code": "not_checked"})
    if body.turn >= len(p.turns):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return await asyncio.to_thread(studio.compare, p.turns[body.turn], body.text)


class RehearsalDone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passage_id: str = Field(max_length=60)
    rehearsal_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


def _make_room(store: dict, at_of, now: float) -> None:
    """Called before an insert: only when the map is full, sweep what is past
    the TTL, then drop the oldest until there is room."""
    if len(store) < _MAX_TRACKED:
        return
    for k in [k for k, v in store.items() if now - at_of(v) > _SIGN_IN_TTL]:
        store.pop(k, None)
    while len(store) >= _MAX_TRACKED:
        store.pop(next(iter(store)))


def _take_slot(student_name: str, auth: dict, passage_id: str, rehearsal_id: str):
    """Reserve one recording for this rehearsal, or None when it is a repeat
    or the per-sign-in cap is reached. The reservation is taken before the
    write (so two concurrent retries cannot both record) and handed back with
    `_release` if the write fails, so a retry with the same id still records."""
    from routers.k2_practice import sign_in_key

    now = time.monotonic()
    sign_in = sign_in_key(auth)
    seen = f"{student_name}|{sign_in}|{rehearsal_id}"
    if seen in _seen_rehearsals:
        return None
    key = (student_name, sign_in, passage_id)
    n, _ = _recorded.get(key, (0, now))
    if n >= MAX_RECORDED_PER_SIGN_IN:
        return None
    _make_room(_seen_rehearsals, lambda at: at, now)
    _seen_rehearsals[seen] = now
    if key not in _recorded:
        _make_room(_recorded, lambda v: v[1], now)
    _recorded[key] = (n + 1, now)
    return seen, key


def _release(slot) -> None:
    seen, key = slot
    _seen_rehearsals.pop(seen, None)
    if key in _recorded:
        n, at = _recorded[key]
        if n <= 1:
            del _recorded[key]
        else:
            _recorded[key] = (n - 1, at)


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
    slot = _take_slot(student_name, auth, p.id, body.rehearsal_id) if p.records else None
    if slot is not None:
        try:
            recorded = await record_activity(
                db, student_name, studio.LEDGER_SUBJECT_AREA, f"orator.{p.id}",
                f"Rehearsed \"{p.title}\"", "correct", source=studio.LEDGER_SOURCE, title=p.title,
            )
        finally:
            if not recorded:
                _release(slot)
    return {"recorded": recorded}


def _title_from_label(label: object) -> str:
    text = str(label or "").removeprefix("Rehearsed ")
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    return text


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
            # The title is its own field; rows written before it was read
            # back from the label, which wraps the title in one pair of quotes.
            "title": d["title"] if isinstance(d.get("title"), str) else _title_from_label(d.get("label")),
            "at": row.completed_at.replace(microsecond=0).isoformat(),
        })
    return {"rehearsals": out}
