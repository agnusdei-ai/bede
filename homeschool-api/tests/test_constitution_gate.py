"""The constitution is in force on every session and every model call.

core/constitution_gate.py refuses a model call whose system prompt does not
carry the constitution; core/constitution.py re-verifies the file at every
session start. These tests drive the REAL paths (the failover client, the
tutor stream, the public demo's chat routes, the real adapter classes) and
break the thing they guard, rather than testing the gate in isolation.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from starlette.requests import Request

import core.constitution as constitution
import core.constitution_gate as gate
from core.audit import AuditEvent
from core.config import settings
from services.adapters import router as adapter_router

API = Path(__file__).resolve().parents[1]
REPO = API.parent


def _preamble() -> str:
    from services.ai_service import _constitution_preamble
    return _constitution_preamble()


class _Stream:
    def __init__(self, owner):
        self.owner = owner

    async def __aenter__(self):
        self.owner.opened += 1
        return self

    async def __aexit__(self, *exc):
        return None

    def __aiter__(self):
        return self._events()

    async def _events(self):
        if False:
            yield None


class _Messages:
    def __init__(self, owner):
        self.owner = owner

    def stream(self, **kw):
        self.owner.sent.append(kw)
        return _Stream(self.owner)

    async def create(self, **kw):
        self.owner.sent.append(kw)
        return object()


class _StubAdapter:
    def __init__(self):
        self.sent, self.opened = [], 0
        self.messages = _Messages(self)


@pytest.fixture
def stubs(monkeypatch):
    """Every adapter name builds a recording stub, still wrapped by the real gate."""
    built = {}

    def make(name):
        built.setdefault(name, _StubAdapter())
        return built[name]

    # The real _build (and so the real gate) runs; only the network clients
    # it constructs are replaced by recording stubs.
    monkeypatch.setattr(adapter_router, "build_anthropic_client", lambda *a, **k: make("anthropic"))
    monkeypatch.setattr(
        adapter_router, "OpenAICompatibleClient",
        lambda base_url="", **k: make("mistral" if base_url == adapter_router._MISTRAL_BASE_URL
                                      else "local" if base_url else "openai"),
    )
    for key in ("anthropic_api_key", "openai_api_key", "mistral_api_key"):
        monkeypatch.setattr(settings, key, "k")
    monkeypatch.setattr(settings, "local_llm_base_url", "")
    monkeypatch.setattr(settings, "bede_force_adapter", "")
    monkeypatch.setattr(settings, "bede_adapter_order", "openai,mistral,anthropic")
    return built


@pytest.fixture(autouse=True)
def _no_demo_signals(monkeypatch):
    """A real demo turn records a structural interaction signal; keep it from
    landing in another test's database."""
    async def _no_signal(*a, **k):
        return None
    monkeypatch.setattr("services.interaction_signals.record_signal", _no_signal)


@pytest.fixture
def audited(monkeypatch):
    seen = []
    import core.audit as audit
    monkeypatch.setattr(audit, "log_event_nowait", lambda event, **kw: seen.append((event, kw)))
    return seen


# ── the gate at the choke point ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_call_without_the_constitution_is_refused_and_never_fails_over(stubs, audited):
    client = adapter_router.resolve_with_failover()
    with pytest.raises(gate.ConstitutionNotCarriedError):
        await client.messages.create(model="m", max_tokens=5, system="You are a tutor.",
                                     messages=[{"role": "user", "content": "hi"}])
    with pytest.raises(gate.ConstitutionNotCarriedError):
        async with client.messages.stream(model="m", max_tokens=5, system=[{"type": "text", "text": "x"}],
                                          messages=[]):
            pass
    # Not one provider was reached, so nothing failed over to a later one.
    assert all(a.sent == [] for a in stubs.values())
    assert [e for e, _ in audited] == [AuditEvent.CONSTITUTION_REFUSED] * 2


@pytest.mark.asyncio
async def test_a_call_carrying_the_constitution_is_sent(stubs):
    client = adapter_router.resolve_with_failover()
    await client.messages.create(model="m", max_tokens=5, system=_preamble() + "\nrules",
                                 messages=[])
    block_form = [{"type": "text", "text": _preamble()}, {"type": "text", "text": "persona"}]
    async with client.messages.stream(model="m", max_tokens=5, system=block_form, messages=[]):
        pass
    assert len(stubs["openai"].sent) == 2


