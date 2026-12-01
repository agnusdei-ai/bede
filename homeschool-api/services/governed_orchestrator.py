"""Server-enforced teacher review of a recommendation.

A pure core component: no HTTP routes, database writes or model calls.
Callers provide a server-authoritative authorization function and durable
audit/persistence adapters (routers/pilot_journey.py does).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Awaitable, Callable
import uuid


class Decision(str, Enum):
    APPROVE = "approve"
    EDIT = "edit"
    REJECT = "reject"


@dataclass(frozen=True)
class Scope:
    campus_id: str
    learner_id: str
    educator_id: str


@dataclass(frozen=True)
class Evidence:
    source_id: str
    summary: str


@dataclass(frozen=True)
class Recommendation:
    text: str
    evidence: tuple[Evidence, ...]
    proposal_id: str = field(default_factory=lambda: str(uuid.uuid4()))


Authorize = Callable[[Scope, str], Awaitable[bool]]
Audit = Callable[[Scope, str, str], Awaitable[None]]


async def review_recommendation(
    scope: Scope,
    proposal: Recommendation,
    decision: Decision,
    *,
    authorize: Authorize,
    persist: Callable[[Scope, Recommendation, Decision], Awaitable[None]],
    audit: Audit,
) -> None:
    """Enforce approval on server; persistence and audit must be durable adapters."""
    if not isinstance(decision, Decision):
        raise ValueError("invalid teacher decision")
    if not all((scope.campus_id, scope.learner_id, scope.educator_id)):
        raise ValueError("immutable scope identifiers required")
    if not proposal.proposal_id or not proposal.text.strip():
        raise ValueError("recommendation identity and text required")
    if not proposal.evidence or any(not e.source_id for e in proposal.evidence):
        raise ValueError("recommendation must cite evidence")
    if not await authorize(scope, "review_recommendation"):
        await audit(scope, proposal.proposal_id, "blocked:authorization")
        raise PermissionError("educator cannot review this learner")
    await persist(scope, proposal, decision)
    await audit(scope, proposal.proposal_id, f"teacher:{decision.value}")
