"""
Security middleware stack applied in order:

1. ExfiltrationGuard    — blocks download endpoints, caps response size, strips embedding arrays
2. SecurityHeadersMiddleware — CSP, HSTS, X-Frame-Options, no-sniff, no-cache on API
3. RateLimitMiddleware  — per-IP sliding-window counter (auth routes stricter)
4. FingerprintValidator — validated inside route handlers, not middleware (needs JWT parse)

None of these can be disabled by env var or request header.

InstanceIdHeaderMiddleware (below) is not part of that security stack — it's
a diagnostic, scoped narrowly to the voice-stream endpoints. See
core/instance_id.py for why it exists.

LoggingCORSMiddleware (below) is Starlette's CORSMiddleware with the same
behaviour, plus a log line saying why a cross-origin request was refused.
See docs/DIAGNOSTICS.md.
"""

import hashlib
import json
import logging
import re
import time
from bisect import bisect_right
from collections import defaultdict
from typing import Callable

from fastapi import Request, Response
from starlette.datastructures import Headers
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.types import Receive, Scope, Send
from starlette.responses import JSONResponse

from core import instance_id, license_state
from core.audit import AuditEvent, log_event
from core.config import settings
from core.security_alerts import alert_blocked_access

# ── Rate limiting ─────────────────────────────────────────────────────────────
# Sliding window: a sorted list of timestamps per (ip, bucket), trimmed from
# the front.
#
# The previous implementation rebuilt the ENTIRE window on every request:
#
#     _rate_windows[key] = [t for t in window if t > cutoff]
#
# — O(limit) Python-level comparisons plus a fresh list allocation, per
# request, ahead of every route handler. Measured on the dev machine: 0.8
# us/call at limit=20, 2.4 at 120, 9.8 at 600, 38.3 at 3000, i.e. linear in
# the configured limit. A Raspberry Pi (docs/PARENT_SETUP.md's target
# hardware) is several times slower again, and the api bucket already
# defaults to 120/min.
#
# time.monotonic() is non-decreasing, so each window is inherently sorted and
# expired entries are always a prefix. bisect finds the cut point in
# O(log n) and a single slice-delete drops them in one memmove — 0.135
# us/call, flat across every limit above (~18x faster at the default, ~280x
# at 3000).
#
# A deque with popleft benchmarks slightly faster still (0.094 us) but costs
# ~760 bytes per key versus a list's ~64, because it preallocates a block.
# That trade is wrong for this deployment: the public demo sees many distinct
# source addresses making one or two requests each, so keys are overwhelmingly
# sparse — 50,000 of them cost 36 MB as deques against 3 MB as lists, on a
# device that may have 1-2 GB in total. A 0.04 us difference is not worth 12x
# the memory here.
_rate_windows: dict[tuple[str, str], list[float]] = defaultdict(list)

# Idle (ip, bucket) entries were never removed — 50,000 distinct IPs held
# 50,000 dict entries and ~10 MB indefinitely, on a device that may only have
# 1-2 GB total. Reachable on the public demo, which is internet-facing and
# sees arbitrary source addresses. Swept lazily on a request rather than by a
# background task: no new moving parts, and the sweep only runs once every
# few minutes regardless of traffic.
_SWEEP_INTERVAL_SECONDS = 300
_last_sweep = 0.0
# Sweeping uses the widest window any caller has actually asked for, so a
# bucket configured with a longer window than another can never have live
# entries evicted by a sweep triggered on a shorter one. Evicting a live
# window would silently reset an attacker's progress toward a limit, which
# is a security weakening, not just a correctness bug.
_max_window_seen = 60.0

# Per-minute limits come from settings (RATE_LIMIT_*_PER_MINUTE env vars —
# see core/config.py), so an operator expecting a crowd behind one shared IP
# can raise them from the deployment dashboard instead of editing code.
# Defaults: auth 10, api 120, voice 20, voice_stream_session 120, speak 240 per IP per minute.

# Matches the sub-resource calls of an already-started streaming-transcription
# session — POST /voice/stream/{id}/chunk, POST /voice/stream/{id}/finish,
# GET /voice/stream/{id}/events — but not POST /voice/stream/start itself
# (no session id segment there), which stays in the stricter "voice" bucket
# as the real new-attempt signal. See the dispatch() comment below.
_VOICE_STREAM_SESSION_PATH = re.compile(r"/voice/stream/[^/]+/(chunk|finish|events)$")

