"""
Pod session management.

The parent saves each student's config before the day's sessions begin.
Students then load their config from the server after PIN login, keyed
by their name from the session URL. All configs are AES-256-GCM encrypted
at rest — no plaintext student data is written to the database.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import child_pin, consent, license_state, licensing
from core import tier_display
from core.audit import AuditEvent, audit_from_request, log_event
from core.config import settings
from core.database import StudentConfig, get_db
from core.deps import require_elevated_parent, require_parent, require_real_user, require_learner_access
from core import student_keys
from core.encryption import decrypt_json, encrypt_json, student_aad
from models.schemas import PodConfigsRequest, SessionConfig, Subject, VoiceNarrationPreferenceRequest
from services.student_deletion import delete_all_student_data

router = APIRouter(prefix="/pod", tags=["pod"])
def _config_aad(student_name: str) -> bytes:
    """Tier 3 (child session content) — docs/DATA_CLASSIFICATION.md."""
    return student_aad("student_configs", "config_enc", student_name)



@router.get("/roster-capacity")
async def get_roster_capacity(
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Parent-visible, entitlement-derived class/household roster capacity.

    This does not assign teaching permissions, merge different households,
    or create Locuto messaging groups. Those are independent boundaries.
    """
    from services.roster_capacity import snapshot
    return await snapshot(db)


@router.post("/configs", status_code=204)
async def save_pod_configs(
    req: PodConfigsRequest,
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
    request: Request = None,  # FastAPI injects it; direct callers may omit it
) -> None:
    """
    Parent saves all student configs for today's pod. Upserts per student
    name. Enforces the seat cap of the EFFECTIVE license (core/
    license_state.py — a key applied in-app via POST /admin/license wins
    over the env LICENSE_KEY, so an upgrade to more seats takes effect
    without a restart). No license at all — dev/self-managed mode — skips
    this, same "empty = disabled" pattern as DEMO_PIN; in production an
    unlicensed instance never reaches this handler (LicenseGateMiddleware
    blocks it), so this is a defense-in-depth check, not the primary gate.
    """
    # A wrong consent acknowledgement is refused before anything is saved.
    if req.consent_notice_hash is not None and req.consent_notice_hash != consent.notice_hash():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "notice_changed",
                "message": "The privacy notice has changed since it was shown. Show the current notice and try again.",
            },
        )

    # Required the moment this deployment OFFERS a non-English login choice
    # at all (settings.locale != "en"), not just for students a parent
    # expects to use it — the toggle lives on the login screen itself
    # (Login.tsx), per-login, so ANY student could land in a non-English
    # session on any given day once the option exists. See core/config.py's
    # comment on `locale` for the full "toggle availability, not active
    # language" reframing this check predates but still matches exactly.
    if settings.locale != "en":
        missing = [c.student_name for c in req.configs if c.sex is None]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Sex must be set for every student once {settings.locale!r} is offered as a login "
                    f"language on this deployment, so Bede can address them grammatically correctly: {', '.join(missing)}"
                ),
            )

    license_info = license_state.effective_info()
    if license_info is not None:
        result = await db.execute(select(StudentConfig.student_name))
        existing_names = {row[0] for row in result.all()}
        new_names = {config.student_name for config in req.configs}
        total_seats_used = len(existing_names | new_names)
        if not licensing.permits_learner_count(license_info, total_seats_used):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Your {tier_display.label_for(license_info.tier)} allows up to {license_info.seats} "
                    f"student{'s' if license_info.seats != 1 else ''} "
                    f"(this pod would have {total_seats_used}) — contact us to upgrade."
                ),
            )
    # Consent is a server-side precondition, not merely a Parent Setup UI tick.
    # Check every student before creating keys or writing configuration rows.
    # Without a notice hash, only current consent or a valid installer
    # acknowledgement can authorize the save; a new child cannot inherit
    # a sibling's consent.
    consent_result = None
    if req.consent_notice_hash is not None:
        # Refuse paused saves before refreshing any consent ledger entries.
        for config in req.configs:
            if await consent.is_paused(db, config.student_name):
                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail={"error": "collection_paused",
                            "message": "A parent has paused collection for this student."},
                )
        try:
            consent_result = await consent.ensure_consent(
                db,
                [c.student_name for c in req.configs],
                parent_label=req.parent_label,
                presented_notice_hash=req.consent_notice_hash,
            )
        except consent.ConsentError as exc:
            raise HTTPException(
                status_code=exc.http_status,
                detail={"error": exc.code, "message": exc.message},
            ) from exc

    for config in req.configs:
        await consent.require_collection(db, config.student_name)

    for config in req.configs:
        # Art & Music (picture study, composer study and Shakespeare
        # recitation) is part of every saved daily plan (owner ruling
        # 2026-11-29: the arts are mandatory). Added here, where the parent's
        # plan is saved, rather than in SessionConfig, so a lesson built from
        # the plan (a focused one-subject lesson, say) is not changed.
        if Subject.art_music not in config.subjects:
            config.subjects = [*config.subjects, Subject.art_music]
        _key = await student_keys.get_or_create(db, config.student_name)
        enc = encrypt_json(config.model_dump(), _config_aad(config.student_name), _key)
        result = await db.execute(
            select(StudentConfig).where(StudentConfig.student_name == config.student_name)
        )
        row = result.scalar_one_or_none()
        if row is None:
            db.add(StudentConfig(student_name=config.student_name, config_enc=enc))
        else:
            row.config_enc = enc
    await db.commit()

    if consent_result is not None:
        from routers.consent import audit_consent_result

        await audit_consent_result(request, consent_result)