def test_every_entry_point_hands_out_a_gated_client(stubs):
    assert isinstance(adapter_router.get_default_client().messages, gate._GatedMessages)
    assert isinstance(adapter_router.resolve_named("mistral").messages._adapter.messages, gate._GatedMessages)
    failover = adapter_router.resolve_with_failover()
    for name in ("openai", "mistral", "anthropic"):
        assert isinstance(failover._adapter(name).messages, gate._GatedMessages)


@pytest.mark.asyncio
async def test_the_named_client_is_gated_too(stubs):
    named = adapter_router.resolve_named("openai")
    with pytest.raises(gate.ConstitutionNotCarriedError):
        await named.messages.create(model="m", max_tokens=5, system="x", messages=[])
    assert stubs["openai"].sent == []


def test_the_real_adapter_classes_are_gated(monkeypatch):
    """No stub: the real Anthropic client and the real OpenAI-compatible client
    (openai, mistral and the local server) refuse before touching the network."""
    import asyncio
    monkeypatch.setattr(settings, "anthropic_api_key", "k")
    monkeypatch.setattr(settings, "openai_api_key", "k")
    monkeypatch.setattr(settings, "mistral_api_key", "k")
    from services.adapters.openai_compatible_adapter import OpenAICompatibleClient
    for name in ("anthropic", "openai", "mistral"):
        client = adapter_router._build(name, settings)
        assert isinstance(client.messages, gate._GatedMessages), name
        if name != "anthropic":
            assert isinstance(client, OpenAICompatibleClient)
        with pytest.raises(gate.ConstitutionNotCarriedError):
            asyncio.run(client.messages.create(model="m", max_tokens=5, system="x", messages=[]))
    monkeypatch.setattr(settings, "local_llm_base_url", "http://127.0.0.1:11434/v1")
    local = adapter_router.resolve_local_only()
    assert isinstance(local.messages, gate._GatedMessages)
    with pytest.raises(gate.ConstitutionNotCarriedError):
        asyncio.run(local.messages.create(model="m", max_tokens=5, system="x", messages=[]))


def test_an_unknown_exemption_name_is_refused():
    with pytest.raises(ValueError):
        with gate.exempt("because I said so"):
            pass


@pytest.mark.asyncio
async def test_a_named_exemption_passes_and_ends_with_its_block(stubs):
    client = adapter_router.resolve_with_failover()
    with gate.exempt("moderation"):
        await client.messages.create(model="m", max_tokens=5, system="labels only", messages=[])
    with pytest.raises(gate.ConstitutionNotCarriedError):
        await client.messages.create(model="m", max_tokens=5, system="labels only", messages=[])


# ── the real tutor stream, household and public demo ──────────────────────

def _request():
    return Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})


async def _collect(response):
    return [c async for c in response.body_iterator]


@pytest.fixture
def stripped_prompts(monkeypatch, stubs):
    """The tutor and sandbox prompt builders lose the constitution, as if a
    regression dropped it; the client is the real failover client."""
    import services.ai_service as ai
    strip = lambda text: text.replace(_preamble(), "")  # noqa: E731
    real_static, real_sandbox = ai._build_static_prompt, ai._build_sandbox_prompt
    monkeypatch.setattr(ai, "_build_static_prompt", lambda *a, **k: strip(real_static(*a, **k)))
    monkeypatch.setattr(ai, "_build_sandbox_prompt", lambda *a, **k: strip(real_sandbox(*a, **k)))
    monkeypatch.setattr(ai, "_client", adapter_router.resolve_with_failover())
    return stubs


def _tutor_request():
    from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest
    return TutorRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.science, conversation_history=[],
        child_message="Where does a tree's mass come from?",
    )


@pytest.mark.usefixtures("demo_db")
@pytest.mark.asyncio
async def test_the_demo_tutor_chat_refuses_a_prompt_without_the_constitution(stripped_prompts, audited, monkeypatch):
    import core.demo_code_session as demo
    import routers.tutor as tutor
    monkeypatch.setattr(tutor, "log_event_nowait", lambda event, **kw: audited.append((event, kw)))
    code = await demo.generate_code(student_name="Ellie", grade="4")
    response = await tutor.chat(_tutor_request(), _request(), auth={"role": "demo_code", "code": code}, db=None)
    chunks = [json.loads(c) for c in await _collect(response)]
    assert all(a.sent == [] for a in stripped_prompts.values()), "a provider received an ungoverned prompt"
    assert any("went wrong" in c.get("content", "") for c in chunks) and chunks[-1]["type"] == "done"
    assert AuditEvent.CONSTITUTION_REFUSED in [e for e, _ in audited]


