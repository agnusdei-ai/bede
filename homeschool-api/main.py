import asyncio
import logging
import os
import sys

# onnxruntime (pulled in by faster-whisper's voice-activity model) carries a
# telemetry client that, unless told otherwise, writes a device id and an
# event store under the home directory for sending to a Microsoft collector
# (checked for the pinned 1.29.0, docs/VOICE_SETUP.md). Off before anything
# can import it; the Dockerfile sets the same variable for every process in
# the image. tests/test_onnxruntime_telemetry_off.py.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
from contextlib import asynccontextmanager

from core.config import settings
from core.offline_boundary import install_offline_boundary

# Apply before database, model, email, or other service clients are imported.
install_offline_boundary(settings)

from fastapi import FastAPI, Response, status
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from core import (
    constitution, device_registry, elevation, identity, license_heartbeat, license_state,
    parent_credential, provider_state,
)
from core.audit import AuditEvent, log_event
from core.database import AsyncSessionLocal, LicenseConfig, create_tables, engine
from core.encryption import get_or_create_install_id, initialize_encryption
from core.middleware import (
    ExfiltrationGuard, InstanceIdHeaderMiddleware, LicenseGateMiddleware, LoggingCORSMiddleware,
    RateLimitMiddleware, RunningRequests, SecurityHeadersMiddleware,
)
from core.open_sessions import purge_expired as purge_expired_sign_ins
from routers import admin, adult_signin, auth, backup_status, catalog, classical_practice, consent, diagnostic, educator_passkeys, educators, essay_studio, feedback, inquiries, k2_practice, lesson_bookmarks, logic_practice, map_practice, mfa, music_practice, narration, open_sessions, orators_studio, pilot_assessments, pilot_campuses, pilot_diagnostic, pilot_journey, pilot_owner, pilot_tutor, pilot_tutor_history, play_back, pod, practice, recitation, recovery, sandbox, transcripts, tutor, voice

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger(__name__)


async def _warm_voice_models():
    """
    Pre-load the local voice models (Resemblyzer speaker verification,
    Whisper fallback STT) in a background thread so the first child of the
    day doesn't pay the multi-second model-load latency at login or first mic
    use. Purely best-effort: each loader logs-and-degrades on its own when a
    package/model isn't installed, and all of them stay lazy anyway — this
    task just fires them early, off the event loop, without delaying boot.

    Two skips here, and together they are what keeps torch out of this
    process entirely — which is the only thing that actually moves the
    memory number.

    Resemblyzer speaker verification is skipped on a demo deployment
    (settings.is_demo_deployment): core/deps.py's require_parent and
    require_real_user both reject the "demo_code" role outright, and
    /voice/enroll, /voice/verify, and /voice/override are the ONLY callers
    of services/voice_auth.py's encoder — so on that deployment shape the
    model is structurally unreachable by any request that can ever occur.

    Whisper is skipped whenever speech-to-text isn't running in this process
    at all (services/transcription.py's uses_local_model — see
    settings.transcription_provider). That skip is the load-bearing one.
    Measured directly, skipping resemblyzer ALONE only trimmed ~30MB of live
    RSS (642MB vs 674MB, both fully warmed): the dominant cost is PyTorch at
    ~480MB just to import, and ctranslate2 (faster-whisper's backend) pulls
    torch in itself whenever torch is present in the environment, so as long
    as the local Whisper model was still being loaded, torch loaded too and
    the process stayed over Render's free-tier 512MB web-service limit. It
    was OOM-killed there for real (see docs/DEMO_HOSTING.md's memory
    section), and because services/streaming_transcription.py holds its
    sessions in memory in a single process, every restart took every
    in-flight child's voice turn down with it.

    A family's self-hosted instance sets neither DEMO_PIN nor
    TRANSCRIPTION_PROVIDER, so both models still preload exactly as before
    and real voice biometric child authentication is untouched.
    """
    from services import transcription, voice_auth, voice_synthesis

    loop = asyncio.get_running_loop()
    try:
        if not settings.is_demo_deployment:
            await loop.run_in_executor(None, voice_auth.preload)
        if transcription.uses_local_model():
            await loop.run_in_executor(None, transcription.preload)
        else:
            log.info(
                "Speech-to-text runs on the '%s' backend — skipping the local Whisper warm-up",
                settings.transcription_provider,
            )
        await voice_synthesis.preload()
        log.info("Voice model warm-up finished")
    except Exception:
        log.warning("Voice model warm-up failed — models will load lazily on first use", exc_info=True)


