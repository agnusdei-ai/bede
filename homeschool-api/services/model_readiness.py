"""Whether Bede can reach the model that teaches a lesson, right now.

Before this, "ready" meant "the database answers": GET /health checked only
Postgres, so six running containers and a green health check could sit in
front of a model server that was stopped, unreachable from the containers,
or no longer serving the configured model. Every lesson then failed with
"let a grown-up know", and nothing an adult looked at said why.

This module holds one answer, kept current by `run()`:

  state   "ready" | "not_ready" | "fallback" | "checking" | "not_checked"
  reason  None, or one code from REASONS (no host, model name, address or
          exception text: GET /health shows it to anyone who can reach Bede)

"fallback" means the local model is not answering but a configured cloud
provider comes after it in the effective order, so FailoverClient still
serves lessons: Bede can teach (READY_STATES), and the reason stays visible
so an adult knows the local model is down. "not_checked" means the model is a cloud provider. Its uptime is already
proved by every real turn and by FailoverClient's circuit breaker, and a
background ping there would spend tokens proving the same thing, which is
why services/adapters/router.check_local_adapter_reachable never pinged one
either. Only a local model (LOCAL_LLM_BASE_URL, and currently the primary)
is checked here.

Recovery is bounded and needs no restart: while the model is not ready the
check repeats on a short, growing interval (RETRY_SECONDS, then capped at
the last value) and goes back to READY_INTERVAL_SECONDS once it answers.
Nothing here restarts, kills or reconfigures anything: a stopped Ollama is
reported, never "fixed". The log gets one line per change of state, never
one per check, and the AI_BACKEND_FAILURE audit event (the household-wide
alert path, core/audit.py's _GLOBAL_ANOMALY_EVENTS) is written when the model
has been down for ALERT_AFTER_SECONDS (so an API that starts before Ollama
after a reboot writes nothing) and then at most once per ALERT_INTERVAL_SECONDS
while it stays down, which is the cadence the old 10-minute check alerted at.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

log = logging.getLogger("bede.model_readiness")

READY = "ready"
NOT_READY = "not_ready"
CHECKING = "checking"
NOT_CHECKED = "not_checked"
FALLBACK = "fallback"
DOWN_STATES = (NOT_READY, FALLBACK)          # the local model is not answering
READY_STATES = (READY, NOT_CHECKED, FALLBACK)  # a lesson can reach a model

REASONS = (
    "model_server_unreachable",   # nothing answered (refused, no route, no such host)
    "model_server_timeout",       # it did not answer within CHECK_TIMEOUT_SECONDS
    "model_server_error",         # it answered with an HTTP error
    "model_missing",              # it answers, but does not serve the configured model
    "model_not_chosen",           # LOCAL_LLM_MODEL is unset and it serves several models
    "check_failed",               # the check itself raised; logged by type
)

CHECK_TIMEOUT_SECONDS = 5.0
READY_INTERVAL_SECONDS = 60.0
RETRY_SECONDS = (5.0, 10.0, 20.0, 30.0)
ALERT_INTERVAL_SECONDS = 10 * 60.0
ALERT_AFTER_SECONDS = 60.0


@dataclass(frozen=True)
class Readiness:
    state: str
    reason: Optional[str] = None
    since: Optional[str] = None          # when this state began (UTC, ISO 8601)
    checked_at: Optional[str] = None     # the last completed check
    failures: int = 0                    # consecutive checks that were not ready

    def public(self) -> dict:
        """What GET /health shows: no host, model or error text."""
        out = {"state": self.state}
        if self.reason:
            out["reason"] = self.reason
        return out

    def detail(self) -> dict:
        """What a signed-in adult sees in /admin/status."""
        return {"state": self.state, "reason": self.reason, "since": self.since,
                "checked_at": self.checked_at, "failures": self.failures}


_current = Readiness(state=CHECKING)


def current() -> Readiness:
    return _current


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _set(state: str, reason: Optional[str]) -> Readiness:
    global _current
    now = _now()
    changed = (state, reason) != (_current.state, _current.reason)
    failures = 0 if state in (READY, NOT_CHECKED) else _current.failures + 1
    _current = Readiness(state=state, reason=reason,
                         since=now if changed or _current.since is None else _current.since,
                         checked_at=now, failures=failures)
    return _current


async def _probe(settings: Any) -> tuple:
    """(state, reason). Builds its own short-lived client, never the one
    lessons use, for the reason check_local_adapter_reachable gives."""
    from services.adapters import router

    if not router._is_configured("local", settings):
        return NOT_CHECKED, None
    if router.current_primary_adapter(settings) != "local":
        return NOT_CHECKED, None
    client = router._build("local", settings)
    try:
        reason = await client.model_readiness(timeout_seconds=CHECK_TIMEOUT_SECONDS)
    finally:
        # A check runs every 5-60 s; an unclosed client per check would
        # leave its connection pool open each time.
        close = getattr(getattr(client, "_openai", None), "close", None)
        if close is not None:
            try:
                await close()
            except Exception as exc:  # noqa: BLE001 - closing must not change the answer
                log.debug("model readiness: closing the check client failed (%s)", type(exc).__name__)
    if reason == READY:
        return READY, None
    from core import provider_state
    backups = [a for a in provider_state.effective_order(router._configured_order(settings)) if a != "local"]
    return (FALLBACK, reason) if backups else (NOT_READY, reason)


async def check_once(settings: Any = None,
                     probe: Optional[Callable[[Any], Awaitable[tuple]]] = None) -> Readiness:
    """Runs one check and records it. Never raises: a check that fails for
    an unexpected reason is reported as not ready (check_failed), since a
    check that cannot run cannot vouch for the model."""
    if settings is None:
        from core.config import settings as _settings
        settings = _settings
    before = _current
    try:
        state, reason = await (probe or _probe)(settings)
    except Exception as exc:  # noqa: BLE001 - reported by type only
        from core.log_redaction import exc_summary
        log.warning("Model readiness check could not run: %s", exc_summary(exc))
        state, reason = NOT_READY, "check_failed"
    after = _set(state, reason)
    if (before.state, before.reason) != (after.state, after.reason):
        if after.state == READY:
            log.info("Model readiness: ready")
        elif after.state == NOT_READY:
            log.warning("Model readiness: not ready (%s)", after.reason)
        elif after.state == FALLBACK:
            log.warning("Model readiness: local model not answering (%s); lessons use the configured backup provider", after.reason)
        elif after.state == NOT_CHECKED:
            log.info("Model readiness: the model is a cloud provider; not checked here")
    return after


def next_delay(readiness: Readiness) -> float:
    if readiness.state not in DOWN_STATES:
        return READY_INTERVAL_SECONDS
    i = max(0, min(readiness.failures - 1, len(RETRY_SECONDS) - 1))
    return RETRY_SECONDS[i]


async def run(settings: Any = None,
              sleep: Optional[Callable[[float], Awaitable[Any]]] = None,
              alert: Optional[Callable[[str], Awaitable[Any]]] = None,
              clock: Optional[Callable[[], float]] = None) -> None:
    """The background loop main.py's lifespan starts. Checks at once, then
    on next_delay(); never ends on its own (main.py's _start_background
    reports it if it ever does)."""
    import time
    clock = clock or time.monotonic
    # Looked up per call, not bound as a default, so it is the module's
    # asyncio.sleep at the time the loop runs.
    sleep = sleep or asyncio.sleep
    alert = alert or _audit_alert
    last_alert: Optional[float] = None
    down_since: Optional[float] = None
    while True:
        r = await check_once(settings)
        if r.state in DOWN_STATES:
            now = clock()
            if down_since is None:
                down_since = now
            if now - down_since < ALERT_AFTER_SECONDS:
                pass
            elif last_alert is None or now - last_alert >= ALERT_INTERVAL_SECONDS:
                last_alert = now
                try:
                    await alert(r.reason or "check_failed")
                except Exception as exc:  # noqa: BLE001
                    from core.log_redaction import exc_summary
                    log.warning("Model readiness alert not recorded: %s", exc_summary(exc))
        else:
            last_alert = None
            down_since = None
            if r.state == READY:
                # At most hourly, and only ever a notice for an adult.
                from services import ollama_version
                await ollama_version.refresh_if_due(settings)
        await sleep(next_delay(r))


async def _audit_alert(reason: str) -> None:
    from core.audit import AuditEvent, log_event
    await log_event(AuditEvent.AI_BACKEND_FAILURE, success=False,
                    detail=f"cause=health_check adapter=local reason={reason}")


def _reset_for_tests(state: Readiness = Readiness(state=CHECKING)) -> None:
    global _current
    _current = replace(state)
