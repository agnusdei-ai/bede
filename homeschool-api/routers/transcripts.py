"""Saved lesson conversations, for the parent's own review.

Nothing is saved unless a parent turns on "Keep lesson conversations" for
that child (SessionConfig.save_lesson_conversations, off by default). The
save route reads that setting from the SAVED StudentConfig on every call and
never from the tablet's copy, and fails closed: no saved row, or one that
cannot be read, is "off". A saved conversation is deleted RETENTION_DAYS
after it was saved by main.py's periodic data purge (purge_expired). Turning
the setting off stops new saves and deletes nothing; the parent deletes one
conversation, or all of a child's, here. Student deletion removes them too
(services/student_deletion.py). See docs/DATA_RETENTION.md.
"""

from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent
from core.audit import AuditEvent, audit_from_request, log_event
from core.database import SessionTranscript, StudentConfig, get_db
from core.deps import (
    require_elevated_parent,
    require_learner_access,
    require_parent,
    require_real_user,
)
from core import student_keys
from core.encryption import decrypt_json, encrypt_json, student_aad
from services.devotional_privacy import drop_prayer_exchanges, is_private_subject
from services.ai_service import _redact_credentials

router = APIRouter(prefix="/transcripts", tags=["transcripts"])

#: How long a saved conversation is kept, in days, before the periodic purge
#: deletes it. A default the owner can change (docs/DATA_RETENTION.md).
RETENTION_DAYS = 90

#: The refusal when the saved setting is off, so the app can tell it apart
#: from a consent refusal (both are 403).
SAVING_OFF = "lesson_saving_off"


async def saved_lesson_saving(db: AsyncSession, student_name: str) -> bool:
    """Whether the parent's SAVED plan for this child keeps lesson
    conversations. Never the tablet's copy: a tablet holds the config it
    loaded at the start of the session, so a parent turning this off
    mid-session would otherwise not reach the save. Fails closed: no saved
    row, or one that cannot be read, is False."""
    try:
        row = await db.get(StudentConfig, student_name)
        if row is None:
            return False
        from models.schemas import SessionConfig
        from routers.pod import _config_aad

        config = SessionConfig(**decrypt_json(
            row.config_enc,
            _config_aad(student_name),
            await student_keys.get_existing(db, student_name),
        ))
        return config.save_lesson_conversations is True
    except Exception:
        return False


def _expires_on(saved: datetime) -> str:
    if saved.tzinfo is None:
        saved = saved.replace(tzinfo=timezone.utc)
    return (saved + timedelta(days=RETENTION_DAYS)).date().isoformat()


