"""Model readiness: "the containers are running" must not read as "ready"
while Bede cannot reach the model that teaches a lesson.

Covers services/model_readiness.py, the adapter check it runs
(OpenAICompatibleClient.model_readiness) and what GET /health reports.
The adapter tests use a stand-in for the OpenAI SDK's models.list(), so they
show which answer each kind of server reply produces, not that a real Ollama
behaves this way; the physical checks on the Mac are separate evidence.
"""
import asyncio
import json
from types import SimpleNamespace

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

import main
from services import model_readiness
from services.adapters import openai_compatible_adapter as oca
from services.adapters.openai_compatible_adapter import OpenAICompatibleClient


@pytest.fixture(autouse=True)
def _fresh():
    model_readiness._reset_for_tests()
    oca._DISCOVERED_MODELS.clear()
    yield
    model_readiness._reset_for_tests()
    oca._DISCOVERED_MODELS.clear()


def _client(model="", fallbacks=(), served=None, raises=None, hang=False):
    c = OpenAICompatibleClient(base_url="http://127.0.0.1:11434/v1", api_key="x",
                               model=model, discover_model=True, fallback_models=fallbacks)

    async def _list():
        if hang:
            await asyncio.sleep(10)
        if raises is not None:
            raise raises
        return SimpleNamespace(data=[SimpleNamespace(id=n) for n in served or ()])

    c._openai = SimpleNamespace(models=SimpleNamespace(list=_list))
    return c


def _request():
    return httpx.Request("GET", "http://127.0.0.1:11434/v1/models")


# ---- the adapter check -------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs, expected", [
    ({"model": "qwen3:8b", "served": ["qwen3:8b"]}, "ready"),
    # Ollama lists an untagged model as name:latest.
    ({"model": "llama3", "served": ["llama3:latest"]}, "ready"),
    # Bede's own context-sized copy beside its base: the base is served.
    ({"model": "qwen3:8b", "served": ["qwen3:8b", "qwen3:8b-bede-ctx32k"]}, "ready"),
    # The copy alone is not enough: a lesson still asks Ollama about the
    # base (ollama_context._ensure) and sends it when it cannot, so a
    # deleted base fails the lesson.
    ({"model": "qwen3:8b", "served": ["qwen3:8b-bede-ctx32k"]}, "model_missing"),
    # Unset LOCAL_LLM_MODEL with one base and its copy is still one model.
    ({"served": ["qwen3:8b", "qwen3:8b-bede-ctx32k"]}, "ready"),
    # A fallback still serves a lesson when the main model is gone.
    ({"model": "big:70b", "fallbacks": ("qwen3:8b",), "served": ["qwen3:8b"]}, "ready"),
    ({"model": "qwen3:8b", "served": ["mistral:7b"]}, "model_missing"),
    ({"model": "qwen3:8b", "served": []}, "model_missing"),
    # LOCAL_LLM_MODEL unset: exactly one served model is the one used.
    ({"served": ["qwen3:8b"]}, "ready"),
    ({"served": ["qwen3:8b", "mistral:7b"]}, "model_not_chosen"),
    ({"served": []}, "model_missing"),
])
async def test_reason_for_each_kind_of_model_list(kwargs, expected):
    assert await _client(**kwargs).model_readiness(timeout_seconds=1) == expected


@pytest.mark.asyncio
async def test_a_previously_discovered_model_is_the_one_checked():
    oca._DISCOVERED_MODELS["http://127.0.0.1:11434/v1"] = "qwen3:8b"
    c = _client(served=["qwen3:8b", "mistral:7b"])
    assert await c.model_readiness(timeout_seconds=1) == "ready"


@pytest.mark.asyncio
async def test_server_not_answering_is_unreachable():
    c = _client(model="m", raises=openai.APIConnectionError(request=_request()))
    assert await c.model_readiness(timeout_seconds=1) == "model_server_unreachable"


@pytest.mark.asyncio
async def test_server_error_is_reported_as_such():
    resp = httpx.Response(500, request=_request())
    c = _client(model="m", raises=openai.InternalServerError("boom", response=resp, body=None))
    assert await c.model_readiness(timeout_seconds=1) == "model_server_error"


@pytest.mark.asyncio
async def test_a_hung_server_is_a_timeout_not_a_hang():
    c = _client(model="m", hang=True)
    assert await c.model_readiness(timeout_seconds=0.05) == "model_server_timeout"


# ---- state, retries and alerts ------------------------------------------

def _probe(*answers):
    seq = list(answers)

    async def _p(_settings):
        v = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(v, Exception):
            raise v
        return v
    return _p


@pytest.mark.asyncio
async def test_state_starts_as_checking_until_the_first_check():
    assert model_readiness.current().state == model_readiness.CHECKING


