"""
Centralised FastAPI dependencies for authentication and authorisation.

This module is the POLICY ENFORCEMENT layer. It authenticates the caller,
builds a Subject, asks core/policy.py for a decision, and either allows the
request or raises. It deliberately contains no authorization *logic* of its
own — the "may they" question lives in core/policy.py, where it's a pure
function over a readable table (P7 in docs/ARCHITECTURE_PRINCIPLES.md).

Every protected endpoint uses one of the guards below. Each validates:
  1. JWT signature + expiry
  2. Device fingerprint match (IP + User-Agent bound at token issuance)
  3. credentials_version, for parent/parent_pending tokens
  4. Device revocation, for parent/child tokens carrying a device_id claim
     (core/device_registry.py, P9)
  5. The policy decision for the action being guarded
  6. Session liveness, where the session is server-tracked (demo codes)
  7. The sign-in itself has not ended (core/open_sessions.py)
  8. A current privileged-access elevation, for the management-plane
     actions core/policy.py marks as requiring one (P8)

Failures are always logged to the audit log before raising HTTPException.

The original five guards keep the exact signatures, status codes, and
user-visible messages they had before the policy layer existed. That equivalence is
load-bearing and covered by tests/test_deps_policy_equivalence.py: this
refactor claims to change where the decision is made, not what gets decided.
"""

from contextlib import contextmanager

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from core import device_registry, elevation, open_sessions, signin_gate
from core.audit import AuditEvent, audit_from_request, log_event
from core.config import settings
from core.database import get_db, release_idle_connection
from core.demo_code_session import code_exists as demo_code_exists
from core.middleware import compute_fingerprint
from core.parent_credential import current_credentials_version
from core.policy import Subject, decide
from core.security import decode_token, validate_fingerprint

_bearer = HTTPBearer()
# Optional form, for a gate that must not demand a token unless it refuses.
_optional_bearer = HTTPBearer(auto_error=False)


@contextmanager
def _database_answers():
    """A database that cannot answer refuses access as "try again", never as
    a sign-out: the app keeps the sign-in and the person loses nothing."""
    try:
        yield
    except (SQLAlchemyError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Bede can't check your sign-in right now. Please try again in a moment.",
        ) from exc


