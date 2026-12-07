"""A session reference: which sign-in a piece of work belongs to.

Phase 1 of the mastery trace (docs/DECISIONS.md entry 56) links each
code-checked answer and recitation observation to the session it came from,
so a grown-up can read a per-session summary and, in phase 2, follow a
mastery area back to its sessions.

The reference is a keyed hash (HMAC-SHA256 under SECRET_KEY) of the token's
own claims: stable across a page reload, different for each new sign-in, and
never the token or anything a reader could turn back into one. It is the
same set of claims `routers/k2_practice.sign_in_key` digests, so "one
sign-in" means the same thing for the practice limits and for the summary.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from typing import Optional

from core.config import settings

_CLAIMS = ("role", "sub", "learner", "device_id", "iat", "exp")
_DOMAIN = b"bede-session-ref|v1|"
#: The shape every stored reference has; anything else is ignored on read.
REF_PATTERN = re.compile(r"^[0-9a-f]{24}$")


def session_ref(auth: dict) -> str:
    """The reference for the sign-in this token belongs to."""
    parts = "|".join(str(auth.get(k, "")) for k in _CLAIMS)
    return hmac.new(settings.secret_key.encode(), _DOMAIN + parts.encode(), hashlib.sha256).hexdigest()[:24]


#: Only a family's own sign-ins are traced. The demo, educators (school
#: rollout is out of scope) and transient roles never get a reference.
TRACED_ROLES = ("parent", "child")


def trace_ref(auth: dict) -> Optional[str]:
    """The reference when the mastery trace is collecting and this is a
    family sign-in, else None, so a caller can pass it straight through and
    write nothing new otherwise. Always computed from the authenticated
    token on the server, never taken from a request."""
    from core import trace_state

    if auth.get("role") not in TRACED_ROLES or not trace_state.enabled():
        return None
    return session_ref(auth)


# The lesson turn's reference, for writes deep inside the tutoring stream
# (lesson check-ins reach the ledger through many helpers). Set by
# routers/tutor.py for a parent or child turn while the trace is on; a
# ContextVar is copied into the tasks the stream runs in, and is None
# everywhere else, so nothing changes when the trace is off.
from contextvars import ContextVar  # noqa: E402

_current: ContextVar[Optional[str]] = ContextVar("bede_session_ref", default=None)


def set_current(ref: Optional[str]) -> None:
    _current.set(ref)


def current() -> Optional[str]:
    return _current.get()