@pytest.mark.asyncio
async def test_a_check_that_raises_is_not_ready_never_ready():
    r = await model_readiness.check_once(object(), probe=_probe(RuntimeError("x")))
    assert (r.state, r.reason) == (model_readiness.NOT_READY, "check_failed")


@pytest.mark.asyncio
async def test_retries_are_bounded_and_return_to_the_normal_interval_on_recovery():
    down = (model_readiness.NOT_READY, "model_server_unreachable")
    delays = []
    for _ in range(6):
        r = await model_readiness.check_once(object(), probe=_probe(down))
        delays.append(model_readiness.next_delay(r))
    assert delays == [5.0, 10.0, 20.0, 30.0, 30.0, 30.0]
    r = await model_readiness.check_once(object(), probe=_probe((model_readiness.READY, None)))
    assert r.failures == 0
    assert model_readiness.next_delay(r) == model_readiness.READY_INTERVAL_SECONDS


@pytest.mark.asyncio
async def test_since_marks_the_start_of_a_state_not_the_last_check(monkeypatch):
    stamps = iter(["t1", "t2", "t3"])
    monkeypatch.setattr(model_readiness, "_now", lambda: next(stamps))
    down = (model_readiness.NOT_READY, "model_server_unreachable")
    await model_readiness.check_once(object(), probe=_probe(down))
    r = await model_readiness.check_once(object(), probe=_probe(down))
    assert (r.since, r.checked_at, r.failures) == ("t1", "t2", 2)
    r = await model_readiness.check_once(object(), probe=_probe((model_readiness.READY, None)))
    assert (r.since, r.failures) == ("t3", 0)


@pytest.mark.asyncio
async def test_alert_re_arms_after_recovery_and_repeats_only_after_the_interval():
    answers = [(model_readiness.NOT_READY, "model_server_unreachable")] * 3 + \
              [(model_readiness.READY, None)] + \
              [(model_readiness.NOT_READY, "model_missing")] * 2
    seq = list(answers)

    async def probe(_s):
        return seq.pop(0)

    # The clock is read on down checks only: alerts once the outage is
    # ALERT_AFTER_SECONDS old, re-arms after the recovery.
    clock = iter([0.0, 60.0, 61.0, 100.0, 160.0])
    alerts = []

    async def alert(reason):
        alerts.append(reason)

    async def sleep(_):
        if not seq:
            raise asyncio.CancelledError()

    original = model_readiness._probe
    model_readiness._probe = probe
    try:
        with pytest.raises(asyncio.CancelledError):
            await model_readiness.run(settings=object(), sleep=sleep, alert=alert,
                                      clock=lambda: next(clock))
    finally:
        model_readiness._probe = original
    assert alerts == ["model_server_unreachable", "model_missing"]


@pytest.mark.asyncio
async def test_a_failing_alert_does_not_stop_the_loop():
    seq = [(model_readiness.NOT_READY, "model_server_unreachable")] * 3

    async def probe(_s):
        return seq.pop(0)

    async def alert(_r):
        raise RuntimeError("audit down")

    async def sleep(_):
        if not seq:
            raise asyncio.CancelledError()

    original = model_readiness._probe
    model_readiness._probe = probe
    try:
        with pytest.raises(asyncio.CancelledError):
            await model_readiness.run(settings=object(), sleep=sleep, alert=alert,
                                      clock=lambda: 10_000.0)
    finally:
        model_readiness._probe = original
    assert model_readiness.current().failures == 3


@pytest.mark.asyncio
async def test_probe_does_not_check_a_cloud_primary(monkeypatch):
    from services.adapters import router
    monkeypatch.setattr(router, "_is_configured", lambda name, s: True)
    monkeypatch.setattr(router, "current_primary_adapter", lambda s: "openai")
    monkeypatch.setattr(router, "_build", lambda *a: pytest.fail("must not build a client"))
    assert await model_readiness._probe(object()) == (model_readiness.NOT_CHECKED, None)


@pytest.mark.asyncio
async def test_probe_closes_the_client_it_built(monkeypatch):
    from services.adapters import router
    closed = []

    async def _close():
        closed.append(True)

    async def _readiness(timeout_seconds):
        return "ready"

    fake = SimpleNamespace(model_readiness=_readiness, _openai=SimpleNamespace(close=_close))
    monkeypatch.setattr(router, "_is_configured", lambda name, s: True)
    monkeypatch.setattr(router, "current_primary_adapter", lambda s: "local")
    monkeypatch.setattr(router, "_build", lambda *a: fake)
    assert await model_readiness._probe(object()) == (model_readiness.READY, None)
    assert closed == [True]


# ---- GET /health ---------------------------------------------------------