@pytest.mark.usefixtures("demo_db")
@pytest.mark.asyncio
async def test_the_demo_sandbox_chat_refuses_a_prompt_without_the_constitution(stripped_prompts, audited):
    import core.demo_code_session as demo
    from models.schemas import SandboxDemoChatRequest
    from routers.sandbox import demo_chat
    code = await demo.generate_code()
    req = SandboxDemoChatRequest(message="Explain photosynthesis.", conversation_history=[])
    response = await demo_chat(req, _request(), auth={"role": "demo_code", "code": code})
    await _collect(response)
    assert all(a.sent == [] for a in stripped_prompts.values())
    assert AuditEvent.CONSTITUTION_REFUSED in [e for e, _ in audited]


@pytest.mark.usefixtures("demo_db")
@pytest.mark.asyncio
async def test_the_household_tutor_turn_is_governed_with_the_real_prompt(stubs, monkeypatch):
    """Control: with the real prompt builder the same turn IS sent, and its
    system opens with the constitution, so the refusal above is the gate's
    doing and not a broken stub."""
    import core.demo_code_session as demo
    import routers.tutor as tutor
    import services.ai_service as ai
    monkeypatch.setattr(ai, "_client", adapter_router.resolve_with_failover())
    code = await demo.generate_code(student_name="Ellie", grade="4")
    await _collect(await tutor.chat(_tutor_request(), _request(), auth={"role": "demo_code", "code": code}, db=None))
    sent = stubs["openai"].sent
    assert sent and _preamble() in gate.system_text(sent[0]["system"])


# ── per-session verification ───────────────────────────────────────────────

@pytest.fixture
def tampered(monkeypatch, tmp_path):
    bad = tmp_path / "bede.constitution.json"
    bad.write_bytes(constitution._CONSTITUTION_PATH.read_bytes() + b" ")
    monkeypatch.setattr(constitution, "_CONSTITUTION_PATH", bad)
    constitution._verified_sessions.clear()


def test_a_session_start_re_reads_the_file_every_time(tampered):
    with pytest.raises(constitution.ConstitutionIntegrityError):
        constitution.verify_for_session("s1")


def test_a_verified_session_id_is_not_re_read_but_a_new_one_is(monkeypatch):
    constitution._verified_sessions.clear()
    reads = []
    monkeypatch.setattr(constitution, "reverify", lambda: reads.append(1))
    constitution.verify_for_session("a")
    constitution.verify_for_session("a")
    constitution.verify_for_session("b")
    constitution.verify_for_session(None)
    constitution.verify_for_session(None)
    assert len(reads) == 4


@pytest.mark.asyncio
async def test_tampering_refuses_demo_code_minting_and_login(tampered, audited, monkeypatch):
    from fastapi import HTTPException
    from routers import auth
    monkeypatch.setattr(auth, "log_event_nowait", lambda event, **kw: audited.append((event, kw)))
    with pytest.raises(HTTPException) as err:
        auth.require_constitution_intact(_request(), role="demo_code")
    assert err.value.status_code == 503 and err.value.detail == constitution.SESSION_REFUSED_LINE
    assert audited[-1][0] == AuditEvent.CONSTITUTION_INTEGRITY
    # Invocation: the routes really carry the check (login body, demo-code dependency).
    src = (API / "routers/auth.py").read_text()
    assert re.search(r"async def login\(.*?require_constitution_intact\(request", src, re.S)
    assert re.search(r"async def create_demo_code\(.*?require_constitution_intact\(request", src, re.S)


@pytest.mark.usefixtures("demo_db")
@pytest.mark.asyncio
async def test_tampering_stops_the_first_turn_of_a_session(tampered, stubs, audited, monkeypatch):
    from fastapi import HTTPException
    import routers.tutor as tutor
    monkeypatch.setattr(tutor, "log_event_nowait", lambda event, **kw: audited.append((event, kw)))
    req = _tutor_request()
    req.session_id = "fresh-session"
    with pytest.raises(HTTPException) as err:
        await tutor.chat(req, _request(), auth={"role": "parent"}, db=None)
    assert err.value.status_code == 503
    assert all(a.sent == [] for a in stubs.values())
    assert AuditEvent.CONSTITUTION_INTEGRITY in [e for e, _ in audited]


def test_the_alert_path_treats_both_events_as_immediate_and_pooled():
    from core import audit
    for event in (AuditEvent.CONSTITUTION_INTEGRITY, AuditEvent.CONSTITUTION_REFUSED):
        assert audit._ANOMALY_RULES[event][0] == 1
        assert event in audit._GLOBAL_ANOMALY_EVENTS