# Read-only status checks under /auth/ that every page load makes: the
# session check AppShell runs on every mount, the login screen's language
# and educator-mode lookups, and the elevation status. They prove nothing
# about a credential, so they belong in the general "api" bucket, not the
# 10-a-minute "auth" bucket that exists to slow password guessing. Before
# this, a child who signed in and reloaded twice inside a minute was sent
# back to sign-in by a 429 on their own session check (found by the
# capacity smoke run, docs/CAPACITY.md). GET only: every credential attempt
# (POST /auth/login, /auth/elevate, /auth/educator-login, ...) stays in "auth".
_AUTH_READ_ONLY_STATUS_PATH = re.compile(r"/auth/(validate|locales|educator-mode|elevate|adult/status|sign-in-state)$")


def _sweep_idle_windows(now: float) -> None:
    """Drop (ip, bucket) entries with no live timestamps left.

    Provably equivalent to leaving them: a window whose NEWEST entry is
    already older than the widest window in use has zero live entries, so it
    would purge to empty on its next access anyway. Deleting it early only
    reclaims the memory sooner — it can never reset a limit that was still
    counting."""
    global _last_sweep
    _last_sweep = now
    cutoff = now - _max_window_seen
    stale = [key for key, window in _rate_windows.items() if not window or window[-1] <= cutoff]
    for key in stale:
        del _rate_windows[key]


def _check_rate(ip: str, bucket: str, limit: int, window_sec: int = 60) -> bool:
    """Returns True if the request is allowed.

    Amortized O(1) per call — see the module-level note on why this matters
    on the target hardware. Semantics are unchanged from the original list
    implementation: a request at or over the limit is refused and NOT
    recorded, so a client hammering a limit can't push its own window
    forward and extend the block indefinitely."""
    global _max_window_seen
    now = time.monotonic()

    if window_sec > _max_window_seen:
        _max_window_seen = float(window_sec)
    if now - _last_sweep > _SWEEP_INTERVAL_SECONDS:
        _sweep_idle_windows(now)

    window = _rate_windows[(ip, bucket)]
    cutoff = now - window_sec
    expired = bisect_right(window, cutoff)
    if expired:
        del window[:expired]

    if len(window) >= limit:
        return False
    window.append(now)
    return True


def reset_rate_limiter() -> None:
    """Clear all rate-limit state. For tests — module-level state is shared
    across every app instance in a test session, so one test's requests can
    otherwise push another over its limit. Exported rather than having tests
    reassign `_rate_windows` directly, so the container type stays an
    implementation detail."""
    global _last_sweep, _max_window_seen
    _rate_windows.clear()
    _last_sweep = 0.0
    _max_window_seen = 60.0


# ── Blocked response patterns (non-exfiltration) ────────────────────────────
# These patterns must not appear in any API response body
_BLOCKED_PATTERNS = [
    re.compile(r'"embedding"\s*:\s*\['),       # raw voice embedding arrays
    re.compile(r'"data_key"'),                  # encryption key material
    re.compile(r'"device_salt"'),
    re.compile(r'SAGE[\x00-\xFF]{4}'),          # encrypted file magic in response
]

# Endpoints that could return large binary blobs are blocked at route level,
# but we double-check here
_BLOCKED_ENDPOINTS = {"/export", "/download", "/dump", "/backup", "/debug"}

_MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MB hard cap on API responses


