"""Essay Studio routes (docs/ESSAY_STUDIO.md).

    GET    /essay-studio/{student}/status          may this learner start one, and what
    GET    /essay-studio/{student}/drafts          every draft (parent)
    POST   /essay-studio/{student}/drafts          start an essay
    GET    /essay-studio/{student}/drafts/active   the unfinished draft
    GET    /essay-studio/{student}/drafts/{id}     one draft
    PUT    /essay-studio/{student}/drafts/{id}     save (must carry the current version)
    POST   /essay-studio/{student}/drafts/{id}/coach     one note and one question
    POST   /essay-studio/{student}/drafts/{id}/complete  mark the essay finished
    POST   /essay-studio/{student}/drafts/{id}/support   "More help" or "Try it myself"
    POST   /essay-studio/{student}/drafts/{id}/archive   archive (parent)
    POST   /essay-studio/{student}/drafts/{id}/restore   undo an archive (parent)
    DELETE /essay-studio/{student}/drafts/{id}     delete (parent, after a confirm step)
    GET    /essay-studio/{student}/support         ladder rung and support level (parent)
    PUT    /essay-studio/{student}/support         the parent's override (parent)
    GET    /essay-studio/{student}/proposals       Bede's proposed readings (parent)
    POST   /essay-studio/{student}/drafts/{id}/proposal  ask for a reading again (parent)
    POST   /essay-studio/{student}/proposals/{id}/decision  accept, edit or reject (parent)

Every route resolves the learner through `require_learner_access`, so a child
token reaches its own learner and nothing else, and every failure that names
a draft is the same 404. Eligibility (grades 6-12, and grades 3-5 once the
parent confirms the student is ready to write) comes from the SAVED
config, never the request. Writes need collection consent. Coaching goes
through the lesson's own routed client, so it follows the installation's
adapter order and any local-only pin; it never changes the draft.

Drafts are stored encrypted with the student's own key, or, with
ESSAY_STUDIO_SAVE_DRAFTS off, only in this process's memory for the sign-in
that wrote them.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent, student_keys
from core.audit import AuditEvent, audit_from_request, log_event, run_in_background
from core.config import settings
from core.database import EssayDraft, get_db
from core.deps import require_family_data_write, require_learner_access, require_parent, require_real_user
from core.encryption import decrypt_json, encrypt_json, student_aad
from core.log_redaction import learner_ref
from services import safety_gate
from models.schemas import SessionConfig, Subject
from services import essay_studio as es

log = logging.getLogger("sage.essay_studio")

router = APIRouter(prefix="/essay-studio", tags=["essay-studio"])

NOT_FOUND = "Essay not found."
COACH_TIMEOUT_SECONDS = 45
SESSION_TTL_SECONDS = 6 * 60 * 60
_MAX_SESSION_DRAFTS = 2048

Stage = Literal["task", "model", "position", "plan", "draft", "examine", "revise", "reflect"]
Exercise = Literal["fable", "narrative", "description", "refutation", "thesis"]


# ── Who, and may they ────────────────────────────────────────────────────────

async def _config(db: AsyncSession, student_name: str) -> SessionConfig:
    from routers.k2_practice import _saved_config

    return await _saved_config(db, student_name)


#: Set by `_learner` for the request in hand: the demo visitor's own key when
#: the caller is the public demo, else None. Every route calls `_learner`
#: first, so storage and persistence below follow the caller, not a global.
_DEMO_KEY: ContextVar[Optional[str]] = ContextVar("essay_studio_demo_key", default=None)


def _is_demo(auth: dict) -> bool:
    return auth.get("role") == "demo_code"


async def _learner(auth: dict, student_name: str, db: AsyncSession) -> SessionConfig:
    if _is_demo(auth):
        # The public demo (owner direction 2026-11-29): the visitor's own demo
        # configuration, everything in memory for this demo session only,
        # never the database and never the writing record.
        from routers.tutor import _demo_session_config

        code = auth.get("code")
        config = await _demo_session_config(code) if code else None
        if config is None or student_name != config.student_name:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        _DEMO_KEY.set(f"demo:{code}")
        return config
    _DEMO_KEY.set(None)
    await require_learner_access(auth, student_name, db)
    try:
        return await _config(db, student_name)
    except HTTPException:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


async def _require_collection(auth: dict, db: AsyncSession, student_name: str) -> None:
    """The family's consent ledger. The demo has none: a visitor agrees on the
    demo's own consent screen, and nothing here outlives the demo session."""
    if not _is_demo(auth):
        await consent.require_collection(db, student_name)


async def _charge_demo_message(auth: dict) -> None:
    """A demo model call counts against the demo's message quota, checked
    before the call (core/demo_code_session.py)."""
    if not _is_demo(auth):
        return
    from core.demo_code_session import has_message_quota, record_message

    code = auth.get("code") or ""
    if not await has_message_quota(code):
        raise HTTPException(status_code=429, detail={"code": "demo_quota"})
    await record_message(code)


def _gate_owner(auth: dict, student_name: str) -> str:
    """Who the safety check's unchecked-message streak is counted for."""
    if _is_demo(auth):
        return f"demo_code:{auth.get('code', '')}"
    return f"{auth.get('role')}:{student_name}"


def _locale(auth: dict) -> str:
    return "es" if auth.get("locale") == "es" else "en"


def _persistence() -> str:
    if _DEMO_KEY.get() is not None:
        return "session"
    return "saved" if settings.essay_studio_save_drafts else "session"


# ── Storage: the database, or this sign-in's memory ──────────────────────────

class _Record:
    """One draft as the routes handle it, whichever store it lives in."""

    def __init__(self, id: str, status: str, version: int, detail: dict,
                 created_at: datetime, updated_at: datetime, row: Optional[EssayDraft] = None,
                 coaching: Optional[dict] = None):
        self.id, self.status, self.version, self.detail = id, status, version, detail
        self.created_at, self.updated_at, self.row = created_at, updated_at, row
        # Bede's latest note, the next step and the coaching log. Stored apart
        # from `detail` so a save and a coaching reply never overwrite each other.
        self.coaching = coaching if coaching is not None else {}
        self.archived_from: Optional[str] = None


_session_drafts: dict[tuple[str, str], dict[str, dict]] = {}
# One coaching request at a time per student (the API runs one process).
_coach_locks: dict[str, asyncio.Lock] = {}


def _session_bucket(student_name: str, auth: dict) -> dict[str, dict]:
    from routers.k2_practice import sign_in_key

    now = time.monotonic()
    if len(_session_drafts) >= _MAX_SESSION_DRAFTS:
        for key in [k for k, v in _session_drafts.items()
                    if all(now - d["touched"] > SESSION_TTL_SECONDS for d in v.values())]:
            _session_drafts.pop(key, None)
        while len(_session_drafts) >= _MAX_SESSION_DRAFTS:
            _session_drafts.pop(next(iter(_session_drafts)))
    bucket = _session_drafts.setdefault((student_name, _DEMO_KEY.get() or sign_in_key(auth)), {})
    for draft_id in [i for i, d in bucket.items() if now - d["touched"] > SESSION_TTL_SECONDS]:
        bucket.pop(draft_id, None)
    return bucket


def _aad(student_name: str, draft_id: str, column: str = "detail_enc") -> bytes:
    return student_aad("essay_drafts", column, student_name, draft_id)


