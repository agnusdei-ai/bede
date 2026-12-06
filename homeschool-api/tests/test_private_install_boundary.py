""""Keep everything on this computer" (BEDE_OFFLINE_INSTALLATION=true).

A family install runs in Docker Compose, where the API reaches the local model
at host.docker.internal, Postgres at `db` and the voice at `voice`. None of
those is loopback, so the first boundary (loopback only) refused all three:
boot failed on the model URL, and the database and voice would have been
blocked. These tests pin the replacement:

- the real audit hook, run in a fresh process with real sockets, lets
  through Bede's own parts by the names the configuration gives them and
  refuses everything else, including an address no allowed name resolved to;
- Resend is reachable only when email alerts are configured;
- a setting that would reach outside stops boot, naming the setting;
- the real main.py import installs the boundary, and refuses uvloop, whose
  network calls the hook cannot see;
- the setup wizard and setup.sh write the setting, and never write a .env
  the API refuses.

Name lookups for `db`, `voice` and the like are answered by a small stand-in
resolver installed before the boundary (it raises the same audit event the
real resolver does), because this machine has no such names. Everything
after the lookup is real: the hook, the recording, and the TCP connection to
a real listening socket on this machine's own non-loopback address.
"""
import json
import os
import socket
import subprocess
import sys
import textwrap
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from core.config import Settings
from core import offline_boundary as ob

API = Path(__file__).resolve().parents[1]
ROOT = API.parent


def _own_address() -> str | None:
    """This machine's non-loopback address (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") else address


OWN = _own_address()
needs_own_address = pytest.mark.skipif(OWN is None, reason="no non-loopback address on this machine")
# A home-network address for the model. This machine's own address when it is
# one (a real listener answers); otherwise an unused private address, where a
# connection the boundary allows goes out and times out or is refused by the
# network, which is a different error from the boundary's PermissionError.
HOME = OWN if OWN and ob.is_home_network_address(OWN) else "10.255.255.1"

# Set up in a child process before the boundary: a listener on this machine's
# own address and a resolver that knows the compose names.
_PRELUDE = """
import socket, sys
from types import SimpleNamespace
OWN = {own!r}
server = socket.socket()
server.bind(("0.0.0.0", 0))
server.listen(8)
PORT = server.getsockname()[1]
NAMES = {names!r}
if isinstance(NAMES, list):
    NAMES = dict.fromkeys(NAMES, OWN)
_real = socket.getaddrinfo
def _standin(host, port, family=0, type=0, proto=0, flags=0):
    sys.audit("socket.getaddrinfo", host, port, family, type, proto, flags)
    name = host.decode() if isinstance(host, bytes) else host
    if name in NAMES:
        address = NAMES[name]
        if isinstance(address, list):  # changes from one lookup to the next
            address = address.pop(0) if len(address) > 1 else address[0]
        if address is None:
            raise socket.gaierror("not answering right now: " + name)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, int(port or 0)))]
    if name in ("localhost", None) or name.replace(".", "").isdigit():
        return _real(host, port, family, type, proto, flags)
    raise socket.gaierror("no such name here: " + str(name))
socket.getaddrinfo = _standin

def refused(action):
    try:
        action()
    except PermissionError:
        return True
    return False

# The boundary let it through: success, or a network error that is not the
# boundary's PermissionError.
def went_out(action):
    try:
        action()
    except PermissionError:
        return False
    except OSError:
        return True
    return True
"""


def _run(code: str, env: dict | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    # tests/conftest.py puts a sample ANTHROPIC_API_KEY in the environment.
    full_env = {k: v for k, v in os.environ.items()
                if not k.startswith(("BEDE_", "UVICORN_")) and not k.endswith("_API_KEY")}
    full_env.update(env or {})
    return subprocess.run([sys.executable, "-c", code], cwd=API, env=full_env,
                          capture_output=True, text=True, timeout=timeout)


def _settings_code(**values) -> str:
    base = {"bede_offline_installation": True, "local_llm_base_url": "http://host.docker.internal:11434/v1",
            "database_url": "postgresql+asyncpg://bede_app:x@db:5432/bede",
            "local_tts_url": "http://voice:5000", "resend_api_key": "", "parent_email": ""}
    base.update(values)
    return f"SimpleNamespace(**{base!r})"


# ── 1. The hook, in a fresh process, with real sockets ─────────────────────

@needs_own_address
def test_bedes_own_parts_are_reached_by_name_and_everything_else_is_refused():
    names = {"db": OWN, "voice": OWN, "elsewhere": OWN, "host.docker.internal": HOME}
    code = _PRELUDE.format(own=OWN, names=names) + f"""