_DATA_PURGE_INTERVAL_SECONDS = 6 * 60 * 60  # every 6 hours


def _log_security_posture() -> None:
    """One line per posture setting, every boot.

    These are the settings whose wrong value is invisible: a step-up that is
    configured off looks exactly like one that is on until somebody attempts
    a privileged action, and a legacy-token grace that nobody ever turned off
    looks exactly like one that was never needed. Neither fails, neither
    logs, and neither shows up in a test. The only thing that surfaces them
    is saying so at startup — GET /admin/status reports the same facts for
    anyone who would rather query than read logs.

    Warnings, not errors: every one of these has a legitimate reason to be
    in its weaker state (a deployment driving the API directly, with no
    frontend to prompt; the upgrade was an hour ago; this is a family
    instance with no demo role). Refusing to boot over a defensible choice
    is how operators learn to work around startup checks.
    """
    if settings.elevation_enforced:
        log.info("Privileged access: step-up ENFORCED (%d min)", settings.elevation_ttl_minutes)
    else:
        log.warning(
            "Privileged access: step-up NOT enforced — a parent session holds "
            "management-plane rights for its full lifetime. This is off by "
            "explicit configuration (the default is enforced); set "
            "ELEVATION_ENFORCED=true to turn it back on. See docs/SECURITY.md."
        )

    if settings.legacy_token_grace:
        log.warning(
            "Auth: LEGACY_TOKEN_GRACE is on — JWTs issued before identity domains "
            "existed are still accepted. Needed only for the first deploy after "
            "upgrading; set LEGACY_TOKEN_GRACE=false once every pre-upgrade token "
            "has expired (8h max)."
        )

    # Only meaningful where the demo role is actually reachable. On a family
    # instance there is no demo token to isolate, so saying anything would be
    # noise an operator learns to skip past.
    if settings.demo_pin:
        if identity.demo_key_is_independent():
            log.info("Identity domains: demo signing key is INDEPENDENT of SECRET_KEY ✓")
        else:
            log.warning(
                "Identity domains: demo signing key is DERIVED from SECRET_KEY. Tokens are "
                "still domain-separated (a demo token cannot be replayed as a parent token), "
                "but a SECRET_KEY compromise yields both. Set DEMO_SECRET_KEY on an "
                "internet-facing demo instance."
            )

    # Outbound license traffic is opt-in — say which state this instance is
    # in, since "is this thing phoning home?" is exactly the kind of question
    # a posture log exists to answer.
    if license_heartbeat.enabled():
        log.info(
            "License heartbeat: ENABLED — activates once, then revalidates daily "
            "with %s (30-day offline grace). See docs/PRODUCTION_SETUP.md#licensing.",
            settings.license_server_url.strip(),
        )
    else:
        log.info(
            "License heartbeat: disabled — licenses verify fully offline; no "
            "outbound license traffic (set LICENSE_SERVER_URL to enable)"
        )


