import json
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse
from typing import List

from core import consent
from core.audit import AuditEvent, audit_from_request, log_event_nowait
from core.database import get_db
from core.deps import require_auth, require_parent, require_real_user, require_learner_access
from services.voice_auth import (
    delete_profile,
    enroll_student,
    list_profiles,
    parent_override,
    verify_student,
)
from services.transcription import transcribe_audio
from services.streaming_transcription import (
    discard_session,
    events as stream_events,
    finish_session,
    push_chunk,
    session_authz,
    start_session,
)
from services import file_safety, pilot_authz
from services import demo_usage

router = APIRouter(prefix="/voice", tags=["voice"])

_MAX_AUDIO_BYTES = 10 * 1024 * 1024


async def _validate_audio(data: bytes, filename: str, *, raw_samples: bool = False) -> None:
    """A voice recording is accepted by its bytes, never its name: it must be
    audio, and it is virus-scanned when the household runs a scanner
    (services/file_safety.py). `filename` is kept for the callers' sake and
    deliberately not consulted."""
    if len(data) > _MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio file too large (max 10 MB)")
    try:
        await file_safety.audio(data, raw_samples=raw_samples)
    except file_safety.FileRejected as exc:
        raise HTTPException(status_code=415, detail="Unsupported file type — only audio files are accepted") from exc
    except (file_safety.ScannerUnavailable, file_safety.UploadBusy) as exc:
        raise HTTPException(status_code=503, detail="The recording could not be checked just now; please try again.") from exc


# Biometric profiles in voice_profiles are keyed only by student_name, not
# immutable campus/learner IDs. No name-keyed biometric operation is safe
# after ANY institutional campus exists (including disabled campuses).
# This applies to parent override and profile management, not just inference.
async def _require_household_biometric_scope(
    db: AsyncSession = Depends(get_db),
) -> None:
    try:
        if await pilot_authz.campus_mode_active(db):
            raise pilot_authz.not_found()
    except HTTPException:
        raise
    except Exception as exc:
        # An unavailable campus lookup must never reopen name-keyed access.
        raise pilot_authz.not_found() from exc


# ── Enrollment (parent only) ─────────────────────────────────────────────────

@router.post("/enroll", dependencies=[Depends(_require_household_biometric_scope)])
async def enroll(
    request: Request,
    student_name: str = Form(..., min_length=1, max_length=50),
    samples: List[UploadFile] = File(...),
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_parent),
):
    """Enrol a student's voice. Embeddings stored encrypted — never returned."""
    # A voiceprint is biometric data about a child. No enrollment without a
    # recorded parental consent (COPPA 312.5; see core/consent.py). Checked
    # before any audio is read, so a refused request stores nothing.
    await consent.require_collection(db, student_name)
    if len(samples) < 2:
        raise HTTPException(status_code=400, detail="At least 2 audio samples required")
    if len(samples) > 5:
        raise HTTPException(status_code=400, detail="Maximum 5 samples per enrolment")

    ctx = audit_from_request(request)
    audio_bytes_list = []
    for sample in samples:
        data = await sample.read()
        await _validate_audio(data, sample.filename or "audio")
        audio_bytes_list.append(data)

    try:
        result = await enroll_student(student_name, audio_bytes_list, db)
        log_event_nowait(AuditEvent.VOICE_ENROLL, student_name=student_name, role="parent", **ctx)
        return {
            "success":      True,
            "student_name": result["student_name"],
            "samples_used": result["samples_used"],
            "method":       result["method"],
        }
    except ValueError as exc:
        log_event_nowait(AuditEvent.VOICE_ENROLL, student_name=student_name, success=False, detail=str(exc), **ctx)
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ── Verification (both roles) ────────────────────────────────────────────────