from core.offline_boundary import install_offline_boundary
install_offline_boundary({_settings_code()})
for name in ("db", "voice"):
    socket.create_connection((name, PORT), timeout=2).close()
assert went_out(lambda: socket.create_connection(("host.docker.internal", PORT), timeout=1)), "model"
socket.create_connection(("127.0.0.1", PORT), timeout=2).close()
# A name the configuration does not give, even one that resolves here.
assert refused(lambda: socket.getaddrinfo("elsewhere", PORT)), "elsewhere"
assert refused(lambda: socket.getaddrinfo("example.com", 443)), "example.com"
assert refused(lambda: socket.create_connection(("203.0.113.1", 443), timeout=1)), "outside ip"
assert refused(lambda: socket.socket(type=socket.SOCK_DGRAM).sendto(b"x", ("203.0.113.1", 53))), "udp"
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr


@needs_own_address
def test_an_address_is_reachable_only_after_an_allowed_name_resolved_to_it():
    """The same address, by IP, is refused until `db` has resolved to it:
    the boundary does not open whole private ranges."""
    code = _PRELUDE.format(own=OWN, names=["db"]) + f"""
from core.offline_boundary import install_offline_boundary
install_offline_boundary({_settings_code()})
assert refused(lambda: socket.create_connection((OWN, PORT), timeout=1)), "before"
socket.getaddrinfo("db", PORT)
socket.create_connection((OWN, PORT), timeout=2).close()
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr


@needs_own_address
def test_a_part_that_is_not_configured_is_not_allowed():
    code = _PRELUDE.format(own=OWN, names=["voice"]) + f"""
from core.offline_boundary import install_offline_boundary
install_offline_boundary({_settings_code(local_tts_url="")})
assert refused(lambda: socket.create_connection(("voice", PORT), timeout=1))
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr


@needs_own_address
@pytest.mark.parametrize("configured", [False, True])
def test_resend_is_reachable_only_when_email_alerts_are_configured(configured):
    values = {"resend_api_key": "re_test", "parent_email": "parent@example.org"} if configured else {}
    code = _PRELUDE.format(own=OWN, names=[ob.RESEND_API_HOST]) + f"""
from core.offline_boundary import install_offline_boundary
install_offline_boundary({_settings_code(**values)})
if {configured!r}:
    socket.create_connection(({ob.RESEND_API_HOST!r}, PORT), timeout=2).close()
else:
    assert refused(lambda: socket.create_connection(({ob.RESEND_API_HOST!r}, PORT), timeout=1))
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr


# The model on another computer in the home (owner ruling) ------------------

@needs_own_address
def test_a_model_at_a_home_network_address_is_allowed_and_nothing_else_private_is():
    code = _PRELUDE.format(own=OWN, names={}) + f"""
from core.offline_boundary import install_offline_boundary
install_offline_boundary({_settings_code(local_llm_base_url="http://" + HOME + ":11434/v1")})
assert went_out(lambda: socket.create_connection(({HOME!r}, PORT), timeout=1)), "model address"
def raw_connect(address):
    sock = socket.socket()
    sock.settimeout(1)
    try:
        sock.connect((address, PORT))
    finally:
        sock.close()
for other in ("10.9.9.9", "192.168.77.77", "172.20.1.1", "169.254.3.3"):
    # Both layers: the lookup check (create_connection looks the literal up
    # first) and the connect check on its own (a bare connect does not).
    assert refused(lambda: socket.create_connection((other, PORT), timeout=1)), other
    assert refused(lambda: raw_connect(other)), "connect " + other
    assert refused(lambda: socket.getaddrinfo(other, PORT)), "lookup " + other
assert went_out(lambda: raw_connect({HOME!r})), "connect model"
assert refused(lambda: socket.create_connection(("8.8.8.8", 443), timeout=1)), "public"
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr


@needs_own_address
def test_a_model_name_that_resolves_to_the_home_network_is_allowed():
    code = _PRELUDE.format(own=OWN, names={"gpu-box.lan": HOME}) + f"""
from core.offline_boundary import install_offline_boundary
install_offline_boundary({_settings_code(local_llm_base_url="http://gpu-box.lan:8000/v1")})
assert went_out(lambda: socket.create_connection(("gpu-box.lan", PORT), timeout=1)), "model name"
assert refused(lambda: socket.create_connection(("10.9.9.9", PORT), timeout=1)), "unrelated private"
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr


def test_a_model_name_that_resolves_publicly_stops_boot_naming_the_setting():
    code = _PRELUDE.format(own=OWN or "127.0.0.1", names={"public-box.example": "8.8.8.8"}) + f"""