async def _periodic_data_purge():
    """
    Runs the demo's own retention policy (services/interaction_signals.py's
    _RETENTION_DAYS-day-old DemoInteractionSignal rows) automatically for the
    life of this process, instead of relying on a human remembering to run
    scripts/export_interaction_signals.py — see docs/DATA_RETENTION.md for
    the full retention policy this is one piece of. A real family's own
    data (StudentConfig, VoiceProfile, narration history, etc.) is
    deliberately NOT swept here, with one exception: lesson conversations a
    parent chose to keep are deleted after routers/transcripts.py's
    RETENTION_DAYS, below. The rest is retained until the parent
    explicitly deletes it (routers/pod.py's DELETE /pod/configs/{student}),
    never on a timer, since a family may use the same student profile for
    years. Self-contained and best-effort: one failed sweep logs a warning
    and tries again next interval rather than crashing the whole process.
    """
    from services.interaction_signals import purge_old_signals

    while True:
        await asyncio.sleep(_DATA_PURGE_INTERVAL_SECONDS)
        try:
            deleted = await purge_old_signals()
            if deleted:
                log.info("Periodic data purge: removed %d expired demo interaction-signal row(s)", deleted)
        except Exception:
            log.warning("Periodic data purge failed — will retry next interval", exc_info=True)

        # Audit-log retention and IP minimisation (core/audit.py's
        # purge_audit_log, COPPA readiness C-18). Its own try so a failure
        # here cannot stop the sweeps around it.
        try:
            from core.audit import purge_audit_log
            audit_result = await purge_audit_log()
            if audit_result["deleted"] or audit_result["minimised"]:
                log.info(
                    "Periodic audit purge: deleted %d row(s), minimised IP on %d",
                    audit_result["deleted"], audit_result["minimised"],
                )
        except Exception:
            log.warning("Periodic audit purge failed — will retry next interval", exc_info=True)

        # Saved lesson conversations past their retention window
        # (routers/transcripts.py's RETENTION_DAYS, docs/DATA_RETENTION.md).
        # Only exists for a child whose parent turned saving on. Its own try
        # so a failure here cannot stop the sweeps around it.
        try:
            from core import database as _database
            from routers.transcripts import purge_expired as purge_expired_transcripts
            async with _database.AsyncSessionLocal() as db:
                removed = await purge_expired_transcripts(db)
            if removed:
                log.info("Periodic data purge: removed %d saved conversation(s) past retention", removed)
        except Exception:
            log.warning("Saved-conversation purge failed — will retry next interval", exc_info=True)

        # Expired privileged-access grants (core/elevation.py). Hygiene, not
        # a security control — is_elevated() checks the timestamp, so an
        # expired row is already inert. Without this the table grows by one
        # row per elevation forever on an appliance nobody prunes. Kept in
        # its own try so a failure here can't stop the retention sweep above,
        # which is the one with an actual policy behind it.
        try:
            async with AsyncSessionLocal() as db:
                await elevation.purge_expired(db)
        except Exception:
            log.warning("Elevation purge failed — will retry next interval", exc_info=True)

        # Sign-ins whose token has expired (core/open_sessions.py). An expired
        # row counts for nothing already; this is so none is kept.
        try:
            async with AsyncSessionLocal() as db:
                await purge_expired_sign_ins(db)
                await db.commit()
        except Exception:
            log.warning("Expired sign-in purge failed — will retry next interval", exc_info=True)


_LICENSE_REFRESH_INTERVAL_SECONDS = 24 * 60 * 60  # once a day — see below


async def _refresh_license_once() -> None:
    """One re-evaluation of the effective license.

    Extracted from the loop below so it can be tested as a unit — the same
    reason `services/diagnostic/activity.py` splits `summarize_records()` out
    of `summarize()`. The loop is then only a schedule, and every rule worth
    asserting lives here.
    """
    try:
        async with AsyncSessionLocal() as db:
            db_license = await db.get(LicenseConfig, "license")
        db_text = db_license.license_text if db_license else None
    except Exception:
        # Deliberately NO refresh() on this path. The DB-applied key wins
        # over the env key, so refreshing with `None` for the DB half after a
        # transient read failure would discard a renewal the parent pasted
        # in-app and gate a family who had paid. A missed cycle costs at most
        # a day of enforcement; a wrongly-dropped renewal costs a lesson.
        log.warning(
            "Periodic license refresh: could not read the stored license, "
            "keeping the current verdict and retrying next interval",
            exc_info=True,
        )
        return

    try:
        was_gated = license_state.is_gated()
        # When the heartbeat is enabled, the last successful server answer
        # (live or cached) outranks the nominal signed expiry in refresh()'s
        # decision order — see core/license_heartbeat.py. An unset
        # LICENSE_SERVER_URL leaves the report None and this behaves
        # exactly as before.
        server_report = None
        if license_heartbeat.enabled():
            async with AsyncSessionLocal() as db:
                server_report = await license_heartbeat.read_cached_report(db)
        state = license_state.refresh(
            settings.license_key,
            db_text,
            required=settings.is_production and not settings.is_demo_deployment,
            server_report=server_report,
        )
        if license_state.is_gated() and not was_gated:
            log.critical(
                "Periodic license refresh: the license is no longer usable — "
                "this instance is now gated. %s",
                state.problem,
            )
    except Exception:
        log.warning(
            "Periodic license refresh failed — will retry next interval",
            exc_info=True,
        )


