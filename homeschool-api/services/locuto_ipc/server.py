"""
The Unix-domain-socket listener — bede-ipc-spec.md §1, §2, §7 tied
together. Run as `python -m services.locuto_ipc` (see __main__.py), a
separate process from the main FastAPI `api` app — see this package's
__init__.py docstring for why.

Per-connection flow (§1: one connection per capability invocation, strictly
request/response, never multiplexed):

    accept()
      -> peer credential check (peer_auth.check_peer) -> close if not allowed
      -> read Hello -> send HelloAck
      -> read ONE of: Request (-> dispatch, send Response, then expect Bye/close),
                      Ping (-> Pong, keep waiting), Bye (-> close)
      -> a second Request on an already-served connection is refused and the
         connection is closed — one connection serves exactly one invocation

Kill-switch (§7): `settings.locuto_ipc_enabled` is checked once, at
`serve()` startup — this process simply never binds the socket at all when
it's False. Defaults to True (Bede is meant to interoperate with a paired
Locuto installation out of the box), so this is an explicit opt-OUT rather
than the "empty/off = disabled" opt-in pattern used elsewhere in this
codebase (DEMO_PIN, sandbox_pin, mcp_external_enabled). This is a
restart-based switch, not a live no-restart one: turning it off means
restarting this process with the flag flipped, same as every other
env-based setting here. A live, no-restart toggle would need the same
DB-backed override pattern core/provider_state.py uses for AI-provider
switching — real, larger scope, and not required for v1.

Disabled-but-running, not disabled-and-exited: `serve()` deliberately stays
up (idling on an event that never fires) rather than returning when the
flag is False. The `locuto-ipc` docker-compose service now starts by
default alongside the rest of the stack (no compose profile gate), with
`restart: unless-stopped` — a `serve()` that simply returned on a False
flag would exit `python -m services.locuto_ipc` immediately, and Docker
would restart-loop the container forever. Idling keeps a disabled
deployment's container in a normal, quiet "up" state instead.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import stat
from pathlib import Path

from . import capabilities, protocol
from .framing import FrameError, decode_body, decode_header, encode_body, encode_frame, HEADER_LEN
from .peer_auth import PeerAuthError, check_peer, default_allowed_uids
from .protocol import HelloAckBody, HelloBody, MsgType, Outcome, RequestBody, ResponseBody
from core.config import settings
from services.adapters.router import LocalAdapterUnavailableError, resolve_local_only
from services.adapters.openai_compatible_adapter import LocalModelNotConfiguredError

log = logging.getLogger(__name__)

SERVER_IDENTITY = "bede"
ADAPTER = "local"


def _policy_hash() -> bytes:
    """A partial answer to LOCUTO_CONNECTOR_DECISIONS.md packet 2, not a
    resolution of it — see protocol.HelloAckBody's own docstring. Hashes
    the current (v1: empty) capability registry's names, sorted, so the
    hash changes the moment a real capability is registered and Locuto has
    something concrete to compare across sessions."""
    names = sorted(capabilities.CAPABILITIES.keys())
    digest = hashlib.sha256(",".join(names).encode("utf-8")).digest()
    return digest


async def _adapter_identity() -> str:
    """What HelloAck reports about the model backing capability calls —
    the local adapter's model name if configured, or 'unavailable' if
    resolve_local_only() would raise right now. Never a base_url, API key,
    or anything else that could leak deployment topology unnecessarily.

    An unset LOCAL_LLM_MODEL is resolved exactly as for tutoring
    (docs/DECISIONS.md entry 43): the server's only model, or 'unavailable'
    with the configuration error logged when it serves several, none, or
    cannot be reached. Never a guess."""
    try:
        client = resolve_local_only(settings)
    except LocalAdapterUnavailableError:
        return "unavailable"
    try:
        model = await client._resolved_model()
    except LocalModelNotConfiguredError:
        return "unavailable"
    return f"local:{model}"


async def _read_frame(reader: asyncio.StreamReader) -> tuple[int, int, dict]:
    """Reads exactly one frame. Raises FrameError (malformed) or
    asyncio.IncompleteReadError (peer closed mid-frame) — server.py's
    caller treats both as "close the connection", never as data to
    interpret partially."""
    header_raw = await reader.readexactly(HEADER_LEN)
    version, msg_type, length = decode_header(header_raw)  # raises FrameError if length > MAX_BODY_LEN
    body_raw = await reader.readexactly(length)
    body = decode_body(body_raw)
    return version, msg_type, body


async def _write_frame(writer: asyncio.StreamWriter, msg_type: int, body: dict) -> None:
    writer.write(encode_frame(msg_type, body))
    await writer.drain()


async def _dispatch_request(body: dict) -> ResponseBody:
    """The §6 enforcement point. A capability handler, if one is ever
    registered, is called here and ONLY here — this is the single place a
    Request's capability name is looked up and invoked, so it is also the
    single place that can be audited/tested for "never calls
    get_default_client()/resolve_with_failover()". v1's empty registry
    means every real capability name currently returns Refused; the
    LocalAdapterUnavailableError translation below exists for the first
    capability that DOES get registered, proven correct now rather than
    written for the first time under deadline pressure later."""
    try:
        req = RequestBody.from_body(body)
    except ValueError as exc:
        log.warning("Malformed Request body: %s", exc)
        # No request_id could be parsed reliably — respond with whatever
        # raw value was present, or an empty placeholder, since Error
        # still needs *a* request_id to echo per the wire shape.
        raw_id = body.get("request_id") if isinstance(body.get("request_id"), bytes) else b"\x00" * 16
        return protocol.error(raw_id)

    if req.is_expired():
        log.info("Refused expired Request capability=%r request_id=%s", req.capability, req.request_id.hex())
        return protocol.refused(req.request_id)

    handler = capabilities.get_handler(req.capability)
    if handler is None:
        log.info("Refused unregistered capability=%r request_id=%s", req.capability, req.request_id.hex())
        return protocol.refused(req.request_id)

    try:
        output = await handler(req.input)
    except LocalAdapterUnavailableError:
        # bede-ipc-spec.md §6/§7: never caught-and-retried against a
        # different adapter. Unavailable is the only permitted outcome.
        log.warning("resolve_local_only() unavailable for capability=%r", req.capability)
        return protocol.unavailable(req.request_id)
    except Exception:
        log.exception("Capability handler failed: capability=%r", req.capability)
        return protocol.error(req.request_id)

    # bede-ipc-spec.md §5: max_response_bytes is an upper bound the server must
    # not exceed. An over-bound output is an Error with no body, never a
    # truncated Succeeded, so a partial draft cannot ride out on a failure.
    if len(encode_body(output)) > req.max_response_bytes:
        log.warning("Capability output over max_response_bytes: capability=%r request_id=%s", req.capability, req.request_id.hex())
        return protocol.error(req.request_id)

    return ResponseBody(request_id=req.request_id, outcome=Outcome.SUCCEEDED, output=output)


async def _handle_connection(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    peer_desc = "unknown"
    try:
        sock = writer.get_extra_info("socket")
        if sock is None:
            log.warning("No underlying socket available for peer credential check — closing")
            return
        try:
            uid = check_peer(sock, default_allowed_uids())
            peer_desc = f"uid={uid}"
        except PeerAuthError as exc:
            log.warning("Peer credential check failed, closing connection: %s", exc)
            return

        try:
            _version, msg_type, body = await _read_frame(reader)
        except (FrameError, asyncio.IncompleteReadError) as exc:
            log.warning("Malformed or incomplete Hello from %s: %s", peer_desc, exc)
            return
        if msg_type != MsgType.HELLO:
            log.warning("Expected Hello from %s, got msg_type=%r — closing", peer_desc, msg_type)
            return

        try:
            hello = HelloBody.from_body(body)
        except ValueError as exc:
            log.warning("Refused Hello from %s: %s", peer_desc, exc)
            return
        if hello.version != 1:
            log.warning("Unsupported protocol version %r from %s — closing", hello.version, peer_desc)
            return
        # The model behind the adapter is operator information, not wire
        # information: log it, never send it (the handshake carries only "local").
        log.info("Hello from %s client=%r adapter=%s", peer_desc, hello.client, await _adapter_identity())

        await _write_frame(
            writer,
            MsgType.HELLO_ACK,
            HelloAckBody(
                server=SERVER_IDENTITY, adapter=ADAPTER, version=1, policy_hash=_policy_hash()
            ).to_body(),
        )

        served_request = False
        while True:
            try:
                _version, msg_type, body = await _read_frame(reader)
            except asyncio.IncompleteReadError:
                return  # peer closed — ordinary end of connection
            except FrameError as exc:
                log.warning("Malformed frame from %s: %s — closing", peer_desc, exc)
                return

            if msg_type == MsgType.PING:
                await _write_frame(writer, MsgType.PONG, {})
                continue
            if msg_type == MsgType.BYE:
                return
            if msg_type == MsgType.REQUEST:
                if served_request:
                    # §1: one connection serves exactly one invocation.
                    log.warning("Second Request on an already-served connection from %s — closing", peer_desc)
                    return
                served_request = True
                response = await _dispatch_request(body)
                await _write_frame(writer, MsgType.RESPONSE, response.to_body())
                continue
            log.warning("Unrecognized/reserved msg_type=%r from %s — closing", msg_type, peer_desc)
            return
    except (ConnectionError, asyncio.IncompleteReadError):
        # The peer disappeared mid-write (broken pipe, reset) — an ordinary
        # disconnect, not a bug. Logged at debug so it doesn't read as an
        # error every time a client drops off, while still being visible
        # if someone's actually watching for it.
        log.debug("Connection from %s ended abruptly", peer_desc)
    except Exception:
        log.exception("Unexpected error handling connection from %s", peer_desc)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception as exc:
            log.debug("Closing the connection from %s failed: %s", peer_desc, type(exc).__name__)


def _is_group_or_world_writable(mode: int) -> bool:
    """bede-ipc-spec.md §2's actual requirement, expressed as a predicate."""
    return bool(stat.S_IMODE(mode) & (stat.S_IWGRP | stat.S_IWOTH))