async def require_live_hosted_child_pairing(
    request: Request, payload: dict, db: AsyncSession | None = None,
) -> None:
    """Enforce hosted child-device approval on *every* token use, not only login.

    A parent revoking a ChildDevicePairing must invalidate already-issued
    child JWTs immediately. This is a device authorization check, not a
    learner/roster grant; the separate learner-scope issue #761 remains open.
    Self-hosted family sessions and all non-child roles are unchanged.
    """
    if not settings.hosted_profile or payload.get("role") != "child":
        return

    from core.database import AsyncSessionLocal, ChildDevicePairing

    device_id = payload.get("device_id")
    pairing = None
    if device_id:
        with _database_answers():
            if db is None:
                async with AsyncSessionLocal() as session:
                    pairing = await session.get(ChildDevicePairing, device_id)
            else:
                pairing = await db.get(ChildDevicePairing, device_id)

    if pairing is None or pairing.state != "paired":
        await log_event(
            AuditEvent.DEVICE_LOGIN_BLOCKED,
            role="child",
            success=False,
            detail="hosted child pairing missing, pending, or revoked",
            **audit_from_request(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This child's device access is not approved — please ask a parent",
        )


async def _validate_token(
    request: Request, credentials: HTTPAuthorizationCredentials, db: AsyncSession | None = None,
) -> dict:
    """Shared JWT signature/expiry + device fingerprint validation.

    Authentication only — this establishes that the token is genuine and
    was issued to this device. It says nothing about what the bearer may do;
    that's _authorize()'s job.

    ``db`` is the request's own session when the guard has one (see
    require_auth). The child-only liveness checks below then read through it
    instead of opening a session of their own on every child request, and
    the connection is handed back before the route runs, so a streamed
    response never holds it. Anything that is not a real AsyncSession (a
    test calling a guard directly, a stub override) falls back to a session
    of the check's own."""
    ctx = audit_from_request(request)

    payload = decode_token(credentials.credentials)
    if payload and settings.educator_pilot_enabled and payload.get("role") == "child":
        raise HTTPException(status_code=403, detail="Classroom pilot requires an authorized educator")
    if not payload:
        await log_event(AuditEvent.TOKEN_INVALID, success=False, **ctx)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session — please log in again",
        )

    fp = compute_fingerprint(ctx["ip"], ctx["user_agent"])
    if not validate_fingerprint(payload, fp):
        await log_event(
            AuditEvent.TOKEN_FINGERPRINT_MISMATCH,
            role=payload.get("role"),
            success=False,
            **ctx,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session cannot be used from a different device — please log in again",
        )

    # Only parent/parent_pending tokens carry a 'cv' (credentials_version)
    # claim — see core/parent_credential.py. A mismatch means the password
    # changed (in-app change, or the 2-factor recovery flow) after this
    # token was issued: the whole point of that mechanism is that an old
    # token, including one an attacker may be holding, must stop working
    # the moment a new password is set, not linger until natural expiry.
    if payload.get("role") in ("parent", "parent_pending") and "cv" in payload:
        if payload["cv"] != current_credentials_version():
            await log_event(
                AuditEvent.TOKEN_INVALID,
                role=payload.get("role"),
                success=False,
                detail="credentials_version mismatch — password changed since this token was issued",
                **ctx,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your password was changed — please log in again",
            )

    # P9 device revocation (core/device_registry.py). Only parent/child
    # tokens ever carry a 'device_id' claim (routers/auth.py's login()) —
    # demo_code sessions are anonymous and were never registered. A revoked
    # device's token stops working on its very next request, not just at
    # its next login; that is the whole point of a revocation mechanism —
    # see docs/DEVICE_IDENTITY_DESIGN.md.
    device_id = payload.get("device_id")
    if device_id and device_registry.is_revoked(device_id):
        await log_event(
            AuditEvent.DEVICE_LOGIN_BLOCKED,
            role=payload.get("role"),
            success=False,
            detail="request rejected — this device was revoked",
            **ctx,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This device's access was revoked — please contact the parent",
        )

    if not isinstance(db, AsyncSession):
        db = None
    await require_live_hosted_child_pairing(request, payload, db)
    await require_live_child_pin(request, payload, db)
    await require_open_session(request, payload, db)
    await release_idle_connection(db)
    return payload