async def _periodic_license_refresh():
    """
    Re-evaluates the effective license while the process runs, so an expiry
    actually takes effect.

    `core/license_state.py`'s `current()` returns a CACHED `_state`, and
    `refresh()` had exactly two call sites: this module's own startup
    lifespan (once) and `routers/admin.py`'s paste endpoint. Nothing else.
    `docker-compose.yml` runs the API under `restart: unless-stopped`, which
    restarts on a crash or a host reboot and never on a schedule, so a
    self-hosted family's LAN server simply keeps running — and kept whatever
    verdict it computed at boot.

    For a perpetual or long-dated key that was invisible. It stops being
    invisible the moment a SHORT-dated key exists: a 30-day trial expires on
    day 31 by design, for every trial that does not convert, and without this
    task the gate never goes up and the trial becomes perpetual. That is
    exactly what `docs/DECISIONS.md` entry 2 rejected ("Pay-per-use, never
    zero") — reached by a cached variable rather than by a decision.

    **Once a day is the correct cadence, and more often buys nothing.**
    `LicenseInfo.is_expired` is `expires < date.today()` — date granularity —
    so the verdict is a pure function of the local date and can only change
    at midnight. A six-hourly loop would do the same work four times for one
    possible transition.

    **A failed read skips the cycle rather than refreshing with half the
    inputs**, which is the inverse of the obvious risk and the one that would
    actually hurt. The DB-applied key WINS over the env key
    (`license_state`'s selection order), so calling `refresh(env, None)`
    after a transient database error would discard a renewal the parent
    pasted in-app and gate a family who had paid. A missed cycle costs at
    most a day of enforcement; a wrongly-dropped renewal costs a family
    their lesson.
    """
    while True:
        await asyncio.sleep(_LICENSE_REFRESH_INTERVAL_SECONDS)
        await _refresh_license_once()




async def _discover_local_model_at_startup() -> None:
    """Once at startup, when the local adapter is configured: settle the
    model to send before a child's first turn rather than during it.
    Without LOCAL_LLM_MODEL the local server is asked which model it serves
    (docs/DECISIONS.md entry 43: one served model is used and logged;
    several, none, or an unreachable server is an error naming
    LOCAL_LLM_MODEL, logged and recorded as AI_BACKEND_FAILURE). On an
    Ollama server the model is then checked for enough context for Bede's
    prompt, and a derived model with a 32K context is created when it has
    less (services/adapters/ollama_context.py). Nothing is downloaded,
    replaced or deleted."""
    from services.adapters.openai_compatible_adapter import (
        LocalModelNotConfiguredError, backend_failure_detail,
    )
    from services.adapters.router import resolve_local_only

    if not settings.local_llm_base_url:
        return
    try:
        client = resolve_local_only(settings)
        await client._resolved_model()
    except LocalModelNotConfiguredError as exc:
        await log_event(
            AuditEvent.AI_BACKEND_FAILURE, success=False,
            detail=f"cause=startup adapter=local {backend_failure_detail(exc)}",
        )
    except Exception as exc:  # a policy refusal or a bad URL: reported elsewhere
        from core.log_redaction import exc_summary
        log.warning("Local model check at startup skipped: %s", exc_summary(exc))


async def _periodic_local_health_check():
    """
    Keeps services/model_readiness.py's answer current: whether a lesson
    could reach its model right now. GET /health and /admin/status report
    it, so "the containers are running" can no longer read as "ready" while
    the model is stopped, unreachable or not serving the configured model.

    It checks at once, then every minute while the model answers and on a
    short, growing interval (5 s up to 30 s) while it does not, so recovery
    shows within seconds and nothing has to be restarted. It only reads the
    model server's /models list: it never restarts, pulls or reconfigures
    anything. A cloud provider is not checked here, for the reason
    check_local_adapter_reachable gives (every real turn already proves it).

    The alert path is unchanged in kind: AuditEvent.AI_BACKEND_FAILURE with
    `cause=health_check adapter=local`, now with the reason code, written
    when the model stops answering and at most every 10 minutes while it
    stays down (the old check's cadence), feeding the same pooled anomaly
    rule (core/audit.py's _GLOBAL_ANOMALY_EVENTS) a failed real turn feeds.
    """
    from services import model_readiness

    await model_readiness.run()