@router.get("/configs", response_model=list[SessionConfig])
async def list_pod_configs(
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> list[SessionConfig]:
    """Parent retrieves all stored student configs for the dashboard."""
    result = await db.execute(select(StudentConfig))
    rows = result.scalars().all()
    return [
        SessionConfig(**decrypt_json(
            row.config_enc,
            _config_aad(row.student_name),
            await student_keys.get_existing(db, row.student_name),
        ))
        for row in rows
    ]


@router.get("/configs/{student_name}", response_model=SessionConfig)
async def get_student_config(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> SessionConfig:
    """Fetch only the server-authorized learner configuration."""
    await require_learner_access(auth, student_name, db)
    result = await db.execute(
        select(StudentConfig).where(StudentConfig.student_name == student_name)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No configuration found for '{student_name}' — ask a parent to set up today's pod.",
        )
    return SessionConfig(**decrypt_json(
        row.config_enc, _config_aad(student_name), await student_keys.get_existing(db, student_name)
    ))


@router.patch("/configs/{student_name}/voice-narration", status_code=204)
async def update_voice_narration_preference(
    student_name: str,
    req: VoiceNarrationPreferenceRequest,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """
    Persists just the child's own mute/unmute choice for Bede's spoken
    narration, so it's remembered next session. Deliberately require_real_user
    (not require_parent) — the child is who actually taps this toggle during
    their own session — but only this one field is ever touched: every other
    stored config value is decrypted and re-saved unchanged, so a child token
    can never use this to rewrite subjects, lesson focus, or any other setting
    that should stay parent-controlled.
    """
    await require_learner_access(auth, student_name, db)
    result = await db.execute(
        select(StudentConfig).where(StudentConfig.student_name == student_name)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No configuration found for '{student_name}'",
        )
    _key = await student_keys.get_existing(db, student_name)
    config = decrypt_json(row.config_enc, _config_aad(student_name), _key)
    config["voice_narration_enabled"] = req.voice_narration_enabled
    row.config_enc = encrypt_json(
        config, _config_aad(student_name), _key or await student_keys.get_or_create(db, student_name)
    )
    await db.commit()


@router.delete("/configs/{student_name}", status_code=204)
async def delete_student_config(
    student_name: str,
    request: Request,
    _: dict = Depends(require_elevated_parent),
    db: AsyncSession = Depends(get_db),
) -> None:
    """
    Parent permanently deletes a student and ALL of their data — not just
    removal from today's pod. Before this, this route only deleted the
    StudentConfig row; every other per-student table (narration history,
    learner profile, mastery tracking, session transcripts, usage events,
    voice enrollment) silently persisted forever with no way for a parent
    to actually remove it. See services/student_deletion.py for the full
    list and reasoning. Idempotent — deleting a student with no data
    (or already deleted) still returns 204, since the end state is
    identical either way.
    """
    counts = await delete_all_student_data(db, student_name)
    await log_event(
        AuditEvent.STUDENT_DATA_DELETED,
        role="parent",
        student_name=student_name,
        detail=f"rows_deleted={sum(counts.values())}",
        **audit_from_request(request),
    )


# ── Per-child PINs (core/child_pin.py) ──────────────────────────────────────
# Status is ordinary parent reading. Setting, changing and clearing change an
# authentication factor, so they need a current elevation (P8) — the same
# line routers/mfa.py draws for the parent's own recovery PIN.

class ChildPinRequest(BaseModel):
    pin: str = Field(min_length=1, max_length=32)


@router.get("/child-pins")
async def get_child_pins(
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Which learners have their own PIN, and whether one is locked. Never
    the PIN or anything derived from it."""
    return {"children": await child_pin.status(db)}


@router.put("/child-pins/{student_name}", status_code=204)
async def set_child_pin(
    student_name: str,
    req: ChildPinRequest,
    request: Request,
    _: dict = Depends(require_elevated_parent),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Set or change a learner's own PIN. Ends that child's existing
    sessions (old-PIN tokens and shared-PIN tablet tokens) and clears any
    lockout. The PIN is never returned or logged."""
    if await db.get(StudentConfig, student_name) is None:
        raise HTTPException(status_code=404, detail="Student not found")
    try:
        await child_pin.validate_new_pin(db, student_name, req.pin)
    except child_pin.ChildPinRejected as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await child_pin.set_pin(db, student_name, req.pin)
    await log_event(
        AuditEvent.CHILD_PIN_SET, role="parent", success=True, student_name=student_name,
        detail="child pin set", **audit_from_request(request),
    )


@router.delete("/child-pins/{student_name}", status_code=204)
async def clear_child_pin(
    student_name: str,
    request: Request,
    _: dict = Depends(require_elevated_parent),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a learner's own PIN; they go back to the shared family PIN.
    Ends every session the old PIN issued."""
    if not await child_pin.clear_pin(db, student_name):
        raise HTTPException(status_code=404, detail="No PIN set for this student")
    await log_event(
        AuditEvent.CHILD_PIN_CLEARED, role="parent", success=True, student_name=student_name,
        detail="child pin cleared", **audit_from_request(request),
    )
