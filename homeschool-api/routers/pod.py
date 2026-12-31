"""
Pod session management.

The parent saves each student's config before the day's sessions begin.
Students then load their config from the server after PIN login, keyed
by their name from the session URL. All configs are AES-256-GCM encrypted
at rest — no plaintext student data is written to the database.

The change check. Parent Setup sends the whole household on every save, from
that tab's own copy. Without a check, a second tab or device with Setup open
silently wrote its older copy over every child the first one had just
changed. Each stored plan therefore has a `config_version`: the first 32 hex
characters of the SHA-256 of its stored ciphertext. AES-GCM uses a fresh
nonce on every encryption, so EVERY write of a StudentConfig row changes it,
whichever route made the write (this file's save and voice-narration toggle,
services/educator_access.py's roster insert, a deletion that removes the
row), with no counter for any writer to remember to bump and no schema
change (the startup migrator creates tables and never alters them). The save
compares, refuses the whole save on any mismatch, and writes each row with a
guarded UPDATE whose WHERE names the exact ciphertext it compared against, so
a write that lands between the check and the update is caught too.
"""

import hashlib
import ipaddress
import logging
from datetime import date, timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core import child_pin, consent, license_state, licensing
from core import tier_display
from core.audit import AuditEvent, audit_from_request, log_event
from core.config import settings
from core.database import StudentConfig, get_db
from core.deps import require_elevated_parent, require_parent, require_real_user, require_learner_access
from core import student_keys
from core.encryption import decrypt_json, encrypt_json, student_aad
from models.schemas import (
    PodConfigsRequest,
    SessionConfig,
    StoredSessionConfig,
    Subject,
    TODAY_MAX_TOTAL_MINUTES,
    TodayPlan,
    TodayPlanRequest,
    VoiceNarrationPreferenceRequest,
)
from services.student_deletion import delete_all_student_data

log = logging.getLogger(__name__)

router = APIRouter(prefix="/pod", tags=["pod"])

CONFIG_CHANGED_ELSEWHERE = "config_changed_elsewhere"


def config_version(config_enc: bytes) -> str:
    """The change-check token for one stored plan (see the module docstring)."""
    return hashlib.sha256(config_enc).hexdigest()[:32]


def changed_students(
    names: list[str], sent: dict[str, str], stored: dict[str, bytes],
) -> list[str]:
    """Which of `names` changed since the client read them.

    A stored student whose token is missing or different has changed (a
    missing token means this tab never saw it: another tab created it). A
    student this tab had a token for that is no longer stored was deleted
    elsewhere, and saving would bring it back. A new student is neither."""
    out = []
    for name in names:
        token = sent.get(name)
        current = stored.get(name)
        if current is None:
            if token is not None:
                out.append(name)
        elif token is None or token != config_version(current):
            out.append(name)
    return sorted(set(out))


def _changed_elsewhere(students: list[str]) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "error": CONFIG_CHANGED_ELSEWHERE,
            "message": (
                "The plan was changed somewhere else since this page loaded. "
                "Reload to see the latest before saving."
            ),
            "students": students,
        },
    )
def _config_aad(student_name: str) -> bytes:
    """Tier 3 (child session content) — docs/DATA_CLASSIFICATION.md."""
    return student_aad("student_configs", "config_enc", student_name)



def tablet_origin() -> str | None:
    """Bede's address for other devices in the home, as setup recorded it in
    CORS_ORIGINS, or None. Never localhost, which only this computer opens."""
    for origin in settings.cors_origins_list:
        parts = urlsplit(origin)
        host = parts.hostname or ""
        if parts.scheme != "https" or host == "localhost" or host.endswith(".localhost"):
            continue
        try:
            if ipaddress.ip_address(host).is_loopback:
                continue
        except ValueError:
            pass  # a name, not an address
        if host:
            return f"https://{parts.netloc}"
    return None


@router.get("/tablet-address")
async def get_tablet_address(_: dict = Depends(require_parent)) -> dict:
    """What a child's tablet should open. A parent sitting at the Bede
    computer is on localhost, so the page cannot work this out itself."""
    return {"origin": tablet_origin()}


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