from core.offline_boundary import install_offline_boundary, OfflineBoundaryRefused
try:
    install_offline_boundary({_settings_code(local_llm_base_url="http://public-box.example:8000/v1")})
except OfflineBoundaryRefused as exc:
    print("refused:", exc)
"""
    result = _run(code)
    assert "refused:" in result.stdout and "LOCAL_LLM_BASE_URL" in result.stdout, \
        result.stdout + result.stderr
    assert "8.8.8.8" in result.stdout


def test_a_model_name_that_resolves_publicly_later_is_refused_at_connect():
    """Off at boot (nothing to check then), public afterwards: the lookup is
    allowed, but the public address is never recorded, so the hook refuses
    the connection."""
    code = _PRELUDE.format(own=OWN or "127.0.0.1", names={"flip.lan": [None, "8.8.8.8"]}) + f"""
from core.offline_boundary import install_offline_boundary
install_offline_boundary({_settings_code(local_llm_base_url="http://flip.lan:8000/v1")})
assert refused(lambda: socket.create_connection(("flip.lan", 443), timeout=1)), "public later"
assert refused(lambda: socket.create_connection(("8.8.8.8", 443), timeout=1)), "public address"
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr


def test_a_public_model_address_is_refused_at_install():
    code = f"""
from types import SimpleNamespace
from core.offline_boundary import install_offline_boundary
try:
    install_offline_boundary({_settings_code(local_llm_base_url="http://8.8.8.8:8000/v1")})
except ValueError as exc:
    print("refused:", exc)
"""
    result = _run(code)
    assert "refused:" in result.stdout and "LOCAL_LLM_BASE_URL" in result.stdout, result.stderr


def test_a_resend_key_alone_with_nowhere_to_send_adds_no_exception():
    from types import SimpleNamespace
    assert ob.allowed_hosts(SimpleNamespace(resend_api_key="re_test")) == set()
    assert ob.RESEND_API_HOST in ob.allowed_hosts(
        SimpleNamespace(resend_api_key="re_test", feedback_email="f@example.org"))


def test_the_resend_host_is_the_one_email_service_sends_to():
    from services import email_service
    assert urlsplit(email_service._RESEND_URL).hostname == ob.RESEND_API_HOST


# ── 2. Contradicting settings stop boot, each named ────────────────────────

def _private(**overrides) -> Settings:
    values = {
        "bede_offline_installation": True, "uvicorn_loop": "asyncio", "anthropic_api_key": "",
        "local_llm_base_url": "http://host.docker.internal:11434/v1",
        "database_url": "postgresql+asyncpg://bede_app:x@db:5432/bede",
        "local_tts_url": "http://voice:5000",
    }
    values.update(overrides)
    return Settings(**values)


def test_a_consistent_private_install_boots_with_cloud_photo_reading_off():
    built = _private()
    assert built.practice_cloud_reading_enabled is False


@pytest.mark.parametrize("override,named", [
    ({"openai_api_key": "sk-x"}, "OPENAI_API_KEY"),
    ({"anthropic_api_key": "sk-ant-x"}, "ANTHROPIC_API_KEY"),
    ({"mistral_api_key": "x"}, "MISTRAL_API_KEY"),
    ({"transcription_provider": "openai"}, "TRANSCRIPTION_PROVIDER=openai"),
    ({"tts_provider": "openai"}, "TTS_PROVIDER=openai"),
    ({"mcp_external_enabled": True}, "MCP_EXTERNAL_ENABLED"),
    ({"license_server_url": "https://licenses.example.org"}, "LICENSE_SERVER_URL"),
    ({"local_llm_base_url": "https://8.8.8.8/v1"}, "LOCAL_LLM_BASE_URL"),
    ({"local_llm_base_url": "http://[2001:db8::1]:8000/v1"}, "LOCAL_LLM_BASE_URL"),
    ({"local_llm_base_url": "http://172.32.0.1:8000/v1"}, "LOCAL_LLM_BASE_URL"),
    ({"local_llm_base_url": "http://user:pw@localhost:11434/v1"}, "LOCAL_LLM_BASE_URL"),
    ({"local_llm_base_url": "http://user:pw@192.168.1.50:8000/v1"}, "LOCAL_LLM_BASE_URL"),
    ({"local_llm_base_url": ""}, "LOCAL_LLM_BASE_URL"),
    ({"database_url": "postgresql+asyncpg://u:p@ep-x.neon.tech/bede"}, "DATABASE_URL"),
    ({"uvicorn_loop": "auto"}, "UVICORN_LOOP"),
])
def test_a_setting_that_leaves_this_computer_stops_boot_and_is_named(override, named):
    with pytest.raises(ValueError, match="BEDE_OFFLINE_INSTALLATION") as raised:
        _private(**override)
    assert named in str(raised.value)


