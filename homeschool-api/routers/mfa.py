"""
Parent MFA: FIDO2 security keys (YubiKey, etc.) and TOTP authenticator apps.

Two distinct sets of endpoints, gated by two different dependencies:
  - Enrollment (register a key, enable TOTP, remove either) requires a FULL
    "parent" session (require_parent) — you must already be logged in to
    change your own second factors.
  - Completing login (using a key/code to finish a password login that
    returned mfa_required=True) requires the transient "parent_pending" role
    (require_mfa_pending) — see core/deps.py and routers/auth.py.

Production (non-demo) feature only — the demo role never reaches parent
auth at all, so nothing here is reachable from the public demo build.
"""

import json
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import AuditEvent, audit_from_request, log_event
from core.config import MIN_PASSWORD_LENGTH, settings
from core.database import get_db
from core import device_registry, open_sessions
from fastapi.security import HTTPAuthorizationCredentials
from core.deps import (
    _authorize,
    _bearer,
    _validate_token,
    require_elevated_parent,
    require_mfa_pending,
    require_parent,
    require_sign_in_open,
)
from core.middleware import compute_fingerprint
from core.parent_credential import set_parent_password_override, verify_parent_password
from models.schemas import (
    ChangePasswordRequest,
    RecoveryPinEnrollRequest,
    TokenResponse,
    TotpConfirmRequest,
    TotpVerifyRequest,
    WebAuthnAuthVerifyRequest,
    WebAuthnRegisterVerifyRequest,
)
from services import mfa_service, parent_recovery

router = APIRouter(prefix="/mfa", tags=["mfa"])


@router.get("/status")
async def status_(db: AsyncSession = Depends(get_db), _: dict = Depends(require_parent)):
    """What's enrolled right now — no secrets, just what a settings screen needs."""
    keys = await mfa_service.list_security_keys(db)
    totp = await mfa_service.get_totp_config(db)
    return {
        "webauthn_available": mfa_service.webauthn_enabled(),
        "security_keys": keys,
        "totp_enabled": bool(totp and totp.confirmed),
        # "pin" | "code" | null — which shape of the "something you know"
        # recovery factor is enrolled, if either (mutually exclusive, see
        # services/parent_recovery.py).
        "recovery_secret": await parent_recovery.recovery_secret_kind(db),
    }


# ── Enrollment ───────────────────────────────────────────────────────────────

