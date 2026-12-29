"""Who is signed in, and whether sign-in is paused for an update.

The list is for the adult parent only. ``/maintenance/running`` answers only
the update now under way, which proves itself with an id that exists for that
update alone; to anyone else, a signed-in child included, it does not exist.
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core import open_sessions, signin_gate
from core.audit import running_background_tasks
from core.database import get_db
from core.deps import require_parent
from core.middleware import RunningRequests
from models.schemas import OpenSessionInfo
from services import streaming_transcription

router = APIRouter(tags=["open sessions"])


@router.get("/admin/sessions", response_model=list[OpenSessionInfo])
async def sessions(
    db: AsyncSession = Depends(get_db), auth: dict = Depends(require_parent),
) -> list[OpenSessionInfo]:
    """Read-only: an open sign-in is ended by signing out on that device."""
    return [
        OpenSessionInfo(
            role=row.role, name=row.student_name or username, device=row.device,
            since=(row.opened_at if row.opened_at.tzinfo else row.opened_at.replace(tzinfo=timezone.utc)).isoformat(),
            until=datetime.fromtimestamp(row.expires_at, timezone.utc).isoformat(),
            this_device=row.sid == auth.get("sid"),
        )
        for row, username in await open_sessions.list_open(db)
    ]


@router.get("/auth/sign-in-state")
async def sign_in_state(db: AsyncSession = Depends(get_db)) -> dict:
    """Public: the sign-in page says Bede is being updated before anyone
    types. One yes or no, and nothing about who is signed in."""
    return {"paused": await signin_gate.is_paused(db)}


@router.get("/maintenance/running", include_in_schema=False)
async def running(
    db: AsyncSession = Depends(get_db), x_bede_update: Optional[str] = Header(default=None),
) -> dict:
    """Work under way in this process, not counting this question: requests
    and streams, saves and alerts finishing behind one, and voice recordings
    still being taken or read, which outlive any single request."""
    if not x_bede_update or not await signin_gate.is_current(db, x_bede_update):
        raise HTTPException(status_code=404, detail="Not Found")
    # Read together, with no await between, so work passing from a request to
    # a background task cannot be missed.
    return {"running": RunningRequests.count - 1 + running_background_tasks() + streaming_transcription.open_count()}
