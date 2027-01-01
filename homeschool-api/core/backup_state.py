"""What this Bede knows about its own backups.

The backup action runs outside the API's container, so the API cannot see the
files it makes. After a backup is complete and checked, that action records the
time here (`python -m scripts.kit_state backed_up`). A backup that failed or was
canceled records nothing, and nothing here is ever inferred: no record means
"not known", never "backed up".
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from core import recovery_kit
from core.database import EncryptionConfig

KEY = "last_backup"
_DAY = 86400


async def record(db: AsyncSession, at: int, confirmed_kit: str = "") -> None:
    """`at` is when the copy was started: work after it is not in the backup.
    `confirmed_kit` is the ID of the Kit the adult has typed back, if any."""
    if at <= 0:
        raise ValueError("not a time")
    value = json.dumps({"at": at, "confirmed_kit": confirmed_kit}).encode()
    row = await db.get(EncryptionConfig, KEY)
    if row:
        row.value = value
    else:
        db.add(EncryptionConfig(key=KEY, value=value))
    await db.commit()


def _loaded(value: bytes | None) -> dict:
    try:
        found = json.loads(value) if value else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def describe(backup: bytes | None, kit: bytes | None, reminder_days: int, now: float | None = None) -> dict:
    """The facts for the notice. A damaged or impossible record is "unknown"."""
    now = time.time() if now is None else now
    held = _loaded(backup)
    at = held.get("at")
    # A date in the future (the clock was wrong) proves nothing about recency.
    known = type(at) is int and 0 < at <= now + _DAY
    state = "unknown" if not known else "recent" if now - at <= reminder_days * _DAY else "old"

    public = _loaded(kit).get("public")
    if kit is not None and not _loaded(kit):
        kit_state = "unknown"
    elif not public:
        kit_state = "none"  # none yet, or an older short one that cannot seal a backup
    else:
        kit_state = "confirmed" if held.get("confirmed_kit") == recovery_kit.kit_id(public) else "unconfirmed"
    return {
        "backup": state,
        "last_backup": datetime.fromtimestamp(at, timezone.utc).isoformat() if known else None,
        "kit": kit_state,
    }
