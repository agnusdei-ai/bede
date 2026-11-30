"""Python network boundary for "keep everything on this computer"
(BEDE_OFFLINE_INSTALLATION=true).

What it allows, and nothing else:
- loopback and unix sockets;
- Bede's own parts, by the names the configuration gives them: the local
  model (LOCAL_LLM_BASE_URL), the database (DATABASE_URL) and the local voice
  (LOCAL_TTS_URL). In the Docker Compose install these are
  `host.docker.internal`, `db` and `voice`, none of which is loopback;
- Resend's API host, only when email alerts are configured (a RESEND_API_KEY
  plus somewhere to send to), so safeguarding and other alerts still reach a
  parent (owner ruling).

A name lookup is allowed only for an allowed name. A connection is allowed
only to loopback, a unix socket, an allowed name, or an address that an
allowed name resolved to in this process. Resolutions are recorded by
wrapping socket.getaddrinfo; anything that resolves another way (a C library
calling the system resolver directly) records nothing, so its connection is
refused: the boundary fails closed, never open.

It is a Python audit hook, so it sees only Python's own socket calls. uvloop
does its DNS and connections in libuv and raises no audit event at all, so
the API must run on the standard asyncio loop (UVICORN_LOOP=asyncio), and
install_offline_boundary refuses to start under any other loop.

Not an OS sandbox: an operator who wants a hard guarantee should also deny
egress at the firewall. Models must be provisioned beforehand; nothing here
permits a download.

Dependency-free on purpose: the setup wizard's container copies this file to
apply the same rules before it writes .env (offline_problems).
"""
from __future__ import annotations

import ipaddress
import re
import socket
import sys
from typing import Iterable, Mapping
from urllib.parse import urlsplit

# Where email goes when no loopback sample sink is configured.
# services/email_service.py's _RESEND_URL names the same host;
# tests/test_private_install_boundary.py checks the two agree.
RESEND_API_HOST = "api.resend.com"

# Settings that name a recipient for an email Bede sends.
EMAIL_RECIPIENT_SETTINGS = (
    "PARENT_EMAIL", "SCHOOL_SAFEGUARDING_EMAIL", "FEEDBACK_EMAIL", "SALES_EMAIL",
)

# Names that always mean "this computer" in an install.
_LOCAL_SERVICE_NAMES = frozenset({"localhost", "host.docker.internal"})
# One compose service reaches another by a single-label name (`db`, `voice`).
_SERVICE_NAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,61}[a-z0-9])?")

_TRUE_WORDS = frozenset({"1", "true", "yes", "on", "t", "y"})

_installed = False
_allowed_names: set[str] = set()
_allowed_addresses: set[str] = set()
_real_getaddrinfo = None


class OfflineBoundaryRefused(RuntimeError):
    pass


# ── Host rules ──────────────────────────────────────────────────────────────

def _normal_host(host: object) -> str:
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="replace")
    text = str(host).strip().lower()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return text.rstrip(".")


def _normal_address(host: object) -> str | None:
    """The canonical text of an IP literal (scope id dropped, IPv4-mapped
    IPv6 unwrapped), or None for anything that is not an IP literal."""
    text = _normal_host(host).split("%", 1)[0]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return None
    mapped = getattr(address, "ipv4_mapped", None)
    return str(mapped or address)


def is_loopback_host(host: object) -> bool:
    if host in (None, "", "localhost", b"localhost"):
        return True
    literal = _normal_address(host)
    if literal is None:
        return _normal_host(host) == "localhost"
    return ipaddress.ip_address(literal).is_loopback


def is_local_service_host(host: object) -> bool:
    """True for a host that is this computer, judged from the literal text
    only: loopback, `localhost`, Docker's `host.docker.internal`, or a
    single-label compose service name such as `db`, `voice` or `ollama`.
    A non-loopback IP literal and any dotted name are refused, so a LAN
    machine or a cloud service cannot be named as one of Bede's own parts."""
    if host is None:
        return False
    text = _normal_host(host)
    if not text:
        return False
    if is_loopback_host(text) or text in _LOCAL_SERVICE_NAMES:
        return True
    if _normal_address(text) is not None:
        return False
    return bool(_SERVICE_NAME_RE.fullmatch(text))


