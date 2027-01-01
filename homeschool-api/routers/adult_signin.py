"""
Passwordless sign-in for the parent (household) and school administrator, who
share the "parent" identity. Modelled on Locuto: one short setup, one Recovery
Kit shown once, no password.

  * Set up: open a one-time link, confirm with Touch ID (or a passcode or key
    PIN), choose a Bede PIN, save the Recovery Kit.
  * Sign in: Touch ID. A device that cannot use passkeys, such as a tablet by
    IP, uses the PIN with a code from an authenticator app.
  * Get back in: the PIN together with one more factor, either a fingerprint or
    face (a passkey on any device already set up), an authenticator code, or the
    Recovery Kit. An emailed link needs the PIN too. A link made on this
    computer (`python -m scripts.adult_enrol_link`) is the last resort when the
    PIN is forgotten: whoever controls the computer already controls Bede.

Nothing here can be read back: the PIN, the kit and the link are stored as
one-way hashes. Once set up, password sign-in is closed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time

import pyotp
import webauthn
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from core import constitution, device_registry, elevation, parent_lockout, recovery_kit
from core.audit import AuditEvent, audit_from_request, log_event, log_event_nowait
from core.config import settings
from core.credential_hash import hash_secret, verify_secret_off_loop
from core.database import EncryptionConfig, ParentSecurityKey, ParentTotpConfig, get_db
from core.deps import require_parent, require_sign_in_open
from core.encryption import decrypt_json, encrypt_json
from core.parent_credential import current_credentials_version
from core.pin_policy import is_published_credential, pin_is_strong
from routers.mfa import _issue_parent_token
from services import mfa_service
from services.email_service import email_configured, send_email

router = APIRouter(prefix="/auth/adult", tags=["adult sign-in"])

LINK_TTL_SECONDS = 30 * 60
EMAIL_INTERVAL_SECONDS = 120
_TICKET, _PIN, _KIT = "adult_enrol_ticket", "adult_pin", "adult_recovery_kit"
_CLOSED = "adult_password_closed"  # written once an adult has set up passwordless sign-in
_REFUSED = "That did not work. Check what you entered and try again."

# ceremony id -> (challenge, expiry). One process (see tests/test_single_worker).
_ceremonies: dict[str, tuple[bytes, float]] = {}
# link digest -> authenticator secret not yet confirmed. Held here so an
# abandoned recovery leaves the authenticator already in use alone.
_pending_authenticators: dict[str, str] = {}
_last_email = 0.0


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TicketBody(_Body):
    ticket: str = Field(max_length=100)
    pin: str | None = Field(default=None, max_length=12)  # needed with an emailed link


class PasskeyEnrolBody(TicketBody):
    ceremony_id: str = Field(max_length=64)
    credential: dict
    pin: str = Field(max_length=12)
    nickname: str = Field(default="Passkey", max_length=60)


class CodeEnrolBody(TicketBody):
    code: str = Field(max_length=8)
    pin: str = Field(max_length=12)


class PasskeyBody(_Body):
    ceremony_id: str = Field(max_length=64)
    credential: dict
    locale: str = Field(default="en", max_length=5)
    device_id: str | None = Field(default=None, max_length=100)


class CodeBody(_Body):
    pin: str = Field(max_length=12)
    code: str = Field(max_length=8)
    locale: str = Field(default="en", max_length=5)
    device_id: str | None = Field(default=None, max_length=100)


class RecoveryBody(_Body):
    """The PIN and exactly one other factor."""
    pin: str = Field(max_length=12)
    recovery_kit: str | None = Field(default=None, max_length=60)
    code: str | None = Field(default=None, max_length=8)
    ceremony_id: str | None = Field(default=None, max_length=64)
    credential: dict | None = None


class ElevateBody(_Body):
    ceremony_id: str | None = Field(default=None, max_length=64)
    credential: dict | None = None
    pin: str | None = Field(default=None, max_length=12)
    code: str | None = Field(default=None, max_length=8)


# ── Small stored values ──────────────────────────────────────────────────────

async def _read(db: AsyncSession, key: str) -> dict | None:
    row = await db.get(EncryptionConfig, key)
    return json.loads(row.value) if row else None


async def _write(db: AsyncSession, key: str, value: dict | None) -> None:
    row = await db.get(EncryptionConfig, key)
    if value is None:
        if row:
            await db.delete(row)
    elif row:
        row.value = json.dumps(value).encode()
    else:
        db.add(EncryptionConfig(key=key, value=json.dumps(value).encode()))
    await db.commit()


def _hashed(secret: str) -> dict:
    digest, salt = hash_secret(secret)
    return {"hash": digest.hex(), "salt": salt.hex()}


async def _matches(secret: str, stored: dict | None) -> bool:
    if not stored:
        return False
    return await verify_secret_off_loop(
        secret, bytes.fromhex(stored["hash"]), bytes.fromhex(stored["salt"]))


async def methods(db: AsyncSession) -> list[str]:
    """What an adult can sign in with today without a password."""
    enrolled = await mfa_service.enrolled_methods(db)
    found = ["passkey"] if "webauthn" in enrolled else []
    if "totp" in enrolled and await _read(db, _PIN):
        found.append("authenticator_and_pin")
    return found


async def password_closed(db: AsyncSession) -> bool:
    """True once an adult has set up passwordless sign-in, or from the start
    where setup never gave anyone a password."""
    return settings.bede_passwordless_setup or await enrolled(db)


async def enrolled(db: AsyncSession) -> bool:
    """True once an adult has set up passwordless sign-in. Deliberately NOT
    "a Recovery Kit record exists": losing or damaging the Kit record must never
    reopen password sign-in or make this look like a fresh install. The PIN is
    written only by set-up, so it stands in for the marker on installs set up
    before the marker existed."""
    return await _read(db, _CLOSED) is not None or await _read(db, _PIN) is not None


# ── Enrolment links ──────────────────────────────────────────────────────────

async def issue_enrolment_link(db: AsyncSession, *, needs_pin: bool = False,
                               replace_kit: bool = True) -> str:
    """A new one-time link; any earlier one stops working. `needs_pin` makes
    holding the link not enough: the current PIN must be entered with it.
    `replace_kit` is for a link made on this computer, and for getting back in
    with the Kit itself; other ways back keep the Kit the family already has."""
    token = secrets.token_urlsafe(32)
    await _write(db, _TICKET, {
        "digest": hashlib.sha256(token.encode()).hexdigest(),
        "expires": time.time() + LINK_TTL_SECONDS,
        "needs_pin": needs_pin,
        "replace_kit": replace_kit,
    })
    origin = (settings.webauthn_origin or "https://localhost").rstrip("/")
    return f"{origin}/adult-enroll#ticket={token}" + ("&pin=current" if needs_pin else "")


async def _require_ticket(db: AsyncSession, request: Request, body: TicketBody) -> None:
    stored = await _read(db, _TICKET)
    digest = hashlib.sha256(body.ticket.encode()).hexdigest()
    if (not stored or stored["expires"] < time.time()
            or not hmac.compare_digest(digest, stored["digest"])):
        raise HTTPException(401, "This link is invalid, used or expired. Ask for a new one.")
    if stored.get("needs_pin"):
        await _require_unlocked(db)
        if not await _matches(body.pin or "", await _read(db, _PIN)):
            await _refuse(db, request, "pin refused on an emailed link")


def _require_pin(pin: str) -> None:
    if not (pin.isdigit() and pin_is_strong(pin)) or is_published_credential(pin):
        raise HTTPException(422, "Choose a PIN of 6 to 12 digits without runs, repeats or patterns.")


async def _finish_enrolment(db: AsyncSession, request: Request, pin: str, method: str) -> dict:
    """Use up the link. A Recovery Kit is handed out once: at first set-up,
    after the Kit was used or a link was made on this computer, and in place of
    an older, shorter one. It changes only here, so an abandoned recovery loses
    nothing."""
    held = await _read(db, _KIT)
    ticket = await _read(db, _TICKET) or {}
    issue = not held or "public" not in held or ticket.get("replace_kit", True)
    await _write(db, _PIN, _hashed(pin))
    await _write(db, _CLOSED, {"closed": True})
    kit = None
    if issue:
        kit = recovery_kit.new_kit()
        record = _hashed(kit)
        record["public"] = recovery_kit.public_hex(kit)
        await _write(db, _KIT, record)
    else:
        record = held
    await _write(db, _TICKET, None)
    await log_event(AuditEvent.ADULT_SIGNIN_ENROLLED, role="parent", success=True,
                    detail=f"passwordless {method}", **audit_from_request(request))
    return {"enrolled": True, "recovery_kit": kit, "kit_id": recovery_kit.kit_id(record["public"]),
            "replaced": bool(issue and held and "public" in held)}


async def _kit_matches(db: AsyncSession, typed: str) -> bool:
    stored = await _read(db, _KIT)
    written = recovery_kit.normalize(typed)
    if written and await _matches(written, stored):
        return True
    return await _matches(typed.strip().lower(), stored)  # an older, shorter Kit


# ── Passkey ceremonies ───────────────────────────────────────────────────────

def _require_webauthn() -> None:
    if not mfa_service.webauthn_enabled():
        raise HTTPException(400, "Passkeys are not set up on this computer. Use an authenticator app.")


def _remember(challenge: bytes) -> str:
    now = time.time()
    for key, (_, expiry) in list(_ceremonies.items()):
        if expiry < now:
            del _ceremonies[key]
    while len(_ceremonies) >= 100:
        del _ceremonies[next(iter(_ceremonies))]
    ceremony_id = secrets.token_hex(16)
    _ceremonies[ceremony_id] = (challenge, now + 300)
    return ceremony_id


def _recall(ceremony_id: str) -> bytes:
    challenge, expiry = _ceremonies.pop(ceremony_id, (b"", 0.0))
    if expiry < time.time():
        raise HTTPException(401, _REFUSED)
    return challenge


async def _stored_keys(db: AsyncSession) -> list[tuple[ParentSecurityKey, dict]]:
    rows = (await db.execute(select(ParentSecurityKey))).scalars().all()
    return [(row, decrypt_json(row.credential_enc, mfa_service._WEBAUTHN_AAD)) for row in rows]


async def _assertion_options(db: AsyncSession) -> dict:
    _require_webauthn()
    keys = await _stored_keys(db)
    if not keys:
        raise HTTPException(401, "No passkey is set up.")
    options = webauthn.generate_authentication_options(
        rp_id=settings.webauthn_rp_id,
        allow_credentials=[PublicKeyCredentialDescriptor(
            id=webauthn.base64url_to_bytes(cred["credential_id"])) for _, cred in keys],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return {"ceremony_id": _remember(options.challenge),
            "options": json.loads(webauthn.options_to_json(options))}


async def _verify_assertion(db: AsyncSession, ceremony_id: str, credential: dict) -> bool:
    challenge = _recall(ceremony_id)
    for row, cred in await _stored_keys(db):
        if cred["credential_id"] != credential.get("rawId"):
            continue
        try:
            result = webauthn.verify_authentication_response(
                credential=json.dumps(credential),
                expected_challenge=challenge,
                expected_rp_id=settings.webauthn_rp_id,
                expected_origin=settings.webauthn_origin,
                credential_public_key=webauthn.base64url_to_bytes(cred["public_key"]),
                credential_current_sign_count=cred["sign_count"],
                require_user_verification=True,
            )
        except Exception:
            return False
        cred["sign_count"] = result.new_sign_count
        row.credential_enc = encrypt_json(cred, mfa_service._WEBAUTHN_AAD)
        await db.commit()
        return True
    return False


async def _require_unlocked(db: AsyncSession) -> None:
    if await parent_lockout.check_locked(db) is not None:
        raise HTTPException(429, "Too many incorrect attempts. Wait, then try again.")


async def _refuse(db: AsyncSession, request: Request, what: str) -> None:
    await parent_lockout.record_failure(db)
    log_event_nowait(AuditEvent.AUTH_FAILURE, role="parent", success=False,
                     detail=what, **audit_from_request(request))
    raise HTTPException(401, _REFUSED)


async def _check_pin_and_code(db: AsyncSession, request: Request, pin: str, code: str) -> None:
    """Both, every time, and one answer whichever was wrong."""
    await _require_unlocked(db)
    pin_ok = await _matches(pin, await _read(db, _PIN))
    code_ok = pin_ok and await mfa_service.verify_totp_login(db, code)
    if not (pin_ok and code_ok):
        await _refuse(db, request, "pin and authenticator code refused")
    await parent_lockout.record_success(db)


async def _session(db: AsyncSession, request: Request, body, method: str) -> dict:
    """The same two checks password sign-in makes, then a real session."""
    try:
        constitution.verify_for_session(None)
    except constitution.ConstitutionIntegrityError:
        await log_event(AuditEvent.CONSTITUTION_INTEGRITY, role="parent", success=False,
                        detail="constitution failed its pinned-digest check at session start",
                        **audit_from_request(request))
        raise HTTPException(503, constitution.SESSION_REFUSED_LINE) from None
    if body.device_id and device_registry.is_revoked(body.device_id):
        await log_event(AuditEvent.DEVICE_LOGIN_BLOCKED, role="parent", success=False,
                        detail="login refused — this device was revoked", **audit_from_request(request))
        raise HTTPException(401, "This device's access was revoked")
    locale = body.locale if body.locale == settings.locale else "en"
    token = await _issue_parent_token(
        db, request, locale, current_credentials_version(), body.device_id, auth_method=method)
    await log_event(AuditEvent.AUTH_SUCCESS, role="parent", success=True,
                    detail=f"passwordless {method}", **audit_from_request(request))
    return {"access_token": token, "token_type": "bearer", "role": "parent"}


# ── Routes ───────────────────────────────────────────────────────────────────

@router.get("/status")
async def status_(db: AsyncSession = Depends(get_db)):
    found = await methods(db)
    return {"enrolled": await enrolled(db), "methods": found,
            "password": not await password_closed(db),
            "passkeys_available": mfa_service.webauthn_enabled(),
            "email_recovery": bool(email_configured() and settings.parent_email)}


@router.post("/enrol/passkey/options", dependencies=[Depends(require_sign_in_open)])
async def enrol_passkey_options(body: TicketBody, request: Request, db: AsyncSession = Depends(get_db)):
    await _require_ticket(db, request, body)
    _require_webauthn()
    options = webauthn.generate_registration_options(
        rp_id=settings.webauthn_rp_id,
        rp_name=settings.webauthn_rp_name,
        user_name="parent",
        user_display_name="Parent",
        exclude_credentials=[PublicKeyCredentialDescriptor(
            id=webauthn.base64url_to_bytes(cred["credential_id"])) for _, cred in await _stored_keys(db)],
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    return {"ceremony_id": _remember(options.challenge),
            "options": json.loads(webauthn.options_to_json(options))}


@router.post("/enrol/passkey", dependencies=[Depends(require_sign_in_open)])
async def enrol_passkey(body: PasskeyEnrolBody, request: Request, db: AsyncSession = Depends(get_db)):
    await _require_ticket(db, request, body)
    _require_webauthn()
    _require_pin(body.pin)
    try:
        result = webauthn.verify_registration_response(
            credential=json.dumps(body.credential),
            expected_challenge=_recall(body.ceremony_id),
            expected_rp_id=settings.webauthn_rp_id,
            expected_origin=settings.webauthn_origin,
            require_user_verification=True,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(401, "The passkey could not be verified.") from exc
    db.add(ParentSecurityKey(
        nickname=body.nickname.strip() or "Passkey",
        credential_enc=encrypt_json({
            "credential_id": bytes_to_base64url(result.credential_id),
            "public_key": bytes_to_base64url(result.credential_public_key),
            "sign_count": result.sign_count,
        }, mfa_service._WEBAUTHN_AAD),
    ))
    await db.commit()
    return await _finish_enrolment(db, request, body.pin, "passkey")


@router.post("/enrol/authenticator/options", dependencies=[Depends(require_sign_in_open)])
async def enrol_authenticator_options(body: TicketBody, request: Request, db: AsyncSession = Depends(get_db)):
    await _require_ticket(db, request, body)
    secret = pyotp.random_base32()
    _pending_authenticators.clear()
    _pending_authenticators[hashlib.sha256(body.ticket.encode()).hexdigest()] = secret
    uri = pyotp.TOTP(secret).provisioning_uri(name="parent", issuer_name=settings.totp_issuer)
    return {"secret": secret, "otpauth_uri": uri}


@router.post("/enrol/authenticator", dependencies=[Depends(require_sign_in_open)])
async def enrol_authenticator(body: CodeEnrolBody, request: Request, db: AsyncSession = Depends(get_db)):
    await _require_ticket(db, request, body)
    _require_pin(body.pin)
    digest = hashlib.sha256(body.ticket.encode()).hexdigest()
    secret = _pending_authenticators.get(digest)
    if not secret or not pyotp.TOTP(secret).verify(body.code, valid_window=1):
        raise HTTPException(401, "That code did not match. Try the current one.")
    encrypted = encrypt_json({"secret": secret}, mfa_service._totp_aad())
    existing = await mfa_service.get_totp_config(db)
    if existing:
        existing.secret_enc, existing.confirmed = encrypted, True
    else:
        db.add(ParentTotpConfig(key="totp", secret_enc=encrypted, confirmed=True))
    await db.commit()
    del _pending_authenticators[digest]
    return await _finish_enrolment(db, request, body.pin, "authenticator and PIN")


@router.post("/login/passkey/options", dependencies=[Depends(require_sign_in_open)])
async def login_passkey_options(db: AsyncSession = Depends(get_db)):
    return await _assertion_options(db)


@router.post("/login/passkey", dependencies=[Depends(require_sign_in_open)])
async def login_passkey(body: PasskeyBody, request: Request, db: AsyncSession = Depends(get_db)):
    if not await _verify_assertion(db, body.ceremony_id, body.credential):
        log_event_nowait(AuditEvent.AUTH_FAILURE, role="parent", success=False,
                         detail="passkey refused", **audit_from_request(request))
        raise HTTPException(401, _REFUSED)
    return await _session(db, request, body, "webauthn_uv")


@router.post("/login/code", dependencies=[Depends(require_sign_in_open)])
async def login_code(body: CodeBody, request: Request, db: AsyncSession = Depends(get_db)):
    await _check_pin_and_code(db, request, body.pin, body.code)
    return await _session(db, request, body, "totp_pin")


@router.post("/recovery/verify", dependencies=[Depends(require_sign_in_open)])
async def recover(body: RecoveryBody, request: Request, db: AsyncSession = Depends(get_db)):
    """Get back in: the PIN and one other factor give a new setup link."""
    await _require_unlocked(db)
    given = [name for name, value in (("passkey", body.credential), ("authenticator", body.code),
                                      ("recovery kit", body.recovery_kit)) if value]
    if len(given) != 1:
        raise HTTPException(422, "Use your PIN with one other factor.")
    ok = await _matches(body.pin, await _read(db, _PIN))
    if ok and body.credential:
        ok = await _verify_assertion(db, body.ceremony_id or "", body.credential)
    elif ok and body.code:
        ok = await mfa_service.verify_totp_login(db, body.code)
    elif ok:
        ok = await _kit_matches(db, body.recovery_kit)
    if not ok:
        await _refuse(db, request, "recovery refused")
    await parent_lockout.record_success(db)
    await log_event(AuditEvent.AUTH_SUCCESS, role="parent", success=True,
                    detail=f"recovery with PIN and {given[0]}", **audit_from_request(request))
    return {"enrolment_url": await issue_enrolment_link(db, replace_kit=body.recovery_kit is not None)}


@router.post("/recovery/email", status_code=202)
async def recover_by_email(request: Request, db: AsyncSession = Depends(get_db)):
    """Send a new enrolment link to the parent's own address. The caller
    names nothing, and gets the same answer whether or not mail was sent."""
    global _last_email
    if (email_configured() and settings.parent_email
            and time.monotonic() - _last_email >= EMAIL_INTERVAL_SECONDS):
        _last_email = time.monotonic()
        url = await issue_enrolment_link(db, needs_pin=await _read(db, _PIN) is not None,
                                         replace_kit=False)
        await send_email(
            settings.parent_email, "Your Bede sign-in link",
            f'<p>Open this link to set up sign-in again. It works once, for 30 minutes, with your Bede PIN.</p>'
            f'<p><a href="{url}">Set up sign-in</a></p>'
            f"<p>If you did not ask for this, ignore it.</p>",
        )
        log_event_nowait(AuditEvent.AUTH_SUCCESS, role="parent", success=True,
                         detail="recovery link emailed", **audit_from_request(request))
    return {"message": "If email is set up on this computer, a link is on its way."}


@router.post("/elevate/options")
async def elevate_options(db: AsyncSession = Depends(get_db), _: dict = Depends(require_parent)):
    return await _assertion_options(db)


@router.post("/elevate")
async def elevate(body: ElevateBody, request: Request, db: AsyncSession = Depends(get_db),
                  auth: dict = Depends(require_parent)):
    """Confirm a sensitive action with a passkey, or PIN and code."""
    jti = auth.get("jti")
    if not jti:
        raise HTTPException(401, "Please sign in again before performing this action")
    if body.credential is not None:
        await _require_unlocked(db)
        if not await _verify_assertion(db, body.ceremony_id or "", body.credential):
            await _refuse(db, request, "elevation passkey refused")
    else:
        await _check_pin_and_code(db, request, body.pin or "", body.code or "")
    expires = await elevation.grant(db, jti)
    log_event_nowait(AuditEvent.ELEVATION_GRANTED, role="parent", success=True,
                     detail="passwordless", **audit_from_request(request))
    return {"elevated": True, "expires_at": expires.isoformat(),
            "ttl_seconds": settings.elevation_ttl_minutes * 60}