def _report_task_end(name: str, task: "asyncio.Task", one_shot: bool = False) -> None:
    """Logs a background job that stopped while the app was still running.

    Every periodic job below catches its own errors and tries again next time,
    so none of them should ever finish. One that does (an error that escaped
    its handler, a bug that returns from the loop) used to stop silently, and
    the work it did (purging expired data, re-reading the license, refreshing
    revoked devices) simply stopped happening with nothing in the logs to say
    so. Cancellation at shutdown is the normal end and is not reported, and
    a one-shot job (the voice-model warm-up) finishing is its normal end too:
    only its failure is.
    See docs/RELIABILITY.md.
    """
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        # The type and where it was raised, never the message: a job's error
        # text can carry a learner's name, a database row or a key, and these
        # logs are read by whoever runs the server (core/log_redaction.py).
        from core.log_redaction import exc_summary

        log.error(
            "Background job %s stopped: %s.%s",
            name, exc_summary(exc),
            "" if one_shot else " It will not run again until the API restarts.",
        )
    elif not one_shot:
        log.error("Background job %s stopped. It will not run again until the API restarts.", name)


def _start_background(coro, name: str, one_shot: bool = False) -> "asyncio.Task":
    """Starts one of the lifespan's background jobs and reports if it ever
    stops (_report_task_end). Every job the lifespan starts goes through this;
    tests/test_background_jobs.py fails on a bare asyncio.create_task there."""
    task = asyncio.create_task(coro, name=name)
    task.add_done_callback(lambda t: _report_task_end(name, t, one_shot))
    return task


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Startup:
      1. Verify Bede's constitution (tamper-evident, digest-pinned — see
         core/constitution.py) BEFORE anything else, including database
         initialization. Already checked once at import time as a
         module-level side effect; re-checked explicitly here so the
         ordering guarantee doesn't depend on which module happened to
         import core.constitution first.
      2. Create database tables (idempotent — safe on every boot)
      3. Load or generate device_salt, DATA_KEY, and the optional
         license heartbeat's install_id from the DB (all first-boot
         persisted state — core/encryption.py).
         PBKDF2 key derivation runs in a thread pool so the event loop
         is not blocked during the ~1.5 s CPU-bound operation.
      4. Resolve the effective license (core/license_state.py): a valid
         license stored in the DB (applied from the parent UI) wins over
         the env LICENSE_KEY. An unlicensed production instance boots into
         a gated "license required" mode (LicenseGateMiddleware) instead
         of refusing to start — the parent renews in-app, no .env edit.
      5. Sync core/parent_credential.py's in-process credentials_version
         cache from the DB — same DB-wins-over-env precedent as licensing,
         applied to PARENT_PASSWORD (core/deps.py checks this cache on
         every parent/parent_pending request, not the DB directly).
      5b. Sync core/provider_state.py's in-process AI-provider-primary
          cache from the DB — same precedent again, applied to WHICH
          configured adapter serves as primary (services/adapters/router.py
          consults this cache on every tutoring turn).
      5c. Sync core/device_registry.py's in-process revoked-device cache
          from the DB (P9) — core/deps.py checks this on every
          parent/child request carrying a device_id claim.
      6. Kick off the voice-model warm-up in the background (non-blocking).
      7. Start the periodic data-retention purge loop (non-blocking) — see
         docs/DATA_RETENTION.md.
      7b. Start the periodic credentials_version and device-revocation
          cache refresh loops (non-blocking) — bounds multi-replica
          staleness for each; see core/parent_credential.py's docstring
          for the full argument. (provider_state has no periodic loop —
          it only ever changes via an explicit parent action, so a
          startup sync is sufficient; credentials_version and device
          revocation both change via a path a *different* session
          — an attacker's stolen one — needs to stop trusting quickly.)
      7c. Start the periodic local-adapter health-check loop
          (non-blocking) — proactively catches a dead/never-started local
          model server rather than only discovering it via a child's
          failed real turn; see _periodic_local_health_check's own
          docstring and CLAUDE.md's "AI backend failure alerting" section.
      7d. Start the optional license-server heartbeat (non-blocking,
          LICENSE_SERVER_URL configured only) — activates once, then
          revalidates daily so renewals and revocations reach a running
          instance without a re-paste; see core/license_heartbeat.py.
    Shutdown:
      8. Dispose the database connection pool cleanly.
      9. Close the pooled httpx clients (OpenAI TTS, Resend) cleanly.
    """
    try:
        constitution.get_constitution()
        log.info("Constitution verified ✓")
        if not await create_tables():
            log.info("Schema owned by the migrator; no DDL at startup ✓")
        async with AsyncSessionLocal() as db:
            await initialize_encryption(settings.master_secret, db)
        log.info("Encryption initialised ✓")
        async with AsyncSessionLocal() as db:
            # The optional license heartbeat's install identity — generated
            # once at first boot, persisted next to device_salt (core/
            # encryption.py). Harmless no-op when the heartbeat is disabled.
            await get_or_create_install_id(db)
        license_server_report = None
        if license_heartbeat.enabled():
            # Seed the first refresh with the last successful heartbeat
            # answer, so a restart during an outage doesn't momentarily
            # fall back to the (nominal) signed expiry.
            async with AsyncSessionLocal() as db:
                license_server_report = await license_heartbeat.read_cached_report(db)
        async with AsyncSessionLocal() as db:
            db_license = await db.get(LicenseConfig, "license")
        license_state.refresh(
            settings.license_key,
            db_license.license_text if db_license else None,
            required=settings.is_production and not settings.is_demo_deployment,
            server_report=license_server_report,
        )
        async with AsyncSessionLocal() as db:
            await parent_credential.refresh_from_db(db)
        async with AsyncSessionLocal() as db:
            await provider_state.refresh_from_db(db)
        async with AsyncSessionLocal() as db:
            await device_registry.refresh_from_db(db)
    # SQLAlchemyError/OSError alongside RuntimeError because the steps above
    # are mostly DATABASE steps, and a database that cannot be reached raises
    # neither a RuntimeError nor anything else this once caught: create_tables()
    # surfaces asyncpg's failure as sqlalchemy.exc.OperationalError, and a DNS
    # failure on the DB host can arrive as a bare socket.gaierror (OSError).
    # Both escaped this handler entirely, so the one boot failure most likely
    # to happen in production — "Postgres is unreachable" — produced an
    # unhandled traceback out of the lifespan instead of the single, greppable
    # "FATAL:" line this block exists to give an operator. Diagnosing a live
    # outage on 2026-08-04 is what surfaced it.
    except (RuntimeError, SQLAlchemyError, OSError) as exc:
        log.critical("FATAL: %s: %s", type(exc).__name__, exc)
        sys.exit(1)

    _log_security_posture()

    warmup_task = _start_background(_warm_voice_models(), "voice-model-warmup", one_shot=True)
    purge_task = _start_background(_periodic_data_purge(), "data-purge")
    # Bounds how long a running replica can keep honouring a token that a
    # SIBLING replica already invalidated by a password change or recovery.
    # A no-op cost on a single-instance deployment (which is what both
    # supported topologies are today) and the thing that stops "change your
    # password to end a takeover" from being quietly false under
    # replication — see core/parent_credential.py and
    # docs/DEPLOYMENT_TOPOLOGY.md.
    credentials_refresh_task = _start_background(parent_credential.periodic_refresh(), "credentials-refresh")
    # Same multi-replica-staleness bound as credentials_refresh_task above,
    # applied to P9's revoked-device set (core/device_registry.py) instead
    # of credentials_version.
    device_refresh_task = _start_background(device_registry.periodic_refresh(), "device-revocation-refresh")
    # Proactively catches a dead/never-started local model server instead of
    # only discovering it via a child's failed real turn — see that
    # function's own docstring and CLAUDE.md's "AI backend failure
    # alerting" section.
    local_health_check_task = _start_background(_periodic_local_health_check(), "local-ai-health-check")
    # An unset LOCAL_LLM_MODEL: find the server's one model, or log the
    # configuration error naming the setting (docs/DECISIONS.md entry 43).
    local_model_task = _start_background(
        _discover_local_model_at_startup(), "local-model-discovery", one_shot=True,
    )
    # Makes an expiry actually take effect on a long-running instance, which
    # nothing did before: license_state.current() is cached and refresh() ran
    # only at startup and on a pasted key. Load-bearing for any short-dated
    # key (a 30-day trial above all) — see that function's own docstring.
    license_refresh_task = _start_background(_periodic_license_refresh(), "license-refresh")
    # The optional license-server heartbeat — only started when
    # LICENSE_SERVER_URL is configured. An unset URL (the default) is the
    # permanent opt-out: no task, no outbound license traffic, byte-for-byte
    # today's offline behavior (asserted as code in
    # tests/test_license_heartbeat.py's opt-out test).
    heartbeat_task = (
        _start_background(license_heartbeat.run_periodic(), "license-heartbeat")
        if license_heartbeat.enabled()
        else None
    )

    yield

    warmup_task.cancel()
    purge_task.cancel()
    credentials_refresh_task.cancel()
    device_refresh_task.cancel()
    local_health_check_task.cancel()
    local_model_task.cancel()
    license_refresh_task.cancel()
    if heartbeat_task is not None:
        heartbeat_task.cancel()

    await engine.dispose()
    log.info("Database connections closed")

    from services import email_service, transcription, voice_synthesis
    await voice_synthesis.aclose_http_client()
    await transcription.aclose_http_client()
    await email_service.aclose_http_client()
    log.info("Pooled HTTP clients closed")


# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(
    title="Bede Homeschool Tutor API",
    description="Secure agentic AI tutor — Classical + Socratic method",
    version="3.0.0",
    lifespan=lifespan,
    docs_url="/docs"        if settings.api_docs_enabled else None,
    redoc_url="/redoc"      if settings.api_docs_enabled else None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)

# ── Middleware ──────────────────────────────────────────────────────────────
# Starlette builds the ASGI stack from `app.user_middleware` by wrapping
# outward: `add_middleware` inserts each new entry at the FRONT of that list
# (see Starlette's `Starlette.add_middleware`), and `build_middleware_stack`
# then wraps the router in `reversed(user_middleware)` order. Net effect:
# the LAST `add_middleware()` call becomes the OUTERMOST layer — first to
# see the request, LAST to touch the response before it leaves the process.
#
# Declared here so GZip is outside every layer that touches a response:
#   request  →  RunningRequests → GZip → LicenseGate → CORS → RateLimit → ExfiltrationGuard → SecurityHeaders → InstanceIdHeader → routes
#   response ←  RunningRequests ← GZip ← LicenseGate ← CORS ← RateLimit ← ExfiltrationGuard ← SecurityHeaders ← InstanceIdHeader ← routes
#
# ExfiltrationGuard must inspect the PLAINTEXT response body — the whole
# point of _BLOCKED_PATTERNS is scanning for leaked key material — so it has
# to run before GZip compresses anything. An earlier ordering had GZip added
# FIRST, which (by the same front-insert/reversed-wrap rule) made GZip the
# INNERMOST layer instead of the outermost one: it compressed the response
# before ExfiltrationGuard ever saw it, so every _BLOCKED_PATTERNS check
# silently stopped matching on any response >= minimum_size sent with
# `Accept-Encoding: gzip` (i.e. every browser) — the guard was scanning gzip
# magic bytes, not the JSON it was written to inspect. See
# tests/test_middleware.py's test_exfiltration_guard_still_scans_a_gzip_
# eligible_response_in_the_assembled_stack for the regression coverage; that
# test builds the real multi-middleware stack specifically because the
# per-middleware unit tests above it can't see an ordering bug like this one.
#
# GZipMiddleware auto-excludes text/event-stream by content-type, so
# /tutor/chat's SSE stream passes through uncompressed and unbuffered
# regardless of where GZip sits in the stack.

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(InstanceIdHeaderMiddleware)
app.add_middleware(ExfiltrationGuard)
app.add_middleware(RateLimitMiddleware)
# LoggingCORSMiddleware is Starlette's CORSMiddleware with identical
# behaviour plus one log line saying why a cross-origin request was refused
# (cors.preflight_refused / cors.origin_not_allowed). See core/middleware.py
# and docs/DIAGNOSTICS.md.
app.add_middleware(
    LoggingCORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    # Without this, a cross-origin response (the demo frontend on Cloudflare
    # Pages calling bede-demo-api.onrender.com) carries X-Bede-Instance over
    # the wire, but fetch()'s Headers object silently drops any header not
    # CORS-safelisted or explicitly exposed here — res.headers.get() would
    # return null forever and InstanceIdHeaderMiddleware's whole point would
    # be invisible to the one place meant to read it. Same-origin deployments
    # (self-hosted behind Caddy/nginx) are unaffected either way; this only
    # matters for the demo's split-origin setup.
    expose_headers=["X-Bede-Instance"],
)
# When an unlicensed production instance is in "license required" mode,
# login/MFA, licensing and parent household review pass. Other routes get a
# clear 403. Added before GZip (so still wrapped BY GZip, i.e. compressed
# on the way out) and after CORS (so a gated response still carries CORS
# headers) — unchanged from the original relative ordering of these two.
app.add_middleware(LicenseGateMiddleware)
# Outermost of the layers that touch a response: compresses only after every other middleware
# — including ExfiltrationGuard's scan — has already run. See the ordering
# note above.
app.add_middleware(GZipMiddleware, minimum_size=500)
# Added LAST, so outside all of them. It only counts, and must see the whole
# life of every request (core/signin_gate.py).
app.add_middleware(RunningRequests)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth.router)
app.include_router(educator_passkeys.router)
app.include_router(mfa.router)
app.include_router(adult_signin.router)
app.include_router(backup_status.router)
app.include_router(recovery.router)
app.include_router(open_sessions.router)
app.include_router(tutor.router)
app.include_router(narration.router)
app.include_router(transcripts.router)
app.include_router(lesson_bookmarks.router)
app.include_router(voice.router)
app.include_router(admin.router)
app.include_router(pod.router)
app.include_router(catalog.router)
app.include_router(consent.router)
app.include_router(sandbox.router)
app.include_router(feedback.router)
app.include_router(inquiries.router)
app.include_router(diagnostic.router)
app.include_router(map_practice.router)
app.include_router(k2_practice.router)
app.include_router(logic_practice.router)
app.include_router(music_practice.router)
app.include_router(play_back.router)
app.include_router(classical_practice.router)
app.include_router(essay_studio.demo_router)  # before `router`: /essay-studio/demo is not a student
app.include_router(essay_studio.router)
app.include_router(recitation.router)
app.include_router(orators_studio.demo_router)  # before `router`: /orators-studio/demo is not a student
app.include_router(orators_studio.router)
app.include_router(practice.status_router)
app.include_router(practice.router)
app.include_router(educators.router)
app.include_router(pilot_campuses.router)
app.include_router(pilot_assessments.campus_router)
app.include_router(pilot_assessments.learner_router)
app.include_router(pilot_diagnostic.router)
app.include_router(pilot_journey.router)
app.include_router(pilot_owner.router)
app.include_router(pilot_tutor_history.router)
app.include_router(pilot_tutor.router)


# Bounds the probe itself. Without a timeout, a connection that hangs rather
# than refusing (a half-open socket, a saturated network path) would hang the
# health check too, and the platform would read "no response" — which is the
# right verdict, but reached by stalling a worker rather than by answering.
_HEALTH_DB_TIMEOUT_SECONDS = 3.0


@app.get("/health")
async def health(response: Response):
    """Readiness check — whether this instance can actually serve, not just
    whether the process is running. No sensitive information returned.

    Deliberately NOT an unconditional `{"status": "ok"}` any more. This is
    the path `render.yaml`'s `healthCheckPath` points at, and a health check
    that cannot fail reports a dead service as healthy. Every real endpoint
    here needs the database — there is no in-memory fallback, see
    core/database.py — so an instance that cannot reach Postgres cannot
    serve a single request. The old version returned 200 anyway: the
    platform dashboard stayed green, nothing alerted, and a live outage on
    2026-08-04 was diagnosed for an hour with "Deployed ✓" on screen the
    whole time, which is precisely the evidence that ruled the database out
    early and wrongly.

    The tradeoff is stated rather than hidden. Returning 503 while the
    database is unreachable means the platform may restart this instance or
    stop routing to it, and if the fault is at the database end a restart
    will not fix it. That is intended. A service that can answer nothing
    should fail visibly rather than sit green absorbing requests it can only
    drop — the failure mode this exists to close is the silent one, and
    trading it for a loud one is the whole point.
    """
    try:
        async with asyncio.timeout(_HEALTH_DB_TIMEOUT_SECONDS):
            async with AsyncSessionLocal() as db:
                await db.execute(text("SELECT 1"))
    except Exception as exc:
        # Logged at WARNING with the exception type, because the platform
        # only records "health check failed" — the reason (timeout vs.
        # refused vs. auth) is the part an operator actually needs, and this
        # is the only place it gets written down.
        log.warning("Health check FAILED — database unreachable: %s: %s", type(exc).__name__, exc)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "degraded", "database": "unreachable",
                "model": _model_readiness_public(), "ready": False}
    model = _model_readiness_public()
    return {"status": "ok", "database": "ok", "model": model,
            "ready": _model_can_teach(model["state"])}


def _model_can_teach(state: str) -> bool:
    from services import model_readiness
    return state in model_readiness.READY_STATES


def _model_readiness_public() -> dict:
    """The model half of readiness (services/model_readiness.py). Kept out of
    the HTTP status on purpose: a stopped model server is not fixed by
    restarting Bede, so a 503 here would only add a restart loop (Docker's
    healthcheck, Render's) to an outage. Callers that mean "can a lesson run"
    read `ready`; `status` still means "this instance can serve requests"."""
    from services import model_readiness
    return model_readiness.current().public()
