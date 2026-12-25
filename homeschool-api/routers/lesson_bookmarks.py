"""
Where a lesson stopped, saved when the app leaves a subject.

The resume point (core/database.py's LessonBookmark) used to be written only
by the parent's end-of-session summary, so a child's own session, or a parent's
who logged out, left no place and the next day opened cold. The app now sends
the finished subject's lines here when the child moves on or signs out. No
model is called, so signing out costs no wait and no turn on a local model:
the note is the last thing Bede said. A parent's summary, written later in the
same sitting, replaces it with its own sentence.

Never kept for the faith subjects or an exchange that names prayer
(services/devotional_privacy.py), and never for a visit where the child said
nothing.
"""
from typing import List, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent
from core.database import get_db
from core.deps import require_learner_access, require_real_user
from models.schemas import Subject
from services.ai_service import _persist_lesson_bookmarks, _redact_credentials
from services.devotional_privacy import drop_prayer_exchanges, is_private_subject, mentions_prayer

router = APIRouter(prefix="/lesson-bookmarks", tags=["lesson-bookmarks"])

#: _persist_lesson_bookmarks keeps 300 characters; this leaves room for the lead-in.
_EXCERPT_CHARS = 260
_SENTINELS = {"[START]", "[CONTINUE]"}


class BookmarkLine(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)


class LessonBookmarkRequest(BaseModel):
    subject: Subject
    messages: List[BookmarkLine] = Field(max_length=400)


def resume_note(messages: List[BookmarkLine]) -> str:
    """The end of what Bede said, or "" when the child said nothing."""
    said = [m for m in messages if m.content.strip() and m.content.strip() not in _SENTINELS]
    if not any(m.role == "user" for m in said):
        return ""
    bede = " ".join(" ".join(m.content.split()) for m in said if m.role == "assistant")
    if len(bede) > _EXCERPT_CHARS:
        bede = bede[-_EXCERPT_CHARS:].split(" ", 1)[-1]
    return f"Bede's last words were: {_redact_credentials(bede)}" if bede else ""


@router.post("/{student_name}")
async def save_lesson_bookmark(
    student_name: str,
    req: LessonBookmarkRequest,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
):
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    note = "" if is_private_subject(req.subject) else resume_note(drop_prayer_exchanges(req.messages))
    if not note or mentions_prayer(note):
        return {"saved": False}
    await _persist_lesson_bookmarks(db, student_name, {req.subject.value: note})
    return {"saved": True}
