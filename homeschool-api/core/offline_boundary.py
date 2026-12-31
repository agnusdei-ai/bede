"""Python network boundary for "keep everything on this computer"
(BEDE_OFFLINE_INSTALLATION=true).

What it allows, and nothing else:
- loopback and unix sockets;
- Bede's own parts, by the names the configuration gives them: the local
  model (LOCAL_LLM_BASE_URL), the database (DATABASE_URL) and the local voice
  (LOCAL_TTS_URL). In the Docker Compose install these are
  `host.docker.internal`, `db` and `voice`, none of which is loopback;
- the packaged stack's own gate (BEDE_EGRESS_PROXY, core/egress_gate.py),
  which holds the same rules for what is behind it;
- the model may also be another computer on the family's own home network
  (owner ruling): a private address (HOME_NETWORKS) or a name that resolves
  only to private addresses. Only that one host, and only the private
  addresses it resolves to, are allowed; a public address it resolves to is
  never recorded, so a connection there is refused, and boot refuses a model
  name that resolves to one;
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

# A family's own network: the private IPv4 ranges, IPv4 link-local, IPv6
# unique-local and IPv6 link-local. Only the model may be reached here, and
# only at the addresses its configured host is or resolves to.
HOME_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
    "fc00::/7", "fe80::/10",
))
_HOSTNAME_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")

_installed = False
_allowed_names: set[str] = set()
# The model host when it is a name: looked up freely, but only the private or
# loopback addresses it resolves to are recorded.
_model_names: set[str] = set()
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


def is_home_network_address(host: object) -> bool:
    """True for an IP literal inside HOME_NETWORKS (judged from text)."""
    literal = _normal_address(host)
    if literal is None:
        return False
    address = ipaddress.ip_address(literal)
    return any(address.version == net.version and address in net for net in HOME_NETWORKS)


def _is_host_name(host: str) -> bool:
    if _normal_address(host) is not None or len(host) > 253:
        return False
    return all(_HOSTNAME_LABEL_RE.fullmatch(label) for label in host.split("."))


def is_model_host(host: object) -> bool:
    """Where the model may run, judged from text: this computer
    (is_local_service_host), a home-network address, or a host name. A name
    is only half-judged here: it must also resolve to home-network or
    loopback addresses only, which model_host_resolution_problem checks at
    boot and the hook enforces on every connection."""
    if host is None:
        return False
    text = _normal_host(host)
    return (is_local_service_host(text) or is_home_network_address(text)
            or _is_host_name(text))


def _is_home_or_loopback(address: str) -> bool:
    return is_loopback_host(address) or is_home_network_address(address)


def model_host_resolution_problem(url: str, resolve) -> str | None:
    """A sentence naming LOCAL_LLM_BASE_URL when its host is a name that
    resolves to an address outside the home network, else None. A name that
    does not resolve right now (the model computer is off) is not a problem
    here: the hook still refuses any public address it resolves to later."""
    host = url_host(url)
    if not host or _normal_address(host) is not None or is_loopback_host(host):
        return None
    try:
        results = resolve(host, None)
    except (OSError, UnicodeError):
        return None
    outside = sorted({
        str(_normal_address(item[4][0])) for item in results
        if item and item[4] and _normal_address(item[4][0]) is not None
        and not _is_home_or_loopback(_normal_address(item[4][0]))
    })
    if outside:
        return (f"LOCAL_LLM_BASE_URL names {host}, which resolves to {outside[0]}, "
                "an address outside this computer and home network")
    return None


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
            or not is_model_host(hostname)
            or parsed.username or parsed.password):
        raise ValueError(
            "Keeping everything on this computer needs LOCAL_LLM_BASE_URL to be a model "
            "server on this computer or another computer in the home (localhost, "
            "host.docker.internal, a compose service name, a private home-network address, "
            "or a name for one), with no password in the address"
        )


def local_model_url_problem(url: str, resolve=None) -> str | None:
    """A sentence naming LOCAL_LLM_BASE_URL when the "local" model is not on
    this computer or the home network, else None. Applies in every mode, not
    only "keep everything on this computer": the local adapter is reported to
    the parent as local, so it must not be a cloud service such as an
    OpenAI-compatible router. A deployment that really runs its own model
    server elsewhere sets LOCAL_LLM_ALLOW_REMOTE=true and is then reported as
    remote (see is_remote_model_url), never as local.

    `resolve` (socket.getaddrinfo's shape) checks a host name's addresses;
    without it only the address text is judged. A name that does not resolve
    right now is not refused here (the model computer may be off)."""
    try:
        parsed = urlsplit(url or "")
        hostname = parsed.hostname
    except ValueError:
        parsed, hostname = None, None
    if (parsed is None or parsed.scheme not in ("http", "https") or not hostname
            or parsed.username or parsed.password or not is_model_host(hostname)):
        # The host only: an address can carry a password, and this is logged.
        return (f"LOCAL_LLM_BASE_URL (host {hostname or 'missing'}) is not a model server on this computer or the home "
                "network (localhost, host.docker.internal, a compose service name, a private "
                "home-network address, or a name for one), with no password in the address. "
                "To use a model server you run elsewhere, set LOCAL_LLM_ALLOW_REMOTE=true; "
                "Bede then reports it as remote, not local")
    if resolve is not None:
        problem = model_host_resolution_problem(url, resolve)
        if problem:
            return (problem + ". To use a model server you run elsewhere, set "
                    "LOCAL_LLM_ALLOW_REMOTE=true; Bede then reports it as remote, not local")
    return None


def is_remote_model_url(url: str, resolve=None) -> bool:
    """True when LOCAL_LLM_BASE_URL is set and fails local_model_url_problem,
    i.e. the model is reachable only because LOCAL_LLM_ALLOW_REMOTE allows it."""
    return bool(url) and local_model_url_problem(url, resolve) is not None


# ── Contradictions, shared by core/config.py and the setup wizard ──────────

def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in _TRUE_WORDS


def offline_problems(env: Mapping[str, object], *, serves_http: bool = True,
                     resolve=None) -> list[str]:
    """Each setting that contradicts BEDE_OFFLINE_INSTALLATION=true, named.

    `env` maps environment-variable names to their values, the way .env
    writes them. Empty list means the combination is consistent. The API
    refuses to start on any non-empty answer (core/config.py), and the setup
    wizard refuses to write one.

    `resolve` (socket.getaddrinfo's shape) also checks that a model host
    name resolves only to home-network addresses. Settings validation passes
    none, so it never touches DNS; install_offline_boundary and the wizard
    pass the real resolver."""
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
    if _truthy(get("LOCAL_LLM_ALLOW_REMOTE")):
        problems.append("LOCAL_LLM_ALLOW_REMOTE allows a model server outside the home; turn it off")
    model_url = get("LOCAL_LLM_BASE_URL")
    if not model_url:
        problems.append("LOCAL_LLM_BASE_URL is empty; a model on this computer is required")
    else:
        try:
            validate_local_model_url(model_url)
        except ValueError:
            problems.append(
                f"LOCAL_LLM_BASE_URL={model_url} is not on this computer or the home network "
                "(use localhost, host.docker.internal, a compose service name, a private "
                "home-network address or a name for one, with no password in it)"
            )
        else:
            problem = model_host_resolution_problem(model_url, resolve) if resolve else None
            if problem:
                problems.append(problem)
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
    hosts = _part_hosts(settings)
    model = url_host(getattr(settings, "local_llm_base_url", "") or "")
    if model and not is_loopback_host(model):
        hosts.add(model)
    return hosts


def _part_hosts(settings) -> set[str]:
    """Database, voice, the outbound gate and (when configured) Resend: reached at whatever
    they resolve to. The model is handled apart (home network only)."""
    hosts: set[str] = set()
    for attr in ("database_url", "local_tts_url", "bede_egress_proxy"):
        host = url_host(getattr(settings, attr, "") or "")
        if host and not is_loopback_host(host):
            hosts.add(host)
    if email_alerts_configured(settings):
        sink = url_host(getattr(settings, "resend_api_base_url", "") or "")
        hosts.add(sink or RESEND_API_HOST)
    return {h for h in hosts if not is_loopback_host(h)}


def _name_allowed(host: object) -> bool:
    """May this name be looked up?"""
    if host is None or is_loopback_host(host):
        return True
    literal = _normal_address(host)
    if literal is not None:
        return literal in _allowed_addresses
    name = _normal_host(host)
    return name in _allowed_names or name in _model_names


def _destination_allowed(host: object) -> bool:
    """May a connection go here? An address must have been recorded. A name
    passed straight to connect() is resolved by C with no record, so only the
    parts' names are trusted that way, never the model's."""
    if host is None or is_loopback_host(host):
        return True
    literal = _normal_address(host)
    if literal is not None:
        return literal in _allowed_addresses
    return _normal_host(host) in _allowed_names


def _record(results: Iterable, home_only: bool = False) -> None:
    for item in results:
        try:
            family, sockaddr = item[0], item[4]
        except (IndexError, TypeError):
            continue
        if family in (socket.AF_INET, socket.AF_INET6) and sockaddr:
            literal = _normal_address(sockaddr[0])
            if literal is not None and (not home_only or _is_home_or_loopback(literal)):
                _allowed_addresses.add(literal)


def _recording_getaddrinfo(host, port, *args, **kwargs):
    results = _real_getaddrinfo(host, port, *args, **kwargs)
    if host is not None and not is_loopback_host(host) and _normal_address(host) is None:
        name = _normal_host(host)
        if name in _allowed_names:
            _record(results)
        elif name in _model_names:
            _record(results, home_only=True)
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
                or not _destination_allowed(address[0])):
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
    model_url = getattr(settings, "local_llm_base_url", "") or ""
    validate_local_model_url(model_url)
    _refuse_uvloop()
    problem = model_host_resolution_problem(model_url, socket.getaddrinfo)
    if problem:
        raise OfflineBoundaryRefused(
            "BEDE_OFFLINE_INSTALLATION=true (keep everything on this computer): " + problem
            + ". Point it at a model on this computer or in the home, or answer No in setup."
        )
    model = url_host(model_url)
    if model and not is_loopback_host(model):
        if _normal_address(model) is not None:
            _allowed_addresses.add(_normal_address(model))
        else:
            _model_names.add(model)
    for host in _part_hosts(settings):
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