def _stored_today(config_enc: bytes | None, student_name: str, key: bytes) -> TodayPlan | None:
    """The today plan in a stored row, for a Setup save to put back. Dropped
    once it is older than yesterday; an unreadable row has none."""
    if config_enc is None:
        return None
    try:
        stored = SessionConfig(**decrypt_json(config_enc, _config_aad(student_name), key)).today
    except Exception as exc:
        log.warning("stored plan unreadable during save: %s", type(exc).__name__)
        return None
    if stored is None or date.fromisoformat(stored.date) < date.today() - timedelta(days=1):
        return None
    return stored


@router.post("/configs", status_code=200)
async def save_pod_configs(
    req: PodConfigsRequest,
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
    request: Request = None,  # FastAPI injects it; direct callers may omit it
) -> Response:
    """
    Parent saves all student configs for today's pod. Upserts per student
    name. Enforces the seat cap of the EFFECTIVE license (core/
    license_state.py — a key applied in-app via POST /admin/license wins
    over the env LICENSE_KEY, so an upgrade to more seats takes effect
    without a restart). No license at all — dev/self-managed mode — skips
    this, same "empty = disabled" pattern as DEMO_PIN; in production an
    unlicensed instance never reaches this handler (LicenseGateMiddleware
    blocks it), so this is a defense-in-depth check, not the primary gate.

    With `config_versions` (the current app always sends it), the change
    check in the module docstring applies: any mismatch refuses the WHOLE
    save with 409 config_changed_elsewhere naming the students, nothing is
    written, and a success returns 200 with each saved student's new
    `config_version`. Without it (an older client, a script) the save works
    exactly as it did before the check existed and returns 204: refusing
    would leave a tab opened before an update unable to save at all, and the
    tab reloads onto the current app on its next load anyway.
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
    names = [c.student_name for c in req.configs]
    versions = req.config_versions
    stored: dict[str, bytes] = {}
    if versions is None:
        log.warning("pod configs saved without config_versions (older client): no change check")
    else:
        rows = await db.execute(
            select(StudentConfig.student_name, StudentConfig.config_enc)
            .where(StudentConfig.student_name.in_(names))
        )
        stored = {name: enc for name, enc in rows.all()}
        changed = changed_students(names, versions, stored)
        if changed:
            raise _changed_elsewhere(changed)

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

    # Keys first: student_keys.get_or_create commits when it creates one, and
    # a commit in the middle of the writes below would make a refused save
    # half-written.
    keys = {name: await student_keys.get_or_create(db, name) for name in names}
    new_versions: dict[str, str] = {}
    for config in req.configs:
        # Art & Music (picture study, composer study and Shakespeare
        # recitation) is part of every saved daily plan (owner ruling
        # 2026-11-29: the arts are mandatory). Added here, where the parent's
        # plan is saved, rather than in SessionConfig, so a lesson built from
        # the plan (a focused one-subject lesson, say) is not changed.
        if Subject.art_music not in config.subjects:
            config.subjects = [*config.subjects, Subject.art_music]
        name = config.student_name
        # Setup never writes today's plan: put back the stored one.
        if versions is not None:
            current = stored.get(name)
        else:
            current = (await db.execute(
                select(StudentConfig.config_enc).where(StudentConfig.student_name == name)
            )).scalar_one_or_none()
        config.today = _stored_today(current, name, keys[name])
        enc = encrypt_json(config.model_dump(), _config_aad(name), keys[name])
        if versions is not None:
            if name in stored:
                # Guarded: only over the exact ciphertext the check compared.
                # A write that landed since leaves zero rows matched.
                result = await db.execute(
                    update(StudentConfig)
                    .where(StudentConfig.student_name == name, StudentConfig.config_enc == stored[name])
                    .values(config_enc=enc)
                    .execution_options(synchronize_session=False)
                )
                if result.rowcount != 1:
                    await db.rollback()
                    raise _changed_elsewhere([name])
            else:
                db.add(StudentConfig(student_name=name, config_enc=enc))
        else:
            result = await db.execute(
                select(StudentConfig).where(StudentConfig.student_name == name)
            )
            row = result.scalar_one_or_none()
            if row is None:
                db.add(StudentConfig(student_name=name, config_enc=enc))
            else:
                row.config_enc = enc
        new_versions[name] = config_version(enc)
    try:
        await db.commit()
    except IntegrityError:
        # A new student another tab created between the check and this
        # insert: the primary key refuses the second row.
        await db.rollback()
        raise _changed_elsewhere(sorted(n for n in names if n not in stored)) from None

    if consent_result is not None:
        from routers.consent import audit_consent_result

        await audit_consent_result(request, consent_result)

    if versions is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return JSONResponse({"config_versions": new_versions})


@router.get("/configs", response_model=list[StoredSessionConfig])
async def list_pod_configs(
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> list[StoredSessionConfig]:
    """Parent retrieves all stored student configs for the dashboard, each
    with the `config_version` a later save sends back for the change check."""
    result = await db.execute(select(StudentConfig))
    rows = result.scalars().all()
    return [
        StoredSessionConfig(
            **decrypt_json(
                row.config_enc,
                _config_aad(row.student_name),
                await student_keys.get_existing(db, row.student_name),
            ),
            config_version=config_version(row.config_enc),
        )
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
    await _require_saved_plan(db, student_name)
    key = await student_keys.get_or_create(db, student_name)

    def mute(config: dict) -> None:
        config["voice_narration_enabled"] = req.voice_narration_enabled

    # A second miss is left alone: the tablet treats this save as best-effort.
    await _rewrite_plan(db, student_name, key, mute)


async def _require_saved_plan(db: AsyncSession, student_name: str) -> None:
    found = await db.execute(
        select(StudentConfig.student_name).where(StudentConfig.student_name == student_name)
    )
    if found.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No configuration found for '{student_name}'",
        )


async def _rewrite_plan(db: AsyncSession, student_name: str, key: bytes, change) -> str | None:
    """Change one stored plan without writing over another save: the write
    only lands over the bytes that were read, and is retried once. Returns the
    new config_version, or None when both attempts lost. `key` is fetched by
    the caller first, since creating one commits."""
    for _attempt in range(2):
        read = (await db.execute(
            select(StudentConfig.config_enc).where(StudentConfig.student_name == student_name)
        )).scalar_one_or_none()
        if read is None:
            return None
        config = decrypt_json(read, _config_aad(student_name), key)
        change(config)
        enc = encrypt_json(config, _config_aad(student_name), key)
        result = await db.execute(
            update(StudentConfig)
            .where(StudentConfig.student_name == student_name, StudentConfig.config_enc == read)
            .values(config_enc=enc)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            await db.commit()
            return config_version(enc)
        await db.rollback()
    return None


@router.put("/today/{student_name}")
async def save_today_plan(
    student_name: str,
    req: TodayPlanRequest,
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """A parent sets one day's plan. Only `today` changes in the saved plan.
    It is cleaned against that plan (stage, course subjects); the one refusal
    is a day longer than TODAY_MAX_TOTAL_MINUTES."""
    await _require_saved_plan(db, student_name)
    await consent.require_collection(db, student_name)
    key = await student_keys.get_or_create(db, student_name)
    saved: dict = {}

    def set_today(config: dict) -> None:
        plan = SessionConfig(**{**config, "today": {
            "date": req.date.isoformat(), "items": req.items, "child_note": req.child_note,
        }}).today
        total = sum(item.minutes for item in plan.items)
        if total > TODAY_MAX_TOTAL_MINUTES:
            raise HTTPException(status_code=422, detail={
                "error": "today_too_long", "minutes": total, "max": TODAY_MAX_TOTAL_MINUTES,
            })
        config["today"] = saved["today"] = plan.model_dump(mode="json")

    version = await _rewrite_plan(db, student_name, key, set_today)
    if version is None:
        raise _changed_elsewhere([student_name])
    return {"today": saved["today"], "config_version": version}


@router.delete("/today/{student_name}")
async def clear_today_plan(
    student_name: str,
    _: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Back to the usual plan. Removes data, so it needs no consent."""
    await _require_saved_plan(db, student_name)
    key = (await student_keys.get_existing(db, student_name)
           or await student_keys.get_or_create(db, student_name))

    def clear(config: dict) -> None:
        config["today"] = None

    version = await _rewrite_plan(db, student_name, key, clear)
    if version is None:
        raise _changed_elsewhere([student_name])
    return {"config_version": version}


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