def _prepare_socket_path(path: str) -> None:
    """bede-ipc-spec.md §2: parent directory not group- or world-writable,
    socket file mode 0600. Creates the parent directory (0700) if it
    doesn't exist; removes a stale socket file left over from a previous
    run (a Unix socket bind() fails on an existing path unconditionally).

    The chmod is best-effort BY NECESSITY. The socket's directory is a
    bind-mount (docker-compose.yml, so a native Locuto process on the host
    can reach it), and Docker creates a missing bind-mount source as
    root-owned. This container runs as `sage`, which cannot chmod a
    directory it does not own: the call raises EPERM — "Operation not
    permitted", distinct from a permissions denial — and that killed the
    process before it could serve anything.

    What §2 actually requires is that the directory not be group- or
    world-writable, never that WE were the one to set that. So an
    already-compliant directory is accepted as-is. A genuinely permissive
    one we cannot tighten is still refused."""
    p = Path(path)
    parent = p.parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(parent, 0o700)  # mkdir's mode is masked by umask; be explicit
    except PermissionError:
        mode = parent.stat().st_mode
        if _is_group_or_world_writable(mode):
            raise PermissionError(
                f"{parent} is group- or world-writable (mode {stat.S_IMODE(mode):04o}) "
                f"and this process does not own it, so it cannot be tightened. "
                f"bede-ipc-spec.md §2 requires a private directory; refusing to "
                f"bind a socket into a shared one."
            ) from None
        log.warning(
            "Could not chmod %s (not owned by this process); its mode %04o already "
            "satisfies bede-ipc-spec.md §2, so continuing.",
            parent, stat.S_IMODE(mode),
        )
    if p.exists():
        if stat.S_ISSOCK(p.stat().st_mode):
            p.unlink()
        else:
            raise RuntimeError(f"{path} exists and is not a socket — refusing to remove it")


