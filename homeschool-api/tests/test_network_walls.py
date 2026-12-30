"""Only one container can reach the internet, and it goes only where this
installation was set up to go.

The layout half reads docker-compose.yml: who is on which network, and that
the networks without a way out stay that way. The gate half runs
core/egress_gate.py on real sockets. That Docker really enforces the layout is
proved on the real stack by production-regression.yml ("Confirm only Bede's
gate can reach the internet")."""
import asyncio
import contextlib
import json
import re
from pathlib import Path

import httpx
import pytest
import yaml

from core import egress_gate as eg

_REPO = Path(__file__).resolve().parents[2]
_COMPOSE = yaml.safe_load((_REPO / "docker-compose.yml").read_text())
_SERVICES = _COMPOSE["services"]
_CADDYFILE = (_REPO / "Caddyfile").read_text()


# ── The layout ──────────────────────────────────────────────────────────────

def _on(network):
    return {name for name, svc in _SERVICES.items() if network in svc.get("networks", [])}


def test_every_service_names_its_networks():
    """A service with none joins Compose's default network, which has a route
    to the internet."""
    assert not [n for n, s in _SERVICES.items() if not s.get("networks")]


def test_only_the_gate_is_on_a_network_with_a_way_out():
    walled = {n for n, net in _COMPOSE["networks"].items() if net.get("internal") is True}
    assert walled == {"front", "voice", "gate"}
    assert _COMPOSE["networks"]["data"]["internal"] == "${BEDE_DATABASE_INTERNAL:-true}"
    assert set(_COMPOSE["networks"]) - walled == {"data", "outside", "edge"}
    assert _on("outside") == {"egress"}
    assert _on("edge") == {"caddy"}
    # Published ports need an ordinary network; without masquerading, nothing
    # Caddy sends to the internet can be answered.
    assert _COMPOSE["networks"]["edge"]["driver_opts"] == {"com.docker.network.bridge.enable_ip_masquerade": "false"}


def test_only_the_api_and_the_database_jobs_can_find_the_database():
    assert _on("data") == {"api", "migrate", "backup", "db"}
    assert _on("gate") == {"api", "locuto-ipc", "egress"}
    assert _on("voice") == {"api", "voice"}


def test_only_the_gate_can_reach_this_computer_from_inside():
    assert [n for n, s in _SERVICES.items() if s.get("extra_hosts")] == ["egress"]