async def require_enrollment_or_elevated_parent(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Who may enroll a second factor (COPPA readiness C-22).

    Either a full elevated parent session (the ordinary case, unchanged), or
    the enrollment-only token that routers/auth.py issues when a hosted
    deployment refuses a password-only sign-in. That token exists for one
    reason: so a parent with no second factor can enroll one. It is honoured
    only while no factor is enrolled, and it grants nothing beyond these
    enrollment routes: it is refused by require_parent and require_auth
    (policy: parent_pending is `mfa.complete` only), and this function does
    not accept it for any other route.
    """
    payload = await _validate_token(request, credentials, db)
    if payload.get("role") == "parent_pending" and payload.get("enroll") is True:
        if await mfa_service.enrolled_methods(db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="A second factor is already set up. Sign in with it to continue.",
            )
        return await _authorize(request, payload, "mfa.complete")
    return await require_elevated_parent(request, credentials, db)



@router.post("/webauthn/register/options")
async def webauthn_register_options(db: AsyncSession = Depends(get_db), _: dict = Depends(require_enrollment_or_elevated_parent)):
    try:
        return json.loads(await mfa_service.build_registration_options(db))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/webauthn/register/verify")
async def webauthn_register_verify(
    req: WebAuthnRegisterVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_enrollment_or_elevated_parent),
):
    try:
        await mfa_service.verify_and_store_registration(db, json.dumps(req.credential), req.nickname)
    except Exception as e:
        await log_event(AuditEvent.AUTH_FAILURE, role="parent", success=False, detail=f"webauthn register failed: {e}", **audit_from_request(request))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Could not verify that security key — please try again") from e
    await log_event(AuditEvent.AUTH_SUCCESS, role="parent", success=True, detail="webauthn key enrolled", **audit_from_request(request))
    return {"success": True}


@router.delete("/webauthn/{key_id}")
async def webauthn_delete(key_id: int, db: AsyncSession = Depends(get_db), _: dict = Depends(require_elevated_parent)):
    if not await mfa_service.delete_security_key(db, key_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Security key not found")
    return {"success": True}


@router.post("/totp/enroll")
async def totp_enroll(db: AsyncSession = Depends(get_db), _: dict = Depends(require_enrollment_or_elevated_parent)):
    """Generates a new secret — the plaintext secret and otpauth:// URI are
    only ever returned from this one call; only the encrypted form is stored."""
    secret, uri = await mfa_service.enroll_totp(db)
    return {"secret": secret, "otpauth_uri": uri}


@router.post("/totp/confirm")
async def totp_confirm(
    req: TotpConfirmRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_enrollment_or_elevated_parent),
):
    if not await mfa_service.confirm_totp(db, req.code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect code — check your authenticator app and try again")
    await log_event(AuditEvent.AUTH_SUCCESS, role="parent", success=True, detail="totp enrolled", **audit_from_request(request))
    return {"success": True}


@router.delete("/totp")
async def totp_disable(db: AsyncSession = Depends(get_db), _: dict = Depends(require_elevated_parent)):
    await mfa_service.disable_totp(db)
    return {"success": True}


# ── Recovery PIN and recovery code (services/parent_recovery.py) ────────────
# The "something you know" leg of the ≥2-of-{recovery secret, totp,
# webauthn} account-recovery scheme (routers/recovery.py) — enrolled here,
# used there. Mutually exclusive: enrolling one clears the other (see
# services/parent_recovery.py's own docstring).

@router.post("/recovery-pin/enroll")
async def recovery_pin_enroll(
    req: RecoveryPinEnrollRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_elevated_parent),
):
    """The favored option — a parent-CHOSEN, memorable PIN, same strength
    floor as CHILD_PIN. Clears any enrolled recovery code."""
    try:
        await parent_recovery.enroll_recovery_pin(db, req.pin)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    await log_event(
        AuditEvent.AUTH_SUCCESS, role="parent", success=True,
        detail="recovery pin enrolled", **audit_from_request(request),
    )
    return {"success": True}


@router.delete("/recovery-pin")
async def recovery_pin_disable(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_elevated_parent),
):
    await parent_recovery.revoke_recovery_pin(db)
    await log_event(
        AuditEvent.AUTH_SUCCESS, role="parent", success=True,
        detail="recovery pin revoked", **audit_from_request(request),
    )
    return {"success": True}


@router.post("/recovery-code/enroll")
async def recovery_code_enroll(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_elevated_parent),
):
    """The alternative to a recovery PIN — a longer, machine-generated
    code for a parent who'd rather have a stronger secret than a
    memorable one. The plaintext is returned exactly once, at this call —
    same "shown once" contract as TOTP's own secret (see totp_enroll
    above). Clears any enrolled recovery PIN."""
    code = await parent_recovery.enroll_recovery_code(db)
    await log_event(
        AuditEvent.AUTH_SUCCESS, role="parent", success=True,
        detail="recovery code enrolled", **audit_from_request(request),
    )
    return {"recovery_code": code}


@router.delete("/recovery-code")
async def recovery_code_disable(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_elevated_parent),
):
    await parent_recovery.revoke_recovery_code(db)
    await log_event(
        AuditEvent.AUTH_SUCCESS, role="parent", success=True,
        detail="recovery code revoked", **audit_from_request(request),
    )
    return {"success": True}


# ── Change password (requires a full parent session) ────────────────────────
# The non-emergency counterpart to routers/recovery.py's "I'm locked out"
# flow — a parent who's already logged in changing their password on
# purpose. Both paths funnel through the same
# core.parent_credential.set_parent_password_override, so both get the
# same length floor and the same credentials_version bump that ends every
# other outstanding session.

@router.post("/change-password")
async def change_password(
    req: ChangePasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(require_parent),
):
    ctx = audit_from_request(request)
    if not await verify_parent_password(db, req.current_password):
        await log_event(AuditEvent.AUTH_FAILURE, role="parent", success=False, detail="change-password: wrong current password", **ctx)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
    if len(req.new_password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"New password must be at least {MIN_PASSWORD_LENGTH} characters",
        )
    await set_parent_password_override(db, req.new_password)
    await log_event(AuditEvent.AUTH_SUCCESS, role="parent", success=True, detail="password changed", **ctx)
    return {"success": True}


# ── Completing a pending login (requires "parent_pending", not full parent) ─

async def _issue_parent_token(
    db: AsyncSession, request: Request, locale: str = "en", cv: int | None = None, device_id: str | None = None,
    *, auth_method: str = "totp",
) -> str:
    """locale/cv/device_id all come from the pending token's own claims
    (see routers/auth.py's login()) — the parent picked their language,
    already matched the current password, and this device was already
    identified at the password step; completing MFA a moment later
    shouldn't silently reset any of them.

    touch()'s the device registry here (P9, core/device_registry.py) rather
    than in auth.py's login() — this is the point a REAL, usable parent
    token is actually issued for the MFA-required path, matching the
    equivalent point in login() for the no-MFA-enrolled path."""
    ctx = audit_from_request(request)
    fp = compute_fingerprint(ctx["ip"], ctx["user_agent"])
    payload = {"sub": "parent", "role": "parent", "locale": locale, "auth_method": auth_method}
    if cv is not None:
        payload["cv"] = cv
    if device_id:
        payload["device_id"] = device_id
        await device_registry.touch(db, device_id, "parent", ctx["user_agent"])
    return await open_sessions.issue(
        db, payload,
        fingerprint=fp,
        expires_delta=timedelta(minutes=settings.access_token_expire_minutes),
        user_agent=ctx["user_agent"],
    )


@router.post("/webauthn/authenticate/options")
async def webauthn_authenticate_options(db: AsyncSession = Depends(get_db), _: dict = Depends(require_mfa_pending)):
    options = await mfa_service.build_authentication_options(db)
    if not options:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No security key is enrolled")
    return json.loads(options)


@router.post("/webauthn/authenticate/verify", response_model=TokenResponse,
             dependencies=[Depends(require_sign_in_open)])
async def webauthn_authenticate_verify(
    req: WebAuthnAuthVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    pending: dict = Depends(require_mfa_pending),
):
    ctx = audit_from_request(request)
    if not await mfa_service.verify_authentication(db, json.dumps(req.credential)):
        await log_event(AuditEvent.AUTH_FAILURE, role="parent", success=False, detail="webauthn login verify failed", **ctx)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Security key verification failed")
    await log_event(AuditEvent.AUTH_SUCCESS, role="parent", success=True, detail="webauthn login", **ctx)
    token = await _issue_parent_token(db, request, pending.get("locale", "en"), pending.get("cv"), pending.get("device_id"), auth_method="webauthn_uv")
    return TokenResponse(access_token=token, role="parent")


@router.post("/totp/authenticate/verify", response_model=TokenResponse,
             dependencies=[Depends(require_sign_in_open)])
async def totp_authenticate_verify(
    req: TotpVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    pending: dict = Depends(require_mfa_pending),
):
    ctx = audit_from_request(request)
    if not await mfa_service.verify_totp_login(db, req.code):
        await log_event(AuditEvent.AUTH_FAILURE, role="parent", success=False, detail="totp login verify failed", **ctx)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect or reused code")
    await log_event(AuditEvent.AUTH_SUCCESS, role="parent", success=True, detail="totp login", **ctx)
    token = await _issue_parent_token(db, request, pending.get("locale", "en"), pending.get("cv"), pending.get("device_id"))
    return TokenResponse(access_token=token, role="parent")