# ── nothing can switch it off ──────────────────────────────────────────────

def test_no_setting_or_example_env_can_disable_the_constitution():
    fields = set(type(settings).model_fields)
    assert not [f for f in fields if "constitution" in f.lower()]
    for path in (API / ".env.example", REPO / ".env.example", REPO / "render.yaml",
                 REPO / "docker-compose.yml", *sorted((REPO / "deploy/demo").glob("*"))):
        if not path.is_file():
            continue
        text = path.read_text(errors="ignore").lower()
        for word in ("constitution_disabled", "disable_constitution", "constitution_enabled",
                     "skip_constitution", "constitution_gate", "bypass_constitution"):
            assert word not in text, f"{path.name} names a constitution switch: {word}"


def test_no_module_reads_an_environment_variable_about_the_constitution():
    hits = []
    for root in ("core", "services", "routers", "main.py"):
        base = API / root
        for p in ([base] if base.is_file() else base.rglob("*.py")):
            tree = ast.parse(p.read_text())
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) \
                        and "constitution" in n.value.lower() and n.value.isupper():
                    hits.append((p.name, n.value))
    assert not hits, hits


def test_the_demo_image_copies_the_gate_and_the_constitution_unchanged():
    dockerfile = (REPO / "deploy/demo/Dockerfile").read_text()
    assert "COPY --chown=sage:sage homeschool-api/ ." in dockerfile
    ignore = (API / ".dockerignore").read_text()
    for needed in ("constitution", "core/constitution_gate.py", "core/constitution.py"):
        assert not any(line.strip().rstrip("/") in (needed, "core", "constitution/bede.constitution.json")
                       for line in ignore.splitlines() if not line.startswith("#"))
    assert (API / "constitution/bede.constitution.json").is_file()


def test_every_exempt_call_site_names_a_registered_exemption():
    """Each call the AST test lists as EXEMPT really sits inside exempt(...)."""
    src = {p: (API / p).read_text() for p in (
        "services/moderation.py", "services/content_screen.py", "services/practice/extract.py",
        "services/practice/generate.py", "services/practice/teacher_quiz.py", "services/orators_studio.py",
        "services/locuto_ipc/draft_capability.py", "routers/pilot_tutor.py",
        "services/contextual_safety.py", "services/safeguarding_handoff.py")}
    used = set()
    for text in src.values():
        used |= set(re.findall(r'exempt\("([a-z_]+)"\)', text))
    used |= {"provider_check"} if 'exempt("provider_check")' in (API / "services/adapters/router.py").read_text() else set()
    assert used == set(gate.EXEMPT), (used ^ set(gate.EXEMPT))


def test_every_construction_path_in_build_returns_through_the_gate():
    """Source guard: no `return` in _build hands back a client ungated."""
    tree = ast.parse((API / "services/adapters/router.py").read_text())
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_build")
    returns = [n for n in ast.walk(build) if isinstance(n, ast.Return)]
    assert len(returns) == 4
    for r in returns:
        assert isinstance(r.value, ast.Call) and r.value.func.id == "gate_messages", ast.unparse(r)
    fallback = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                and getattr(n.func, "id", "") == "build_anthropic_client" and n not in ast.walk(build)]
    for call in fallback:  # the get_default_client() last-resort path
        parent = next(p for p in ast.walk(tree) if isinstance(p, ast.Call) and call in p.args)
        assert parent.func.id == "gate_messages"


def test_each_adapter_path_and_the_offline_refusal_are_built_for_real(monkeypatch):
    """No stubs: construct every adapter through the real _build."""
    from types import SimpleNamespace
    base = dict(anthropic_api_key="k", anthropic_workspace_id="", openai_api_key="k", openai_model="m",
                mistral_api_key="k", mistral_model="m", local_llm_base_url="http://127.0.0.1:11434/v1",
                local_llm_api_key="x", local_llm_model="m", local_llm_fallback_model_list=(),
                bede_offline_installation=False)
    for name in ("anthropic", "openai", "mistral", "local"):
        client = adapter_router._build(name, SimpleNamespace(**base))
        assert isinstance(client.messages, gate._GatedMessages), name
    for name in ("anthropic", "openai", "mistral"):
        with pytest.raises(PermissionError):
            adapter_router._build(name, SimpleNamespace(**{**base, "bede_offline_installation": True}))
