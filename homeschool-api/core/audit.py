"""
Encrypted audit log backed by managed PostgreSQL.

Each event is independently AES-256-GCM encrypted before the row is inserted,
so the database provider sees only opaque BYTEA values — never plaintext.

log_event() opens its own session so callers do not need to pass one in.
This keeps audit writes independent of the main request transaction and
means a rollback in a route handler will not suppress the audit entry.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select

log = logging.getLogger(__name__)

# Holds strong references to in-flight detached audit writes and anomaly
# alerts. asyncio only keeps a WEAK reference to a task once nothing else
# holds one, so a fire-and-forget task can otherwise be garbage-collected
# mid-write on a busy event loop. Discarded via the task's own done callback
# once it finishes, so this never grows unbounded.
_background_tasks: set[asyncio.Task] = set()


def _track_background_task(task: asyncio.Task) -> None:
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def run_in_background(coro) -> asyncio.Task:
    """
    Schedule a fire-and-forget coroutine (a safeguarding alert, say) and
    keep a strong reference to it until it finishes. Use this instead of a
    bare ``asyncio.create_task`` from a request handler: a bare task can be
    garbage-collected mid-flight, and test fixtures drain only the tasks in
    ``_background_tasks``. ``tests/test_background_tasks_tracked.py`` fails
    if a router calls ``asyncio.create_task`` directly.
    """
    task = asyncio.create_task(coro)
    _track_background_task(task)
    return task


def running_background_tasks() -> int:
    """How many of those are not finished (core/signin_gate.py)."""
    return sum(not task.done() for task in _background_tasks)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ── Audit event constants ────────────────────────────────────────────────────

class AuditEvent:
    AUTH_SUCCESS             = "auth.success"
    AUTH_FAILURE             = "auth.failure"
    VOICE_ENROLL             = "voice.enroll"
    VOICE_VERIFY_PASS        = "voice.verify.pass"
    VOICE_VERIFY_FAIL        = "voice.verify.fail"
    VOICE_OVERRIDE           = "voice.parent_override"
    SESSION_START            = "session.start"
    SESSION_END              = "session.end"
    TUTOR_CHAT               = "tutor.chat"
    ADMIN_VIEW_AUDIT         = "admin.view_audit"
    ACCESS_DENIED            = "access.denied"
    TOKEN_INVALID            = "token.invalid"
    TOKEN_FINGERPRINT_MISMATCH = "token.fingerprint_mismatch"
    RATE_LIMITED             = "rate_limited"
    SUSPICIOUS_REQUEST       = "suspicious_request"
    SAFEGUARDING             = "safeguarding.alert"
    # services/safeguarding_alerts.py: where the real-time email for a
    # SAFEGUARDING concern was routed (a school only) and what happened (sent,
    # duplicate, no_route, not_configured, failed, not_emailed). Never the address.
    SAFEGUARDING_ALERT       = "safeguarding.alert_delivery"
    # append_correction(): a later note about a protected entry, which stays as
    # it was. Detail: the entry's id and a fixed reason, never free text.
    SAFEGUARDING_CORRECTION  = "safeguarding.correction"
    # Someone asked Bede to change or delete audit entries and was refused. An
    # access-control event about the log as a whole, not a sign of abuse.
    # Detail: the kind of request only.
    AUDIT_CHANGE_DENIED      = "audit.change_denied"
    SUMMARY_EMAILED          = "summary.emailed"
    DIAGNOSTIC_VIEW          = "diagnostic.view"
    FEEDBACK_SUBMITTED       = "feedback.submitted"
    STUDENT_DATA_DELETED     = "student.data_deleted"
    TRANSCRIPT_DELETED       = "transcript.deleted"
    LICENSE_APPLIED          = "license.applied"
    AI_PROVIDER_CHANGED      = "ai_provider.changed"
    PARENT_PROFILE_CHANGED   = "parent_profile.changed"
    ANOMALY_ALERT            = "security.anomaly_alert"
    MODERATION_FLAGGED       = "moderation.flagged"
    #: The moderation check could not complete (timeout, provider error or a
    #: reply that was not the documented shape), so the message was NOT
    #: checked and did not reach the tutor (services/moderation.py fails
    #: closed). Detail: ``reason=<timeout|error|malformed> streak=<n>``. Never
    #: the message. Distinct from MODERATION_FLAGGED and from a clean check,
    #: which records nothing.
    MODERATION_UNAVAILABLE   = "moderation.unavailable"
    TOOL_INVOKED             = "tool.invoked"
    #: A parent accepted, edited or rejected Bede's proposed reading of an
    #: Essay Studio piece. Detail: draft and proposal ids, the decision, which
    #: fields were edited, whether mastery was updated. Never any writing.
    ESSAY_PROPOSAL_DECIDED   = "essay.proposal_decided"
    TOOL_CALL_SUPPRESSED     = "tool.call_suppressed"
    ADVERSARIAL_DETECTED     = "adversarial.detected"
    AGENTIC_LOOP_CAPPED      = "agentic.loop_capped"
    AI_BACKEND_FAILURE       = "ai_backend.failure"
    # A turn gave up waiting for the household's one model slot. Bede was busy,
    # nothing failed, so it is not AI_BACKEND_FAILURE and raises no alert.
    MODEL_QUEUE_TIMEOUT      = "ai_backend.queue_timeout"
    #: The constitution file no longer matches the digest pinned in the build,
    #: found when a session started. The session was refused. Never any text.
    CONSTITUTION_INTEGRITY   = "constitution.integrity_failed"
    #: A model call was refused before it was sent because its system prompt
    #: did not carry Bede's constitution (core/constitution_gate.py). Detail:
    #: the call's own description, never any prompt text.
    CONSTITUTION_REFUSED     = "constitution.call_refused"
    # An external MCP tool ran (services/mcp_client.py). Distinct from
    # TOOL_INVOKED on purpose: this is the ONLY event in the system marking a
    # moment when content from outside this process entered model context, and
    # collapsing it into ordinary tool use would make that indistinguishable
    # from Bede consulting its own catalog. Parent sandbox only — never a
    # child's session — so any occurrence at all is worth being able to find.
    EXTERNAL_TOOL_INVOKED    = "tool.external_invoked"
    # P8 privileged access. ELEVATION_GRANTED is the one a parent should be
    # able to scan for: it marks every window in which someone held
    # management-plane rights on this deployment.
    ELEVATION_GRANTED        = "elevation.granted"
    ELEVATION_DENIED         = "elevation.denied"
    ELEVATION_DROPPED        = "elevation.dropped"
    # P9 device revocation (core/device_registry.py). DEVICE_LOGIN_BLOCKED
    # covers both a blocked login attempt AND a per-request rejection of an
    # already-issued token — either way, someone is trying to use a device
    # a parent has explicitly revoked.
    DEVICE_REVOKED           = "device.revoked"
    DEVICE_LOGIN_BLOCKED     = "device.login_blocked"
    # services/pilot_authz.py: an educator's grant stopped holding while a
    # voice stream, tutoring turn or write was already in flight, and the
    # output or write was refused. Detail carries UUIDs and the stage only.
    AUTHZ_REVOKED_IN_FLIGHT  = "authz.revoked_in_flight"
    # routers/pilot_campuses.py: the administrator changed a campus roster
    # grant or an educator's campus membership. Written by the ADMIN ACTION
    # itself, so a revocation is evidenced even when nothing was in flight
    # to be refused. Detail carries UUIDs and the grant version only.
    # routers/educator_passkeys.py: an administrator issued a teacher's
    # passkey enrollment invitation (or, for RECOVERY_ISSUED, a lost-passkey
    # recovery link). Detail carries the educator UUID and how
    # the one-time link was delivered (email | shown_to_admin), never the
    # link, the ticket, the token or the email address.
    # routers/adult_signin.py: a parent or administrator set up sign-in
    # without a password. Detail names the method only.
    ADULT_SIGNIN_ENROLLED      = "parent.passwordless_enrolled"
    EDUCATOR_INVITED           = "educator.passkey_invited"
    EDUCATOR_RECOVERY_ISSUED   = "educator.passkey_recovery_issued"
    PILOT_GRANT_APPROVED       = "pilot.roster_grant_approved"
    PILOT_GRANT_REVOKED        = "pilot.roster_grant_revoked"
    PILOT_MEMBERSHIP_DISABLED  = "pilot.campus_membership_disabled"
    PILOT_CAMPUS_DISABLED      = "pilot.campus_disabled"
    # core/school_authorization.py: a school official authorized, or the
    # administrator withdrew, storage of learner data for a campus. Detail
    # carries the campus UUID, role and notice hash prefix only, never a name.
    SCHOOL_DATA_AUTHORIZED     = "pilot.school_data_authorized"
    SCHOOL_DATA_AUTH_REVOKED   = "pilot.school_data_authorization_revoked"
    # core/consent.py and routers/consent.py: parental consent ledger and
    # per-child collection controls (COPPA 312.5, 312.6). Detail carries the
    # notice hash prefix and method only, never the parent's alias or reason.
    CONSENT_GRANTED            = "consent.granted"
    CONSENT_REVOKED            = "consent.revoked"
    COLLECTION_PAUSED          = "collection.paused"
    COLLECTION_RESUMED         = "collection.resumed"
    DATA_EXPORTED              = "data.exported"
    COLLECTION_REFUSED         = "collection.refused"
    CONSENT_INSTALL_ACK_RECORDED = "consent.install_ack_recorded"
    # core/child_pin.py: a parent set, changed, or cleared a learner's own
    # sign-in PIN. Detail carries a keyed learner reference only — never the
    # PIN, its hash, or the learner's name.
    CHILD_PIN_SET              = "child_pin.set"
    CHILD_PIN_CLEARED          = "child_pin.cleared"
    # services/content_screen.py: an uploaded picture (a worksheet, quiz or
    # source page, or a lesson photo or drawing in the chat) was refused as
    # unfit for a school. Detail carries the category and surface only, never
    # the picture or the model's reply.
    UPLOAD_REFUSED             = "upload.refused"
    FILE_FLAGGED               = "file.flagged"


# ── Protected entries ────────────────────────────────────────────────────────
# A safety match must not be erased, altered or shown by Bede's own controls to
# a parent who may be the person the child named (docs/DECISIONS.md). Protected
# entries are left alone by purge_audit_log and left out of a family's
# GET /admin/audit. This is application behavior: whoever administers the
# computer can still delete or replace the database (docs/RETENTION_POLICY.md).

PROTECTED_EVENTS = frozenset({
    AuditEvent.SAFEGUARDING, AuditEvent.SAFEGUARDING_ALERT, AuditEvent.SAFEGUARDING_CORRECTION,
})
CORRECTION_REASONS = ("recorded_in_error", "wrong_learner", "more_context")
#: How long a child's supportive reply may wait for its entry to be saved. The
#: write carries on after that.
_PROTECTED_WAIT_SECONDS = 3.0


def is_protected(entry: dict) -> bool:
    """A safety entry, or another entry from the same turn that would give it
    away: marked `restricted` when written, or, for older rows, naming self-harm."""
    if entry.get("event") in PROTECTED_EVENTS or entry.get("restricted"):
        return True
    return (entry.get("event") in (AuditEvent.MODERATION_FLAGGED, AuditEvent.UPLOAD_REFUSED)
            and "self_harm" in str(entry.get("detail", "")))


# ── Anomaly detection (AIUC-1 E009) ─────────────────────────────────────────
# The audit log used to be write-only — every security event was durably
# recorded but nothing ever looked back at the pattern. This is a lightweight,
# in-process sliding-window watch over specific security-relevant event
# types, mirroring core/middleware.py's RateLimitMiddleware bucket approach
# (no new infra, no persistence across restarts, resets on redeploy). It's
# sized for what it actually is: a defense-in-depth signal for a self-hosted
# single-family deployment, not a SIEM — the goal is the parent finding out
# about a sustained brute-force/probing attempt in real time, not forensic-
# grade anomaly detection.

_ANOMALY_RULES: dict[str, tuple[int, float]] = {
    # event -> (occurrences, window_seconds) that trigger an alert from one IP
    AuditEvent.AUTH_FAILURE: (5, 600),
    AuditEvent.TOKEN_FINGERPRINT_MISMATCH: (3, 600),
    AuditEvent.ACCESS_DENIED: (8, 600),
    # Repeated failed step-ups mean someone holding a live parent session is
    # guessing at the password. Tighter than AUTH_FAILURE's threshold
    # because reaching this at all requires an already-authenticated
    # session, so the benign explanation ("I mistyped") runs out sooner.
    AuditEvent.ELEVATION_DENIED: (3, 600),
    AuditEvent.VOICE_VERIFY_FAIL: (5, 600),
    AuditEvent.SUSPICIOUS_REQUEST: (1, 1),  # ExfiltrationGuard hits are alert-worthy on their own
    # MODERATION_FLAGGED, UPLOAD_REFUSED and ADVERSARIAL_DETECTED are left out
    # on purpose. They come from what a child wrote or sent, which may be about
    # someone hurting them, and this alarm emails the parent. No label can be
    # trusted to tell the two apart, because the check can return a missing or
    # wrong one. They are still recorded.
    # A file the local virus scanner recognised (services/file_safety.py).
    # One is enough: it is never a misjudged picture, and the parent should
    # know a malicious file reached their tablet or computer. Pooled across
    # addresses (below), since the detection point has no request address.
    AuditEvent.FILE_FLAGGED: (1, 1),
    # A generous ceiling on ordinary tool use — a busy, multi-subject
    # session can legitimately rack up dozens of request_narration/
    # celebrate_discovery/etc. calls over a couple of hours — sized to
    # sit well above that while still catching a scripted abuse pattern
    # or a jailbroken model stuck calling tools in a loop across turns.
    AuditEvent.TOOL_INVOKED: (40, 600),
    # Far tighter than TOOL_INVOKED's 40. External MCP tools are parent-
    # sandbox-only, capped at 4 per turn, and reach outside this process for
    # their content — so a sustained run of them is either a parent working
    # hard in the sandbox or something using that path to pull external text
    # into Bede repeatedly, and the second is worth surfacing early. 12 in 10
    # minutes sits above a real exploratory session without hiding a pattern.
    AuditEvent.EXTERNAL_TOOL_INVOKED: (12, 600),
    # A single trip of stream_tutor_response's own per-turn tool-call cap
    # (see _MAX_TOOL_CALLS_PER_TURN) is already anomalous by construction —
    # one legitimate turn has never needed this many tool calls — so it
    # alerts immediately, same as ExfiltrationGuard's suspicious_request.
    AuditEvent.TOOL_CALL_SUPPRESSED: (1, 1),
    # A device a parent explicitly revoked (P9, core/device_registry.py)
    # trying repeatedly to log in or continue an already-issued session is
    # exactly the pattern a parent wants to know about — same tight
    # threshold as ELEVATION_DENIED, for the same reason: reaching this at
    # all means someone is actively trying to use hardware that was already
    # reported lost or compromised.
    AuditEvent.DEVICE_LOGIN_BLOCKED: (3, 600),
    # Unlike every rule above — all keyed per-IP, since they're about ONE
    # actor's behavior — a failing AI backend (local model down, API key
    # revoked, every configured provider rate-limited) affects the whole
    # household identically regardless of which device happens to trip it
    # first. 3 different children on 3 different tablets each hitting one
    # failure would never individually cross a per-IP threshold even
    # though the backend is clearly broken. See _GLOBAL_ANOMALY_EVENTS
    # below — this rule's count is pooled across every IP instead.
    AuditEvent.AI_BACKEND_FAILURE: (3, 600),
    # A constitution that fails its check, or a model call that would have
    # gone out without it, is never routine: the first one alerts.
    AuditEvent.CONSTITUTION_INTEGRITY: (1, 600),
    AuditEvent.CONSTITUTION_REFUSED: (1, 600),
}
_ANOMALY_ALERT_COOLDOWN_SECONDS = 1800  # don't re-alert the same (ip, event) pattern for 30 min

from core.encryption import aad_for

_AUDIT_AAD = aad_for("audit_log", "event_enc", "audit")

# Events whose anomaly count is pooled across every caller instead of
# tracked per-IP (see AI_BACKEND_FAILURE's own comment above) — a
# reliability signal about the deployment as a whole, not a security
# pattern from one actor. _GLOBAL_ANOMALY_KEY is a fixed placeholder, not
# a real IP, used only to key these events' shared window.
_GLOBAL_ANOMALY_EVENTS = frozenset({
    AuditEvent.AI_BACKEND_FAILURE, AuditEvent.FILE_FLAGGED,
    AuditEvent.CONSTITUTION_INTEGRITY, AuditEvent.CONSTITUTION_REFUSED,
})
_GLOBAL_ANOMALY_KEY = "*"

_anomaly_windows: dict[tuple[str, str], list[float]] = {}
_anomaly_last_alert: dict[tuple[str, str], float] = {}


def _check_anomaly(event: str, ip: str) -> Optional[int]:
    """Returns the occurrence count if `event` just crossed its threshold
    (and isn't still in cooldown from a prior alert on the same pattern),
    else None. Not async / has no side effects beyond its own module-level
    dicts — safe to call synchronously from log_event().

    For a per-IP rule, "just crossed its threshold" means from that one
    `ip`; ip="unknown"/"" is skipped outright since there's no actor to
    attribute a pattern to. For a rule in _GLOBAL_ANOMALY_EVENTS, `ip` is
    ignored for bucketing purposes (including "unknown", which many
    internal callers pass by default — see AI_BACKEND_FAILURE call sites)
    since the whole point is pooling occurrences across every caller.
    """
    rule = _ANOMALY_RULES.get(event)
    if rule is None:
        return None
    is_global = event in _GLOBAL_ANOMALY_EVENTS
    if not is_global and ip in ("unknown", ""):
        return None
    threshold, window = rule
    key = (_GLOBAL_ANOMALY_KEY if is_global else ip, event)
    now = time.monotonic()

    last_alert = _anomaly_last_alert.get(key)
    if last_alert is not None and now - last_alert < _ANOMALY_ALERT_COOLDOWN_SECONDS:
        return None

    timestamps = [t for t in _anomaly_windows.get(key, []) if now - t < window]
    timestamps.append(now)

    if len(timestamps) >= threshold:
        _anomaly_last_alert[key] = now
        _anomaly_windows[key] = []
        return len(timestamps)

    _anomaly_windows[key] = timestamps
    return None


async def _fire_anomaly_alert(event: str, ip: str, count: int) -> None:
    """Fire-and-forget: records the alert itself in the audit log (so the
    alert is part of the durable trail, not just implied by the events that
    triggered it) and best-effort emails the parent — same pattern as
    ai_service.py's safeguarding alert.

    AI_BACKEND_FAILURE gets its own email (send_backend_failure_alert) —
    reusing the security-alert template's "unusual activity"/"from
    address" copy for a reliability problem would be actively misleading
    (there IS no single culprit address here, see _GLOBAL_ANOMALY_EVENTS
    above), so this is a genuinely different notice, not a reskin.
    """
    from services.email_service import (
        security_alert_configured,
        send_backend_failure_alert,
        send_file_flagged_alert,
        send_security_alert,
    )

    is_global = event in _GLOBAL_ANOMALY_EVENTS
    await log_event(
        AuditEvent.ANOMALY_ALERT, ip=ip, success=True,
        detail=f"{event} x{count}" if is_global else f"{event} x{count} from {ip}",
    )
    if not security_alert_configured():
        return
    if event == AuditEvent.AI_BACKEND_FAILURE:
        await send_backend_failure_alert(count)
    elif event == AuditEvent.FILE_FLAGGED:
        await send_file_flagged_alert()
    else:
        await send_security_alert(event, ip, count)


# ── Write ────────────────────────────────────────────────────────────────────

async def log_event(
    event: str,
    *,
    ip: str = "unknown",
    user_agent: str = "",
    role: Optional[str] = None,
    student_name: Optional[str] = None,
    success: bool = True,
    detail: str = "",
    restricted: bool = False,
) -> None:
    """
    Encrypt and persist one audit event. Creates its own short-lived DB session
    so callers don't need to manage transaction boundaries for audit writes.
    Failures are caught and logged locally — never propagated to the caller.

    `restricted` marks an ordinary event that would give away a safety match
    made in the same turn (is_protected).
    """
    entry: dict = {
        "ts": _now_iso(),
        "event": event,
        "ip": ip,
        "ua": user_agent[:200],
        "success": success,
    }
    if role:
        entry["role"] = role
    if student_name:
        entry["student"] = student_name
    if detail:
        entry["detail"] = detail[:500]
    if restricted:
        entry["restricted"] = True

    if is_protected(entry):
        # Minimized now, because a protected entry is never rewritten later.
        if ip not in _NO_IP_VALUES:
            entry["ip"] = ip_pseudonym(ip)
        entry["ua"] = ""
        # A slow database must not hold up the reply, and a child who closes
        # the page must not cancel the write.
        await asyncio.wait({run_in_background(_store(entry))}, timeout=_PROTECTED_WAIT_SECONDS)
    else:
        await _store(entry)

    # Anomaly watch runs regardless of whether the write above succeeded —
    # the pattern lives in this process's in-memory window either way.
    # Fire-and-forget, same reasoning as the safeguarding alert: the request
    # this call is part of must never wait on an outbound email.
    trigger_count = _check_anomaly(event, ip)
    if trigger_count is not None:
        _track_background_task(
            asyncio.create_task(_fire_anomaly_alert(event, ip, trigger_count))
        )


async def _store(entry: dict) -> None:
    from core.config import settings

    if settings.is_public_demo:
        return  # The public demo keeps no record of its visitors.

    from core.database import AsyncSessionLocal, AuditLog
    from core.encryption import encrypt

    try:
        # Tier 4 — docs/DATA_CLASSIFICATION.md. audit_log has an
        # autoincrement id unavailable at insert and is deliberately NOT
        # student-scoped (the log must outlive any student deletion), so
        # this binds table and column only. That blocks moving an audit
        # payload into a different table or column; reordering rows within
        # the log stays undetected, which is acceptable because an attacker
        # with the DB write access needed to do it can also just delete or
        # insert audit rows outright — AAD was never the control for that.
        blob = encrypt(json.dumps(entry, separators=(",", ":")).encode(), _AUDIT_AAD)
        async with AsyncSessionLocal() as db:
            db.add(AuditLog(event_enc=blob))
            await db.commit()
    except Exception as exc:
        # Audit failure must never crash the request. The type only: a
        # database error quotes the row it could not save.
        log.warning("Audit write failed: %s", type(exc).__name__)


async def append_correction(entry_id: int, reason: str) -> bool:
    """Add a note about a protected entry. The entry itself is not touched.
    False when there is no such entry. No screen or route offers this yet."""
    from core.database import AsyncSessionLocal, AuditLog
    from core.encryption import decrypt

    if reason not in CORRECTION_REASONS:
        raise ValueError("unknown correction reason")
    async with AsyncSessionLocal() as db:
        row = await db.get(AuditLog, entry_id)
    try:
        if row is None or not is_protected(json.loads(decrypt(row.event_enc, _AUDIT_AAD))):
            return False
    except Exception:
        return False
    await log_event(AuditEvent.SAFEGUARDING_CORRECTION, detail=f"corrects={entry_id} reason={reason}")
    return True


def log_event_nowait(*args, **kwargs) -> None:
    """
    Fire-and-forget log_event() — for hot paths (login, voice verify) where
    the audit write's own DB round-trip must not add to user-facing
    latency. Safe specifically because log_event() already treats its own
    failures as non-fatal and never propagates them (see its docstring) —
    detaching it here only trades an infinitesimal risk of losing one
    audit line, if the process crashes in the instant between the
    response being sent and this task finishing, for removing a full DB
    round-trip from that response's critical path.
    """
    run_in_background(log_event(*args, **kwargs))


# ── Read ─────────────────────────────────────────────────────────────────────

_READ_BATCH = 200


async def read_audit_log(db, limit: int = 100, include_protected: bool = False) -> list[dict]:
    """
    Decrypt and return the most recent audit entries.
    Returns only safe display fields — never raw embeddings or key material.

    Protected entries are left out unless asked for, and older ones fill the
    page, so neither the list nor its length shows that any exist.
    """
    from core.database import AuditLog
    from core.encryption import decrypt

    limit = max(0, min(limit, 200))
    safe_fields = {"ts", "event", "ip", "ua", "success", "role", "student", "detail"}
    entries: list[dict] = []
    offset = 0
    while len(entries) < limit:
        rows = (await db.execute(
            select(AuditLog)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .offset(offset)
            .limit(_READ_BATCH)
        )).scalars().all()
        for row in rows:
            try:
                entry = json.loads(decrypt(row.event_enc, _AUDIT_AAD))
            except Exception:
                entries.append({"_corrupt": True})
                continue
            if include_protected or not is_protected(entry):
                entries.append({k: v for k, v in entry.items() if k in safe_fields})
        if len(rows) < _READ_BATCH:
            break
        offset += _READ_BATCH
    return entries[:limit]


# ── Request context helper ────────────────────────────────────────────────────

def audit_from_request(request) -> dict:
    """Extract loggable fields from a FastAPI Request."""
    return {
        "ip": (request.client.host if request.client else "unknown"),
        "user_agent": request.headers.get("user-agent", ""),
    }


# ── Retention and IP minimisation (COPPA readiness C-18 / F5) ──────────────
# An audit row keeps the requesting IP and user-agent, which are persistent
# identifiers of a device in a household. Two rules bound them:
#
#   * a row older than settings.audit_retention_days is deleted, once it has
#     been decrypted and is not a protected entry (is_protected);
#   * a row older than settings.audit_ip_truncate_days keeps the event but has
#     its IP replaced by a keyed pseudonym and its user-agent cleared. The IP
#     sits inside event_enc, so this decrypts, changes two fields, and
#     re-encrypts under the same AAD.
#
# Security review keeps the event, the outcome, the role and the detail, and
# keeps the ability to tell that two events came from one address, because the
# pseudonym is stable for one deployment's SECRET_KEY. It loses the address
# itself. There is no hash chain over audit rows in this module to preserve.
#
# Cost: each run decrypts every row older than the truncate window, because a
# row's state is only visible inside its ciphertext. That is a full pass per
# run, in batches of _MINIMISE_BATCH with a yield between batches. It runs
# every six hours (main.py's _periodic_data_purge). Acceptable at family-scale
# row counts; revisit with a plaintext marker column if a deployment grows.

_IP_PSEUDONYM_LABEL = "bede/audit-ip/v1/"
_IP_PSEUDONYM_PREFIX = "ip-pseudonym:"
_NO_IP_VALUES = ("", "unknown")
_MINIMISE_BATCH = 500


def ip_pseudonym(ip: str) -> str:
    """A stable, non-reversible stand-in for an IP address, keyed on
    SECRET_KEY through a domain-separated label (core/identity.py's pattern)."""
    from core.config import settings

    key = hmac.new(
        settings.secret_key.encode("utf-8"), _IP_PSEUDONYM_LABEL.encode("utf-8"), hashlib.sha256
    ).digest()
    digest = hmac.new(key, ip.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return _IP_PSEUDONYM_PREFIX + digest


def _needs_minimising(entry: dict) -> bool:
    ip = str(entry.get("ip", ""))
    ip_is_raw = ip not in _NO_IP_VALUES and not ip.startswith(_IP_PSEUDONYM_PREFIX)
    return ip_is_raw or bool(entry.get("ua"))


async def purge_audit_log(now: Optional[datetime] = None) -> dict:
    """Apply both audit retention rules once. Returns counts:
    {"deleted": rows removed, "minimised": rows whose IP/UA were replaced,
     "corrupt": rows that could not be decrypted and were left untouched}.

    A protected entry is neither deleted nor rewritten. A row that cannot be
    decrypted might be one, so it is kept too: losing the key must not turn into
    a way to have the entry cleaned up.

    Best-effort at the caller: main.py wraps it in its own try block so a
    failure here cannot stop the demo sweep, and it is safe to re-run.
    """
    from sqlalchemy import delete, update

    from core.config import settings
    from core.database import AUDIT_RETENTION, AsyncSessionLocal, AuditLog
    from core.encryption import decrypt, encrypt

    now = now or datetime.now(timezone.utc)
    delete_before = now - timedelta(days=settings.audit_retention_days)
    truncate_before = now - timedelta(days=settings.audit_ip_truncate_days)

    deleted = 0
    minimised = 0
    corrupt = 0
    last_id = 0
    while True:
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(AuditLog.id, AuditLog.event_enc, AuditLog.created_at < delete_before)
                    .where(AuditLog.created_at < max(delete_before, truncate_before), AuditLog.id > last_id)
                    .order_by(AuditLog.id)
                    .limit(_MINIMISE_BATCH)
                )
            ).all()
            if not rows:
                break
            expired = []
            for row_id, blob, past_retention in rows:
                last_id = row_id
                try:
                    entry = json.loads(decrypt(blob, _AUDIT_AAD))
                except Exception:
                    corrupt += 1
                    continue
                if is_protected(entry):
                    continue
                if past_retention:
                    expired.append(row_id)
                    continue
                if not _needs_minimising(entry):
                    continue
                ip = str(entry.get("ip", ""))
                if ip not in _NO_IP_VALUES and not ip.startswith(_IP_PSEUDONYM_PREFIX):
                    entry["ip"] = ip_pseudonym(ip)
                entry["ua"] = ""
                new_blob = encrypt(json.dumps(entry, separators=(",", ":")).encode(), _AUDIT_AAD)
                await db.execute(
                    update(AuditLog).where(AuditLog.id == row_id).values(event_enc=new_blob),
                    execution_options={AUDIT_RETENTION: True},
                )
                minimised += 1
            if expired:
                await db.execute(
                    delete(AuditLog).where(AuditLog.id.in_(expired)),
                    execution_options={AUDIT_RETENTION: True},
                )
                deleted += len(expired)
            await db.commit()
        await asyncio.sleep(0)

    return {"deleted": deleted, "minimised": minimised, "corrupt": corrupt}
