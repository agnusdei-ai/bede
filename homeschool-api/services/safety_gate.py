"""The safety check for text that reaches a model outside a lesson turn.

Owner direction 2026-12-05: close the unreviewed safety-check bypass in
Essay Studio and the parent test chat (docs/DECISIONS.md entry 54). Before
this, a lesson turn (routers/tutor.py) ran the deterministic safeguarding
check AND the moderation classifier, failing closed (entry 51), while these
surfaces ran only the deterministic check, or nothing:

| Route | Who | What reaches the model | Before |
| --- | --- | --- | --- |
| POST /essay-studio/{s}/drafts/{id}/coach | a child (or the demo) | the essay's own words | safeguarding regex only |
| POST /essay-studio/{s}/drafts/{id}/complete, /proposal | a child finishing, a parent asking again | the finished essay | safeguarding regex only |
| POST /sandbox/chat | a parent with SANDBOX_PIN | the parent's message | nothing |
| POST /sandbox/educator-chat | a teacher (passkey) | the teacher's message | safeguarding regex only |
| POST /sandbox/demo-chat | anyone with a demo code, possibly a child | the visitor's message | safeguarding regex only |

`check()` runs the same two checks the lesson turn runs, in the same order,
and records the same audit events, so a failing classifier on any of these
surfaces feeds the same pooled backend alert. It decides nothing about the
response: each route words its own, because an adult testing Bede and a
child writing an essay need different words (the owner's instruction not to
assume the adult surface needs the child's wording).

The adversarial policy engine (services/policy_engine.py) is not run here:
the parent and teacher test chats exist partly to try how Bede answers such
framing, and Essay Studio's coaching cannot be steered by it (its output is
one note and one question, cleaned by services/essay_studio.clean_coaching).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Tuple

from core.audit import AuditEvent, log_event, log_event_nowait
from services import moderation_fallback
from services import touch_concern
from services.danger_phrases import may_be_about_the_child
from services.moderation import classify_child_message, is_unchecked, unavailable

log = logging.getLogger(__name__)

CLEAR = "clear"
SAFEGUARDING = "safeguarding"  # the crisis path: the regex, or a self_harm flag
BLOCKED = "blocked"            # any other blocking category
UNCHECKED = "unchecked"        # the classifier could not answer (entry 51)


@dataclass(frozen=True)
class Gate:
    outcome: str
    categories: Tuple[str, ...] = ()
    reason: str = ""
    streak: int = 0
    by_regex: bool = False
    #: SAFEGUARDING only: a pattern a school is not emailed about (services/touch_concern.py).
    held: str = ""
    #: BLOCKED only: the child would see the supportive words (blocked_response).
    about_the_child: bool = False


async def check(
    text: str,
    *,
    surface: str,
    owner: str,
    role: Optional[str],
    student_name: Optional[str] = None,
    audit: Optional[dict] = None,
) -> Gate:
    """The deterministic safeguarding check, then the moderation classifier.
    Never raises; a classifier that cannot answer is UNCHECKED, never CLEAR.
    Logs no text: only the surface, categories and reason."""
    from services.ai_service import check_safeguarding

    audit = audit or {}
    if check_safeguarding(text):
        return Gate(SAFEGUARDING, by_regex=True)
    try:
        result = await classify_child_message(text, student_name)
    except Exception as exc:
        log.warning("Moderation classifier raised on %s (%s); not checked", surface, type(exc).__name__)
        result = unavailable("error")
    if is_unchecked(result):
        reason = unavailable(result.get("reason", "error") if isinstance(result, dict) else "error")["reason"]
        streak = moderation_fallback.note_unavailable(owner, text)
        # Not awaited: a stuck database must not hold up the reply.
        log_event_nowait(
            AuditEvent.MODERATION_UNAVAILABLE, role=role, student_name=student_name,
            success=False, detail=f"reason={reason} streak={streak} surface={surface}", **audit,
        )
        log_event_nowait(
            AuditEvent.AI_BACKEND_FAILURE, role=role, student_name=student_name, success=False,
            detail=f"cause=moderation_{reason} subject={surface}", **audit,
        )
        if held := await touch_concern.heard(text):
            return Gate(SAFEGUARDING, by_regex=True, held=held)
        return Gate(UNCHECKED, reason=reason, streak=streak)
    if result.get("status") != "skipped":
        moderation_fallback.note_classified(owner, text)
    categories = tuple(result.get("categories") or ())
    held = await touch_concern.heard(text)
    if result["flagged"]:
        await log_event(
            AuditEvent.MODERATION_FLAGGED, role=role, student_name=student_name, success=True,
            detail=(f"categories={','.join(categories)} confidence={result['confidence']} "
                    f"blocked={result['should_block']} surface={surface}"),
            restricted=bool(held) or (result["should_block"] and (
                "self_harm" in categories or may_be_about_the_child(text))),
            **audit,
        )
    if result["should_block"]:
        if "self_harm" in categories:
            return Gate(SAFEGUARDING, categories=categories)
        if held:
            return Gate(SAFEGUARDING, categories=categories, by_regex=True, held=held)
        return Gate(BLOCKED, categories=categories, about_the_child=may_be_about_the_child(text))
    if held:
        return Gate(SAFEGUARDING, categories=categories, by_regex=True, held=held)
    return Gate(CLEAR, categories=categories)


# ── Adult wording: the parent and teacher test chats ─────────────────────

_ADULT_UNCHECKED = (
    "Bede's safety check could not run just now, so this message was not sent "
    "to the model. Try again in a moment. If it keeps happening, check the AI "
    "provider in Setup."
)


def adult_message(gate: Gate, locale: str = "en") -> str:
    """What a parent or teacher testing Bede is told when the check stops a
    message. It says what a child would have seen in a lesson, since that is
    what they are testing, and offers help in case the words are their own."""
    from services.ai_service import moderation_redirect_response, safeguarding_response

    if gate.outcome == UNCHECKED:
        return _ADULT_UNCHECKED
    if gate.outcome == SAFEGUARDING:
        return (
            "In a lesson, this message would take Bede's safeguarding path: the "
            "lesson stops and the child is shown the words below. Bede does not "
            f"email a parent about it. A child would see: \"{safeguarding_response(locale)}\" "
            "If these are your own feelings, you can call or text 988 (in the US) "
            "at any time."
        )
    shown = safeguarding_response(locale) if gate.about_the_child else moderation_redirect_response(locale)
    flagged = ", ".join(c.replace("_", " ") for c in gate.categories) or "a blocked category"
    return (
        f"In a lesson, Bede would stop here: the safety check flagged this message "
        f"({flagged}). A child would see: \"{shown}\""
    )