async def purge_expired(db: AsyncSession, now: datetime | None = None) -> int:
    """Delete every saved conversation older than RETENTION_DAYS. Called by
    main.py's _periodic_data_purge. Returns the number of rows deleted."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
    result = await db.execute(
        delete(SessionTranscript).where(SessionTranscript.session_date < cutoff)
    )
    await db.commit()
    return result.rowcount or 0


def _transcript_aad(student_name: str) -> bytes:
    """Tier 3, docs/DATA_CLASSIFICATION.md. The LEGACY binding: student scope
    only. Rows written before opt-in saving used it, and reads still accept
    it for those rows; new rows use _row_aad."""
    return student_aad("session_transcripts", "transcript_enc", student_name)


def _micros(saved: datetime) -> str:
    if saved.tzinfo is None:  # SQLite hands back naive UTC
        saved = saved.replace(tzinfo=timezone.utc)
    return str(int(saved.timestamp() * 1_000_000))


def _row_aad(student_name: str, session_date: datetime) -> bytes:
    """Bound to the row, not only the student. The autoincrement id does not
    exist at insert, so the row is identified by its own session_date, which
    this route sets (to the microsecond) in the same insert. Two of a child's
    saved conversations therefore cannot be swapped undetected, which the
    student-only binding allowed (core/encryption.py's student_aad)."""
    return student_aad("session_transcripts", "transcript_enc", student_name, "row", _micros(session_date))


def candidate_aads(row) -> tuple:
    """The AADs a stored row may have been written with, newest first. Used
    by every read here and by the parent export (services/student_export.py)."""
    return (_row_aad(row.student_name, row.session_date), _transcript_aad(row.student_name))


def decrypt_row(row, key: bytes) -> dict:
    last = None
    for aad in candidate_aads(row):
        try:
            return decrypt_json(row.transcript_enc, aad, key)
        except Exception as exc:  # noqa: BLE001 — try the legacy binding next
            last = exc
    raise last


class TranscriptMessage(BaseModel):
    role: str
    content: str
    timestamp: str


class TranscriptSaveRequest(BaseModel):
    student_name: str
    subjects: List[str]
    duration_minutes: int
    messages: List[TranscriptMessage]


@router.post("/{student_name}")
async def save_transcript(
    student_name: str,
    req: TranscriptSaveRequest,
    request: Request,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Save encrypted session transcript. Callable by parent or child at session end.
    Stored as AES-256-GCM BYTEA — the database provider never sees plaintext content.
    """
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    if not await saved_lesson_saving(db, student_name):
        raise HTTPException(status_code=403, detail={
            "error": SAVING_OFF,
            "message": "Saving lesson conversations is off for this child.",
        })
    # What a child prays about is not kept (services/devotional_privacy.py).
    messages = (
        [] if any(is_private_subject(s) for s in req.subjects)
        else drop_prayer_exchanges(req.messages)
    )
    if not messages:
        return {"saved": False, "reason": "private"}
    now = datetime.now(timezone.utc)
    data = {
        "student_name": student_name,
        "subjects": req.subjects,
        "duration_minutes": req.duration_minutes,
        # AIUC-1 A008 — this is a client-submitted, independently-stored
        # copy of the conversation (not derived from the already-redacted
        # /tutor/chat path), so it needs its own credential redaction
        # before it's encrypted and persisted.
        "messages": [
            {**m.model_dump(), "content": _redact_credentials(m.content)}
            for m in messages
        ],
        "saved_at": now.isoformat(),
    }
    db.add(SessionTranscript(
        student_name=student_name,
        session_date=now,
        subjects=",".join(req.subjects),
        duration_minutes=req.duration_minutes,
        transcript_enc=encrypt_json(
            data, _row_aad(student_name, now), await student_keys.get_or_create(db, student_name)
        ),
    ))
    await db.commit()
    await log_event(
        AuditEvent.SESSION_END,
        role=auth.get("role"),
        student_name=student_name,
        detail=f"transcript saved duration={req.duration_minutes}min msgs={len(messages)}",
        **audit_from_request(request),
    )
    return {"saved": True}


@router.get("/{student_name}")
async def list_transcripts(
    student_name: str,
    request: Request,
    limit: int = 10,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
):
    """List recent saved conversations for a student. Parent only."""
    result = await db.execute(
        select(SessionTranscript)
        .where(SessionTranscript.student_name == student_name)
        .order_by(SessionTranscript.session_date.desc())
        .limit(max(1, min(limit, 100)))
    )
    rows = result.scalars().all()
    transcripts = []
    for row in rows:
        try:
            data = decrypt_row(row, await student_keys.get_existing(db, row.student_name))
            transcripts.append({
                "id": row.id,
                "session_date": row.session_date.isoformat(),
                "subjects": row.subjects.split(","),
                "duration_minutes": row.duration_minutes,
                "message_count": len(data.get("messages", [])),
                "expires_on": _expires_on(row.session_date),
            })
        except Exception:
            transcripts.append({"id": row.id, "_corrupt": True})
    return {
        "transcripts": transcripts,
        "retention_days": RETENTION_DAYS,
        "saving_on": await saved_lesson_saving(db, student_name),
    }


@router.get("/{student_name}/{transcript_id}")
async def get_transcript(
    student_name: str,
    transcript_id: int,
    request: Request,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve a full decrypted transcript. Parent only."""
    result = await db.execute(
        select(SessionTranscript).where(
            SessionTranscript.id == transcript_id,
            SessionTranscript.student_name == student_name,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Transcript not found")
    data = decrypt_row(row, await student_keys.get_existing(db, student_name))
    return {**data, "id": row.id, "expires_on": _expires_on(row.session_date)}


@router.delete("/{student_name}/{transcript_id}")
async def delete_transcript(
    student_name: str,
    transcript_id: int,
    request: Request,
    auth: dict = Depends(require_elevated_parent),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete one saved conversation. Parent only, with a current
    elevation, like every other permanent deletion of a child's data."""
    result = await db.execute(
        delete(SessionTranscript).where(
            SessionTranscript.id == transcript_id,
            SessionTranscript.student_name == student_name,
        )
    )
    await db.commit()
    if not result.rowcount:
        raise HTTPException(status_code=404, detail="Transcript not found")
    await log_event(
        AuditEvent.TRANSCRIPT_DELETED,
        role=auth.get("role"),
        student_name=student_name,
        detail="deleted=1 scope=one",
        **audit_from_request(request),
    )
    return {"deleted": 1}


@router.delete("/{student_name}")
async def delete_all_transcripts(
    student_name: str,
    request: Request,
    auth: dict = Depends(require_elevated_parent),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete every saved conversation for one child. Parent
    only, with a current elevation. Leaves the setting itself unchanged."""
    result = await db.execute(
        delete(SessionTranscript).where(SessionTranscript.student_name == student_name)
    )
    await db.commit()
    count = result.rowcount or 0
    await log_event(
        AuditEvent.TRANSCRIPT_DELETED,
        role=auth.get("role"),
        student_name=student_name,
        detail=f"deleted={count} scope=all",
        **audit_from_request(request),
    )
    return {"deleted": count}