async def _all(db: AsyncSession, student_name: str, auth: dict) -> list[_Record]:
    if _persistence() == "session":
        out = []
        for i, d in _session_bucket(student_name, auth).items():
            record = _Record(i, d["status"], d["version"], d["detail"], d["created_at"], d["updated_at"],
                             coaching=d.get("coaching") or {})
            record.archived_from = d.get("archived_from")
            out.append(record)
        return out
    # populate_existing: the writes are bulk UPDATEs, so a row already in this
    # session must be re-read rather than served from the identity map.
    rows = (await db.execute(select(EssayDraft).where(EssayDraft.student_name == student_name)
                             .execution_options(populate_existing=True))).scalars().all()
    if not rows:
        return []
    key = await student_keys.get_existing(db, student_name)
    out = []
    for row in rows:
        try:
            detail = decrypt_json(row.detail_enc, _aad(student_name, row.id), key)
            coaching = (decrypt_json(row.coaching_enc, _aad(student_name, row.id, "coaching_enc"), key)
                        if row.coaching_enc else {})
        except Exception:  # an unreadable row is skipped, never shown half-read
            log.warning("Unreadable essay draft for %s", learner_ref(student_name))
            continue
        record = _Record(row.id, row.status, row.version, detail, row.created_at, row.updated_at, row, coaching)
        record.archived_from = row.archived_from
        out.append(record)
    return out


async def _one(db: AsyncSession, student_name: str, auth: dict, draft_id: str) -> _Record:
    for record in await _all(db, student_name, auth):
        if record.id == draft_id:
            return record
    raise HTTPException(status_code=404, detail=NOT_FOUND)


def _active(records: list[_Record]) -> Optional[_Record]:
    active = [r for r in records if r.status == "active"]
    return max(active, key=lambda r: r.updated_at) if active else None