async def require_live_child_pin(request: Request, payload: dict, db: AsyncSession | None = None) -> None:
    """A token issued by a learner's own PIN (core/child_pin.py) stops
    working on its very next request once a parent changes or clears that
    PIN — the child-PIN counterpart of the parent credentials_version check
    above. Tokens without the claim (every shared-PIN token) are untouched."""
    if payload.get("role") != "child" or "learner" not in payload:
        return
    from core import child_pin
    from core.database import AsyncSessionLocal

    with _database_answers():
        if db is None:
            async with AsyncSessionLocal() as session:
                live = await child_pin.token_is_live(session, payload)
        else:
            live = await child_pin.token_is_live(db, payload)
    if not live:
        await log_event(
            AuditEvent.TOKEN_INVALID,
            role="child",
            success=False,
            detail="child pin changed or cleared since this token was issued",
            **audit_from_request(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your PIN was changed — please sign in again",
        )


async def require_sign_in_open(db: AsyncSession = Depends(get_db)) -> None:
    """For routes that sign someone in or change how they do: refuse, in plain
    words, while Bede is being updated. Checked first, so a one-time code is
    not used up. A sign-in that slips past this is still settled by the gate
    row itself (core/signin_gate.py's admit)."""
    if await signin_gate.is_paused(db):
        raise HTTPException(status_code=423, detail=signin_gate.PAUSED)
    await release_idle_connection(db)


async def require_open_session(request: Request, payload: dict, db: AsyncSession | None = None) -> None:
    """The sign-in this token came from has not ended (core/open_sessions.py).

    One lookup by primary key, never cached, so a sign-out holds from the very
    next request. A token from before sign-ins were recorded carries no id and
    is refused: that person signs in once more. If the database cannot answer,
    access is refused as "try again", not as a sign-out."""
    from core.database import AsyncSessionLocal

    if payload.get("role") not in open_sessions.SESSION_ROLES and "sid" not in payload:
        return
    with _database_answers():
        if isinstance(db, AsyncSession):
            live = await open_sessions.is_open(db, payload)
        else:
            async with AsyncSessionLocal() as session:
                live = await open_sessions.is_open(session, payload)
    if not live:
        await log_event(
            AuditEvent.TOKEN_INVALID,
            role=payload.get("role"),
            success=False,
            detail="this sign-in has ended",
            **audit_from_request(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This sign-in has ended. Please sign in again.",
        )


async def _authorize(request: Request, payload: dict, action: str) -> dict:
    """Ask the policy layer, audit a denial, raise or return.

    The single place an authorization decision is enforced. Any new guard
    goes through here rather than inlining a role comparison — an inline
    check is invisible to anyone auditing what the policy actually is, which
    is how five of them ended up scattered through router bodies before this
    layer existed."""
    subject = Subject.from_token(payload)
    decision = decide(subject, action)
    if not decision.allowed:
        await log_event(
            AuditEvent.ACCESS_DENIED,
            role=subject.role or None,
            success=False,
            detail=f"action={action} — {decision.reason}",
            **audit_from_request(request),
        )
        raise HTTPException(status_code=decision.status_code, detail=decision.reason)
    return payload


async def _require_live_session(request: Request, payload: dict) -> dict:
    """Session liveness for server-tracked sessions.

    Separate from the policy decision on purpose: this needs a database read,
    and core/policy.py is pure. Policy answers "may this subject do this";
    this answers "is this session still real". Two roles are checked here:
    an educator (the account must still be live, core.educator_access's
    live_educator) and a demo code (the code must still exist). The checks
    every role shares (the sign-in has not ended, credentials version, device
    revocation, a child's own-PIN nonce, hosted pairing) run in
    _validate_token instead."""
    if payload.get("role") == "educator":
        if not settings.educator_pilot_enabled:
            raise HTTPException(status_code=403, detail="Educator pilot not enabled")
        from core.database import AsyncSessionLocal
        from services.educator_access import live_educator
        async with AsyncSessionLocal() as session:
            await live_educator(session, payload)
        return payload
    if payload.get("role") != "demo_code":
        return payload
    code = payload.get("code", "")
    if not await demo_code_exists(code):
        await log_event(
            AuditEvent.TOKEN_INVALID,
            role="demo_code",
            success=False,
            detail="code was logged out or forgotten (long abandoned)",
            **audit_from_request(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This session ended — generate a new code to keep exploring",
        )
    return payload


# ── Guards ───────────────────────────────────────────────────────────────────

async def require_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Validate JWT + fingerprint for a *fully* authenticated session.

    Rejects the transient roles — "parent_pending" (password verified,
    second factor outstanding) and "parent_recovery" (2 recovery factors
    verified, may only set a new password). Each is usable solely with its
    own guard below.

    Note "parent_recovery" specifically: before the policy layer, this guard
    rejected parent_pending by name and said nothing about parent_recovery,
    so a recovery token could reach any of the 17 endpoints behind this
    guard. Enumerating transient roles in core/policy.py rather than
    rejecting known-bad ones case by case is what closes that.

    ``db`` is the same per-request session the route gets from get_db
    (FastAPI resolves a dependency once per request), passed through so a
    child request's liveness checks open no extra session."""
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "session.self")
    return await _require_live_session(request, payload)


async def require_practice_coach_enabled(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Router-wide gate for every /practice route (PRACTICE_COACH_ENABLED).

    When Coach is on this does nothing, and each route's own guard decides
    who may call it, exactly as before. When it is off, a genuine session
    gets 403 practice_coach_disabled; a missing or bad token still gets the
    usual 401 first, so the switch is not readable without signing in."""
    if settings.practice_coach_enabled:
        return
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    await _validate_token(request, credentials, db)
    raise HTTPException(status_code=403, detail="practice_coach_disabled")


async def require_educator(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Teacher identity plus live credential-version check. Roster access
    is always checked again for the specifically requested student."""
    payload = await _validate_token(request, credentials, db)
    if payload.get("auth_method") != "webauthn_uv":
        raise HTTPException(status_code=401, detail="Educator session requires a verified passkey")
    await _authorize(request, payload, "educator.roster")
    return await _require_live_session(request, payload)


async def require_mfa_pending(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Validate JWT + fingerprint for the transient "parent_pending" role only —
    used exclusively by the MFA completion endpoints in routers/mfa.py. A
    fully authenticated "parent" token is deliberately NOT accepted here,
    since there'd be nothing left to complete.
    """
    payload = await _validate_token(request, credentials, db)
    return await _authorize(request, payload, "mfa.complete")


async def require_parent_recovery(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Validate JWT + fingerprint for the transient "parent_recovery" role
    only — issued by routers/recovery.py's verify() once the parent has
    proven >=2 of {recovery_code, totp, webauthn}, and usable for exactly
    one thing: POST /auth/recovery/reset-password. Deliberately a separate
    role from "parent_pending" (which means "password already verified,
    second factor still needed") — recovery is a different trust path
    entirely, reached WITHOUT the password."""
    payload = await _validate_token(request, credentials, db)
    return await _authorize(request, payload, "recovery.reset_password")


async def require_real_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Same as require_auth, but rejects the scoped "demo_code" role — for
    every endpoint beyond the fixed demo chat/TTS and the diagnostic
    preview itself (catalog browsing, student configs, narration history,
    transcripts, voice enrollment/verification). Parent and child both
    pass through unchanged.
    """
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "family.data.read")
    return await _require_live_session(request, payload)


async def require_family_data_write(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Require a family parent or child for a learner-data write."""
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "family.data.write")
    return await _require_live_session(request, payload)


async def require_parent(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Require parent role. Children, the demo role, transient roles, and
    unauthenticated requests are all rejected."""
    payload = await _validate_token(request, credentials, db)
    return await _authorize(request, payload, "admin.manage")


async def require_elevated_parent(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Require parent role AND a current privileged-access elevation (P8).

    For the management-plane actions a parent cannot undo by trying again:
    reading the audit log, repointing the AI provider, changing an
    authentication factor, permanently destroying a student's data. See
    core/policy.py's _REQUIRES_ELEVATION for where the line is drawn and
    core/elevation.py for what an elevation is.

    The 403 is deliberately distinguishable from an ordinary authorization
    denial by its `elevation_required` marker, so the frontend can prompt
    for the password rather than showing "not authorized" to the one person
    who is."""
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "admin.privileged")

    # See settings.elevation_enforced for why this can be off, and why that
    # is temporary. The policy decision above still runs either way — only
    # the step-up requirement is gated, so turning it on changes one thing
    # rather than switching on an untested path.
    if not settings.elevation_enforced:
        return payload

    if not await elevation.is_elevated(db, payload.get("jti")):
        await log_event(
            AuditEvent.ACCESS_DENIED,
            role=payload.get("role"),
            success=False,
            detail="action=admin.privileged — no current elevation",
            **audit_from_request(request),
        )
        detail = {
            "message": "Confirm your password to continue — this action needs to be re-authorised",
            "elevation_required": True,
        }
        # Set up without a password (routers/adult_signin.py): the prompt
        # must ask for a fingerprint or PIN and code instead.
        from routers.adult_signin import enrolled as _signin_set_up

        # A Kit made for backups alone does not close the password.
        if await _signin_set_up(db):
            detail["passwordless"] = True
            from services.mfa_service import enrolled_methods

            detail["passkey"] = "webauthn" in await enrolled_methods(db)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
    return payload


# ── Action-specific guards (previously inline role checks in routers) ────────
# Each of these replaces a hand-written `role == "..."` comparison in a router
# body. Those were real authorization decisions living outside the dependency
# layer, invisible to anyone auditing authorization by reading deps.py or
# grepping for Depends(...).

async def require_email_summary(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Parent or demo visitor may email a session summary; a child may not
    (they should not be able to send mail to an arbitrary address).
    Replaces routers/tutor.py's inline `role not in ("parent", "demo_code")`."""
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "tutor.email_summary")
    return await _require_live_session(request, payload)


async def require_demo_parent_config(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """The demo's own Parent Setup (POST /auth/demo-code/config) — the
    visitor configuring their own demo session. Its own policy action
    rather than a third use of require_demo_preview: this one WRITES, and
    an action that changes what the model is told should not ride on a
    guard whose name and docstring say "preview"."""
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "demo.parent_config")
    return await _require_live_session(request, payload)


async def require_demo_preview(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Public-demo previews (the sandbox preview, the diagnostic preview) —
    reachable only from the demo identity domain, deliberately not by a real
    family session. Replaces the inline `role != "demo_code"` checks in
    routers/sandbox.py and routers/diagnostic.py."""
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "sandbox.demo_preview")
    return await _require_live_session(request, payload)


async def require_demo_practice_preview(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Keep transient Practice Coach previews in the demo identity domain."""
    payload = await _validate_token(request, credentials, db)
    await _authorize(request, payload, "practice.demo_preview")
    return await _require_live_session(request, payload)

async def require_learner_access(auth: dict, student_name: str, db: AsyncSession) -> None:
    """Fail closed before any learner-specific read or write; parent remains separate."""
    if auth.get("role") == "parent":
        return
    if auth.get("role") != "child":
        raise HTTPException(status_code=404, detail="Resource unavailable")
    from core.database import ChildLearnerBinding, ChildDevicePairing, ChildPin
    device_id = auth.get("device_id")
    if "learner" in auth:
        # Signed in with the learner's own PIN: the session is bound to the
        # learner whose PIN was verified, server-side, and to nothing else.
        # The device id is not consulted for WHICH child this is.
        from core import child_pin
        if auth.get("learner") != student_name or not await child_pin.token_is_live(db, auth):
            raise HTTPException(status_code=404, detail="Resource unavailable")
    else:
        nonce = auth.get("learner_nonce")
        if not device_id or not nonce:
            raise HTTPException(status_code=403, detail="Ask your parent or teacher to set up this device.")
        binding = await db.get(ChildLearnerBinding, device_id)
        if (binding is None or binding.nonce != nonce or binding.student_name != student_name):
            raise HTTPException(status_code=404, detail="Resource unavailable")
        # A learner with their own PIN is never reachable through the shared
        # PIN + tablet binding: the device id is a client-held identifier,
        # not a secret, so it cannot stand in for that child's PIN.
        if await db.get(ChildPin, student_name) is not None:
            raise HTTPException(status_code=404, detail="Resource unavailable")
    if settings.hosted_profile:
        pairing = await db.get(ChildDevicePairing, device_id) if device_id else None
        if pairing is None or pairing.state != "paired":
            raise HTTPException(status_code=403, detail="Ask your parent or teacher to set up this device.")
    if device_id and device_registry.is_revoked(device_id):
        raise HTTPException(status_code=403, detail="Ask your parent or teacher to set up this device.")