class ExfiltrationGuard(BaseHTTPMiddleware):
    """Prevent any path that could exfiltrate stored data."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path.rstrip("/").lower()

        # Block known exfiltration endpoints unconditionally
        for blocked in _BLOCKED_ENDPOINTS:
            if blocked in path:
                await log_event(
                    AuditEvent.SUSPICIOUS_REQUEST,
                    ip=request.client.host if request.client else "unknown",
                    user_agent=request.headers.get("user-agent", ""),
                    success=False,
                    detail=f"Blocked endpoint: {path}",
                )
                await alert_blocked_access("prohibited_endpoint", request.client.host if request.client else "unknown")
                return JSONResponse({"detail": "Not found"}, status_code=404)

        response = await call_next(request)

        # For streaming (SSE tutor) don't buffer — just add headers
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Cache-Control"] = "no-store"
            return response

        # Buffer and inspect JSON responses
        body = b""
        async for chunk in response.body_iterator:
            body += chunk
            if len(body) > _MAX_RESPONSE_BYTES:
                await log_event(
                    AuditEvent.SUSPICIOUS_REQUEST,
                    ip=request.client.host if request.client else "unknown",
                    success=False,
                    detail=f"Response too large: {path}",
                )
                return JSONResponse({"detail": "Response too large"}, status_code=500)

        # Scan for blocked patterns in JSON responses
        if "application/json" in response.headers.get("content-type", ""):
            text = body.decode("utf-8", errors="replace")
            for pattern in _BLOCKED_PATTERNS:
                if pattern.search(text):
                    await log_event(
                        AuditEvent.SUSPICIOUS_REQUEST,
                        ip=request.client.host if request.client else "unknown",
                        success=False,
                        detail=f"Blocked pattern in response: {path}",
                    )
                    await alert_blocked_access("sensitive_response", request.client.host if request.client else "unknown")
                    return JSONResponse(
                        {"detail": "Response blocked by data policy"}, status_code=500
                    )

        # Enforce inline-only, no attachment downloads
        headers = dict(response.headers)
        headers.pop("content-disposition", None)
        headers["content-disposition"] = "inline"
        headers["x-content-type-options"] = "nosniff"

        return Response(
            content=body,
            status_code=response.status_code,
            headers=headers,
            media_type=response.media_type,
        )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach strict security headers to every response."""

    # Content-Security-Policy: self-only, no inline scripts or eval
    _CSP = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "   # Tailwind needs inline styles
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        # blob: for recorded audio; data: for useTextToSpeech.ts's silent-WAV
        # iOS audio unlock — without data: Bede goes mute on iPad.
        "media-src 'self' blob: data:; "
        "worker-src 'self' blob:; "
        "frame-ancestors 'none'; "
        "form-action 'self'; "
        "base-uri 'self';"
    )

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)

        h = response.headers
        h["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
        h["X-Frame-Options"] = "DENY"
        h["X-Content-Type-Options"] = "nosniff"
        h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = (
            "camera=(), geolocation=(), payment=(), usb=(), "
            "microphone=(self)"  # microphone allowed only for voice auth
        )
        h["Content-Security-Policy"] = self._CSP
        h["Cache-Control"] = "no-store, no-cache, must-revalidate"
        h["Pragma"] = "no-cache"
        # Prevent MIME type sniffing on API responses
        h["X-Permitted-Cross-Domain-Policies"] = "none"
        # Remove server fingerprinting
        if "server" in h:
            del h["server"]
        if "x-powered-by" in h:
            del h["x-powered-by"]

        return response


class InstanceIdHeaderMiddleware(BaseHTTPMiddleware):
    """
    Diagnostic only — see core/instance_id.py for the full rationale.
    Deliberately scoped to `/voice/stream/*` rather than every response:
    this answers one narrow question (did start/chunk/finish for the same
    session land on the same process?), not a general fingerprinting
    surface — SecurityHeadersMiddleware just above goes out of its way to
    STRIP server-identifying headers everywhere else, and adding a new one
    globally would cut against that on a deployment (the public demo) any
    visitor can reach.

    Applied on every outcome, success or failure — the 404 case ("Unknown or
    finished streaming session") is the one this actually needs to catch: a
    session that started on one instance and then hit a DIFFERENT instance
    for its next call reads, from a single process's own logs, identically
    to a session that never existed. Runs after the route handler (whether
    it returned normally or raised HTTPException — either way `call_next`
    hands back a fully-formed Response), so it always has a real response to
    stamp.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        if request.url.path.startswith("/voice/stream/"):
            response.headers["X-Bede-Instance"] = instance_id.INSTANCE_ID
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP sliding-window rate limiter."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        ip = request.client.host if request.client else "0.0.0.0"
        path = request.url.path

        if path.rstrip("/") == "/inquiries" and request.method == "POST":
            # Public owner-directed business mail, separate from demo
            # sessions and from the much larger general API allowance.
            bucket, limit = "inquiries", 3
        elif "/auth/recovery/" in path:
            # Own bucket, separate from plain "auth" — see config.py's
            # rate_limit_account_recovery_per_minute comment for why a
            # shared bucket with /auth/login was a real bug: the exact
            # failed-login burst that trips parent_lockout.py also
            # exhausted the budget the parent's very next recovery attempt
            # needed.
            bucket, limit = "auth_recovery", settings.rate_limit_account_recovery_per_minute
        elif request.method == "GET" and _AUTH_READ_ONLY_STATUS_PATH.search(path.rstrip("/")):
            bucket, limit = "api", settings.rate_limit_api_per_minute
        elif request.method == "POST" and path.rstrip("/").endswith("/auth/logout"):
            # Signing out proves nothing and guesses nothing. Counted as a
            # sign-in, a few children leaving one after another used up the
            # home's allowance and refused the parent's correct password.
            bucket, limit = "api", settings.rate_limit_api_per_minute
        elif "/auth/" in path:
            bucket, limit = "auth", settings.rate_limit_auth_per_minute
        elif _VOICE_STREAM_SESSION_PATH.search(path):
            # Mechanics of a session /voice/stream/start already approved —
            # NOT a new attempt. A single hold can only ever produce a
            # bounded number of these (a handful of chunk uploads capped by
            # useHybridVoiceInput's own upload interval and max hold
            # duration, one finish, one events stream), so counting them
            # against the same budget as new-session starts punishes
            # ordinary multi-turn conversation, not abuse. Real regression
            # this fixes: the streaming-transcription rewrite (see
            # docs/VOICE_SETUP.md) turned one voice utterance into ~4
            # requests instead of the old single-shot /voice/transcribe's 1,
            # so as few as 5 taps in a minute could exhaust the 20/min
            # "voice" bucket outright — confirmed live on the public demo via
            # a debug-panel trace showing startVoiceStream failing on every
            # attempt after a handful of presses.
            bucket, limit = "voice_stream_session", settings.rate_limit_voice_stream_session_per_minute
        elif "/voice/" in path:
            bucket, limit = "voice", settings.rate_limit_voice_per_minute
        elif path.rstrip("/").endswith("/tutor/speak"):
            # Bede's voice: a reply is spoken a sentence at a time while it
            # streams, so one reply can be a dozen requests. Its own bucket,
            # so speech never spends the general "api" budget a lesson's own
            # turns need, and the reverse (RATE_LIMIT_SPEAK_PER_MINUTE).
            bucket, limit = "speak", settings.rate_limit_speak_per_minute
        else:
            bucket, limit = "api", settings.rate_limit_api_per_minute
        allowed = _check_rate(ip, bucket, limit)

        if not allowed:
            await log_event(
                AuditEvent.RATE_LIMITED,
                ip=ip,
                success=False,
                detail=f"bucket={bucket} limit={limit}",
            )
            return JSONResponse(
                {"detail": "Too many requests — please wait before trying again"},
                status_code=429,
                headers={"Retry-After": "60"},
            )

        return await call_next(request)


class LicenseGateMiddleware(BaseHTTPMiddleware):
    """When a production instance has no usable license (missing, invalid,
    or expired — see core/license_state.py), restrict the API to exactly
    the surface a parent needs to FIX that in-app: logging in (auth + any
    enrolled second factor) the license endpoints and a parent-only household record read. This
    replaces the old refuse-to-boot behavior — an expired license used to
    brick the instance until someone edited .env on the server; now the
    parent pastes the renewed key into the UI and the gate lifts live, no
    restart. Never active in dev or on the public demo (same exemptions
    the old startup check had)."""

    # /maintenance/: an update must be possible without a current license.
    _ALLOWED_PREFIXES = ("/auth/", "/mfa/", "/admin/license", "/maintenance/")

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if not license_state.is_gated():
            return await call_next(request)
        path = request.url.path
        if (
            request.method == "OPTIONS"  # CORS preflight must always answer
            or path == "/health"
            or (
                path == "/pod/records/review"
                and request.method == "POST"
                and license_state.household_records_available(license_state.current())
            )
            or any(path.startswith(p) for p in self._ALLOWED_PREFIXES)
        ):
            return await call_next(request)
        return JSONResponse(
            {
                "detail": license_state.current().problem
                or "A valid license is required — a parent can apply one from Setup.",
                "code": "license_required",
            },
            status_code=403,
        )


class RunningRequests:
    """Counts requests from their first byte to the last byte of the answer
    and the end of anything run after it, so an update can wait for them
    (core/signin_gate.py). A plain ASGI wrapper, outside everything else: a
    streamed reply is still running while it streams. The count is this
    process's own, so it is zero again after a restart, as the work is."""

    count = 0

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        RunningRequests.count += 1
        try:
            await self.app(scope, receive, send)
        finally:
            RunningRequests.count -= 1


# ── Session fingerprint helpers (called from route handlers) ─────────────────

def compute_fingerprint(ip: str, user_agent: str) -> str:
    """SHA-256(IP + '|' + UA) → 16-char hex. Binds JWT to device."""
    raw = f"{ip}|{user_agent}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


# ── Refused cross-origin requests, made visible ──────────────────────────────
#
# Starlette's CORSMiddleware answers a refused preflight with a bare 400
# ("Disallowed CORS origin, method") and logs nothing. A real
# iPhone (Chrome on iOS) loaded the public demo, got a 200 from
# GET /auth/locales, then a 400 on both OPTIONS /auth/demo-code preflights,
# while the watchdog's own preflight from https://agnusdei.ai got 200. Render's
# request log showed the two 400s and nothing else, so which rule refused them
# could not be told. The visitor saw only "Could not reach the server".
#
# LoggingCORSMiddleware changes no CORS decision. It hands every preflight to
# Starlette's own preflight_response() and returns that response unchanged;
# when the response is not 200 it works out the reason with the same checks
# Starlette uses and writes one warning line. Values are sanitized: control
# characters stripped (so a hostile Origin cannot forge a log line), each value
# and the whole line length-bounded, and only header NAMES are recorded, never
# a header value, cookie, Authorization, body, query string or client address.

cors_log = logging.getLogger("bede.cors")

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_MAX_VALUE_CHARS = 200
_MAX_HEADER_NAMES = 20
_MAX_LINE_CHARS = 1000

# Simple-request refusals: one info line per origin per window, in memory, so a
# crawler sending a foreign Origin cannot fill the log.
ORIGIN_NOT_ALLOWED_WINDOW_SECONDS = 600.0
_MAX_TRACKED_ORIGINS = 1000
_origin_last_logged: dict[str, float] = {}


def _clean(value: str | None, limit: int = _MAX_VALUE_CHARS) -> str:
    """Strip control characters and bound the length of one logged value."""
    if value is None:
        return ""
    cleaned = _CONTROL_CHARS.sub("", value)
    if len(cleaned) > limit:
        cleaned = cleaned[:limit] + "…"
    return cleaned


# Ordered: the iOS wrappers (CriOS, FxiOS, EdgiOS) also carry "Safari", and
# desktop Edge and Opera also carry "Chrome", so the specific token must win.
_BROWSER_TOKENS = (
    ("CriOS/", "CriOS"),
    ("FxiOS/", "FxiOS"),
    ("EdgiOS/", "EdgiOS"),
    ("Edg/", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser/", "SamsungBrowser"),
    ("Firefox/", "Firefox"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)
_PLATFORM_TOKENS = (
    ("iPhone", "iOS"),
    ("iPad", "iOS"),
    ("iPod", "iOS"),
    ("Android", "Android"),
    ("CrOS", "ChromeOS"),
    ("Macintosh", "macOS"),
    ("Windows", "Windows"),
    ("Linux", "Linux"),
)


def ua_family(user_agent: str | None) -> str:
    """Browser and platform only ("CriOS/iOS"), never the full string."""
    ua = user_agent or ""
    browser = next((name for token, name in _BROWSER_TOKENS if token in ua), "other")
    platform = next((name for token, name in _PLATFORM_TOKENS if token in ua), "other")
    return f"{browser}/{platform}"


def _requested_header_names(raw: str | None) -> list[str]:
    if not raw:
        return []
    names = [_clean(h.strip().lower(), 64) for h in raw.split(",") if h.strip()]
    return names[:_MAX_HEADER_NAMES]


def _bounded(line: str) -> str:
    return line if len(line) <= _MAX_LINE_CHARS else line[:_MAX_LINE_CHARS] + "…"


def _q(value: str) -> str:
    """JSON-quote an already-cleaned value so spaces or quotes in it cannot
    be read as a new key=value field."""
    return json.dumps(value, ensure_ascii=True)


def reset_origin_log_state() -> None:
    """Test hook: forget which origins were logged recently."""
    _origin_last_logged.clear()


class LoggingCORSMiddleware(CORSMiddleware):
    """Starlette's CORSMiddleware, unchanged in behaviour, that logs why it
    refused a cross-origin request. See the block comment above."""

    def preflight_reasons(self, request_headers: Headers) -> list[str]:
        """The same rules, in the same order, as CORSMiddleware.preflight_response."""
        reasons: list[str] = []
        if not self.is_allowed_origin(origin=request_headers["origin"]):
            reasons.append("origin")
        if request_headers["access-control-request-method"] not in self.allow_methods:
            reasons.append("method")
        requested = request_headers.get("access-control-request-headers")
        if not self.allow_all_headers and requested is not None:
            if any(h.strip() not in self.allow_headers for h in requested.lower().split(",")):
                reasons.append("headers")
        if (
            request_headers.get("access-control-request-private-network") is not None
            and not self.allow_private_network
        ):
            reasons.append("private-network")
        return reasons

    def _refused_header_names(self, request_headers: Headers) -> list[str]:
        if self.allow_all_headers:
            return []
        names = _requested_header_names(request_headers.get("access-control-request-headers"))
        return [n for n in names if n not in self.allow_headers]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # pragma: no cover
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origin = headers.get("origin")

        # A request with no Origin is not a cross-origin request at all: pass it
        # straight through, exactly as Starlette's own __call__ does. Starlette's
        # simple_response/send read request_headers["Origin"] and raise KeyError
        # without one, which turned every same-origin and server-side request
        # into a 500.
        if origin is None:
            await self.app(scope, receive, send)
            return

        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            response = self.preflight_response(request_headers=headers)
            if response.status_code != 200:
                self._log_refused_preflight(scope, headers)
            await response(scope, receive, send)
            return

        if not self.is_allowed_origin(origin=origin):
            self._log_origin_not_allowed(scope, origin)

        await self.simple_response(scope, receive, send, request_headers=headers)

    def _log_refused_preflight(self, scope: Scope, headers: Headers) -> None:
        try:
            reasons = self.preflight_reasons(headers) or ["unknown"]
            line = (
                "cors.preflight_refused"
                f" reason={','.join(reasons)}"
                f" origin={_q(_clean(headers.get('origin')))}"
                f" method={_q(_clean(headers.get('access-control-request-method'), 32))}"
                f" requested_headers={_q(','.join(_requested_header_names(headers.get('access-control-request-headers'))))}"
                f" refused_headers={_q(','.join(self._refused_header_names(headers)))}"
                f" path={_q(_clean(scope.get('path', '')))}"
                f" ua={_q(ua_family(headers.get('user-agent')))}"
                f" instance={_q(_clean(instance_id.INSTANCE_ID, 64))}"
            )
            cors_log.warning(_bounded(line))
        except Exception:  # noqa: BLE001 - logging must never change a response
            cors_log.warning("cors.preflight_refused reason=unlogged")

    def _log_origin_not_allowed(self, scope: Scope, origin: str) -> None:
        try:
            key = _clean(origin)
            now = time.monotonic()
            last = _origin_last_logged.get(key)
            if last is not None and now - last < ORIGIN_NOT_ALLOWED_WINDOW_SECONDS:
                return
            if key not in _origin_last_logged and len(_origin_last_logged) >= _MAX_TRACKED_ORIGINS:
                # Drop entries older than the window; if every slot is still
                # fresh, stay quiet rather than grow without bound.
                for k, t in list(_origin_last_logged.items()):
                    if now - t >= ORIGIN_NOT_ALLOWED_WINDOW_SECONDS:
                        del _origin_last_logged[k]
                if len(_origin_last_logged) >= _MAX_TRACKED_ORIGINS:
                    return
            _origin_last_logged[key] = now
            cors_log.info(
                _bounded(
                    "cors.origin_not_allowed"
                    f" origin={_q(key)}"
                    f" method={_q(_clean(scope.get('method', ''), 16))}"
                    f" path={_q(_clean(scope.get('path', '')))}"
                    f" instance={_q(_clean(instance_id.INSTANCE_ID, 64))}"
                )
            )
        except Exception:  # noqa: BLE001 - logging must never change a response
            cors_log.info("cors.origin_not_allowed unlogged")