async def _write(db: AsyncSession, student_name: str, auth: dict, record: _Record, *, new: bool = False) -> None:
    record.updated_at = datetime.now(timezone.utc)
    if _persistence() == "session":
        _session_bucket(student_name, auth)[record.id] = {
            "status": record.status, "version": record.version, "detail": record.detail,
            "coaching": record.coaching, "archived_from": record.archived_from,
            "created_at": record.created_at, "updated_at": record.updated_at, "touched": time.monotonic(),
        }
        return
    key = await student_keys.get_or_create(db, student_name)
    blob = encrypt_json(record.detail, _aad(student_name, record.id), key)
    if new:
        db.add(EssayDraft(id=record.id, student_name=student_name, status=record.status,
                          version=record.version, detail_enc=blob,
                          created_at=record.created_at, updated_at=record.updated_at))
        await db.commit()
        return
    # A status change only. The text and the coaching each have their own
    # guarded write (save, coach), so neither is rewritten here.
    from sqlalchemy import update

    result = await db.execute(
        update(EssayDraft)
        .where(EssayDraft.id == record.id, EssayDraft.student_name == student_name)
        .values(status=record.status, archived_from=record.archived_from, updated_at=record.updated_at)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await db.rollback()
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    await db.commit()


async def _write_coaching(db: AsyncSession, student_name: str, auth: dict, draft_id: str, coaching: dict) -> None:
    """Store Bede's latest coaching without touching the draft's text or
    version, so a save in flight never conflicts with it."""
    if _persistence() == "session":
        entry = _session_bucket(student_name, auth).get(draft_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        entry["coaching"], entry["touched"] = coaching, time.monotonic()
        return
    from sqlalchemy import update

    key = await student_keys.get_or_create(db, student_name)
    result = await db.execute(
        update(EssayDraft)
        .where(EssayDraft.id == draft_id, EssayDraft.student_name == student_name)
        .values(coaching_enc=encrypt_json(coaching, _aad(student_name, draft_id, "coaching_enc"), key))
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await db.rollback()
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    await db.commit()


async def _remove(db: AsyncSession, student_name: str, auth: dict, record: _Record) -> None:
    if _persistence() == "session":
        _session_bucket(student_name, auth).pop(record.id, None)
        return
    row = record.row or await db.get(EssayDraft, record.id)
    if row is not None and row.student_name == student_name:
        await db.delete(row)
        await db.commit()


# ── Placement and support: approved evidence only ────────────────────────────


def _proposal_aad(student_name: str, proposal_id: str, column: str) -> bytes:
    return student_aad("essay_proposals", column, student_name, proposal_id)


def _setting_aad(student_name: str) -> bytes:
    return student_aad("essay_support_settings", "setting_enc", student_name)


#: The demo's readings, in memory per demo visitor, gone with the session.
_demo_proposals: dict[str, list[dict]] = {}
_MAX_DEMO_PROPOSAL_KEYS = 2048


def _demo_proposal_list() -> Optional[list[dict]]:
    key = _DEMO_KEY.get()
    if key is None:
        return None
    if key not in _demo_proposals and len(_demo_proposals) >= _MAX_DEMO_PROPOSAL_KEYS:
        _demo_proposals.pop(next(iter(_demo_proposals)))
    return _demo_proposals.setdefault(key, [])


async def _proposals(db: AsyncSession, student_name: str) -> list[dict]:
    """Every proposal for this student, decrypted, oldest first. Saved mode
    only: with drafts kept in memory there are no proposals, except in the
    demo, which keeps its readings in memory for the demo session."""
    from core.database import EssayProposal

    demo = _demo_proposal_list()
    if demo is not None:
        return [dict(p) for p in demo]
    if _persistence() != "saved":
        return []
    rows = (await db.execute(select(EssayProposal).where(EssayProposal.student_name == student_name)
                             .order_by(EssayProposal.created_at)
                             # The decision is written by guarded UPDATEs that
                             # bypass the identity map, so a row already in
                             # this session must be re-read, never trusted.
                             .execution_options(populate_existing=True))).scalars().all()
    if not rows:
        return []
    key = await student_keys.get_existing(db, student_name)
    out = []
    for row in rows:
        try:
            proposal = decrypt_json(row.proposal_enc, _proposal_aad(student_name, row.id, "proposal_enc"), key)
            decision = (decrypt_json(row.decision_enc, _proposal_aad(student_name, row.id, "decision_enc"), key)
                        if row.decision_enc else None)
        except Exception:
            log.warning("Essay proposal unreadable for %s", learner_ref(student_name))
            continue
        out.append({"id": row.id, "draft_id": row.draft_id, "status": row.status,
                    "created_at": row.created_at.isoformat(), "proposal": proposal, "decision": decision,
                    "_row": row})
    return out


def _decisions(proposals: list[dict]) -> list[dict]:
    """What placement and support read: decided proposals only, with the
    FINAL (approved or edited) values. Pending and rejected ones carry no
    weight, so nothing a model proposed moves anything by itself."""
    out = []
    for p in proposals:
        dec = p.get("decision") or {}
        if p["status"] not in ("approved", "edited"):
            continue
        final = dec.get("final") or {}
        out.append({"status": p["status"], "band": p["proposal"].get("band"),
                    "exercise": p["proposal"].get("exercise"), "secure": bool(final.get("secure")),
                    "support": final.get("support"), "day": dec.get("day"), "decided_at": dec.get("decided_at")})
    return out


async def _load_setting(db: AsyncSession, student_name: str) -> dict:
    from core.database import EssaySupportSetting

    if _persistence() != "saved":
        return {}
    row = await db.get(EssaySupportSetting, student_name)
    if row is None:
        return {}
    try:
        value = decrypt_json(row.setting_enc, _setting_aad(student_name), await student_keys.get_existing(db, student_name))
        return value if isinstance(value, dict) else {}
    except Exception:
        log.warning("Essay support setting unreadable for %s", learner_ref(student_name))
        return {}


async def _context(db: AsyncSession, student_name: str, auth: dict, config: SessionConfig,
                   records: Optional[list[_Record]] = None) -> Optional[dict]:
    band = es.band_for(config)
    if band is None:
        return None
    decisions = _decisions(await _proposals(db, student_name))
    setting = await _load_setting(db, student_name)
    rung_override = setting.get("rung") if isinstance(setting.get("rung"), int) else None
    index = es.placement(band, decisions, rung_override)
    inferred_index = es.placement(band, decisions)
    support_override = setting.get("support") if setting.get("support") in es.SUPPORT_LEVELS else None
    return {"band": band, "index": index, "inferred_index": inferred_index,
            "offered": es.offered_exercises(band, index),
            "support": es.support_level(band, decisions, support_override),
            "inferred_support": es.support_level(band, decisions),
            "override": {k: v for k, v in (("support", support_override), ("rung", rung_override)) if v is not None},
            "decisions": decisions}


def _draft_support(record: _Record, ctx: Optional[dict], *, for_coaching: bool = False) -> str:
    """The support for this essay: the level in effect, moved by the
    student's own "More help" / "Try it myself". A parent's override always
    wins for coaching; the student's buttons then change only which fixed
    prompts show."""
    base = ctx["support"] if ctx else es.DEFAULT_SUPPORT.get(record.detail.get("band") or "", "guided")
    if for_coaching and ctx and "support" in (ctx.get("override") or {}):
        return base
    return es.shifted(base, record.coaching.get("support_shift") or 0)


# ── What a client sees ───────────────────────────────────────────────────────

def _summary(record: _Record, locale: str) -> dict:
    d = record.detail
    return {"id": record.id, "title": es.title_for(d.get("prompt", ""), d["exercise"], locale, d.get("band")),
            "exercise": d["exercise"], "stage": d["stage"], "status": record.status,
            "word_count": es.word_count(d.get("text", "")), "updated_at": record.updated_at.isoformat()}


def _full(record: _Record, locale: str, ctx: Optional[dict] = None) -> dict:
    """A draft as the studio shows it. Carries the fixed structure prompts for
    the student's current support, never the support level itself."""
    d = record.detail
    text = d.get("text", "")
    band = d.get("band")
    grammar = band == "grammar"
    lang = "es" if locale == "es" else "en"
    return {
        **_summary(record, locale),
        "subject": d["subject"], "prompt": d.get("prompt", ""),
        "model_source": d.get("model_source", ""), "model_observation": d.get("model_observation", ""),
        "position": d.get("position", ""), "opposing_view": d.get("opposing_view", ""),
        "plan": d.get("plan", []), "text": text, "reflection": d.get("reflection", ""),
        "next_step": record.coaching.get("next_step", ""), "version": record.version,
        "word_count": es.word_count(text), "paragraph_count": es.paragraph_count(text),
        "typed_chars": d.get("typed_chars", 0), "pasted_chars": d.get("pasted_chars", 0),
        "coaching": record.coaching.get("coaching"),
        "reflect_questions": es.reflect_questions(d["exercise"], locale, band),
        "uses_opposing_view": es.uses_opposing_view(d["exercise"]),
        "criteria": es.criteria_for(d["exercise"], None, locale, band=band),
        "grammar_stage": grammar,
        "exercise_label": es.exercise_label(d["exercise"], locale, band),
        "model_read": bool(d.get("model_read")),
        "structure_labels": es.structure_labels(d["exercise"], _draft_support(record, ctx), locale),
        "starting_ideas": es.starting_ideas(d["exercise"], _draft_support(record, ctx), locale)
        if grammar else [],
        "tell_back_prompt": es.TELL_BACK[lang] if d["exercise"] == "fable" else None,
        "read_aloud_prompt": es.READ_ALOUD[lang] if grammar else None,
        "optional_follow_up": (es.OPTIONAL_FOLLOW_UP.get(d["exercise"]) or {}).get(lang),
        "persistence": _persistence(),
        "created_at": record.created_at.isoformat(),
    }


# ── Routes ───────────────────────────────────────────────────────────────────

@router.get("/{student_name}/status")
async def status(
    student_name: str,
    subject: Optional[Subject] = Query(default=None),
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _learner(auth, student_name, db)
    locale = _locale(auth)
    band = es.band_for(config)
    reason = None
    if band is None:
        reason = "grade"
    elif subject is not None and (subject not in es.ESSAY_SUBJECTS or subject not in config.subjects):
        reason = "subject"
    available = reason is None
    records = await _all(db, student_name, auth) if band else []
    ctx = await _context(db, student_name, auth, config, records) if band else None
    active = _active(records) if band else None
    offered = ctx["offered"] if ctx else ()
    rung = es.LADDER[ctx["index"]] if ctx else None
    return {
        "available": available, "reason": reason, "persistence": _persistence(),
        "stage_band": band,
        "exercises": [{"id": e, "label": es.exercise_label(e, locale, b)} for b, e in offered]
        if available else [],
        # The rung the ladder suggests next, when it is offered. Never a level.
        "suggested": rung[1] if available and rung in offered else None,
        # Grades 3-5 not yet confirmed ready to write keep to narration in
        # the ordinary lessons (the readiness gate).
        "narration_first": band is None and es.is_grammar_grade(config),
        "active": _summary(active, locale) if active else None,
    }


@router.get("/{student_name}/drafts")
async def list_drafts(
    student_name: str,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await _learner(auth, student_name, db)
    records = sorted(await _all(db, student_name, auth),
                     key=lambda r: (r.status != "active", -r.updated_at.timestamp()))
    return {"drafts": [_summary(r, _locale(auth)) | {"pasted_chars": r.detail.get("pasted_chars", 0)}
                       for r in records], "persistence": _persistence()}


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: Subject
    exercise: Exercise
    prompt: str = Field(default="", max_length=es.MAX_PROMPT_CHARS)
    replace: bool = False
    time_remaining_seconds: Optional[int] = Field(default=None, ge=0)


@router.post("/{student_name}/drafts", status_code=201)
async def start(
    student_name: str,
    body: StartRequest,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from services.action_governance import MIN_SECONDS_FOR_LONG_FORM_TASK
    from services.ai_service import _redact_credentials

    config = await _learner(auth, student_name, db)
    if (es.band_for(config) is None or body.subject not in es.ESSAY_SUBJECTS
            or body.subject not in config.subjects):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    records = await _all(db, student_name, auth)
    ctx = await _context(db, student_name, auth, config, records)
    # Eligibility is the student's place on the ladder (or the parent's
    # override), worked out here on the server from approved evidence, never
    # from a request.
    pair = next((p for p in ctx["offered"] if p[1] == body.exercise), None)
    if pair is None:
        raise HTTPException(status_code=422, detail="That exercise is not offered to this student now.")
    if body.time_remaining_seconds is not None and body.time_remaining_seconds < MIN_SECONDS_FOR_LONG_FORM_TASK:
        raise HTTPException(status_code=409, detail={"code": "not_enough_time"})
    await _require_collection(auth, db, student_name)
    locale = _locale(auth)
    active = _active(records)
    if active is not None:
        if not body.replace:
            raise HTTPException(status_code=409, detail={"code": "active_draft_exists",
                                                         "active": _summary(active, locale)})
        # Set aside, never deleted: a child cannot erase their own work this
        # way, and the parent still sees it on Progress.
        active.status = "set_aside"
        await _write(db, student_name, auth, active)
    now = datetime.now(timezone.utc)
    record = _Record(str(uuid.uuid4()), "active", 1, {
        "subject": body.subject.value, "exercise": body.exercise, "band": pair[0],
        "prompt": _redact_credentials(body.prompt.strip()) or "", "stage": "task",
        "plan": [], "text": "", "typed_chars": 0, "pasted_chars": 0,
    }, now, now)
    await _write(db, student_name, auth, record, new=True)
    return _full(record, locale, ctx)


@router.get("/{student_name}/drafts/active")
async def active_draft(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _learner(auth, student_name, db)
    records = await _all(db, student_name, auth)
    record = _active(records)
    if record is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return _full(record, _locale(auth), await _context(db, student_name, auth, config, records))


@router.get("/{student_name}/drafts/{draft_id}")
async def get_draft(
    student_name: str,
    draft_id: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _learner(auth, student_name, db)
    records = await _all(db, student_name, auth)
    record = next((r for r in records if r.id == draft_id), None)
    # A finished piece is the parent's to read; a demo visitor is both.
    if record is None or (record.status != "active" and auth.get("role") not in ("parent", "demo_code")):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return _full(record, _locale(auth), await _context(db, student_name, auth, config, records))


class SaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    stage: Optional[Stage] = None
    model_source: Optional[str] = Field(default=None, max_length=es.MAX_FIELD_CHARS)
    model_observation: Optional[str] = Field(default=None, max_length=es.MAX_FIELD_CHARS)
    position: Optional[str] = Field(default=None, max_length=es.MAX_FIELD_CHARS)
    opposing_view: Optional[str] = Field(default=None, max_length=es.MAX_FIELD_CHARS)
    plan: Optional[list[str]] = Field(default=None, max_length=es.MAX_PLAN_POINTS)
    text: Optional[str] = Field(default=None, max_length=es.MAX_TEXT_CHARS)
    reflection: Optional[str] = Field(default=None, max_length=es.MAX_FIELD_CHARS)
    #: The student marked the model as read (the "Listen or read" step).
    model_read: Optional[bool] = None
    typed_chars: int = Field(default=0, ge=0, le=es.MAX_TEXT_CHARS * 4)
    pasted_chars: int = Field(default=0, ge=0, le=es.MAX_TEXT_CHARS * 4)


def _conflict(record: _Record):
    return HTTPException(status_code=409, detail={"code": "version_conflict", "current_version": record.version})


@router.put("/{student_name}/drafts/{draft_id}")
async def save(
    student_name: str,
    draft_id: str,
    body: SaveRequest,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await _learner(auth, student_name, db)
    await _require_collection(auth, db, student_name)
    record = await _one(db, student_name, auth, draft_id)
    if record.status != "active":
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if body.version != record.version:
        raise _conflict(record)
    # Work on a copy: a refused save must leave the stored draft untouched,
    # including the in-memory copy kept when drafts are not saved.
    d = dict(record.detail)
    had_text = bool((d.get("text") or "").strip())
    for field in ("stage", "model_source", "model_observation", "position", "reflection", "text"):
        value = getattr(body, field)
        if value is not None:
            d[field] = value
    if body.model_read:
        d["model_read"] = True
    # A model is read before the student writes: in the grammar stage the
    # server refuses the first writing until the model is marked read.
    # Writing already saved is never refused, so no draft can get stuck.
    starts_text = not had_text and bool((d.get("text") or "").strip())
    if d.get("band") == "grammar" and starts_text and not d.get("model_read"):
        raise HTTPException(status_code=409, detail={"code": "model_first"})
    # The fable: the model is told back in the student's own words before
    # they invent their own.
    if (d.get("exercise") == "fable" and starts_text
            and not (d.get("model_observation") or "").strip()):
        raise HTTPException(status_code=409, detail={"code": "tell_back_first"})
    if body.opposing_view is not None and es.uses_opposing_view(d["exercise"]):
        d["opposing_view"] = body.opposing_view
    # Refutation and thesis: the other side is stated fairly, in the
    # student's own words, before any reply is written.
    if (es.uses_opposing_view(d["exercise"]) and starts_text
            and not (d.get("opposing_view") or "").strip()):
        raise HTTPException(status_code=409, detail={"code": "opposing_view_first"})
    if body.plan is not None:
        d["plan"] = [str(p)[: es.MAX_FIELD_CHARS] for p in body.plan if str(p).strip()][: es.MAX_PLAN_POINTS]
    d["typed_chars"] = d.get("typed_chars", 0) + body.typed_chars
    d["pasted_chars"] = d.get("pasted_chars", 0) + body.pasted_chars
    record.detail = d
    record.version += 1
    if _persistence() == "saved":
        # The version check and the write are one guarded UPDATE, so two tabs
        # saving the same version at once cannot both succeed.
        from sqlalchemy import update

        key = await student_keys.get_or_create(db, student_name)
        now = datetime.now(timezone.utc)
        result = await db.execute(
            update(EssayDraft)
            .where(EssayDraft.id == draft_id, EssayDraft.student_name == student_name,
                   EssayDraft.version == body.version)
            .values(version=record.version, updated_at=now,
                    detail_enc=encrypt_json(d, _aad(student_name, draft_id), key))
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            await db.rollback()
            current = await _one(db, student_name, auth, draft_id)
            raise _conflict(current)
        await db.commit()
        record.updated_at = now
    else:
        await _write(db, student_name, auth, record)
    return {"version": record.version, "updated_at": record.updated_at.isoformat(), "persistence": _persistence()}


class CoachRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)


@router.post("/{student_name}/drafts/{draft_id}/coach")
async def coach(
    student_name: str,
    draft_id: str,
    body: CoachRequest,
    request: Request,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _learner(auth, student_name, db)
    await _require_collection(auth, db, student_name)
    record = await _one(db, student_name, auth, draft_id)
    if record.status != "active" or es.band_for(config) is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if body.version != record.version:
        raise _conflict(record)
    ctx = await _context(db, student_name, auth, config)
    band = record.detail.get("band") or ctx["band"]
    d = record.detail
    # One reading at a time per student, and the daily limit counts every
    # draft, so neither parallel requests nor starting a new essay resets it.
    lock = _coach_locks.setdefault(_DEMO_KEY.get() or student_name, asyncio.Lock())
    if lock.locked():
        raise HTTPException(status_code=409, detail={"code": "coaching_in_progress"})
    async with lock:
        await _charge_demo_message(auth)
        return await _coach_locked(db, student_name, auth, draft_id, record, config, band, request,
                                   _draft_support(record, ctx, for_coaching=True),
                                   ctx["band"] if ctx else None)


async def _coach_locked(db, student_name, auth, draft_id, record, config, band, request,
                        support: str, student_band: Optional[str] = None) -> dict:
    from services import ai_service, safeguarding_alerts
    from services.practice.extract import _text_of

    d = record.detail
    used = sum(es.coaching_used_today(r.coaching.get("log", [])) for r in await _all(db, student_name, auth))
    if used >= es.MAX_COACHING_PER_DAY:
        raise HTTPException(status_code=429, detail="That is all the coaching for today.")
    locale = _locale(auth)
    words = es.own_words(d)
    # The same two checks a lesson turn runs (services/safety_gate.py,
    # docs/DECISIONS.md entry 54), before any coaching is asked for.
    audit = audit_from_request(request) if request is not None else {}
    gate = await safety_gate.check(
        words, surface="essay_coaching", owner=_gate_owner(auth, student_name),
        role=auth.get("role"), student_name=student_name, audit=audit,
    )
    if gate.outcome == safety_gate.SAFEGUARDING:
        await log_event(AuditEvent.SAFEGUARDING, role=auth.get("role"), student_name=student_name,
                        success=True,
                        detail="trigger:essay_studio" if gate.by_regex else "trigger(moderation):essay_studio",
                        **audit)
        run_in_background(safeguarding_alerts.deliver(
            role=auth.get("role"), student_name=student_name, display_name=config.display_name,
            trigger_excerpt="(in an essay draft)", dedupe_source=words, audit=audit, hold=bool(gate.held),
        ))
        return {"safeguarding": True, "message": ai_service.safeguarding_response(locale)}
    if gate.outcome == safety_gate.BLOCKED:
        # Shown in place of coaching, through the same field the screen
        # already uses for a message instead of a note. `redirect` marks the
        # ordinary "back to the lesson" line, which the finished view drops.
        blocked = {"safeguarding": True, "message": ai_service.blocked_response(words, locale)}
        return blocked if gate.about_the_child else {**blocked, "redirect": True}
    if gate.outcome == safety_gate.UNCHECKED:
        # Nothing about this draft reaches the model unchecked. The screen
        # reads 503 as "could not look at your essay just now; try again".
        raise HTTPException(status_code=503, detail="Bede could not look at your essay just now. "
                                                    "Your writing is saved; try again in a moment.")
    redacted = {**d, **{k: ai_service._redact_credentials(d.get(k)) or "" for k in (
        "prompt", "model_observation", "position", "opposing_view", "text")},
        "plan": [ai_service._redact_credentials(p) or "" for p in d.get("plan", [])]}
    stage = d.get("stage", "draft")
    system = es.coaching_system_prompt(d["exercise"], stage, band, locale, config.learning_support,
                                       support=support, student_band=student_band)
    try:
        # The lesson's own routed client: the installation's adapter order and
        # any BEDE_FORCE_ADAPTER pin, so a local-only install stays local.
        response = await asyncio.wait_for(ai_service._client.messages.create(
            model=settings.tutor_model, max_tokens=400, temperature=0.3, system=system,
            messages=[{"role": "user", "content": [{"type": "text", "text": es.coaching_user_message(redacted)}]}],
        ), timeout=COACH_TIMEOUT_SECONDS)
        coaching = es.clean_coaching(es.parse_model_json(_text_of(response)), draft=d, stage=stage,
                                     draft_version=record.version, locale=locale)
    except Exception as exc:  # never log the draft
        log.warning("Essay coaching unavailable for %s: %s", learner_ref(student_name), type(exc).__name__)
        raise HTTPException(status_code=503, detail="Bede could not look at your essay just now. "
                                                    "Your writing is saved; try again in a moment.") from None
    # Coaching is stored without touching the draft's text or version, so a
    # save in flight never conflicts with it.
    latest = (await _one(db, student_name, auth, draft_id)).coaching
    await _write_coaching(db, student_name, auth, draft_id, {
        **latest, "coaching": coaching, "next_step": coaching["question"],
        "log": (latest.get("log", []) + [coaching["created_at"]])[-50:],
    })
    return {"coaching": coaching}


@router.post("/{student_name}/drafts/{draft_id}/complete")
async def complete(
    student_name: str,
    draft_id: str,
    request: Request = None,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = await _learner(auth, student_name, db)
    await _require_collection(auth, db, student_name)
    record = await _one(db, student_name, auth, draft_id)
    if record.status != "active":
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    record.status = "finished"
    await _write(db, student_name, auth, record)
    # Bede's reading for the parent, PENDING until they decide. Best effort:
    # finishing never fails because of it, and the student never sees it.
    made = await _make_proposal(db, student_name, auth, record, config, request)
    finished = _full(record, _locale(auth), None)
    if made == _CONCERN:
        # The words coaching answers with. Only this reply carries them: they
        # are not stored, so no later read of the essay shows them to anyone.
        from services import ai_service

        finished |= {"safeguarding": True, "message": ai_service.safeguarding_response(_locale(auth))}
    return finished


class SupportStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    direction: Literal["more_help", "try_myself"]


@router.post("/{student_name}/drafts/{draft_id}/support")
async def support_step(
    student_name: str,
    draft_id: str,
    body: SupportStepRequest,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """The student's own "More help" or "Try it myself" for this essay. Moves
    the support one step, within two steps of where it started. Answers with
    the structure prompts to show, never a level."""
    config = await _learner(auth, student_name, db)
    await _require_collection(auth, db, student_name)
    records = await _all(db, student_name, auth)
    record = next((r for r in records if r.id == draft_id and r.status == "active"), None)
    if record is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    shift = int(record.coaching.get("support_shift") or 0) + (-1 if body.direction == "more_help" else 1)
    shift = max(-es.MAX_SUPPORT_SHIFT, min(es.MAX_SUPPORT_SHIFT, shift))
    await _write_coaching(db, student_name, auth, draft_id, {**record.coaching, "support_shift": shift})
    record.coaching = {**record.coaching, "support_shift": shift}
    ctx = await _context(db, student_name, auth, config, records)
    support = _draft_support(record, ctx)
    return {"structure_labels": es.structure_labels(record.detail["exercise"], support, _locale(auth)),
            "starting_ideas": es.starting_ideas(record.detail["exercise"], support, _locale(auth))
            if record.detail.get("band") == "grammar" else []}


async def _parent_record(db, student_name, auth, draft_id) -> _Record:
    await _learner(auth, student_name, db)
    return await _one(db, student_name, auth, draft_id)


@router.post("/{student_name}/drafts/{draft_id}/archive")
async def archive_draft(
    student_name: str,
    draft_id: str,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """The parent's usual way to put an essay away. Nothing is deleted: an
    archived essay keeps its writing, follows the same retention and deletion
    rules as any other draft, and can be restored."""
    record = await _parent_record(db, student_name, auth, draft_id)
    if record.status != "archived":
        record.archived_from, record.status = record.status, "archived"
        await _write(db, student_name, auth, record)
    return _summary(record, _locale(auth))


@router.post("/{student_name}/drafts/{draft_id}/restore")
async def restore_draft(
    student_name: str,
    draft_id: str,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Undo an archive. An essay archived while unfinished comes back set
    aside when the student has started another, so there is still one
    unfinished essay at a time."""
    await _learner(auth, student_name, db)
    records = await _all(db, student_name, auth)
    record = next((r for r in records if r.id == draft_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if record.status == "archived":
        back = record.archived_from or "set_aside"
        if back == "active" and _active([r for r in records if r.id != draft_id]) is not None:
            back = "set_aside"
        record.status, record.archived_from = back, None
        await _write(db, student_name, auth, record)
    return _summary(record, _locale(auth))


@router.get("/{student_name}/support")
async def get_support(
    student_name: str,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Where the student is on the ladder and what support Essay Studio gives,
    both worked out from approved evidence only; the parent's override if
    any; and what is in effect. Parent only; the student never sees it."""
    config = await _learner(auth, student_name, db)
    ctx = await _context(db, student_name, auth, config)
    if ctx is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    locale = _locale(auth)
    ladder = [{"index": i, "band": b, "exercise": e, "label": es.exercise_label(e, locale, b),
               "secure": es.rung_secure((b, e), ctx["decisions"])} for i, (b, e) in enumerate(es.LADDER)]
    return {"band": ctx["band"], "ladder": ladder, "rung": ctx["index"], "inferred_rung": ctx["inferred_index"],
            "support": ctx["support"], "inferred_support": ctx["inferred_support"],
            "override": ctx["override"] or None,
            "offered": [e for _, e in ctx["offered"]],
            "can_override": _persistence() == "saved"}


class SupportOverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    support: Optional[Literal["modeled", "guided", "independent"]] = None
    rung: Optional[int] = Field(default=None, ge=0, le=len(es.LADDER) - 1)


@router.put("/{student_name}/support")
async def set_support(
    student_name: str,
    body: SupportOverrideRequest,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """The parent's override, or nulls to go back to what approved evidence
    suggests. The override always wins. Stored in its own row, encrypted with
    the student's key, in the export, removed with the student."""
    from core.database import EssaySupportSetting

    config = await _learner(auth, student_name, db)
    if es.band_for(config) is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if _persistence() != "saved":
        raise HTTPException(status_code=409, detail={"code": "not_saved"})
    setting = {k: v for k, v in (("support", body.support), ("rung", body.rung)) if v is not None}
    row = await db.get(EssaySupportSetting, student_name)
    if not setting:
        if row is not None:
            await db.delete(row)
    else:
        blob = encrypt_json(setting, _setting_aad(student_name), await student_keys.get_or_create(db, student_name))
        if row is None:
            db.add(EssaySupportSetting(student_name=student_name, setting_enc=blob))
        else:
            row.setting_enc, row.updated_at = blob, datetime.now(timezone.utc)
    await db.commit()
    return await get_support(student_name, auth=auth, db=db)


# ── Proposals and approval (owner decisions 19-26) ───────────────────────────

PROPOSAL_TIMEOUT_SECONDS = 60
#: What `_make_proposal` answers when the essay may hold a disclosure: there is
#: no reading, and the student who just finished it gets the supportive words.
_CONCERN = {"concern": True}


async def _fixed_phrases(words: str) -> Optional[safety_gate.Gate]:
    """The part of `safety_gate.check` that calls no model: its safeguarding
    answer, or None. Includes the touch patterns once they are installed, and
    marks them `held` as the gate does, which keeps them out of alert email."""
    from services import ai_service

    if ai_service.check_safeguarding(words):
        return safety_gate.Gate(safety_gate.SAFEGUARDING, by_regex=True)
    try:
        from services import touch_concern
    except ImportError:  # this version of Bede does not have them yet
        return None
    held = await touch_concern.heard(words)
    return safety_gate.Gate(safety_gate.SAFEGUARDING, by_regex=True, held=held) if held else None


async def _make_proposal(db: AsyncSession, student_name: str, auth: dict, record: _Record,
                         config: SessionConfig, request: Optional[Request]) -> Optional[dict]:
    """Ask the lesson's own routed client to read the finished piece, and
    store what it proposes as PENDING. Best effort: on any failure there is
    no proposal and the parent can ask again. Saved mode only; with drafts
    kept in memory the essay is still checked for a disclosure, by the fixed
    phrases alone. `_CONCERN` when one is found."""
    from core.database import EssayProposal
    from services import ai_service, safeguarding_alerts
    from services.practice.extract import _text_of

    demo = _demo_proposal_list()
    d = record.detail
    band = d.get("band") or es.band_for(config)
    words = es.own_words(d)
    audit = audit_from_request(request) if request is not None else {}
    if demo is None and _persistence() != "saved":
        gate = await _fixed_phrases(words)
        if gate is None:
            return None
    else:
        gate = await safety_gate.check(
            words, surface="essay_proposal", owner=_gate_owner(auth, student_name),
            role=auth.get("role"), student_name=student_name, audit=audit,
        )
    if gate.outcome == safety_gate.BLOCKED and gate.about_the_child:
        # Coaching answers this with the supportive words too (blocked_response).
        return _CONCERN
    if gate.outcome in (safety_gate.BLOCKED, safety_gate.UNCHECKED):
        # No reading of a piece the check stopped or could not check; the
        # parent can ask again (POST .../proposal) once it can.
        return None
    if gate.outcome == safety_gate.SAFEGUARDING:
        await log_event(AuditEvent.SAFEGUARDING, role=auth.get("role"), student_name=student_name,
                        success=True, detail="trigger:essay_studio_proposal", **audit)
        run_in_background(safeguarding_alerts.deliver(
            role=auth.get("role"), student_name=student_name, display_name=config.display_name,
            trigger_excerpt="(in an essay draft)", dedupe_source=words, audit=audit, hold=bool(gate.held),
        ))
        return _CONCERN
    redacted = {**d, "text": ai_service._redact_credentials(d.get("text")) or "",
                "prompt": ai_service._redact_credentials(d.get("prompt")) or ""}
    if demo is not None:
        try:
            await _charge_demo_message(auth)
        except HTTPException:
            return None
    try:
        # The lesson's own routed client, as coaching: the installation's
        # adapter order and any local-only pin hold on retry and failover.
        response = await asyncio.wait_for(ai_service._client.messages.create(
            model=settings.tutor_model, max_tokens=700, temperature=0, system=es.proposal_system_prompt(
                d["exercise"], band),
            messages=[{"role": "user", "content": [{"type": "text", "text": es.proposal_user_message(redacted)}]}],
        ), timeout=PROPOSAL_TIMEOUT_SECONDS)
        cleaned = es.clean_proposal(es.parse_model_json(_text_of(response)), draft=d, band=band)
    except Exception as exc:  # never log the draft
        log.warning("Essay proposal unavailable for %s: %s", learner_ref(student_name), type(exc).__name__)
        return None
    proposal_id = str(uuid.uuid4())
    payload = {**cleaned, "exercise": d["exercise"], "band": band, "draft_version": record.version}
    if demo is not None:
        demo.append({"id": proposal_id, "draft_id": record.id, "status": "pending",
                     "created_at": datetime.now(timezone.utc).isoformat(), "proposal": payload, "decision": None})
        return {"id": proposal_id, "status": "pending"}
    db.add(EssayProposal(
        id=proposal_id, student_name=student_name, draft_id=record.id, status="pending",
        proposal_enc=encrypt_json(payload, _proposal_aad(student_name, proposal_id, "proposal_enc"),
                                  await student_keys.get_or_create(db, student_name)),
    ))
    await db.commit()
    return {"id": proposal_id, "status": "pending"}


def _proposal_view(p: dict, records: dict, locale: str) -> dict:
    r = records.get(p["draft_id"])
    return {"id": p["id"], "draft_id": p["draft_id"], "status": p["status"], "created_at": p["created_at"],
            "title": _summary(r, locale)["title"] if r else "",
            "exercise_label": es.exercise_label(p["proposal"].get("exercise"), locale, p["proposal"].get("band")),
            "text": (r.detail.get("text") or "") if r else "",
            "proposal": {k: p["proposal"].get(k) for k in ("parts", "ratings", "secure", "support", "band",
                                                           "exercise")},
            "decision": p["decision"]}


@router.get("/{student_name}/proposals")
async def list_proposals(
    student_name: str,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Parent only: Bede's proposed readings, each beside the student's own
    words. The student never sees any of it."""
    await _learner(auth, student_name, db)
    records = {r.id: r for r in await _all(db, student_name, auth)}
    locale = _locale(auth)
    return {"proposals": [_proposal_view(p, records, locale) for p in reversed(await _proposals(db, student_name))]}


@router.post("/{student_name}/drafts/{draft_id}/proposal", status_code=201)
async def request_proposal(
    student_name: str,
    draft_id: str,
    request: Request = None,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Parent only: ask Bede again for a reading of a finished piece that has
    none waiting (the one made on finishing failed, or was rejected)."""
    config = await _learner(auth, student_name, db)
    if _persistence() != "saved" and _demo_proposal_list() is None:
        raise HTTPException(status_code=409, detail={"code": "not_saved"})
    record = await _one(db, student_name, auth, draft_id)
    status_now = record.archived_from if record.status == "archived" else record.status
    if status_now != "finished":
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if any(p["draft_id"] == draft_id and p["status"] == "pending" for p in await _proposals(db, student_name)):
        raise HTTPException(status_code=409, detail={"code": "proposal_pending"})
    made = await _make_proposal(db, student_name, auth, record, config, request)
    if made is None or made == _CONCERN:  # the parent is told no more than "could not read"
        raise HTTPException(status_code=503, detail="Bede could not read this piece just now. Try again later.")
    return made


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "edit", "reject"]
    ratings: Optional[dict[str, Literal["not_yet", "developing", "secure"]]] = None
    secure: Optional[bool] = None
    support: Optional[Literal["modeled", "guided", "independent"]] = None
    #: The approver's IANA time zone (the browser sends it), so "a day" is a
    #: calendar day in the household's zone, not UTC (owner decision 24).
    time_zone: Optional[str] = Field(default=None, max_length=64)


def household_day(now: datetime, zone: Optional[str]) -> tuple[str, str]:
    """(calendar day, zone used). A zone that is not a real IANA name falls
    back to UTC, and the decision records which zone it used."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if zone:
        try:
            return now.astimezone(ZoneInfo(zone)).date().isoformat(), zone
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return now.astimezone(timezone.utc).date().isoformat(), "UTC"


@router.post("/{student_name}/proposals/{proposal_id}/decision")
async def decide_proposal(
    student_name: str,
    proposal_id: str,
    body: DecisionRequest,
    request: Request = None,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Accept, edit or reject a pending proposal, once. A rejection applies
    nothing. An accepted or edited proposal's domain ratings (never its part
    observations) go to the existing composition update, at most one essay
    per student per day, and the argument ratings to the separate "argument"
    row. Who decided, when, and each edit are recorded."""
    await _learner(auth, student_name, db)
    # One decision at a time per student: the once-a-day count reads the
    # other decisions, so two decided together must not both count.
    lock = _decision_locks.setdefault(_DEMO_KEY.get() or student_name, asyncio.Lock())
    async with lock:
        return await _decide_locked(student_name, proposal_id, body, request, auth, db)


_decision_locks: dict[str, asyncio.Lock] = {}


async def _decide_locked(student_name, proposal_id, body, request, auth, db) -> dict:
    from sqlalchemy import update

    from core.database import EssayProposal

    proposals = await _proposals(db, student_name)
    p = next((x for x in proposals if x["id"] == proposal_id), None)
    if p is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if p["status"] != "pending":
        raise HTTPException(status_code=409, detail={"code": "already_decided"})
    proposed = p["proposal"]
    domains = es.proposal_domains(proposed.get("exercise", ""), proposed.get("band", ""))
    final = {"ratings": dict(proposed.get("ratings") or {}), "secure": bool(proposed.get("secure")),
             "support": proposed.get("support")}
    edits: dict[str, dict] = {}
    if body.action == "edit":
        if body.ratings is not None:
            if set(body.ratings) - set(domains):
                raise HTTPException(status_code=422, detail="Only this piece's domains can be rated.")
            for k, v in body.ratings.items():
                if final["ratings"].get(k) != v:
                    edits[f"ratings.{k}"] = {"proposed": final["ratings"].get(k), "chosen": v}
                    final["ratings"][k] = v
        for field in ("secure", "support"):
            value = getattr(body, field)
            if value is not None and value != final[field]:
                edits[field] = {"proposed": final[field], "chosen": value}
                final[field] = value
    status = {"accept": "approved", "edit": "edited" if edits else "approved", "reject": "rejected"}[body.action]
    now = datetime.now(timezone.utc)
    day, zone_used = household_day(now, body.time_zone)
    already_counted = any(
        (x.get("decision") or {}).get("counted") and (x.get("decision") or {}).get("day") == day
        for x in proposals if x["id"] != proposal_id)
    counts = status != "rejected" and not already_counted
    decision = {"status": status, "by_role": auth.get("role"), "decided_at": now.isoformat(), "day": day,
                "time_zone": zone_used,
                "final": final if status != "rejected" else None, "edits": edits,
                "counted": counts, "applied": {"composition": False, "argument": False}}
    demo = _demo_proposal_list()
    if demo is not None:
        # The demo records the decision for the visitor to see and applies
        # nothing: no writing record, no placement, nothing outlives the session.
        entry = next((x for x in demo if x["id"] == proposal_id), None)
        if entry is None or entry["status"] != "pending":
            raise HTTPException(status_code=409, detail={"code": "already_decided"})
        decision.update({"counted": False, "demo": True})
        entry["status"], entry["decision"] = status, decision
        return {"id": proposal_id, "status": status, "decision": decision}
    key = await student_keys.get_or_create(db, student_name)

    def _blob():
        return encrypt_json(decision, _proposal_aad(student_name, proposal_id, "decision_enc"), key)

    # The claim: only a row still pending becomes decided, in one guarded
    # UPDATE, so a double click or a second tab can never decide it twice.
    claimed = await db.execute(
        update(EssayProposal)
        .where(EssayProposal.id == proposal_id, EssayProposal.student_name == student_name,
               EssayProposal.status == "pending")
        .values(status=status, decided_at=now, decision_enc=_blob())
        .execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "already_decided"})
    await db.commit()
    if counts and settings.retain_mastery_profiles:
        # Words become numbers here and only here, on the way into the
        # existing update; nothing numeric is stored or shown.
        ratings = es.rating_scores(final["ratings"])
        composition = {k: v for k, v in ratings.items() if k in es.COMPOSITION_DOMAINS}
        argument = {k: v for k, v in ratings.items() if k in es.ARGUMENT_DOMAINS}
        if composition:
            # The one permitted contact with the diagnostic package: its
            # existing entry point, called with approved values only.
            from services.diagnostic.composition import process_assessment
            decision["applied"]["composition"] = await process_assessment(db, student_name, composition) is not None
        if argument:
            decision["applied"]["argument"] = await _apply_argument(db, student_name, argument)
        await db.execute(update(EssayProposal).where(EssayProposal.id == proposal_id)
                         .values(decision_enc=_blob()).execution_options(synchronize_session=False))
        await db.commit()
    await log_event(AuditEvent.ESSAY_PROPOSAL_DECIDED, role=auth.get("role"), student_name=student_name,
                    success=True, detail=(f"draft={p['draft_id']} proposal={proposal_id} decision={status} "
                                          f"edited={','.join(sorted(edits)) or 'none'} counted={counts} "
                                          f"composition={decision['applied']['composition']} "
                                          f"argument={decision['applied']['argument']}"),
                    **(audit_from_request(request) if request is not None else {}))
    return {"id": proposal_id, "status": status, "decision": decision}


async def _apply_argument(db: AsyncSession, student_name: str, ratings: dict) -> bool:
    """The separate "argument" row (owner decision 23, ruling pending): the
    same simple blend as composition, kept here so the composition vector
    keeps its meaning. Reversible: drop the row."""
    from core.database import MasteryProfile

    aad = student_aad("mastery_profiles", "profile_enc", student_name, "argument")
    try:
        row = (await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name, MasteryProfile.subject_area == "argument",
        ))).scalar_one_or_none()
        key = await student_keys.get_or_create(db, student_name)
        vector = decrypt_json(row.profile_enc, aad, key) if row else {d: 0.5 for d in es.ARGUMENT_DOMAINS}
        updated = es.blend_argument(vector, ratings, row.evidence_count if row else 0)
        blob = encrypt_json(updated, aad, key)
        if row is None:
            db.add(MasteryProfile(student_name=student_name, subject_area="argument", evidence_count=1,
                                  profile_enc=blob))
        else:
            row.profile_enc, row.evidence_count = blob, row.evidence_count + 1
        await db.commit()
        return True
    except Exception as exc:
        await db.rollback()
        log.warning("Essay argument row not updated for %s: %s", learner_ref(student_name), type(exc).__name__)
        return False


@router.delete("/{student_name}/drafts/{draft_id}", status_code=204)
async def delete_draft(
    student_name: str,
    draft_id: str,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await _learner(auth, student_name, db)
    record = await _one(db, student_name, auth, draft_id)
    await _remove(db, student_name, auth, record)
    if _persistence() == "saved":
        from sqlalchemy import delete

        from core.database import EssayProposal

        await db.execute(delete(EssayProposal).where(EssayProposal.student_name == student_name,
                                                     EssayProposal.draft_id == draft_id))
        await db.commit()
    return Response(status_code=204)


# ── The public demo (owner direction 2026-11-29) ─────────────────────────────
# The same handlers as above, for a demo visitor, under /essay-studio/demo with
# no student name in the path: the student is the demo session's own. Drafts
# and Bede's readings stay in memory for the demo session; nothing reaches the
# database, the writing record or placement beyond the session; each coaching
# note and each reading counts against the demo's message quota. Registered
# before `router` in main.py so "/essay-studio/demo/..." is never read as a
# student named "demo".

from core.deps import require_demo_practice_preview  # noqa: E402

demo_router = APIRouter(prefix="/essay-studio/demo", tags=["essay-studio"])


async def _demo_name(auth: dict) -> str:
    from routers.tutor import _demo_session_config

    code = auth.get("code")
    if not code:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return (await _demo_session_config(code)).student_name


@demo_router.get("/status")
async def demo_status(subject: Optional[Subject] = Query(default=None),
                      auth: dict = Depends(require_demo_practice_preview),
                      db: AsyncSession = Depends(get_db)) -> dict:
    return await status(await _demo_name(auth), subject=subject, auth=auth, db=db)


@demo_router.get("/drafts")
async def demo_list_drafts(auth: dict = Depends(require_demo_practice_preview),
                           db: AsyncSession = Depends(get_db)) -> dict:
    return await list_drafts(await _demo_name(auth), auth=auth, db=db)


@demo_router.post("/drafts", status_code=201)
async def demo_start(body: StartRequest, auth: dict = Depends(require_demo_practice_preview),
                     db: AsyncSession = Depends(get_db)) -> dict:
    return await start(await _demo_name(auth), body, auth=auth, db=db)


@demo_router.get("/drafts/active")
async def demo_active(auth: dict = Depends(require_demo_practice_preview),
                      db: AsyncSession = Depends(get_db)) -> dict:
    return await active_draft(await _demo_name(auth), auth=auth, db=db)


@demo_router.get("/drafts/{draft_id}")
async def demo_get(draft_id: str, auth: dict = Depends(require_demo_practice_preview),
                   db: AsyncSession = Depends(get_db)) -> dict:
    return await get_draft(await _demo_name(auth), draft_id, auth=auth, db=db)


@demo_router.put("/drafts/{draft_id}")
async def demo_save(draft_id: str, body: SaveRequest, auth: dict = Depends(require_demo_practice_preview),
                    db: AsyncSession = Depends(get_db)) -> dict:
    return await save(await _demo_name(auth), draft_id, body, auth=auth, db=db)


@demo_router.post("/drafts/{draft_id}/coach")
async def demo_coach(draft_id: str, body: CoachRequest, request: Request,
                     auth: dict = Depends(require_demo_practice_preview),
                     db: AsyncSession = Depends(get_db)) -> dict:
    return await coach(await _demo_name(auth), draft_id, body, request, auth=auth, db=db)


@demo_router.post("/drafts/{draft_id}/complete")
async def demo_complete(draft_id: str, request: Request, auth: dict = Depends(require_demo_practice_preview),
                        db: AsyncSession = Depends(get_db)) -> dict:
    return await complete(await _demo_name(auth), draft_id, request, auth=auth, db=db)


@demo_router.post("/drafts/{draft_id}/support")
async def demo_support_step(draft_id: str, body: SupportStepRequest,
                            auth: dict = Depends(require_demo_practice_preview),
                            db: AsyncSession = Depends(get_db)) -> dict:
    return await support_step(await _demo_name(auth), draft_id, body, auth=auth, db=db)


@demo_router.get("/proposals")
async def demo_list_proposals(auth: dict = Depends(require_demo_practice_preview),
                              db: AsyncSession = Depends(get_db)) -> dict:
    return await list_proposals(await _demo_name(auth), auth=auth, db=db)


@demo_router.post("/drafts/{draft_id}/proposal", status_code=201)
async def demo_request_proposal(draft_id: str, request: Request,
                                auth: dict = Depends(require_demo_practice_preview),
                                db: AsyncSession = Depends(get_db)) -> dict:
    return await request_proposal(await _demo_name(auth), draft_id, request, auth=auth, db=db)


@demo_router.post("/proposals/{proposal_id}/decision")
async def demo_decide(proposal_id: str, body: DecisionRequest, request: Request,
                      auth: dict = Depends(require_demo_practice_preview),
                      db: AsyncSession = Depends(get_db)) -> dict:
    return await decide_proposal(await _demo_name(auth), proposal_id, body, request, auth=auth, db=db)


@demo_router.get("/support")
async def demo_get_support(auth: dict = Depends(require_demo_practice_preview),
                           db: AsyncSession = Depends(get_db)) -> dict:
    return await get_support(await _demo_name(auth), auth=auth, db=db)