@router.post("/verify", dependencies=[Depends(_require_household_biometric_scope)])
async def verify(
    request: Request,
    student_name: str = Form(..., min_length=1, max_length=50),
    audio: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    auth: dict = Depends(require_real_user),
):
    """Verify only the token-bound learner voice; never return another child's score."""
    # A child token is scoped to one current device/learner binding. Check
    # before reading uploaded audio or looking up a biometric profile.
    await require_learner_access(auth, student_name, db)
    ctx = audit_from_request(request)
    data = await audio.read()
    await _validate_audio(data, audio.filename or "audio")

    result = await verify_student(student_name, data, db)

    event = AuditEvent.VOICE_VERIFY_PASS if result["verified"] else AuditEvent.VOICE_VERIFY_FAIL
    log_event_nowait(
        event,
        student_name=student_name,
        role=auth.get("role"),
        detail=f"level={result['level']} score={result.get('score')}",
        success=result["verified"],
        **ctx,
    )
    return {
        "verified": result["verified"],
        "score":    result.get("score"),
        "level":    result["level"],
        "message":  result["message"],
    }


# ── Parent override ───────────────────────────────────────────────────────────

@router.post("/override", dependencies=[Depends(_require_household_biometric_scope)])
async def override_verification(
    request: Request,
    student_name: str = Form(..., min_length=1, max_length=50),
    _: dict = Depends(require_parent),
):
    """Parent approves a medium-confidence session. Logged in audit trail."""
    ctx = audit_from_request(request)
    log_event_nowait(AuditEvent.VOICE_OVERRIDE, student_name=student_name, role="parent", **ctx)
    return parent_override(student_name)


# ── Profile management (parent only) ─────────────────────────────────────────

@router.get("/profiles", dependencies=[Depends(_require_household_biometric_scope)])
async def get_profiles(
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_parent),
):
    """List enrolled student names. No embeddings returned."""
    return {"enrolled_students": await list_profiles(db)}


@router.delete("/profiles/{student_name}", dependencies=[Depends(_require_household_biometric_scope)])
async def remove_profile(
    student_name: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_parent),
):
    if await delete_profile(student_name, db):
        log_event_nowait(
            AuditEvent.VOICE_ENROLL,
            student_name=student_name,
            role="parent",
            detail="profile deleted",
            **audit_from_request(request),
        )
        return {"deleted": student_name}
    raise HTTPException(status_code=404, detail="Profile not found")


# ── Whisper fallback STT ──────────────────────────────────────────────────────

@router.post("/transcribe")
async def transcribe(
    request: Request,
    audio: UploadFile = File(...),
    language: str = Form(default="en"),
    # require_auth (not require_real_user): demo sessions may use the STT
    # fallback too — browser speech recognition breaks under them exactly
    # like under a real session (a Chrome update once removed it outright),
    # and this endpoint is safe to expose at demo scope: stateless (the
    # result is returned inline, nothing stored), size-capped by
    # _validate_audio, rate-limited under the per-IP voice bucket, and
    # backed by the 'base' Whisper model in a worker thread.
    # (upgraded from 'tiny' for better accuracy on real utterances)
    auth: dict = Depends(require_auth),
):
    """
    Server-side Whisper transcription fallback.
    Result is returned inline — not stored anywhere on the server.
    """
    data = await audio.read()
    await _validate_audio(data, audio.filename or "audio")
    result = await transcribe_audio(data, language=language)
    return {"text": result.get("text", ""), "language": result.get("language", language)}


# ── Streaming (SSE) transcription ─────────────────────────────────────────────
#
# Primary voice-input path, replacing browser-native SpeechRecognition
# entirely (see services/streaming_transcription.py's module docstring for
# why, and docs/VOICE_SETUP.md). The client always captures raw mic audio
# locally and periodically POSTs the growing buffer to /chunk; each push is
# re-transcribed server-side and the result appears on the /events SSE
# stream. Four small endpoints rather than one bidirectional connection —
# a plain POST per chunk is broadly compatible (including iOS Safari, which
# has inconsistent support for streaming request bodies), and SSE is the
# proven pattern already used for /tutor/chat.

