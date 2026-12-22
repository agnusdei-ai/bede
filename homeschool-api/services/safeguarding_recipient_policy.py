"""Inactive, pure eligibility policy for future safeguarding routing.

Inputs must be trusted, code-provided records, independently reviewed for
the applicable concern. Neither model output nor a person's message grants
authority to construct or update them. UUIDs are opaque references, not
addresses or names. This module does not send, resolve, or select a route.

An eligible route is not proof of delivery or of a person's safety. Existing
safeguarding and notification paths do not call this module.
"""
from dataclasses import dataclass
from enum import Enum
from uuid import UUID


class Context(Enum):
    HOUSEHOLD_CHILD = "household_child"
    INSTITUTIONAL_CHILD = "institutional_child"
    PRIVATE_ADULT_SANDBOX = "private_adult_sandbox"
    INSTITUTIONAL_ADULT = "institutional_adult"


class RouteScope(Enum):
    HOUSEHOLD = "household"
    INSTITUTIONAL = "institutional"


class PersonStatus(Enum):
    NOT_IMPLICATED = "not_implicated"
    IMPLICATED = "implicated"
    UNKNOWN = "unknown"


class Outcome(Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class RouteRecord:
    route_id: UUID
    person_id: UUID
    scope: RouteScope
    identity_verified: bool
    independently_reviewed: bool
    person_status: PersonStatus


@dataclass(frozen=True)
class InstitutionalAdultPolicy:
    adopted: bool
    independently_reviewed: bool


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    eligible_route_ids: tuple[UUID, ...] = ()


_UNAVAILABLE = Decision(Outcome.UNAVAILABLE)


def decide(
    context: Context,
    routes: tuple[RouteRecord, ...],
    *,
    institutional_adult_policy: InstitutionalAdultPolicy | None = None,
) -> Decision:
    """Return all eligible opaque route IDs, without choosing between them.

    Unknown, contradictory, malformed, or absent inputs fail closed. If
    multiple alternatives qualify, their sorted IDs do not express priority;
    any future caller needs its own explicit reviewed selection policy.
    """
    if not isinstance(context, Context) or type(routes) is not tuple:
        return _UNAVAILABLE
    if context is Context.PRIVATE_ADULT_SANDBOX:
        return _UNAVAILABLE
    if context is Context.INSTITUTIONAL_ADULT:
        policy = institutional_adult_policy
        if (
            type(policy) is not InstitutionalAdultPolicy
            or policy.adopted is not True
            or policy.independently_reviewed is not True
        ):
            return _UNAVAILABLE

    scope = (
        RouteScope.HOUSEHOLD
        if context is Context.HOUSEHOLD_CHILD
        else RouteScope.INSTITUTIONAL
    )
    seen_routes: set[UUID] = set()
    statuses: dict[UUID, set[PersonStatus]] = {}
    for route in routes:
        if (
            type(route) is not RouteRecord
            or type(route.route_id) is not UUID
            or not route.route_id.int
            or type(route.person_id) is not UUID
            or not route.person_id.int
            or not isinstance(route.scope, RouteScope)
            or type(route.identity_verified) is not bool
            or type(route.independently_reviewed) is not bool
            or not isinstance(route.person_status, PersonStatus)
            or route.route_id in seen_routes
        ):
            return _UNAVAILABLE
        seen_routes.add(route.route_id)
        statuses.setdefault(route.person_id, set()).add(route.person_status)

    eligible = tuple(sorted(
        (
            route.route_id for route in routes
            if route.scope is scope
            and route.identity_verified is True
            and route.independently_reviewed is True
            and statuses[route.person_id] == {PersonStatus.NOT_IMPLICATED}
        ),
        key=lambda route_id: route_id.int,
    ))
    return Decision(Outcome.AVAILABLE, eligible) if eligible else _UNAVAILABLE
