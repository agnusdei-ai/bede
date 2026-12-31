"""
Where a lesson stopped, saved when the app leaves a subject.

The resume point (core/database.py's LessonBookmark) used to be written only
by the parent's end-of-session summary, so a child's own session, or a parent's
who logged out, left no place and the next day opened cold. The app now sends
the finished subject's last lines here when the child moves on or signs out.
No model is called, so signing out costs no wait and no turn on a local model.

Only one sentence is kept: the last question Bede asked. It is kept whether or
not lesson saving is on, so it is deliberately not a copy of the conversation:
never the child's words, and nothing from a reply with no question of its own
(a pause, an error, a model that is down, the server's fixed lines). A parent's
summary, written later in the same sitting, replaces it with its own sentence.

Never kept for the faith subjects or an exchange that names prayer
(services/devotional_privacy.py), for lines that hold a safety response, or for
a visit where the child said nothing.
"""
import asyncio
import re
from typing import List, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent
from core.database import get_db
from core.deps import require_family_data_write, require_learner_access
from models.schemas import Subject
from services.ai_service import (
    _CELEBRATION_FALLBACK_QUESTIONS, _EMPTY_TURN_RESPONSES, _FAITH_FALLBACK_QUESTIONS,
    _MODERATION_REDIRECT_RESPONSES, _SAFEGUARDING_RESPONSES, _persist_lesson_bookmarks, _redact_credentials,
)
from services.devotional_privacy import drop_prayer_exchanges, is_private_subject, mentions_prayer
from services.disclosure_privacy import holds_disclosure
from services.discovery_feedback import _LINES as _FEEDBACK_LINES
from services.subject_requests import _LINES as _SUBJECT_REQUEST_LINES

router = APIRouter(prefix="/lesson-bookmarks", tags=["lesson-bookmarks"])

#: _persist_lesson_bookmarks keeps 300 characters; this leaves room for the lead-in.
_QUESTION_CHARS = 240
_SENTINELS = {"[START]", "[CONTINUE]"}
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
#: The server's own fixed safety lines. A visit holding one keeps no new place,
#: so no lesson ever reopens on it.
_SAFETY_LINES = tuple(_SAFEGUARDING_RESPONSES.values()) + tuple(_MODERATION_REDIRECT_RESPONSES.values())
#: The server's other fixed questions, which say nothing about the lesson.
_CANNED_QUESTIONS = (
    tuple(_EMPTY_TURN_RESPONSES.values())
    + tuple(q for fallbacks in (_CELEBRATION_FALLBACK_QUESTIONS, _FAITH_FALLBACK_QUESTIONS)
            for questions in fallbacks.values() for q in questions)
    + tuple(lines[name] for lines in _FEEDBACK_LINES.values() for name in ("why", "support"))
)
#: "Which would you like to move to ...?" (the rest of it names subjects).
_SUBJECT_ASKS = tuple(lines["ask"].split("{")[0] for lines in _SUBJECT_REQUEST_LINES.values())


class BookmarkLine(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)
    #: A faith or error card: checked with the visit, never the saved question.
    aside: bool = False


class LessonBookmarkRequest(BaseModel):
    subject: Subject
    messages: List[BookmarkLine] = Field(max_length=400)


def _held_back(m: BookmarkLine) -> bool:
    return m.role == "assistant" and any(line in m.content for line in _SAFETY_LINES)


def _last_question(messages: List[BookmarkLine]) -> str:
    for m in reversed(messages):
        if m.role != "assistant" or m.aside:
            continue
        text = " ".join(m.content.split())
        if any(ask in text for ask in _SUBJECT_ASKS):
            continue
        for canned in _CANNED_QUESTIONS:
            text = text.replace(canned, "")
        for sentence in reversed(_SENTENCE_END.split(text)):
            if sentence.rstrip("\"'*)\u201d\u2019").endswith("?"):
                return sentence[max(sentence.rfind("\u00bf"), 0):]
    return ""


def resume_note(messages: List[BookmarkLine]) -> str:
    """The last question Bede asked, or "" when there is nothing safe to keep.

    Takes the whole visit, uncut. The safety check runs before prayer exchanges
    are dropped, so a disclosure made while praying still holds the visit back.
    """
    if holds_disclosure(messages) or any(_held_back(m) for m in messages):
        return ""
    said = [m for m in drop_prayer_exchanges(messages)
            if m.content.strip() and m.content.strip() not in _SENTINELS]
    if not any(m.role == "user" for m in said):
        return ""
    question = _last_question(said)
    if len(question) > _QUESTION_CHARS:
        question = question[-_QUESTION_CHARS:].split(" ", 1)[-1]
    return f"The last question Bede asked was: {_redact_credentials(question)}" if question else ""


@router.post("/{student_name}")
async def save_lesson_bookmark(
    student_name: str,
    req: LessonBookmarkRequest,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
):
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    # In a worker thread: reading a whole visit can take seconds (services/touch_concern.py).
    note = "" if is_private_subject(req.subject) else await asyncio.to_thread(resume_note, req.messages)
    if not note or mentions_prayer(note):
        return {"saved": False}
    await _persist_lesson_bookmarks(db, student_name, {req.subject.value: note})
    return {"saved": True}
