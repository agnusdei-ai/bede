"""Keep what a child disclosed out of writing made for a parent.

The person named may be the parent who reads it. End-of-lesson notes, resume
points and the free-text part of a narration record are written by a model from
the conversation, and an instruction to a model is not a control, so the check
is here, in code, over the whole conversation it was given.

It recognizes what the lesson's own checks recognize: a child's message that
matches a fixed rule, or Bede's fixed supportive reply, which is also there when
only the moderation model or the picture check matched. A disclosure none of
them caught is not caught here either.
"""
from __future__ import annotations

import asyncio
from typing import Iterable


def holds_disclosure(messages: Iterable) -> bool:
    from services import touch_concern
    from services.ai_service import _SAFEGUARDING_RESPONSES, check_safeguarding

    asked = None
    for message in messages:
        text = message.content or ""
        if message.role == "assistant":
            if any(reply in text for reply in _SAFEGUARDING_RESPONSES.values()):
                return True
            asked = text
        elif check_safeguarding(text, asked) or touch_concern.concern(text):
            return True
    return False


async def conversation_holds_disclosure(messages: Iterable) -> bool:
    """`holds_disclosure` for async code: a whole conversation can take seconds to
    read, so it is read in a worker thread. An error is raised, never read as "no"."""
    return await asyncio.to_thread(holds_disclosure, list(messages))