async def serve(socket_path: str | None = None) -> None:
    """Binds and serves forever. Refuses to bind the socket at all if
    settings.locuto_ipc_enabled is False at startup — checked once, not
    live (see this module's own docstring). Deliberately does not RETURN in
    that case: it idles on an Event that never fires, so the owning process
    (`python -m services.locuto_ipc`, run under `restart: unless-stopped`
    in docker-compose.yml) stays up rather than exiting and being
    restart-looped by Docker — the listener defaults to enabled, so a
    deployer who explicitly disables it should get a quiet, stable
    container, not a crash loop."""
    if not settings.locuto_ipc_enabled:
        log.info("locuto_ipc_enabled is False — not starting the listener")
        await asyncio.Event().wait()
        return

    path = socket_path or settings.locuto_ipc_socket_path
    try:
        _prepare_socket_path(path)
        server = await asyncio.start_unix_server(_handle_connection, path=path)
        os.chmod(path, 0o600)
    except OSError as exc:
        # Same reasoning as the disabled branch above, for a different cause:
        # exiting here means Docker restart-loops this container forever under
        # `restart: unless-stopped`. That loop is not just untidy — it reprints
        # this traceback every second or so, and `docker compose logs` is what
        # production-regression's own "Dump logs on failure" step captures, so
        # a looping listener drowns the diagnostics for every OTHER failure in
        # the stack. Report the cause once, clearly, and idle.
        log.error(
            "Locuto IPC listener could not bind %s (%s). The connector is "
            "unavailable for this run; the rest of the stack is unaffected. "
            "Most likely the socket's host directory is owned by another user: "
            "Docker creates a missing bind-mount source as root, and this "
            "container runs unprivileged. Idling rather than restart-looping.",
            path, exc,
        )
        await asyncio.Event().wait()
        return
    log.info("Locuto IPC listener bound at %s", path)

    try:
        async with server:
            await server.serve_forever()
    finally:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Could not remove the IPC socket at %s: %s", path, type(exc).__name__)
