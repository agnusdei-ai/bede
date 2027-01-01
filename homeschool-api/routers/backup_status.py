"""What Parent Setup says about backups and the Recovery Kit. Adults only."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from core import backup_state
from core.config import settings
from core.database import EncryptionConfig, get_db
from core.deps import require_parent
from routers.adult_signin import _KIT

router = APIRouter(tags=["backup status"])

# docker-compose.yml's own Postgres service. With any other database the
# records are with an online provider, whose backups Bede cannot see.
_LOCAL_DATABASE = "db"


# Not "/backup...": ExfiltrationGuard (core/middleware.py) refuses any address
# with that word in it, Bede's own included.
@router.get("/records-protection")
async def backup_status(db: AsyncSession = Depends(get_db), _: dict = Depends(require_parent)):
    if not settings.backups_recorded or make_url(settings.database_url).host != _LOCAL_DATABASE:
        return {"applies": False}
    backup = await db.get(EncryptionConfig, backup_state.KEY)
    kit = await db.get(EncryptionConfig, _KIT)
    return {"applies": True, **backup_state.describe(
        backup.value if backup else None, kit.value if kit else None, settings.backup_reminder_days)}