@pytest.mark.parametrize("name", sorted(_SERVICES))
def test_every_container_runs_with_few_powers(name):
    svc = _SERVICES[name]
    assert svc.get("cap_drop") == ["ALL"]
    assert svc.get("read_only") is True
    assert svc.get("pids_limit")
    allowed = {"ui": {"NET_BIND_SERVICE", "CHOWN", "SETUID", "SETGID"}, "caddy": {"NET_BIND_SERVICE"},
               "db": {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"}}.get(name, set())
    assert set(svc.get("cap_add", [])) == allowed
    assert not {"privileged", "network_mode", "pid", "ipc", "devices"} & set(svc)
    assert not [v for v in svc.get("volumes", []) if "docker.sock" in v]


def _env(name):
    return dict(line.split("=", 1) for line in _SERVICES[name]["environment"])


@pytest.mark.parametrize("name", ["api", "locuto-ipc"])
def test_the_api_is_told_where_the_gate_is(name):
    env = _env(name)
    where = f"http://egress:{eg.PORT}"
    assert {env[k] for k in ("BEDE_EGRESS_PROXY", "HTTPS_PROXY", "HTTP_PROXY")} == {where}
    assert {"localhost", "127.0.0.1"} <= set(env["NO_PROXY"].split(","))


def test_the_gate_is_never_given_a_key():
    env = _env("egress")
    for name, value in env.items():
        for secret in re.findall(r"\$\{(\w*(?:KEY|SECRET|PASSWORD|PIN)\w*)", value):
            assert value == f"${{{secret}:+configured}}", (name, value)
    # Every name the gate reads is passed, and nothing it does not read.
    source = (_REPO / "homeschool-api" / "core" / "egress_gate.py").read_text()
    read = set(re.findall(r'env\.get\("(\w+)"', source)) | set(eg.HOSTED)
    assert set(env) == read


def test_caddy_answers_only_devices_at_home():
    snippet = _CADDYFILE.split("(home_only) {", 1)[1].split("\n}", 1)[0]
    assert "not remote_ip private_ranges" in snippet and "abort @outside" in snippet
    assert _CADDYFILE.count("import home_only") == 2  # https and http
    https, http = _CADDYFILE.split("\n:443 {", 1)[1].split("\n:80 {", 1)
    assert https.index("import home_only") < https.index("reverse_proxy")
    assert http.index("import home_only") < http.index("redir ")


def test_the_operator_bundle_ships_the_gate():
    assert '"egress": "api"' in (_REPO / "packaging" / "build_operator_bundle.py").read_text()


# ── What the gate opens ─────────────────────────────────────────────────────

FULL = {
    "LOCAL_LLM_BASE_URL": "http://host.docker.internal:11434/v1", "EGRESS_ANTHROPIC": "configured",
    "EGRESS_OPENAI": "configured", "EGRESS_MISTRAL": "configured", "EGRESS_EMAIL": "configured",
    "LICENSE_SERVER_URL": "https://licensing.example.com", "MCP_EXTERNAL_ENABLED": "true",
    "MCP_EXTERNAL_SERVERS": json.dumps([{"name": "books", "url": "http://192.168.1.9:7000/mcp"}]),
}


def test_each_configured_service_opens_exactly_its_own_place():
    assert {k: r.where for k, r in eg.rules_from(FULL).items()} == {
        ("host.docker.internal", 11434): "home", ("api.anthropic.com", 443): "public",
        ("api.openai.com", 443): "public", ("api.mistral.ai", 443): "public",
        ("api.resend.com", 443): "public", ("licensing.example.com", 443): "public",
        ("192.168.1.9", 7000): "any",
    }


def test_nothing_configured_opens_nothing():
    assert eg.rules_from({}) == {}
    assert eg.rules_from({**{k: "" for k in FULL}, "MCP_EXTERNAL_SERVERS": FULL["MCP_EXTERNAL_SERVERS"]}) == {}
    assert eg.rules_from({"MCP_EXTERNAL_ENABLED": "true", "MCP_EXTERNAL_SERVERS": "not json"}) == {}


def test_keep_everything_on_this_computer_leaves_the_model_and_email():
    rules = eg.rules_from({**FULL, "BEDE_OFFLINE_INSTALLATION": "true", "LOCAL_LLM_ALLOW_REMOTE": "true"})
    assert {k: r.where for k, r in rules.items()} == {
        ("host.docker.internal", 11434): "home", ("api.resend.com", 443): "public"}


def test_the_hosted_places_are_the_ones_the_api_uses():
    from services.adapters.router import _MISTRAL_BASE_URL
    from services.email_service import _RESEND_URL
    assert httpx.URL(_MISTRAL_BASE_URL).host == eg.HOSTED["EGRESS_MISTRAL"]
    assert httpx.URL(_RESEND_URL).host == eg.RESEND_API_HOST
    import anthropic
    import openai
    assert openai.OpenAI(api_key="x", base_url=None).base_url.host == eg.HOSTED["EGRESS_OPENAI"]
    assert anthropic.Anthropic(api_key="x").base_url.host == eg.HOSTED["EGRESS_ANTHROPIC"]


@pytest.mark.parametrize("address,where,ok", [
    ("8.8.8.8", "public", True), ("192.168.1.5", "public", False), ("127.0.0.1", "public", False),
    ("169.254.169.254", "public", False), ("::ffff:10.0.0.1", "public", False), ("fd00::1", "public", False),
    ("192.168.1.5", "home", True), ("172.17.0.1", "home", True), ("8.8.8.8", "home", False),
    ("8.8.8.8", "any", True), ("nonsense", "any", False),
])
def test_a_place_must_also_resolve_to_the_right_kind_of_address(address, where, ok):
    assert eg.address_allowed(address, where) is ok


# ── The gate itself, on real sockets ────────────────────────────────────────

class _Upstream:
    """A stand-in model server that records what reached it."""

    def __init__(self):
        self.heads, self.closed = [], asyncio.Event()

    async def handle(self, reader, writer):
        self.heads.append((await reader.readuntil(b"\r\n\r\n")).decode())
        if "/slow" in self.heads[-1]:
            writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n")
            await writer.drain()
            await reader.read()  # until the caller leaves
            self.closed.set()
        else:
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        writer.close()


def _run(scenario, env=None):
    async def main():
        up = _Upstream()
        server = await asyncio.start_server(up.handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        gate = await eg.serve(env or {"LOCAL_LLM_BASE_URL": f"http://localhost:{port}/v1"}, "127.0.0.1", 0)
        proxy = f"http://127.0.0.1:{gate.sockets[0].getsockname()[1]}"
        try:
            await asyncio.wait_for(scenario(up, port, proxy), 20)
        finally:  # not `async with`, which would wait for a connection left open
            server.close()
            gate.close()
    asyncio.run(main())


def test_a_model_request_arrives_as_an_ordinary_one():
    async def scenario(up, port, proxy):
        async with httpx.AsyncClient(trust_env=False, proxy=proxy) as http:
            for _ in range(2):
                r = await http.post(f"http://localhost:{port}/v1/chat?x=1", json={"a": 1})
                assert (r.status_code, r.text) == (200, "ok")
        assert up.heads[0].startswith("POST /v1/chat?x=1 HTTP/1.1\r\n")
        assert f"host: localhost:{port}" in up.heads[0].lower()
        assert "proxy-" not in up.heads[0].lower()
    _run(scenario)


def test_a_child_who_leaves_stops_the_model():
    async def scenario(up, port, proxy):
        async with httpx.AsyncClient(trust_env=False, proxy=proxy) as http:
            async with http.stream("GET", f"http://localhost:{port}/slow") as r:
                async for chunk in r.aiter_raw():
                    assert chunk == b"abc"
                    break
        await asyncio.wait_for(up.closed.wait(), 5)
    _run(scenario)


@pytest.mark.parametrize("url", ["https://evil.example/", "http://evil.example/", "http://localhost:1/", "https://1.1.1.1/"])
def test_anywhere_else_is_refused_and_never_looked_up(url, monkeypatch):
    async def scenario(up, port, proxy):
        loop = asyncio.get_running_loop()
        looked = []
        real = loop.getaddrinfo

        async def spy(host, *a, **k):
            looked.append(host)
            return await real(host, *a, **k)
        monkeypatch.setattr(loop, "getaddrinfo", spy)
        async with httpx.AsyncClient(trust_env=False, proxy=proxy) as http:
            with pytest.raises(httpx.TransportError):
                await http.get(url)
        assert set(looked) <= {"127.0.0.1"}  # the client finding the gate
        assert not up.heads
    _run(scenario)


def test_a_cloud_name_that_points_home_is_refused(monkeypatch):
    async def scenario(up, port, proxy):
        gate = eg.Gate(eg.rules_from({"EGRESS_OPENAI": "configured"}))

        async def home(*a, **k):
            return [(2, 1, 6, "", ("192.168.1.1", 443))]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", home)
        with pytest.raises(eg.Refused, match="not public"):
            await gate.connect("api.openai.com", 443)
    _run(scenario)


def test_a_model_that_is_off_reads_as_a_connection_failure():
    """Not as an answer: the readiness check and the backup provider both tell
    the two apart."""
    async def scenario(up, port, proxy):
        async with httpx.AsyncClient(trust_env=False, proxy=proxy) as http:
            with pytest.raises(httpx.TransportError):
                await http.get("http://localhost:9/v1/models")
    _run(scenario, {"LOCAL_LLM_BASE_URL": "http://localhost:9/v1"})


def test_a_request_line_cannot_smuggle_another_destination():
    async def scenario(up, port, proxy):
        p = int(proxy.rsplit(":", 1)[1])
        for head in (f"GET http://localhost:{port}@evil.example/ HTTP/1.1\r\n\r\n", "GET /v1 HTTP/1.1\r\n\r\n",
                     "CONNECT localhost HTTP/1.1\r\n\r\n", "nonsense\r\n\r\n", "GET " + "a" * 40000 + "\r\n\r\n"):
            r, w = await asyncio.open_connection("127.0.0.1", p)
            w.write(head.encode())
            assert b" 200 " not in await r.read()
            w.close()
        assert not up.heads
    _run(scenario)


# ── The API's own clients go through it ─────────────────────────────────────

def test_the_local_model_clients_use_the_gate(monkeypatch):
    """These three ignore proxies from the environment on purpose, so they have
    to be told about Bede's own gate. Driven for real: a request that skipped
    the gate would still arrive here, so the gate's own count is what matters."""
    from core.config import settings
    from services import local_model_residency as residency
    from services.adapters import ollama_context
    from services.adapters.openai_compatible_adapter import OpenAICompatibleClient

    async def scenario(up, port, proxy):
        base = f"http://localhost:{port}/v1"
        seen = []
        real = eg.Gate.connect

        async def counting(self, host, p):
            seen.append(p)
            return await real(self, host, p)
        monkeypatch.setattr(eg.Gate, "connect", counting)
        monkeypatch.setattr(settings, "bede_egress_proxy", proxy)
        monkeypatch.setattr(settings, "bede_offline_installation", True)
        monkeypatch.setattr(settings, "local_llm_base_url", base)
        client = OpenAICompatibleClient(base_url=base, model="m", strict_local_transport=True)
        with pytest.raises(Exception):
            await client._openai.models.list()
        assert len(seen) >= 1, "the strict local client went around the gate"
        n = len(seen)
        with contextlib.suppress(Exception):  # this stand-in is not a real Ollama
            await ollama_context.ensure_context(base, "m")
        assert len(seen) > n, "the context check went around the gate"
        n = len(seen)
        monkeypatch.setattr(settings, "local_model_stays_for_lessons", True)
        monkeypatch.setattr(residency.local_model_slots, "local_model_is_primary", lambda: True)
        monkeypatch.setattr(residency, "_asked_at", None)
        await residency.stay_for_lesson()
        assert len(seen) > n, "the stay-loaded request went around the gate"
    _run(scenario)


def test_the_offline_boundary_lets_the_api_reach_the_gate():
    from types import SimpleNamespace
    from core.offline_boundary import allowed_hosts
    hosts = allowed_hosts(SimpleNamespace(bede_egress_proxy="http://egress:3128", database_url="", local_tts_url="",
                                          local_llm_base_url="", resend_api_key=""))
    assert hosts == {"egress"}


def test_a_caddyfile_edit_runs_this_suite():
    line = next(l for l in (_REPO / ".github" / "workflows" / "test.yml").read_text().splitlines()
                if "grep -qE" in l and "docker-compose" in l)
    assert "|Caddyfile|" in line