def url_host(url: str) -> str | None:
    """The host a URL names, or None (no URL, or no host such as sqlite)."""
    url = (url or "").strip()
    if not url:
        return None
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    return _normal_host(host) if host else None


def validate_local_model_url(url: str) -> None:
    try:
        parsed = urlsplit(url or "")
        hostname = parsed.hostname
    except ValueError:
        hostname = None
        parsed = None
    if (parsed is None or parsed.scheme not in ("http", "https") or not hostname
            or not is_local_service_host(hostname)
            or parsed.username or parsed.password):
        raise ValueError(
            "Keeping everything on this computer needs LOCAL_LLM_BASE_URL to be a model "
            "server on this computer (localhost, host.docker.internal, or a compose service "
            "name), with no password in the address"
        )


# ── Contradictions, shared by core/config.py and the setup wizard ──────────

def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in _TRUE_WORDS


def offline_problems(env: Mapping[str, object], *, serves_http: bool = True) -> list[str]:
    """Each setting that contradicts BEDE_OFFLINE_INSTALLATION=true, named.

    `env` maps environment-variable names to their values, the way .env
    writes them. Empty list means the combination is consistent. The API
    refuses to start on any non-empty answer (core/config.py), and the setup
    wizard refuses to write one."""
    def get(name: str) -> str:
        value = env.get(name)
        return "" if value is None else str(value).strip()

    problems: list[str] = []
    for key, what in (
        ("OPENAI_API_KEY", "an OpenAI key"),
        ("ANTHROPIC_API_KEY", "an Anthropic key"),
        ("MISTRAL_API_KEY", "a key for Mistral's hosted service (the local Mistral model needs none)"),
    ):
        if get(key):
            problems.append(f"{key} is set ({what}); remove it")
    if get("TRANSCRIPTION_PROVIDER").lower() == "openai":
        problems.append("TRANSCRIPTION_PROVIDER=openai sends a child's voice to a cloud service; remove it")
    tts = get("TTS_PROVIDER").lower()
    if tts not in ("", "local", "none"):
        problems.append(f"TTS_PROVIDER={tts} is a cloud voice; remove it or use TTS_PROVIDER=local")
    if _truthy(get("MCP_EXTERNAL_ENABLED")):
        problems.append("MCP_EXTERNAL_ENABLED reaches outside tool servers; turn it off")
    if get("LICENSE_SERVER_URL"):
        problems.append("LICENSE_SERVER_URL checks the license online; remove it (the license key works offline)")
    model_url = get("LOCAL_LLM_BASE_URL")
    if not model_url:
        problems.append("LOCAL_LLM_BASE_URL is empty; a model on this computer is required")
    else:
        try:
            validate_local_model_url(model_url)
        except ValueError:
            problems.append(
                f"LOCAL_LLM_BASE_URL={model_url} is not on this computer (use localhost, "
                "host.docker.internal, or a compose service name, with no password in it)"
            )
    db_host = url_host(get("DATABASE_URL"))
    if db_host is not None and not is_local_service_host(db_host):
        problems.append(
            f"DATABASE_URL names {db_host}, which is not on this computer; use the local database"
        )
    voice_host = url_host(get("LOCAL_TTS_URL"))
    if voice_host is not None and not is_local_service_host(voice_host):
        problems.append(
            f"LOCAL_TTS_URL names {voice_host}, which is not on this computer; use http://voice:5000"
        )
    if serves_http and get("UVICORN_LOOP").lower() != "asyncio":
        problems.append(
            "UVICORN_LOOP must be asyncio: the faster default loop (uvloop) makes network "
            "calls the boundary cannot see"
        )
    return problems


# ── Allowed hosts at run time ───────────────────────────────────────────────