@pytest.mark.parametrize("url", [
    "http://192.168.1.50:8000/v1", "http://10.0.0.7:11434/v1", "http://172.20.0.3:8000/v1",
    "http://169.254.10.10:8000/v1", "http://[fd12:3456::50]:8000/v1", "http://[fe80::1]:8000/v1",
    "http://gpu-box.lan:8000/v1", "http://studio.local:11434/v1", "http://bede.home.arpa:8000/v1",
    "http://gpubox:8000/v1",
])
def test_a_model_on_another_computer_in_the_home_is_accepted(url):
    assert _private(local_llm_base_url=url).bede_offline_installation is True


@pytest.mark.parametrize("url", [
    "http://8.8.8.8/v1", "http://192.168.1.50:8000/v1", "http://gpu-box.lan:8000/v1",
])
def test_the_database_and_voice_stay_on_this_computer(url):
    host_url = url.replace("http://", "postgresql+asyncpg://u:p@").replace("/v1", "/bede")
    with pytest.raises(ValueError, match="DATABASE_URL"):
        _private(database_url=host_url)
    with pytest.raises(ValueError, match="LOCAL_TTS_URL"):
        _private(local_tts_url=url.replace("/v1", ""))


def test_every_contradiction_is_named_at_once():
    with pytest.raises(ValueError) as raised:
        _private(openai_api_key="sk-x", license_server_url="https://l.example.org")
    assert "OPENAI_API_KEY" in str(raised.value) and "LICENSE_SERVER_URL" in str(raised.value)


def test_the_locuto_listener_is_not_held_to_the_uvicorn_loop():
    built = _private(bede_process_role="locuto_ipc", uvicorn_loop="auto")
    assert built.bede_offline_installation is True


def test_the_setting_is_off_by_default_and_changes_nothing_then():
    built = Settings(openai_api_key="sk-x", license_server_url="https://l.example.org")
    assert built.bede_offline_installation is False
    assert built.practice_cloud_reading_enabled is True


def test_practice_coach_reports_local_reading_only(monkeypatch):
    from core.config import settings
    from services.practice import extract
    built = _private()
    for name in ("bede_offline_installation", "practice_cloud_reading_enabled", "local_llm_base_url"):
        monkeypatch.setattr(settings, name, getattr(built, name))
    # Even a key slipped past validation is not offered for photos or drafts.
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-x")
    route = extract.reading_route()
    assert route == {"local_available": True, "cloud_provider": None, "draft_provider": None}


# ── 3. The real main.py import path ───────────────────────────────────────

def _main_env(**extra) -> dict:
    env = {
        "BEDE_OFFLINE_INSTALLATION": "true", "UVICORN_LOOP": "asyncio",
        "LOCAL_LLM_BASE_URL": "http://host.docker.internal:11434/v1",
        "DATABASE_URL": "postgresql+asyncpg://bede_app:x@db:5432/bede",
        "LOCAL_TTS_URL": "http://voice:5000", "PRODUCTION": "false",
    }
    env.update(extra)
    return env


@needs_own_address
def test_importing_main_installs_the_boundary_and_asyncio_clients_go_through_it():
    names = {"db": OWN, "voice": OWN, "elsewhere": OWN, "host.docker.internal": HOME}
    code = _PRELUDE.format(own=OWN, names=names) + """
import asyncio
import main
from core import offline_boundary as ob
assert ob._installed

async def check():
    # asyncio's own resolver and connect, the path asyncpg and httpx take.
    for name in ("db", "voice"):
        reader, writer = await asyncio.open_connection(name, PORT)
        writer.close()
    try:
        await asyncio.wait_for(asyncio.open_connection("host.docker.internal", PORT), 1)
    except PermissionError:
        raise AssertionError("the model host was refused")
    except (OSError, asyncio.TimeoutError):
        pass
    for name in ("elsewhere", "example.com"):
        try:
            await asyncio.open_connection(name, 443)
        except PermissionError:
            continue
        raise AssertionError(name + " was not refused")
asyncio.run(check())
print("ok")
"""
    result = _run(code, _main_env())
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr[-3000:]