class StreamStartRequest(BaseModel):
    language: str = "en"
    # Educator sessions only, and required for them: which learner this
    # voice session is for. In campus mode that is the learner UUID (the
    # campus is resolved server-side from the grant; a campus sent here is
    # only compared). In single-household mode it is the roster name. Every
    # other role ignores these fields.
    learner_id: Optional[str] = Field(default=None, max_length=64)
    campus_id: Optional[str] = Field(default=None, max_length=64)
    student_name: Optional[str] = Field(default=None, max_length=100)


# Matches no session's owner. Used when an educator's token cannot be paired
# with the session it names, so the comparison in streaming_transcription
# fails exactly as it does for an unknown session.
_NO_OWNER = "\x00no-owner"
_UNKNOWN_SESSION = "Unknown or finished streaming session"


def _stream_owner(auth: dict) -> str:
    """The owner of a NON-educator session. session_id is already a random
    122-bit token (uuid4), but nothing else stops a second authenticated
    caller who learned another session's id. auth["code"] is unique per demo
    visitor; parent and child are single shared-credential roles in this
    app's single-tenant design (docs/SECURITY.md's scope statement), so role
    is the right granularity for them.

    Educators never come through here. A literal "educator" owner once
    shared every educator's session with every other educator; an educator
    session's owner is pilot_authz.PilotAuthzContext.owner_key() instead."""
    return auth.get("code") or auth.get("role", "")


def _educator_owner(session_id: str, auth: dict):
    """(owner, context) for an educator request against an existing session.

    The owner is recomputed from the TOKEN's principal and credential
    version plus the session's bound campus, learner, grant id and grant
    version, then compared in full by streaming_transcription. A different
    teacher, a stale token, or a session started by another role all yield an
    owner that matches nothing, which reads exactly like an unknown session."""
    ctx = session_authz(session_id)
    if (ctx is None or ctx.principal_id != auth.get("sub")
            or ctx.credential_version != auth.get("ev")):
        return _NO_OWNER, None
    return ctx.owner_key(), ctx


async def _resolve_voice_context(db, auth: dict, req: StreamStartRequest):
    """Server-side resolution of the learner an educator's session is for.
    Campus mode (any campus exists, or a learner UUID was sent): the uniform
    404 for every bad, foreign, revoked or missing id. Single-household mode:
    the roster name, denied instance-wide once any campus exists."""
    if req.learner_id is not None or await pilot_authz.campus_mode_active(db):
        return await pilot_authz.resolve_campus_learner(
            db, auth, req.learner_id, pilot_authz.ACTION_VOICE,
            claimed_campus_id=req.campus_id,
        )
    if req.student_name:
        return await pilot_authz.resolve_legacy_learner(
            db, auth, req.student_name, pilot_authz.ACTION_VOICE,
        )
    raise pilot_authz.not_found()


async def _revoke_if_stale(session_id: str, ctx, request: Request) -> bool:
    """Re-validate an educator session's grant. On failure: audit, discard
    the session (its worker is cancelled with it), and report True so the
    caller answers exactly as it would for an unknown session."""
    if await pilot_authz.revalidate(ctx):
        return False
    pilot_authz.audit_revoked(ctx, "voice.write", audit_from_request(request))
    discard_session(session_id)
    return True