class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, *_a, **_k):
        return None


client = TestClient(main.app)


def _health(monkeypatch, readiness):
    model_readiness._reset_for_tests(readiness)
    monkeypatch.setattr(main, "AsyncSessionLocal", lambda: _Session())
    return client.get("/health")


@pytest.mark.parametrize("readiness, ready", [
    (model_readiness.Readiness(state="ready"), True),
    (model_readiness.Readiness(state="not_checked"), True),
    (model_readiness.Readiness(state="fallback", reason="model_server_unreachable"), True),
    (model_readiness.Readiness(state="checking"), False),
    (model_readiness.Readiness(state="not_ready", reason="model_server_unreachable"), False),
])
def test_health_reports_whether_a_lesson_could_run(monkeypatch, readiness, ready):
    res = _health(monkeypatch, readiness)
    body = res.json()
    # The HTTP status still means "this instance can serve": a stopped model
    # is not fixed by restarting Bede, so it must not trigger a restart loop.
    assert res.status_code == 200
    assert body["status"] == "ok" and body["database"] == "ok"
    assert body["ready"] is ready
    assert body["model"] == readiness.public()


def test_health_shows_no_host_model_or_error_text(monkeypatch):
    res = _health(monkeypatch, model_readiness.Readiness(
        state="not_ready", reason="model_missing", since="2026-12-17T00:00:00+00:00",
        checked_at="2026-12-17T00:00:05+00:00", failures=7))
    assert res.json()["model"] == {"state": "not_ready", "reason": "model_missing"}
    text = json.dumps(res.json())
    for leak in ("11434", "127.0.0.1", "qwen", "since", "failures"):
        assert leak not in text


def test_every_reason_the_adapter_can_give_is_a_documented_code():
    import inspect
    import re
    source = inspect.getsource(OpenAICompatibleClient.model_readiness)
    returned = set(re.findall(r'"(model_[a-z_]+)"', source))
    assert returned and returned <= set(model_readiness.REASONS)


@pytest.mark.asyncio
async def test_no_alert_while_an_outage_is_younger_than_the_grace_period():
    """A Mac reboot starts the API before Ollama: a short outage at start
    writes no AI_BACKEND_FAILURE event (it would count toward the email)."""
    seq = [(model_readiness.NOT_READY, "model_server_unreachable")] * 3 + [(model_readiness.READY, None)]

    async def probe(_s):
        return seq.pop(0)

    clock = iter([0.0, 5.0, 15.0])
    alerts = []

    async def alert(reason):
        alerts.append(reason)

    async def sleep(_):
        if not seq:
            raise asyncio.CancelledError()

    original = model_readiness._probe
    model_readiness._probe = probe
    try:
        with pytest.raises(asyncio.CancelledError):
            await model_readiness.run(settings=object(), sleep=sleep, alert=alert,
                                      clock=lambda: next(clock))
    finally:
        model_readiness._probe = original
    assert alerts == []
    assert model_readiness.current().state == model_readiness.READY


def _fallback_settings(order):
    from types import SimpleNamespace
    return SimpleNamespace(local_llm_base_url="http://host.docker.internal:11434/v1",
                           local_llm_api_key="", local_llm_model="m", local_llm_fallback_model_list=(),
                           local_llm_picture_model="", anthropic_api_key="sk-test",
                           anthropic_workspace_id="", openai_api_key="", mistral_api_key="",
                           bede_offline_installation=False, bede_force_adapter="",
                           bede_adapter_order=order)


@pytest.mark.asyncio
@pytest.mark.parametrize("order,expected", [
    ("local,anthropic", "fallback"),   # a configured backup serves lessons
    ("local", "not_ready"),            # nothing after local: lessons cannot run
])
async def test_a_configured_backup_makes_a_local_outage_fallback_not_not_ready(monkeypatch, order, expected):
    from services.adapters import router

    class _Down:
        async def model_readiness(self, timeout_seconds=5.0):
            return "model_server_unreachable"

    monkeypatch.setattr(router, "_build", lambda name, s: _Down())
    monkeypatch.setattr(router, "approved_provider", lambda name: True)
    from core import provider_state
    monkeypatch.setattr(provider_state, "effective_order", lambda configured: list(configured))
    state, reason = await model_readiness._probe(_fallback_settings(order))
    assert (state, reason) == (expected, "model_server_unreachable")


def test_fallback_counts_as_able_to_teach_and_keeps_rechecking_quickly():
    assert model_readiness.FALLBACK in model_readiness.READY_STATES
    r = model_readiness.Readiness(state=model_readiness.FALLBACK, reason="model_server_unreachable", failures=1)
    assert model_readiness.next_delay(r) == model_readiness.RETRY_SECONDS[0]