def test_importing_main_with_a_contradicting_setting_stops_and_names_it():
    result = _run("import main", _main_env(OPENAI_API_KEY="sk-x"))
    assert result.returncode != 0
    assert "OPENAI_API_KEY" in result.stderr and "BEDE_OFFLINE_INSTALLATION" in result.stderr


def test_importing_main_under_uvloop_is_refused():
    """uvloop resolves and connects in libuv, raising no audit event, so the
    boundary would see nothing. uvicorn imports the app inside its running
    loop, which is what this reproduces."""
    pytest.importorskip("uvloop")
    code = """
import uvloop
async def load():
    import main  # noqa: F401
try:
    uvloop.run(load())
except Exception as exc:
    print(type(exc).__name__, exc)
else:
    print("NOT REFUSED")
"""
    result = _run(code, _main_env())
    assert "OfflineBoundaryRefused" in result.stdout and "UVICORN_LOOP=asyncio" in result.stdout, \
        result.stdout + result.stderr[-2000:]


def test_main_installs_the_boundary_before_network_clients_are_imported():
    text = (API / "main.py").read_text()
    assert text.index("install_offline_boundary(settings)") < text.index("from core.database import")


# ── 4. Setup writes it, and never writes what the API refuses ─────────────

def _wizard():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "bede_wizard_private", ROOT / "scripts" / "setup_wizard" / "wizard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wizard = _wizard()

import sys as _sys
_sys.path.insert(0, str(ROOT / "scripts" / "setup_wizard"))
import qualified_for_tests  # noqa: E402
import sys as _sys_q
_sys_q.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "setup_wizard"))
import qualified_for_tests as _qft  # noqa: E402
qualified_for_tests.qualify(wizard)


