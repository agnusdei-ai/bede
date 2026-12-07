"""Orator's Studio routes (services/orators_studio.py).

    GET  /orators-studio/{student}/status                may this learner open it, and if not why
    GET  /orators-studio/{student}/passages              the passages they may rehearse
    GET  /orators-studio/{student}/passages/{id}         one passage in full
    POST /orators-studio/{student}/compare               line an attempt up with a passage
    POST /orators-studio/{student}/rehearsals            a rehearsal was finished
    GET  /orators-studio/{student}/history               finished rehearsals (parent)

    POST /orators-studio/{student}/own-passage           the student's own passage, typed
    POST /orators-studio/{student}/own-passage/file      read the text of a file the student added

    GET  /orators-studio/demo/status, /demo/passages, /demo/passages/{id}
    POST /orators-studio/demo/compare, /demo/own-passage, /demo/own-passage/file
                                                          the public demo's own
        (a demo session's settings, the same library and comparison; nothing
        is read from or written to any learner's records, and no rehearsal is
        recorded)

Every learner route resolves the learner through `require_learner_access`, so
a child token reaches its own learner and nothing else. Eligibility (grades
3-12, a plan with Art & Music or Language Arts) and the passages come from the
SAVED config, never the request. The only model calls are the content check
and the reading of a photo the student adds for their own passage.

WHAT IS KEPT. One work-ledger row per finished rehearsal of a passage that
records: which passage, and that it was rehearsed, unaided, with
source="recitation_rehearsal". Never the child's words, a recording, a time,
or anything about how the passage was said. The comparison is worked out in
memory and dropped. Prayers, Scripture and devotional poems are never
recorded (services/orators_studio.py's docstring).
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent, student_keys
from core.audit import AuditEvent, audit_from_request, log_event, run_in_background
from core.database import SkillActivityLog, get_db
from core.deps import (
    require_demo_practice_preview, require_family_data_write, require_learner_access, require_parent,
    require_real_user,
)
from core.config import settings
from core.encryption import decrypt_json, student_aad
from core.session_ref import trace_ref
from models.schemas import SessionConfig
from services import orators_studio as studio
from services import recitation_observations as observations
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
#: A student's own passage as sent; it is cleaned and cut to
#: studio.MAX_PARENT_TEXT, as a parent's is.
_OWN_TEXT_BODY = 2 * studio.MAX_PARENT_TEXT
#: A file the student adds: a photo (file_safety.MAX_PICTURE_BYTES) or a PDF
#: (document_extraction.MAX_PDF_BYTES), as base64.
_OWN_FILE_BODY = 8_500_000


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
    #: The student's own passage, sent again with each check because it is
    #: never stored; its id must match (studio.own_passage).
    own_text: Optional[str] = Field(None, max_length=_OWN_TEXT_BODY)
    #: What the screen showed for this check, for the grown-ups' observation
    #: (entry 56, phase 1). Used only while MASTERY_TRACE_ENABLED is on, and
    #: only for a passage that is both checked and recorded. Older clients
    #: send none of these and are answered exactly as before.
    aid: Optional[Literal["full", "first_letters", "blanks", "hidden"]] = None
    lines_shown: int = Field(0, ge=0, le=500)
    mode: Optional[Literal["spoken", "typed"]] = None
    rehearsal_id: Optional[str] = Field(None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")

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
    p = _compared_passage(config, body, auth)
    if not p.checks:
        # Prayer and Scripture are never checked word by word.
        raise HTTPException(status_code=409, detail={"code": "not_checked"})
    if body.turn >= len(p.turns):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    # The attempt is compared in memory and dropped; it is never logged. The
    # alignment runs off the event loop (the API is one worker process).
    result = await asyncio.to_thread(studio.compare, p.turns[body.turn], body.text)
    if settings.mastery_trace_enabled and p.records and body.rehearsal_id:
        _hold_check(student_name, auth, body, p, result)
    return result


# ── The grown-ups' observation (entry 56, phase 1) ──────────────────────────
# The last check of each turn in a rehearsal is held here, in memory, as marks
# on the passage (never the attempt), and kept as one observation when the
# rehearsal finishes. A finish never takes counts from the client: only what
# the server itself checked is kept.
_held: dict[str, dict] = {}


def _held_key(student_name: str, auth: dict, rehearsal_id: str) -> str:
    from routers.k2_practice import sign_in_key
    return f"{student_name}|{sign_in_key(auth)}|{rehearsal_id}"


def _hold_check(student_name: str, auth: dict, body: "CompareRequest", p, result: dict) -> None:
    now = time.monotonic()
    key = _held_key(student_name, auth, body.rehearsal_id)
    if key not in _held:
        _make_room(_held, lambda v: v["at"], now)
    entry = _held.setdefault(key, {"at": now, "passage_id": p.id, "turns": {}})
    if entry["passage_id"] != p.id:
        entry.update(passage_id=p.id, turns={})
    entry["at"] = now
    entry["turns"][body.turn] = {
        "marks": observations.marks_from_compare(result),
        "aid": body.aid or "full",
        "lines_shown": body.lines_shown,
        "mode": body.mode or "typed",
        "checked_all": bool(result.get("checked_all", True)),
    }


async def _keep_observations(db, student_name: str, auth: dict, p, rehearsal_id: str) -> int:
    held = _held.pop(_held_key(student_name, auth, rehearsal_id), None)
    if not held or held["passage_id"] != p.id:
        return 0
    ref = trace_ref(auth)
    kept = 0
    for turn, h in sorted(held["turns"].items()):
        obs = observations.Observation(
            area=studio.LEDGER_SUBJECT_AREA, passage_id=p.id, title=p.title, turn=turn,
            marks=h["marks"], aid=h["aid"], lines_shown=h["lines_shown"], mode=h["mode"],
            checked_all=h["checked_all"], session_ref=ref,
        )
        kept += int(await observations.store(db, student_name, obs))
    return kept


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
    p = _compared_passage(config, body, auth)
    if not p.checks:
        raise HTTPException(status_code=409, detail={"code": "not_checked"})
    if body.turn >= len(p.turns):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return await asyncio.to_thread(studio.compare, p.turns[body.turn], body.text)


# ── The student's own passage ───────────────────────────────────────────────
# Typed, pasted, or read from a file the student adds. Every file goes through
# services/file_safety.py first, exactly as a lesson photo or a narration file
# does: its kind from its bytes, a virus scan when the household runs one
# (failing closed when it is set and cannot answer), and, for a photo, a
# rebuild to a fresh picture and the lesson content check (with its crisis
# path) before any model reads it. A text file or PDF is read without a model.
# Every passage is put through the safeguarding check before it can be
# practiced. Nothing here stores, logs or records the passage or the file.


def _compared_passage(config: SessionConfig, body: "CompareRequest", auth: dict) -> studio.StudioPassage:
    if body.passage_id.startswith(studio.OWN_PREFIX):
        faith = body.passage_id.startswith(studio.OWN_FAITH_PREFIX)
        p = studio.own_passage(body.own_text or "", _locale(auth), faith=faith)
        if p is None or p.id != body.passage_id:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return p
    return _passage(config, body.passage_id, auth)


class OwnPassage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(max_length=_OWN_TEXT_BODY)
    #: "This is a prayer or Scripture": shown in full and never checked.
    prayer_or_scripture: bool = False


class OwnFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["txt", "pdf", "image"]
    content_base64: str = Field(min_length=1, max_length=_OWN_FILE_BODY)


async def _safeguarding_hit(text: str, auth: dict, config: SessionConfig, request: Request,
                            picture: Optional[str] = None, dedupe: Optional[str] = None) -> dict:
    from services import ai_service, safeguarding_alerts

    excerpt = f"[picture: {picture}]" if picture else "(in an Orator's Studio passage)"
    await log_event(AuditEvent.SAFEGUARDING, role=auth.get("role"), student_name=config.student_name,
                    success=True, detail="trigger:orators_studio" + ("(picture)" if picture else ""),
                    **audit_from_request(request))
    run_in_background(safeguarding_alerts.deliver(
        role=auth.get("role"), student_name=config.student_name, display_name=config.display_name,
        trigger_excerpt=excerpt, dedupe_source=dedupe if dedupe is not None else text, picture=picture,
        audit=audit_from_request(request),
    ))
    return {"safeguarding": True, "message": ai_service.safeguarding_response(_locale(auth))}


async def _own_passage(body: OwnPassage, auth: dict, config: SessionConfig, request: Request) -> dict:
    from services import ai_service

    if ai_service.check_safeguarding(body.text):
        return await _safeguarding_hit(body.text, auth, config, request)
    p = studio.own_passage(body.text, _locale(auth), faith=body.prayer_or_scripture)
    if p is None:
        raise HTTPException(status_code=422, detail={"code": "empty"})
    return {"passage": studio.full(p)}


async def _own_file(body: OwnFile, auth: dict, config: SessionConfig, request: Request, charge=None) -> dict:
    from routers.tutor import _screen_lesson_picture
    from services import ai_service, file_safety
    from services.document_extraction import UnsupportedNarrationFileError, extract_narration_text

    try:
        raw = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail={"code": "unreadable"}) from None
    try:
        if body.kind == "image":
            picture = await file_safety.lesson_picture(body.content_base64)
        else:
            await file_safety.narration_file(raw, body.kind)
            picture = None
    except file_safety.FileRejected:
        # ScannerFlagged is a FileRejected: recorded and alerted where it is raised.
        raise HTTPException(status_code=400, detail={"code": "rejected"}) from None
    except (file_safety.ScannerUnavailable, file_safety.UploadBusy):
        raise HTTPException(status_code=503, detail={"code": "busy"}) from None
    if picture is None:
        try:
            text = await asyncio.to_thread(extract_narration_text, f"passage.{body.kind}", body.content_base64)
        except UnsupportedNarrationFileError:
            raise HTTPException(status_code=400, detail={"code": "no_text"}) from None
        text = studio.clean_text(text)
    else:
        if charge is not None:
            await charge()   # the content check
        refusal, crisis = await _screen_lesson_picture(picture, auth, config.student_name, request)
        if crisis:
            return await _safeguarding_hit("", auth, config, request, picture=crisis, dedupe=body.content_base64)
        if refusal is not None:
            return {"refused": True, "message": refusal}
        if charge is not None:
            await charge()   # the reading
        try:
            text = await studio.read_page_text(ai_service._client, picture)
        except Exception as exc:  # never log the picture or its words
            log.warning("orator's studio page reading failed: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail={"code": "not_read"}) from None
    if not text:
        raise HTTPException(status_code=400, detail={"code": "no_text"})
    return {"text": text}


@router.post("/{student_name}/own-passage")
async def own_passage(
    student_name: str, body: OwnPassage, request: Request,
    auth: dict = Depends(require_family_data_write), db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _open_learner(auth, student_name, db)
    await consent.require_collection(db, student_name)
    return await _own_passage(body, auth, config, request)


@router.post("/{student_name}/own-passage/file")
async def own_passage_file(
    student_name: str, body: OwnFile, request: Request,
    auth: dict = Depends(require_family_data_write), db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _open_learner(auth, student_name, db)
    await consent.require_collection(db, student_name)
    return await _own_file(body, auth, config, request)


@demo_router.post("/own-passage")
async def demo_own_passage(
    body: OwnPassage, request: Request, auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    return await _own_passage(body, auth, await _open_demo(auth), request)


@demo_router.post("/own-passage/file")
async def demo_own_passage_file(
    body: OwnFile, request: Request, auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    async def charge() -> None:
        # Each model call a photo takes (the content check, then the reading)
        # counts against the demo's message quota, claimed before the call.
        from core.demo_code_session import claim_message

        if not await claim_message(auth.get("code") or ""):
            raise HTTPException(status_code=429, detail={"code": "demo_quota"})

    return await _own_file(body, auth, await _open_demo(auth), request, charge=charge)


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
                session_ref=trace_ref(auth),
            )
        finally:
            if not recorded:
                _release(slot)
    if settings.mastery_trace_enabled and p.records and p.checks and (slot is None or recorded):
        await _keep_observations(db, student_name, auth, p, body.rehearsal_id)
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
