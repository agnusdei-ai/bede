"""Fail-closed gate: no model call that speaks to or judges a child goes out
without Bede's constitution in its system prompt.

`services/adapters/router.py` installs `gate_messages()` on every adapter
client it builds (the Anthropic client, the OpenAI-compatible client behind
openai, mistral and the local server, and so the failover, named and
local-only clients that wrap them). Before a call reaches a provider the gate
checks that the outgoing `system` contains the full rendered preamble
(`services.ai_service._constitution_preamble()`, built from the digest-pinned
constitution). If it does not, the call is refused: never sent, never retried
on another provider (the refusal is not one of the failover errors), audited
as `AuditEvent.CONSTITUTION_REFUSED` (which alerts the parent at once), and
the turn's own error path gives the child its fixed "something went wrong"
line.

A call that never speaks as Bede (a classifier returning labels, a reader
copying a page's words) may skip the check only by naming itself in
`EXEMPT` below and wrapping the call in `exempt(<name>)`. An unknown name
raises. There is no setting, header, request field or environment variable
that switches the gate off, and `tests/test_constitution_gate.py` scans the
configuration for one.

This is tamper-EVIDENT, not secret: the repository is public, so anyone can
read this file. What it guarantees is that a running build refuses to speak
to a child without the constitution, and that removing the gate means
changing reviewed, tested code.

It covers what Bede SENDS. A local model server whose context window is too
small can still drop the start of the prompt on its own side; that is checked
by the Ollama default (#1011) and the context guard (#1016), not here.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
from typing import Any, Iterator

log = logging.getLogger("bede.constitution_gate")

#: Every call allowed to go out without the constitution, and why. Keep in step
#: with EXEMPT in tests/test_constitution_on_every_prompt.py, which checks that
#: each exempt call site wraps itself in `exempt(...)`.
EXEMPT = {
    "moderation": "classifier that returns category labels for a child's message; never speaks as Bede",
    "content_screen": "classifier that returns a picture's kind and safety labels; never speaks as Bede",
    "campus_safety_classifier": "the campus turn's {\"safe\": bool} classifier; never speaks as Bede",
    "page_reader": "copies the words and marks on a photographed page; judges nothing, never speaks as Bede",
    "quiz_answer_check": "answers a drafted quiz blind, only to compare with the draft's key",
    "parent_draft": "drafts one message in the parent's own voice for the parent to edit; never speaks to a child",
    "provider_check": "a parent-pressed one-word request that only checks a provider answers",
    "safeguarding_handoff": "classifier that returns whether a child names a parent as the cause of harm; never speaks as Bede",
    "contextual_safety": "classifier that returns safety labels for a conversation; never speaks as Bede",
}

_exempt_name: contextvars.ContextVar = contextvars.ContextVar("constitution_exempt", default=None)


class ConstitutionNotCarriedError(RuntimeError):
    """A model call was refused because its system prompt lacked the constitution."""


@contextlib.contextmanager
def exempt(name: str) -> Iterator[None]:
    """Mark the calls made inside this block as one of the named exemptions."""
    if name not in EXEMPT:
        raise ValueError(f"{name!r} is not a named constitution exemption")
    token = _exempt_name.set(name)
    try:
        yield
    finally:
        _exempt_name.reset(token)


def system_text(system: Any) -> str:
    """The outgoing system prompt as one string (a string, or a list of blocks)."""
    if isinstance(system, str):
        return system
    if isinstance(system, (list, tuple)):
        return "\n".join(
            b if isinstance(b, str) else str(b.get("text", "")) if isinstance(b, dict) else str(getattr(b, "text", ""))
            for b in system
        )
    return ""


def _required() -> str:
    from services.ai_service import _constitution_preamble
    return _constitution_preamble()


def check(kwargs: dict) -> None:
    """Raise ConstitutionNotCarriedError unless this call carries the
    constitution or is inside a named exemption."""
    if _exempt_name.get() is not None:
        return
    if _required() in system_text(kwargs.get("system")):
        return
    log.error("Model call refused: its system prompt does not carry the constitution")
    try:
        from core.audit import AuditEvent, log_event_nowait
        log_event_nowait(
            AuditEvent.CONSTITUTION_REFUSED, role="system", success=False,
            detail=f"model call refused before sending; model={str(kwargs.get('model', ''))[:60]}",
        )
    except Exception:  # auditing must never turn a refusal into a send
        log.exception("Could not audit a refused model call")
    raise ConstitutionNotCarriedError(
        "This request does not carry Bede's constitution, so it was not sent."
    )


class _GatedMessages:
    """Stands in for `client.messages`: checks, then delegates."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def stream(self, **kwargs: Any) -> Any:
        check(kwargs)
        return self._inner.stream(**kwargs)

    async def create(self, **kwargs: Any) -> Any:
        check(kwargs)
        return await self._inner.create(**kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def gate_messages(client: Any) -> Any:
    """Install the gate on a client's `.messages` (in place, once) and return
    the same client, so isinstance checks on the real adapter class still hold."""
    if not isinstance(client.messages, _GatedMessages):
        client.messages = _GatedMessages(client.messages)
    return client