@router.post("/stream/start", dependencies=[Depends(demo_usage.count_demo_feature("voice"))])
async def stream_start(
    req: StreamStartRequest,
    request: Request = None,
    auth: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    if auth.get("role") == "educator":
        ctx = await _resolve_voice_context(db, auth, req)
        return {"session_id": start_session(
            language=req.language, owner=ctx.owner_key(), authz=ctx,
        )}
    return {"session_id": start_session(language=req.language, owner=_stream_owner(auth))}


@router.post("/stream/{session_id}/chunk")
async def stream_chunk(
    session_id: str,
    request: Request = None,
    audio: UploadFile = File(...),
    auth: dict = Depends(require_auth),
):
    data = await audio.read()
    # The app streams raw sound samples here, with no file header.
    await _validate_audio(data, audio.filename or "audio", raw_samples=True)
    owner = _stream_owner(auth)
    if auth.get("role") == "educator":
        owner, ctx = _educator_owner(session_id, auth)
        if ctx is not None and await _revoke_if_stale(session_id, ctx, request):
            raise HTTPException(status_code=404, detail=_UNKNOWN_SESSION)
    if not push_chunk(session_id, data, owner=owner):
        raise HTTPException(status_code=404, detail=_UNKNOWN_SESSION)
    return {"accepted": True}


@router.post("/stream/{session_id}/finish")
async def stream_finish(
    session_id: str,
    request: Request = None,
    auth: dict = Depends(require_auth),
):
    owner = _stream_owner(auth)
    if auth.get("role") == "educator":
        owner, ctx = _educator_owner(session_id, auth)
        if ctx is not None and await _revoke_if_stale(session_id, ctx, request):
            raise HTTPException(status_code=404, detail="Unknown or already-finished streaming session")
    if not finish_session(session_id, owner=owner):
        raise HTTPException(status_code=404, detail="Unknown or already-finished streaming session")
    return {"accepted": True}


@router.get("/stream/{session_id}/events")
async def stream_events_endpoint(
    session_id: str,
    request: Request = None,
    auth: dict = Depends(require_auth),
):
    """
    Consumed via fetch() + a manual stream reader on the client (see
    services/api.ts's parseSSEStream), NOT the browser's native EventSource
    API — EventSource can't attach an Authorization header, and this
    endpoint needs one like every other authenticated route here.
    """
    owner, ctx = _stream_owner(auth), None
    if auth.get("role") == "educator":
        owner, ctx = _educator_owner(session_id, auth)

    async def event_generator():
        # The session reader distinguishes intentional recording silence from
        # stalled final processing. A generic 45s item timeout cuts off a valid
        # 120s hold when a metered backend deliberately produces no partials.
        items = stream_events(session_id, owner=owner)
        if ctx is None:
            async for item in items:
                yield json.dumps(item)
            return
        # An educator's stream re-validates the grant before every item and
        # while idle (services/pilot_authz.guarded_stream). On revocation the
        # inner stream is closed, which discards the session and cancels its
        # worker, so a reconnect or a later chunk finds nothing. The client
        # is told exactly what an unknown session tells it.
        try:
            async for item in pilot_authz.guarded_stream(
                items, ctx, stage="voice.events", request_ctx=audit_from_request(request),
            ):
                yield json.dumps(item)
        except pilot_authz.AuthzRevoked:
            discard_session(session_id)
            yield json.dumps({"type": "error", "message": "unknown or expired session"})

    # A shorter ping than sse-starlette's 15s default, for this endpoint
    # specifically. /tutor/chat and /sandbox/chat (the other EventSourceResponse
    # call sites in this app) stream near-continuous text chunks from the
    # model, so they rarely sit fully idle. This stream is different: a
    # session can go completely silent for the first CHUNK_UPLOAD_INTERVAL_MS
    # (4s) after opening — no chunk uploaded yet, nothing in session.queue,
    # not even a real partial — and a short hold can end before that first
    # tick ever fires at all. Reported live from the demo: a session opened,
    # then 404'd on its own first chunk/finish call ~4 seconds later, on the
    # SAME X-Bede-Instance the whole time. That identifier does not distinguish
    # multiple workers on one Render instance. Early events disconnects now
    # preserve the owner-bound session until completion or the idle TTL.
    # A likely cause: an intermediary between the browser and this instance
    # (Render's own edge, or something in between) treating a connection
    # with zero bytes flowing as idle-and-dead well before 15s. Pinging
    # every few seconds instead keeps real bytes moving through that gap —
    # cheap for a stream that's normally open a few seconds to at most a
    # couple minutes. See docs/VOICE_SETUP.md's cross-instance section.
    return EventSourceResponse(event_generator(), media_type="text/event-stream", ping=3)
