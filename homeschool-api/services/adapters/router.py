"""Adapter router — which concrete provider backs ai_service's `_client`.

Two entry points:

* `get_default_client()` — called once at ai_service import time, it resolves a
  single concrete adapter (exactly today's behavior: one object assigned to
  `_client`). This is what keeps the ~20 tests that
  `patch.object(ai_service._client.messages, "stream", ...)` working unchanged —
  whatever concrete adapter is resolved, it exposes the identical `.messages`
  surface.

* `resolve_with_failover()` — the Phase-6 continuity helper. Returns a
  `FailoverClient` presenting the same `.messages` surface but trying each
  configured adapter in order, tripping a short in-memory circuit breaker on a
  provider that returns auth/rate-limit/connection errors so a downed provider
  isn't retried on every request. Call sites may opt into it; it is deliberately
  NOT the default `_client` so the single-client test contract stays intact.

* `resolve_local_only()` — a fail-closed resolver that ALWAYS returns the
  local adapter, never any other configured provider, regardless of
  BEDE_ADAPTER_ORDER/BEDE_FORCE_ADAPTER/any live DB override. Raises
  `LocalAdapterUnavailableError` rather than falling back when `local` isn't
  configured. Exists for docs/LOCUTO_CONNECTOR_DECISIONS.md's first packet:
  a capability handling content from outside Bede's own process must never
  be able to reach a commercial model API through this codebase's ordinary
  adapter routing.

## The account-closure scenario this exists for

The whole refactor's trigger case is "we can no longer rely on Anthropic at
all" (account closed/denied). So the default order is deliberately
`local,anthropic`, NOT `anthropic`:

* `local` (a self-hosted Ollama or vLLM server, docs/DECISIONS.md entry 43, via
  the OpenAI-compatible adapter) is the practical primary.
* `anthropic` is kept in the code and last in the order so access can be
  restored instantly by re-adding it, but the router NEVER requires
  `anthropic_api_key` to be set or valid in order to start up or serve — an
  adapter that isn't configured is simply skipped.

An adapter is "configured" when the credentials it needs are present:
`local` needs `local_llm_base_url`; `anthropic` needs `anthropic_api_key`;
`openai`/`mistral` need their API key. The router picks the FIRST configured
adapter in the order. Because a deployment that has lost Anthropic access sets
`LOCAL_LLM_BASE_URL`, `local` wins there; a legacy deployment that only has
`ANTHROPIC_API_KEY` set (and the test suite) falls through to `anthropic`.

`openai`/`mistral` are supported secondaries but are intentionally kept OUT of
the zero-config default order: `openai_api_key` already exists in this codebase
for OpenAI **TTS** (services/voice_synthesis.py), and auto-selecting the OpenAI
**chat** adapter merely because a TTS key is present would silently reroute the
tutor. Operators add them explicitly, e.g. `BEDE_ADAPTER_ORDER=local,openai,anthropic`.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from core.config import settings as _global_settings
from core import provider_state
from core.coppa_provider_policy import (approved_provider, enforcement_enabled,
                                        require_qualified_local_endpoint)
from .anthropic_adapter import build_anthropic_client
from .provider_errors import classify
from .context_guard import LocalContextError
from .openai_compatible_adapter import OpenAICompatibleClient

log = logging.getLogger(__name__)

# Mistral's OpenAI-compatible endpoint. OpenAI itself needs no base_url (the SDK
# default); vLLM/local uses whatever LOCAL_LLM_BASE_URL points at.
_MISTRAL_BASE_URL = "https://api.mistral.ai/v1"

_KNOWN_ADAPTERS = ("local", "openai", "mistral", "anthropic")

# Public alias — routers/admin.py's AI-provider switcher needs the known-name
# list and a "what's actually configured right now" helper without reaching
# into this module's underscore-prefixed internals.
KNOWN_ADAPTERS = _KNOWN_ADAPTERS


def configured_adapters(settings: Any = _global_settings) -> List[str]:
    """Which adapters currently have credentials configured, in
    KNOWN_ADAPTERS order (not preference order) — what the parent UI shows
    as selectable in the AI-provider switcher (core/provider_state.py)."""
    return [name for name in _KNOWN_ADAPTERS if _is_configured(name, settings) and approved_provider(name)]


def preference_order(settings: Any = _global_settings) -> List[str]:
    """Public alias for the effective env preference order (honors a
    BEDE_FORCE_ADAPTER pin) — what routers/admin.py shows as the baseline
    before any DB override (core/provider_state.py) reorders it."""
    return _order(settings)


def _order(settings: Any) -> List[str]:
    """Effective adapter order. A non-empty BEDE_FORCE_ADAPTER overrides the
    order/failover entirely (a manual pin to one provider)."""
    if getattr(settings, "bede_offline_installation", False):
        return ["local"]
    forced = (settings.bede_force_adapter or "").strip()
    if forced:
        return [forced]
    return [x.strip() for x in settings.bede_adapter_order.split(",") if x.strip()]


def _is_configured(name: str, settings: Any) -> bool:
    if getattr(settings, "bede_offline_installation", False) and name != "local":
        return False
    if name == "anthropic":
        return bool(settings.anthropic_api_key)
    if name == "local":
        return bool(settings.local_llm_base_url)
    if name == "openai":
        return bool(settings.openai_api_key)
    if name == "mistral":
        return bool(settings.mistral_api_key)
    return False


def _build(name: str, settings: Any) -> Any:
    if getattr(settings, "bede_offline_installation", False):
        if name != "local":
            raise PermissionError("Offline installations cannot use a cloud model adapter")
        from core.offline_boundary import validate_local_model_url
        validate_local_model_url(settings.local_llm_base_url)
    if not approved_provider(name):
        raise PermissionError("COPPA provider qualification required")
    if name == "anthropic":
        return build_anthropic_client(
            settings.anthropic_api_key, getattr(settings, "anthropic_workspace_id", "")
        )
    if name == "local":
        require_qualified_local_endpoint(settings.local_llm_base_url)
        return OpenAICompatibleClient(
            base_url=settings.local_llm_base_url,
            api_key=settings.local_llm_api_key,
            model=settings.local_llm_model,
            strict_local_transport=enforcement_enabled() or getattr(settings, "bede_offline_installation", False),
            # An unset LOCAL_LLM_MODEL is filled from the server's own
            # /models list when that names exactly one model, and is a
            # configuration error otherwise (openai_compatible_adapter.py).
            discover_model=True,
            # A model that thinks before answering can spend a short reply's
            # whole budget thinking; LOCAL_LLM_THINKING_OFF_VIA says how to
            # ask this server not to (empty sends nothing).
            thinking_off_via=getattr(settings, "local_llm_thinking_off_via", ""),
            # Every request is checked against the context the server
            # actually loaded before the model sees it (context_guard.py).
            context_guard=True,
        )
    if name == "openai":
        return OpenAICompatibleClient(
            base_url="",  # SDK default → api.openai.com
            api_key=settings.openai_api_key,
            model=settings.openai_model,
        )
    if name == "mistral":
        return OpenAICompatibleClient(
            base_url=_MISTRAL_BASE_URL,
            api_key=settings.mistral_api_key,
            model=settings.mistral_model,
        )
    raise ValueError(f"Unknown adapter {name!r} — expected one of {_KNOWN_ADAPTERS}")


def _configured_order(settings: Any) -> List[str]:
    return [name for name in _order(settings) if _is_configured(name, settings) and approved_provider(name)]


def current_primary_adapter(settings: Any = _global_settings) -> Optional[str]:
    """Which configured adapter is primary right now, honoring any live DB
    override (core/provider_state.py) — the same value FailoverClient.
    _live_order() would put first, ignoring circuit-breaker state (that's
    per-FailoverClient-instance and irrelevant to "who is primary" as a
    static question). None if nothing is configured. Used by main.py's
    periodic local-adapter health check to decide whether a ping is even
    worth sending."""
    order = provider_state.effective_order(_configured_order(settings))
    return order[0] if order else None


async def check_local_adapter_reachable(
    settings: Any = _global_settings, timeout_seconds: float = 5.0,
) -> Optional[bool]:
    """
    True/False if `local` is configured, currently primary, and got
    checked; None if `local` isn't configured or isn't primary right now —
    nothing worth checking (a cloud provider's uptime is already caught
    fast by real traffic plus FailoverClient's circuit breaker; a
    background health ping there would just spend tokens proving what a
    real turn already proves — see main.py's periodic health-check task).

    Builds its OWN short-lived OpenAICompatibleClient rather than reaching
    into ai_service._client's cached FailoverClient — a health check must
    never share state with, or risk interfering with, the client real
    tutoring turns actually go through.
    """
    if not _is_configured("local", settings):
        return None
    if current_primary_adapter(settings) != "local":
        return None
    client = _build("local", settings)
    return await client.is_reachable(timeout_seconds=timeout_seconds)


class LocalAdapterUnavailableError(RuntimeError):
    """Raised by resolve_local_only() when no local adapter is configured.

    Deliberately its own type rather than a bare RuntimeError: a caller must
    treat this as "the capability is unavailable right now" (the same
    fail-closed convention docs/PROVIDER_ADAPTERS.md and host-connector.md's
    own "a model-backed feature that cannot run simply stops, disclosed as
    such" already use elsewhere), never as a signal to retry against a
    different adapter."""


def resolve_local_only(settings: Any = _global_settings) -> Any:
    """Resolve a client that is ALWAYS the local adapter — never any other
    configured provider, regardless of BEDE_ADAPTER_ORDER, BEDE_FORCE_ADAPTER,
    or any live core/provider_state.py override, all of which govern ordinary
    tutoring's adapter choice and must have zero influence here.

    This exists for exactly one reason: docs/LOCUTO_CONNECTOR_DECISIONS.md's
    first packet. A capability that touches content from an external,
    non-Bede source may only ever call this resolver, never
    get_default_client()/resolve_with_failover() — so a household's general
    model configuration (which a parent can change live, at any time, for
    reasons having nothing to do with that capability) can never determine
    whether that content reaches a commercial API. Deliberately bypasses
    _order()/provider_state.effective_order() entirely rather than merely
    reordering around them, since even being LISTED in that order would let
    a future refactor of this function accidentally reintroduce a path to a
    non-local adapter.

    Raises LocalAdapterUnavailableError when `local` isn't configured —
    never falls back to any other adapter, silently or otherwise. Builds a
    fresh client on every call rather than caching one, matching
    check_local_adapter_reachable()'s own reasoning: this must never share
    state with, or be affected by, whatever client ordinary tutoring turns
    are using."""
    if not _is_configured("local", settings):
        raise LocalAdapterUnavailableError(
            "No local adapter is configured (LOCAL_LLM_BASE_URL unset) — "
            "this capability requires local-only inference and has no "
            "fallback to any other provider."
        )
    return _build("local", settings)


def get_default_client(settings: Any = _global_settings) -> Any:
    """Resolve the single concrete adapter used as ai_service._client.

    Never raises on a missing/closed Anthropic account: if the first-choice
    provider isn't configured it's skipped, and if NOTHING in the order is
    configured we still return a constructed adapter (the last one listed, or
    anthropic) so the app boots — construction is lazy and only an actual
    request would surface the misconfiguration, exactly as before."""
    if getattr(settings, "bede_offline_installation", False):
        return resolve_local_only(settings)
    order = provider_state.effective_order(_configured_order(settings)) or _order(settings)
    for name in order:
        if _is_configured(name, settings):
            log.info("Bede adapter resolved to %r (order=%s)", name, order)
            return _build(name, settings)

    fallback = order[-1] if order else "anthropic"
    log.warning(
        "No configured Bede adapter in order=%s — constructing %r unconfigured; "
        "requests will fail until credentials are set",
        order,
        fallback,
    )
    try:
        return _build(fallback, settings)
    except PermissionError:
        # A policy denial must NEVER become a fallback to an unqualified
        # external model, even when no configured adapter is available.
        raise
    except Exception as exc:
        # Preserve legacy boot behavior only when Anthropic is permitted.
        # Under school-pilot or explicit COPPA enforcement this must fail
        # closed rather than constructing an unqualified cloud client.
        if not approved_provider("anthropic"):
            raise PermissionError("COPPA provider qualification required") from exc
        return build_anthropic_client(
            settings.anthropic_api_key, getattr(settings, "anthropic_workspace_id", "")
        )


# ── Phase 6: failover router with a short in-memory circuit breaker ───────────

_FAILOVER_ERRORS: tuple = ()


def _failover_error_types() -> tuple:
    """The exception classes that should trip failover: auth (401/403), rate
    limit (429), and connection/timeout errors from the primary. Resolved lazily
    and cached so importing this module never forces `openai`/`anthropic` error
    classes to import in an Anthropic-only or offline deployment."""
    global _FAILOVER_ERRORS
    if _FAILOVER_ERRORS:
        return _FAILOVER_ERRORS
    types: List[type] = [ConnectionError, TimeoutError]
    try:
        import anthropic

        types += [
            anthropic.AuthenticationError,
            anthropic.PermissionDeniedError,
            anthropic.RateLimitError,
            anthropic.APIConnectionError,
        ]
    except (ImportError, AttributeError):  # SDK not installed, or too old to name these
        pass
    try:
        import openai

        types += [
            openai.AuthenticationError,
            openai.PermissionDeniedError,
            openai.RateLimitError,
            openai.APIConnectionError,
        ]
    except (ImportError, AttributeError):  # SDK not installed, or too old to name these
        pass
    _FAILOVER_ERRORS = tuple(types)
    return _FAILOVER_ERRORS


_REQUEST_ERRORS: tuple = ()


def _request_error_types() -> tuple:
    """400 "bad request" errors. These also move a turn to the next adapter,
    because Anthropic reports an empty account ("Your credit balance is too
    low") as a 400, so without this a Claude primary with no credit would end
    every lesson without trying the backups.

    Unlike _failover_error_types, these do NOT trip the circuit breaker. A 400
    can be about one request (an oversized picture, a malformed message), and
    marking the provider down for a minute would then refuse every other
    child's turn too. The next request simply tries the provider again."""
    global _REQUEST_ERRORS
    if _REQUEST_ERRORS:
        return _REQUEST_ERRORS
    types: List[type] = []
    try:
        import anthropic

        types.append(anthropic.BadRequestError)
    except (ImportError, AttributeError):  # SDK not installed, or too old to name it
        pass
    try:
        import openai

        types.append(openai.BadRequestError)
    except (ImportError, AttributeError):  # SDK not installed, or too old to name it
        pass
    _REQUEST_ERRORS = tuple(types)
    return _REQUEST_ERRORS



_STATUS_ERRORS: tuple = ()


def _status_error_types() -> tuple:
    """Every other answer a provider can give with an HTTP status: 402
    Payment Required (Mistral's empty account), 404 (a model the plan lacks),
    422, and 5xx outages. These used to escape the failover loop entirely, so
    the backups were never tried and the lesson said only "Something went
    wrong on my end" with no reason recorded (2026-12-03: OpenAI 429 no
    credit, then Mistral 402, on every demo turn). Caught after the two
    narrower groups above, so those keep their own handling."""
    global _STATUS_ERRORS
    if _STATUS_ERRORS:
        return _STATUS_ERRORS
    types: List[type] = []
    for module in ("anthropic", "openai"):
        try:
            types.append(__import__(module).APIStatusError)
        except (ImportError, AttributeError):  # SDK not installed, or too old to name it
            pass
    _STATUS_ERRORS = tuple(types)
    return _STATUS_ERRORS


def _status_trips_breaker(exc: BaseException) -> bool:
    """An unpaid account (402) or a provider outage (5xx) refuses every
    request, so skip that provider for the cooldown. Any other 4xx may be
    about this one request and must not refuse other children's turns."""
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and (status == 402 or status >= 500)


#: Attribute set on the exception raised when every provider failed, so the
#: lesson's error handling can tell the child "no provider could answer"
#: apart from a bug, and name each provider's reason in the audit record.
PROVIDER_FAILURES_ATTR = "bede_provider_failures"


def _attach_failures(exc: Exception, failures: List[Tuple[str, str]]) -> None:
    try:
        setattr(exc, PROVIDER_FAILURES_ATTR, tuple(failures))
    except (AttributeError, TypeError):  # an exception type that refuses attributes keeps its old behaviour
        pass


def provider_failures(exc: BaseException) -> Tuple[Tuple[str, str], ...]:
    """(provider, reason code) for each provider that refused, or () when the
    exception did not come from every provider failing."""
    return tuple(getattr(exc, PROVIDER_FAILURES_ATTR, ()) or ())

class _CircuitBreaker:
    """Per-adapter cooldown. After a provider fails, skip it for `cooldown_s`
    rather than paying its timeout on every subsequent request."""

    def __init__(self, cooldown_s: float = 60.0) -> None:
        self._cooldown_s = cooldown_s
        self._down_until: Dict[str, float] = {}

    def is_open(self, name: str) -> bool:
        import time

        until = self._down_until.get(name)
        return until is not None and time.monotonic() < until

    def trip(self, name: str) -> None:
        import time

        self._down_until[name] = time.monotonic() + self._cooldown_s

    def reset(self, name: str) -> None:
        self._down_until.pop(name, None)


async def _best_effort_failover_alert(primary: str, chosen: str) -> None:
    """Nice-to-have from the plan: tell the operator a failover happened. Uses
    the existing email_service (PARENT_EMAIL/Resend) and is fully best-effort —
    never raises, no-op if email isn't configured."""
    try:
        from services import email_service

        if not email_service.email_configured() or not _global_settings.parent_email:
            return
        html_body = (
            "<p>Bede switched AI providers automatically.</p>"
            f"<p>Primary provider <b>{primary}</b> was unavailable; now serving "
            f"from <b>{chosen}</b>. Sessions continue uninterrupted — this is an "
            "FYI so you know the primary needs attention.</p>"
        )
        await email_service.send_email(
            _global_settings.parent_email,
            subject=f"Bede failed over to {chosen}",
            html_body=html_body,
        )
    except Exception:
        log.debug("Failover alert email suppressed", exc_info=True)


#: Sampling parameters the Anthropic SDK removed from its typed signature in
#: 1.x. Passing one to messages.create()/stream() there is a TypeError raised
#: client-side, before any request goes out.
#:
#: They are translated here rather than deleted from call sites because every
#: OTHER adapter still takes them as ordinary kwargs — openai_compatible_adapter
#: reads `temperature` explicitly when it builds its request — so removing them
#: upstream would quietly drop the setting on the OpenAI, Mistral and local
#: paths to fix a problem only Anthropic has. Adapting per-adapter is what this
#: layer is for.
_SDK_REMOVED_SAMPLING_PARAMS = ("temperature", "top_p", "top_k")


def _kwargs_for(name: str, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Adapt one call's kwargs to the adapter about to serve it.

    `extra_body` is merged into the request JSON by the Anthropic SDK as-is, so
    the parameter still reaches the API and a model that honours it behaves
    exactly as before. Whether a given model honours it is a separate question
    from whether the SDK will accept the keyword.
    """
    if name != "anthropic":
        return kwargs
    present = {k: kwargs[k] for k in _SDK_REMOVED_SAMPLING_PARAMS if k in kwargs}
    if not present:
        return kwargs
    adapted = {k: v for k, v in kwargs.items() if k not in present}
    extra_body: Dict[str, Any] = dict(adapted.get("extra_body") or {})
    for key, value in present.items():
        extra_body.setdefault(key, value)
    adapted["extra_body"] = extra_body
    return adapted


class _FailoverStreamContext:
    """Opens a stream against the first healthy adapter, trying the next on an
    open-time failover error. Failover only happens BEFORE any event is yielded
    — once streaming to the child starts, switching mid-stream isn't safe."""

    def __init__(self, client: "FailoverClient", kwargs: Dict[str, Any]) -> None:
        self._client = client
        self._kwargs = kwargs
        self._active_ctx: Optional[Any] = None

    async def __aenter__(self) -> Any:
        errs = _failover_error_types()
        candidates = self._client._live_order()
        primary = candidates[0] if candidates else None
        last_exc: Optional[Exception] = None
        failures: List[Tuple[str, str]] = []
        for name in candidates:
            adapter = self._client._adapter(name)
            ctx = adapter.messages.stream(**_kwargs_for(name, self._kwargs))
            try:
                stream = await ctx.__aenter__()
            except LocalContextError as exc:
                # The local model cannot hold this request. Never move it to
                # another provider: that would send a child's lesson to a
                # cloud service because the local one was too small.
                _remember_local_refusal(exc)
                failures.append((name, exc.code))
                log.warning("Adapter %r refused the request before sending it: %s", name, exc.summary())
                _attach_failures(exc, failures)
                raise
            except errs as exc:  # type: ignore[misc]
                last_exc = exc
                self._client._breaker.trip(name)
                failures.append((name, classify(exc).code))
                log.warning("Adapter %r failed to open stream: %s (reason: %s)", name, exc, failures[-1][1])
                continue
            except _request_error_types() as exc:  # type: ignore[misc]
                last_exc = exc
                failures.append((name, classify(exc).code))
                log.warning("Adapter %r refused the request (400), trying the next: %s (reason: %s)", name, exc, failures[-1][1])
                continue
            except _status_error_types() as exc:  # type: ignore[misc]
                last_exc = exc
                if _status_trips_breaker(exc):
                    self._client._breaker.trip(name)
                failures.append((name, classify(exc).code))
                log.warning("Adapter %r answered with an error status, trying the next: %s (reason: %s)", name, exc, failures[-1][1])
                continue
            self._active_ctx = ctx
            self._client._breaker.reset(name)
            if primary is not None and name != primary:
                await _best_effort_failover_alert(primary, name)
            return stream
        if last_exc is not None:
            _attach_failures(last_exc, failures)
            raise last_exc
        raise RuntimeError("No configured Bede adapter available for streaming")

    async def __aexit__(self, *exc: Any) -> Any:
        if self._active_ctx is not None:
            return await self._active_ctx.__aexit__(*exc)
        return None


class _FailoverMessages:
    def __init__(self, client: "FailoverClient") -> None:
        self._client = client

    def stream(self, **kwargs: Any) -> _FailoverStreamContext:
        return _FailoverStreamContext(self._client, kwargs)

    async def create(self, **kwargs: Any) -> Any:
        errs = _failover_error_types()
        candidates = self._client._live_order()
        primary = candidates[0] if candidates else None
        last_exc: Optional[Exception] = None
        failures: List[Tuple[str, str]] = []
        for name in candidates:
            adapter = self._client._adapter(name)
            try:
                result = await adapter.messages.create(**_kwargs_for(name, kwargs))
            except LocalContextError as exc:
                # The local model cannot hold this request. Never move it to
                # another provider: that would send a child's lesson to a
                # cloud service because the local one was too small.
                _remember_local_refusal(exc)
                failures.append((name, exc.code))
                log.warning("Adapter %r refused the request before sending it: %s", name, exc.summary())
                _attach_failures(exc, failures)
                raise
            except errs as exc:  # type: ignore[misc]
                last_exc = exc
                self._client._breaker.trip(name)
                failures.append((name, classify(exc).code))
                log.warning("Adapter %r failed on create: %s (reason: %s)", name, exc, failures[-1][1])
                continue
            except _request_error_types() as exc:  # type: ignore[misc]
                last_exc = exc
                failures.append((name, classify(exc).code))
                log.warning("Adapter %r refused the request (400), trying the next: %s (reason: %s)", name, exc, failures[-1][1])
                continue
            except _status_error_types() as exc:  # type: ignore[misc]
                last_exc = exc
                if _status_trips_breaker(exc):
                    self._client._breaker.trip(name)
                failures.append((name, classify(exc).code))
                log.warning("Adapter %r answered with an error status, trying the next: %s (reason: %s)", name, exc, failures[-1][1])
                continue
            self._client._breaker.reset(name)
            if primary is not None and name != primary:
                await _best_effort_failover_alert(primary, name)
            return result
        if last_exc is not None:
            _attach_failures(last_exc, failures)
            raise last_exc
        raise RuntimeError("No configured Bede adapter available for create")


def local_boundary(order: List[str], settings: Any = _global_settings) -> List[str]:
    """Nothing after the local model, unless cloud fallback was authorized.

    Owner decision (docs/DECISIONS.md entry 52): a local-model failure must
    not silently route a lesson to a cloud provider. The boundary is enforced
    before the request is sent, not reported after the data has left, so the
    order is cut just after `local`: a cloud provider placed BEFORE the local
    model (a household or a parent's override that chose the cloud first) is
    a separate authorization and is kept, but nothing is tried after the
    local model fails. LOCAL_MODEL_CLOUD_FALLBACK=true restores the old
    behaviour for a household that wants a cloud backup on purpose."""
    if "local" not in order or getattr(settings, "local_model_cloud_fallback", False):
        return list(order)
    return list(order[: order.index("local") + 1])


class FailoverClient:
    """Anthropic-shaped `_client` that fails over across configured adapters.

    Presents the same `.messages.stream()`/`.messages.create()` surface as any
    single adapter, so it's a drop-in for `_client`. Adapters are built once and
    reused; a circuit breaker skips a provider that recently failed."""

    def __init__(self, settings: Any = _global_settings, cooldown_s: float = 60.0) -> None:
        self._settings = settings
        self._breaker = _CircuitBreaker(cooldown_s)
        self._built: Dict[str, Any] = {}
        self.messages = _FailoverMessages(self)

    def _adapter(self, name: str) -> Any:
        if name not in self._built:
            self._built[name] = _build(name, self._settings)
        return self._built[name]

    def _live_order(self) -> List[str]:
        """Configured adapters, reordered by any DB-set primary override
        (core/provider_state.py — live, no restart, e.g. a parent switching
        away from a degraded local model), skipping any currently in
        circuit-breaker cooldown — unless every one is cooling down, in which
        case fall back to the full (overridden) configured order rather than
        refusing service."""
        configured = local_boundary(
            provider_state.effective_order(_configured_order(self._settings)), self._settings,
        )
        live = [n for n in configured if not self._breaker.is_open(n)]
        return live or configured


_named_clients: Dict[Any, "_NamedClient"] = {}


class NamedAdapterUnavailableError(RuntimeError):
    """The one named adapter a caller asked for is not configured."""


class _NamedMessages:
    def __init__(self, name: str, adapter: Any) -> None:
        self._name = name
        self._adapter = adapter

    async def create(self, **kwargs: Any) -> Any:
        return await self._adapter.messages.create(**_kwargs_for(self._name, kwargs))


class _NamedClient:
    def __init__(self, name: str, adapter: Any) -> None:
        self.name = name
        self.messages = _NamedMessages(name, adapter)


def resolve_named(name: str, settings: Any = _global_settings) -> Any:
    """Exactly one adapter, with no failover to any other.

    For a call the user agreed to by provider name (Practice Coach asks
    "send this to OpenAI?"): failing over would send it somewhere they did
    not agree to. An error from that provider is returned, never retried
    elsewhere.
    """
    if name not in _configured_order(settings):
        raise NamedAdapterUnavailableError(f"{name!r} is not configured")
    # Built once per (settings, provider) and reused, as FailoverClient does,
    # so each request does not open a new HTTP connection pool.
    key = (id(settings), name)
    if key not in _named_clients:
        _named_clients[key] = _NamedClient(name, _build(name, settings))
    return _named_clients[key]


def resolve_with_failover(settings: Any = _global_settings) -> FailoverClient:
    return FailoverClient(settings)


# ── Parent-run check: does each configured provider actually answer? ─────────
#
# A backup nobody has seen answer is not a backup: on 2026-11-17 the demo's
# Mistral and Claude backups were both unable to answer, and nothing showed it
# until OpenAI ran out of credit. This sends each configured provider the
# smallest possible request, on a parent's button press only (each call is a
# real, billed request, so it never runs on a schedule), and says in plain
# words what each answered. Fresh clients are built per check so it shares no
# state, and no circuit-breaker trip, with the client real lessons use.

CHECK_TIMEOUT_SECONDS = 20.0
_CHECK_PROMPT = "Reply with the single word OK."


# The last local lesson stopped because its context could not be shown to fit,
# kept in memory so Setup's "Check" can tell the adult what happened and when
# it is fixed. Only codes and token counts, never the request.
_last_local_refusal: Optional[Dict[str, Any]] = None


def _remember_local_refusal(exc: LocalContextError) -> None:
    global _last_local_refusal
    _last_local_refusal = {"code": exc.code, "reason": exc.reason,
                           "needed": exc.needed, "loaded": exc.loaded}


def _cloud_after_local(settings: Any) -> List[str]:
    """Configured cloud adapters the local-only boundary now keeps a local
    lesson from moving to (empty when the household allowed it on purpose)."""
    if getattr(settings, "local_model_cloud_fallback", False):
        return []
    order = [n for n in preference_order(settings) if n in configured_adapters(settings)]
    if "local" not in order:
        return []
    return order[order.index("local") + 1:]


async def _local_check(client: Any, settings: Any) -> Optional[Dict[str, Any]]:
    """After the tiny probe answered: report a lesson that was stopped for its
    context until the model is loaded with enough, so the adult who fixes it
    can see that it is fixed."""
    global _last_local_refusal
    refusal = _last_local_refusal
    if refusal is None:
        return None
    if refusal["code"] != "context_too_small":
        # The probe went through the same check and passed, so the server can
        # be verified again.
        _last_local_refusal = None
        return None
    needed, before = refusal.get("needed"), refusal.get("loaded")
    # Enough is what the lesson needed; when the server refused without a
    # count, more than it had loaded then.
    enough = needed or (before + 1 if before else None)
    guard = getattr(client, "_context_guard", None)
    loaded = None
    if guard is not None:
        try:
            loaded = await guard.loaded_context(await client._resolved_model())
        except Exception:
            loaded = None
    if enough is None or (loaded is not None and loaded >= enough):
        # Fixed, or nothing to compare: the next lesson that does not fit is
        # recorded again.
        _last_local_refusal = None
        if enough is not None:
            return None
    from .provider_errors import message_for
    shown = loaded if loaded is not None else before
    if needed:
        detail = f"The last lesson that stopped needed {needed} tokens of context"
    else:
        detail = "The last lesson that stopped needed more context than the model had"
    detail += f"; the model is loaded with {shown}." if shown is not None else "."
    return {"ok": False, "code": "context_too_small", "message": message_for("context_too_small"),
            "detail": detail}


async def check_providers(settings: Any = _global_settings) -> List[Dict[str, Any]]:
    import asyncio

    async def one(name: str) -> Dict[str, Any]:
        try:
            client = _build(name, settings)
            await asyncio.wait_for(
                client.messages.create(**_kwargs_for(name, {
                    "model": settings.tutor_model,
                    "max_tokens": 5,
                    "messages": [{"role": "user", "content": _CHECK_PROMPT}],
                })),
                timeout=CHECK_TIMEOUT_SECONDS,
            )
        except Exception as exc:  # every failure is reported, none is raised
            problem = classify(exc if not isinstance(exc, asyncio.TimeoutError) else TimeoutError())
            log.warning("Provider check: %r failed (%s)", name, problem.code)
            return {"provider": name, "ok": False, "code": problem.code,
                    "message": problem.message, "detail": problem.detail}
        if name == "local":
            stopped = await _local_check(client, settings)
            if stopped is not None:
                return {"provider": name, **stopped}
        return {"provider": name, "ok": True, "code": "ok",
                "message": _provider_ok_message(), "detail": ""}

    names = configured_adapters(settings)
    results = list(await asyncio.gather(*(one(n) for n in names)))
    kept_from = _cloud_after_local(settings)
    if kept_from:
        # An installation that used to fall back to a cloud provider learns
        # why lessons now stop instead, and how to allow it on purpose.
        for r in results:
            if r["provider"] == "local":
                r["message"] = (r["message"] + " Bede keeps lessons on the local model and no longer "
                                "moves one to " + ", ".join(kept_from) + " on its own when the local "
                                "model cannot take it. To allow that on purpose, set "
                                "LOCAL_MODEL_CLOUD_FALLBACK=true.")
    return results


def _provider_ok_message() -> str:
    from .provider_errors import message_for
    return message_for("ok")