def _parse(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


def _boots(env: dict) -> Settings:
    kwargs = {k.lower(): v for k, v in env.items() if k.lower() in Settings.model_fields}
    kwargs["production"] = "false"
    kwargs.setdefault("anthropic_api_key", "")  # tests/conftest.py sets a sample one
    return Settings(**kwargs)


def _local_fields(**overrides):
    from tests.test_wizard_and_api_agree_on_credentials import _wizard_fields
    fields = _wizard_fields(private="yes")
    fields.update(overrides)
    return fields


@pytest.fixture
def wizard_env(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setattr(wizard, "REPO_DIR", str(tmp_path))
    return tmp_path


def test_the_wizard_writes_the_setting_and_the_result_boots(wizard_env):
    fields = _local_fields()
    assert wizard.validate(fields) == ""
    env = _parse(wizard.build_env_file(fields))
    assert env["BEDE_OFFLINE_INSTALLATION"] == "true" and env["UVICORN_LOOP"] == "asyncio"
    assert _boots(env).bede_offline_installation is True


def test_the_wizard_writes_nothing_on_no(wizard_env):
    env = _parse(wizard.build_env_file(_local_fields(private="no")))
    assert "BEDE_OFFLINE_INSTALLATION" not in env and "UVICORN_LOOP" not in env


@pytest.mark.parametrize("provider,key_field", [
    ("anthropic", "anthropic_key"), ("openai", "openai_key"), ("mistral", "mistral_key"),
])
def test_the_wizard_refuses_a_cloud_provider_on_yes_and_on_no(wizard_env, provider, key_field):
    """Owner ruling 2026-12-06: never an online provider, whatever the answer."""
    from tests.test_wizard_and_api_agree_on_credentials import _wizard_fields
    for private in ("yes", "no"):
        fields = _wizard_fields(provider=provider, private=private, **{key_field: "sk-test"})
        assert "does not send lessons to an online AI provider" in wizard.validate(fields)


def test_the_wizard_refuses_a_kept_outside_setting_and_names_it(wizard_env):
    (wizard_env / ".env").write_text("LICENSE_SERVER_URL=https://licenses.example.org\n")
    error = wizard.validate(_local_fields())
    assert "LICENSE_SERVER_URL" in error
    with pytest.raises(ValueError, match="LICENSE_SERVER_URL"):
        _boots(_parse(wizard.build_env_file(_local_fields())))


@pytest.mark.parametrize("url", ["http://192.168.1.50:8000/v1", "http://gpu-box.lan:8000/v1"])
def test_the_wizard_accepts_a_qualified_server_in_the_home(wizard_env, monkeypatch, url):
    """A qualified Bede server on the home network, reached through Connect
    to a Bede server; the router's DNS finds a name."""
    host = url.split("//")[1].split(":")[0]
    try:
        monkeypatch.setattr(wizard, "NETWORK", {**wizard.NETWORK, "dns": "192.168.1.1"})
        qualified_for_tests.connect(wizard, host, query=lambda name, qtype, server: ["192.168.1.50"])
        fields = _local_fields()
        assert wizard.validate(fields) == ""
        env = _parse(wizard.build_env_file(fields))
        assert env["LOCAL_LLM_BASE_URL"] == "http://192.168.1.50:11434/v1"
        assert _boots(env).bede_offline_installation is True
    finally:
        wizard._SERVER.clear()


def test_the_wizard_never_connects_to_a_server_outside_the_home(wizard_env):
    asked = []
    v = wizard.connect_server("8.8.8.8", probe=lambda ip: asked.append(ip) or {})
    assert not v.eligible and asked == []


def test_the_wizard_refuses_a_server_name_that_resolves_publicly(wizard_env, monkeypatch):
    monkeypatch.setattr(wizard, "NETWORK", {**wizard.NETWORK, "dns": "192.168.1.1"})
    asked = []
    v = wizard.connect_server("public-box.example", probe=lambda ip: asked.append(ip) or {},
                              query=lambda name, qtype, server: ["8.8.8.8"])
    assert not v.eligible and asked == []


def test_the_wizard_refuses_a_managed_database_with_yes(wizard_env):
    fields = _local_fields(db_choice="managed", database_url="postgresql+asyncpg://u:p@ep-x.neon.tech/bede")
    assert "DATABASE_URL" in wizard.validate(fields)


def test_yes_drops_an_earlier_openai_key_that_would_stop_boot(wizard_env):
    (wizard_env / ".env").write_text("OPENAI_API_KEY=sk-old\n")
    fields = _local_fields()
    assert wizard.validate(fields) == ""
    env = _parse(wizard.build_env_file(fields))
    assert "OPENAI_API_KEY" not in env
    _boots(env)
    # On No too: lessons never go to an online provider (owner ruling 2026-12-06).
    assert "OPENAI_API_KEY" not in _parse(wizard.build_env_file(_local_fields(private="no")))


def test_the_form_defaults_to_yes_only_with_a_model_installed_on_this_computer(wizard_env):
    page = wizard.render_form()
    assert 'name="private" value="no" onclick="privateTouched = true" checked' in page
    (wizard_env / wizard.LOCAL_AI_MARKER_NAME).write_text(
        '{"base_url": "http://host.docker.internal:11434/v1", "model": "ministral-3:3b"}')
    page = wizard.render_form()
    assert 'name="private" value="yes" onclick="privateTouched = true" checked' in page
    assert "Keep everything on this computer?" in page
    assert "Wikimedia" in page and "Email alerts" in page


@pytest.mark.parametrize("written,expected", [("true", "yes"), ("false", "no"), ("maybe", "no")])
def test_a_rerun_keeps_the_existing_answer(wizard_env, written, expected):
    (wizard_env / ".env").write_text(f"BEDE_OFFLINE_INSTALLATION={written}\n")
    assert wizard.existing_choices()["private"] == expected


def test_the_wizard_container_copies_the_rules_it_imports():
    dockerfile = (ROOT / "scripts" / "setup_wizard" / "Dockerfile").read_text()
    assert "homeschool-api/core/offline_boundary.py" in dockerfile


def test_the_boundary_module_needs_nothing_outside_the_standard_library():
    """The wizard's container has no pydantic or httpx."""
    import ast
    tree = ast.parse((API / "core" / "offline_boundary.py").read_text())
    top = {(n.module or "").split(".")[0] for n in tree.body if isinstance(n, ast.ImportFrom)}
    top |= {a.name.split(".")[0] for n in tree.body if isinstance(n, ast.Import) for a in n.names}
    assert top <= {"__future__", "ipaddress", "re", "socket", "sys", "typing", "urllib"}, top


# setup.sh -----------------------------------------------------------------

@pytest.fixture
def setup_sandbox(tmp_path):
    import shutil
    shutil.copy(ROOT / "setup.sh", tmp_path / "setup.sh")
    (tmp_path / "homeschool-api" / "data").mkdir(parents=True)
    shutil.copy(ROOT / "homeschool-api" / "data" / "consent_notice.txt",
                tmp_path / "homeschool-api" / "data" / "consent_notice.txt")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    _qft.write_stubs(stubs)
    return tmp_path


def _setup(sandbox, stdin, **extra_env):
    env = {**os.environ, "PATH": f"{sandbox / 'stubs'}:{os.environ['PATH']}", **extra_env}
    return subprocess.run(["bash", "setup.sh", "--accept-consent-notice"], cwd=sandbox, input=stdin,
                          text=True, capture_output=True, env=env, timeout=60)


_TAIL = "\nparentpass123\n805274199\nlicense-value\n"


def _local_answers(private=""):
    # local db, password, pin, licence, coach, curriculum, private. No AI
    # question: setup.sh finds the qualified private AI (owner ruling 2026-12-06).
    return f"{_TAIL}\n\n{private}\n"


def test_setup_sh_defaults_to_yes_for_a_model_on_this_computer_and_the_result_boots(setup_sandbox):
    result = _setup(setup_sandbox, _local_answers())
    assert result.returncode == 0, result.stdout + result.stderr
    env = _parse((setup_sandbox / ".env").read_text())
    assert env["BEDE_OFFLINE_INSTALLATION"] == "true" and env["UVICORN_LOOP"] == "asyncio"
    assert env["BEDE_FORCE_ADAPTER"] == "local" and env["LOCAL_LLM_BASE_URL"] == "http://host.docker.internal:11434/v1"
    assert "Keep everything on this computer" in result.stdout
    assert _boots(env).bede_offline_installation is True


def test_setup_sh_pauses_and_writes_nothing_without_a_qualified_configuration(setup_sandbox):
    result = _setup(setup_sandbox, "\n", BEDE_TEST_AI="paused")
    assert result.returncode != 0 and not (setup_sandbox / ".env").exists()
    for line in ("Setup paused", "will not continue by switching to a cloud",
                 "No learner content has been sent to an AI provider during this check.",
                 "No home configuration has been qualified yet."):
        assert line in result.stdout, line
    for cloud in ("Anthropic", "OpenAI", "Mistral"):
        assert cloud not in result.stdout


def test_setup_sh_connects_to_a_qualified_server_in_the_home(setup_sandbox):
    result = _setup(setup_sandbox, "bede-server.lan\n" + _local_answers(),
                    BEDE_TEST_AI="paused", BEDE_TEST_SERVER="bede-server.lan=192.168.1.40")
    assert result.returncode == 0, result.stdout + result.stderr
    env = _parse((setup_sandbox / ".env").read_text())
    assert env["LOCAL_LLM_BASE_URL"] == "http://192.168.1.40:11434/v1"
    assert "the Bede server at bede-server.lan" in result.stdout
    assert _boots(env).bede_offline_installation is True


def test_setup_sh_refuses_an_unqualified_server_and_writes_nothing(setup_sandbox):
    result = _setup(setup_sandbox, "8.8.8.8\n\n", BEDE_TEST_AI="paused", BEDE_TEST_SERVER="bede-server.lan=192.168.1.40")
    assert result.returncode != 0 and not (setup_sandbox / ".env").exists()
    assert "not a qualified configuration" in result.stdout


def test_setup_sh_rerun_keeps_yes_and_a_no_drops_it(setup_sandbox):
    assert _setup(setup_sandbox, _local_answers()).returncode == 0
    with open(setup_sandbox / ".env", "a") as handle:
        handle.write("OPENAI_API_KEY=sk-old\n")
    result = _setup(setup_sandbox, "y\n" + _local_answers())
    assert result.returncode == 0, result.stdout + result.stderr
    env = _parse((setup_sandbox / ".env").read_text())
    assert env["BEDE_OFFLINE_INSTALLATION"] == "true" and "OPENAI_API_KEY" not in env
    result = _setup(setup_sandbox, "y\n" + _local_answers(private="n"))
    env = _parse((setup_sandbox / ".env").read_text())
    assert "BEDE_OFFLINE_INSTALLATION" not in env and "UVICORN_LOOP" not in env


# ── 5. Compose passes it ──────────────────────────────────────────────────

def test_compose_passes_both_settings_to_the_api():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert "- BEDE_OFFLINE_INSTALLATION=${BEDE_OFFLINE_INSTALLATION:-false}" in compose
    assert "- UVICORN_LOOP=${UVICORN_LOOP:-auto}" in compose


# ── setup.sh: a paused setup is kept, resumed, removed, or closes itself ───

def test_setup_sh_keeps_a_record_when_paused_and_checks_again_next_run(setup_sandbox):
    record = setup_sandbox / ".bede-setup-paused.json"
    first = _setup(setup_sandbox, "\n", BEDE_TEST_AI="paused")
    assert first.returncode == 4 and "checks again where it stopped" in first.stdout
    data = json.loads(record.read_text())
    assert data["checks"] == 1 and data["reason"] == "not_yet_tested"
    assert set(data) == {"schema", "paused_at", "last_checked_at", "checks", "reason", "code"}   # nothing typed is kept
    assert data["code"] == "BEDE-S101"
    assert "Error code: BEDE-S101" in first.stdout and "For a Bede engineer" in first.stdout
    second = _setup(setup_sandbox, _local_answers())   # the AI is there now
    assert second.returncode == 0, second.stdout + second.stderr
    assert "Checking again from where it stopped" in second.stdout
    assert not record.exists()                          # completed: the record is gone


def test_setup_sh_remove_deletes_only_what_setup_made(setup_sandbox):
    log = setup_sandbox / "docker.log"
    (setup_sandbox / "stubs" / "docker").write_text(
        f"#!/bin/sh\necho \"$*\" >> {log}\n" + (setup_sandbox / "stubs" / "docker").read_text().split("\n", 1)[1])
    _setup(setup_sandbox, "\n", BEDE_TEST_AI="paused")
    result = _setup(setup_sandbox, "r\n", BEDE_TEST_AI="paused")
    assert result.returncode == 0 and "Bede setup removed" in result.stdout
    assert not (setup_sandbox / ".bede-setup-paused.json").exists() and not (setup_sandbox / ".env").exists()
    assert "image rm bede-setup-wizard" in log.read_text()
    assert (setup_sandbox / "setup.sh").exists()        # the folder itself is left alone


def test_setup_sh_closes_after_the_wait_with_no_answer(setup_sandbox):
    env = {**os.environ, "PATH": f"{setup_sandbox / 'stubs'}:{os.environ['PATH']}",
           "BEDE_TEST_AI": "paused", "PAUSE_WAIT_SECONDS": "1"}
    # stdin stays open and silent, as an unattended window would.
    proc = subprocess.Popen(["bash", "setup.sh", "--accept-consent-notice"], cwd=setup_sandbox, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        proc.wait(timeout=30)
        out = proc.stdout.read()
    finally:
        proc.stdin.close()
    assert proc.returncode == 5, out
    assert "paused for 24 hours with no answer" in out
    assert (setup_sandbox / ".bede-setup-paused.json").exists() and not (setup_sandbox / ".env").exists()


def test_setup_sh_waits_24_hours_by_default():
    text = (ROOT / "setup.sh").read_text()
    assert 'PAUSE_WAIT_SECONDS=${PAUSE_WAIT_SECONDS:-86400}' in text
    assert 'read -t "$PAUSE_WAIT_SECONDS"' in text


def test_setup_leaves_no_temporary_files_and_drops_its_own_image(setup_sandbox):
    log = setup_sandbox / "docker.log"
    (setup_sandbox / "stubs" / "docker").write_text(
        f"#!/bin/sh\necho \"$*\" >> {log}\n" + (setup_sandbox / "stubs" / "docker").read_text().split("\n", 1)[1])
    import tempfile
    before = set(os.listdir(tempfile.gettempdir()))
    result = _setup(setup_sandbox, _local_answers())
    assert result.returncode == 0, result.stdout + result.stderr
    assert "image rm bede-setup-wizard" in log.read_text()
    leaked = {f for f in set(os.listdir(tempfile.gettempdir())) - before if f.startswith("tmp.")}
    assert not leaked, leaked
    left = {p.name for p in setup_sandbox.iterdir()}
    assert not {n for n in left if n.startswith((".bede-pause", ".env-tmp", ".bede-setup-paused"))}


def test_the_browser_launchers_drop_the_setup_image_after_a_final_answer():
    common = (ROOT / "scripts" / "setup-gui-common.sh").read_text()
    final = common.index("docker image rm bede-setup-wizard >/dev/null 2>&1 || true\n\n# A non-zero exit")
    assert common.index("  4)") < final < common.index('if [[ "$WIZARD_STATUS" -ne 0 ]]')
    bat = (ROOT / "setup-gui.bat").read_text()
    assert bat.index('"%WIZARD_ERR%"=="5"') < bat.rindex("docker image rm bede-setup-wizard") < bat.index('if not "%WIZARD_ERR%"=="0"')