def email_alerts_configured(settings) -> bool:
    """A Resend key plus somewhere to send: a recipient setting, or a real
    sending address (invitations go to addresses typed in the app)."""
    if not (getattr(settings, "resend_api_key", "") or "").strip():
        return False
    if any((getattr(settings, name.lower(), "") or "").strip() for name in EMAIL_RECIPIENT_SETTINGS):
        return True
    sender = (getattr(settings, "resend_from_address", "") or "").strip()
    try:
        from core.config import DEFAULT_RESEND_FROM_ADDRESS
    except Exception:  # pragma: no cover - only outside the API package
        DEFAULT_RESEND_FROM_ADDRESS = ""
    return bool(sender) and sender != DEFAULT_RESEND_FROM_ADDRESS


def allowed_hosts(settings) -> set[str]:
    """Every host the boundary lets this process reach besides loopback."""
    hosts: set[str] = set()
    for attr in ("local_llm_base_url", "database_url", "local_tts_url"):
        host = url_host(getattr(settings, attr, "") or "")
        if host and not is_loopback_host(host):
            hosts.add(host)
    if email_alerts_configured(settings):
        sink = url_host(getattr(settings, "resend_api_base_url", "") or "")
        hosts.add(sink or RESEND_API_HOST)
    return {h for h in hosts if not is_loopback_host(h)}


def _name_allowed(host: object) -> bool:
    if host is None or is_loopback_host(host):
        return True
    literal = _normal_address(host)
    if literal is not None:
        return literal in _allowed_addresses
    return _normal_host(host) in _allowed_names


def _record(results: Iterable) -> None:
    for item in results:
        try:
            family, sockaddr = item[0], item[4]
        except (IndexError, TypeError):
            continue
        if family in (socket.AF_INET, socket.AF_INET6) and sockaddr:
            literal = _normal_address(sockaddr[0])
            if literal is not None:
                _allowed_addresses.add(literal)


def _recording_getaddrinfo(host, port, *args, **kwargs):
    results = _real_getaddrinfo(host, port, *args, **kwargs)
    if host is not None and not is_loopback_host(host) and _name_allowed(host):
        _record(results)
    return results


def _audit_network(event: str, args: tuple) -> None:
    if event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        if not _name_allowed(args[0]):
            raise PermissionError("Offline installation: external name resolution denied")
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        sock, address = args[:2]
        if sock.family == socket.AF_UNIX:
            return
        # A connected socket's sendmsg may have no destination; its connect
        # was already checked. Never permit an external explicit destination.
        if address is None and event == "socket.sendmsg":
            return
        if (sock.family not in (socket.AF_INET, socket.AF_INET6)
                or not isinstance(address, tuple) or not address
                or not _name_allowed(address[0])):
            raise PermissionError("Offline installation: external network access denied")


def _refuse_uvloop() -> None:
    import asyncio
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if type(loop).__module__.split(".", 1)[0] == "uvloop":
        raise OfflineBoundaryRefused(
            "BEDE_OFFLINE_INSTALLATION=true needs the standard asyncio event loop: uvloop "
            "makes network calls Bede's boundary cannot see. Set UVICORN_LOOP=asyncio "
            "(the setup wizard writes it) and restart."
        )


def install_offline_boundary(settings) -> None:
    """Install before importing network clients; a restart is needed to disable."""
    global _installed, _real_getaddrinfo
    if not getattr(settings, "bede_offline_installation", False):
        return
    validate_local_model_url(getattr(settings, "local_llm_base_url", "") or "")
    _refuse_uvloop()
    for host in allowed_hosts(settings):
        literal = _normal_address(host)
        if literal is not None:
            _allowed_addresses.add(literal)
        else:
            _allowed_names.add(host)
    if not _installed:
        _real_getaddrinfo = socket.getaddrinfo
        socket.getaddrinfo = _recording_getaddrinfo
        sys.addaudithook(_audit_network)
        _installed = True
