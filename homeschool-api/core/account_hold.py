"""Access closed because a child named both of the family's safety contacts.

Owner ruling (docs/DECISIONS.md): when the child's own words name both
parents as the source of harm, there is no one at home to tell, so Bede
closes access and asks Agnus Dei to review the account. Closing here is not
deprovisioning: a person at Agnus Dei decides that.

What the household sees is neutral. The people named may be the ones reading
it, and the reason would tell them what the child said. Agnus Dei is sent the
license key, the install id and a fixed reason code: never a name, a message
or anything else the child said.

The hold is bound to the applied license key. A different valid key, which
Agnus Dei issues after its review, lifts it. It is stored sealed like the
license answer (core/license_heartbeat.py), in the same table.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone

from core.config import settings

log = logging.getLogger(__name__)

REASON = "safety_contacts_unavailable"
NOTICE = "Bede is paused on this account. Please contact Agnus Dei to continue."
_ROW_KEY = "account_hold"
_MAC_INFO = b"bede/account-hold/v1"
_FLAG_PATH = "/v1/account-flag"

_held_key: str | None = None  # digest of the license key the hold is bound to


def _digest(license_text: str | None) -> str:
    return hashlib.sha256((license_text or "").strip().encode("utf-8")).hexdigest()


def _mac(payload: dict) -> str:
    key = hmac.new(settings.secret_key.encode("utf-8"), _MAC_INFO, hashlib.sha256).digest()
    return hmac.new(key, json.dumps(payload, sort_keys=True).encode("utf-8"), hashlib.sha256).hexdigest()


def is_active() -> bool:
    return _held_key is not None


async def _write(db, payload: dict) -> None:
    from core.database import EncryptionConfig

    blob = json.dumps({"hold": payload, "mac": _mac(payload)}).encode("utf-8")
    row = await db.get(EncryptionConfig, _ROW_KEY)
    if row is None:
        db.add(EncryptionConfig(key=_ROW_KEY, value=blob))
    else:
        row.value = blob
    await db.commit()


async def _read(db) -> dict | None:
    from core.database import EncryptionConfig

    row = await db.get(EncryptionConfig, _ROW_KEY)
    if row is None:
        return None
    try:
        stored = json.loads(row.value.decode("utf-8"))
        if hmac.compare_digest(stored["mac"], _mac(stored["hold"])):
            return stored["hold"]
    except Exception:
        pass
    log.warning("The account hold record failed its integrity check and is ignored")
    return None


async def load(db) -> None:
    """At startup, and after a new license key is applied."""
    from core.license_heartbeat import current_license_text

    global _held_key
    held = await _read(db)
    same_key = held is not None and held["key"] == _digest(await current_license_text(db))
    _held_key = held["key"] if same_key else None


async def close(db) -> None:
    """Close access, then ask Agnus Dei to review. Closing never waits on it."""
    from core.license_heartbeat import current_license_text

    global _held_key
    digest = _digest(await current_license_text(db))
    if _held_key == digest:
        return
    await _write(db, {"key": digest, "at": datetime.now(timezone.utc).isoformat(), "told": False})
    _held_key = digest
    await tell_agnus_dei(db)


async def tell_agnus_dei(db) -> bool:
    """Ask for a review once. Tried again at each daily license check until
    the license server accepts it. False when it was not accepted, which on an
    install with no LICENSE_SERVER_URL is always."""
    from core import encryption, license_heartbeat

    held = await _read(db)
    if held is None or held["told"] or not is_active():
        return False
    if not license_heartbeat.enabled():
        log.warning("Account hold: no license server is configured, so Agnus Dei was not told")
        return False
    try:
        status, _ = await license_heartbeat._post_json(_FLAG_PATH, {
            "license_key": await license_heartbeat.current_license_text(db) or "",
            "install_id": await encryption.get_or_create_install_id(db),
            "reason": REASON,
        })
    except Exception as exc:
        log.warning("Account hold: Agnus Dei could not be told (%s); will try again", type(exc).__name__)
        return False
    if status != 200:
        log.warning("Account hold: the license server answered %s; will try again", status)
        return False
    await _write(db, {**held, "told": True})
    return True
