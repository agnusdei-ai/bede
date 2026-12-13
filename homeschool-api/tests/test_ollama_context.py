"""A local Ollama model runs with enough context for Bede's prompt
(services/adapters/ollama_context.py).

Bede's first turn is about 17,000-19,000 tokens and Ollama's default context
below 24 GB of GPU memory is 4,096, with no way to raise it through the
OpenAI-compatible endpoint. These tests drive the REAL adapter and the REAL
startup hook against a stand-in Ollama over HTTP that keeps each model's
`num_ctx` the way Ollama does (a derived model created with "from" and
"parameters"), so what reaches /v1/chat/completions is observed, not assumed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from services.adapters import ollama_context
from services.adapters import openai_compatible_adapter as adapter
from services.adapters.ollama_context import (
    CONTEXT_TOKENS, base_of, derived_name, without_derived,
)
from services.adapters.openai_compatible_adapter import OpenAICompatibleClient


@pytest.fixture(autouse=True)
def _fresh():
    ollama_context._reset_for_tests()
    adapter._DISCOVERED_MODELS.clear()
    adapter._LOGGED_PROBLEMS.clear()
    yield
    ollama_context._reset_for_tests()
    adapter._DISCOVERED_MODELS.clear()


class FakeOllama:
    """Ollama's /api/show, /api/create, /v1/models and /v1/chat/completions.
    `models` maps a name to its num_ctx (None: Ollama's default)."""

    def __init__(self, models, *, trained=131072, create_status=200, ollama_api=True):
        self.models = dict(models)
        self.ollama_api = ollama_api
        self.ignore_num_ctx = False
        self.measure_prompts = False
        self.prompts: list[dict] = []
        self.trained = trained
        self.create_status = create_status
        self.requests: list[tuple[str, str, dict]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status, obj):
                data = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append(("GET", self.path, {}))
                self._send(200, {"object": "list", "data": [{"id": m, "object": "model"} for m in outer.models]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                outer.requests.append(("POST", self.path, body))
                if self.path.startswith("/api/") and not outer.ollama_api:
                    return self._send(404, {"detail": "Not Found"})   # vLLM's answer
                if self.path == "/api/show":
                    if body["model"] not in outer.models:
                        return self._send(404, {"error": f"model '{body['model']}' not found"})
                    ctx = outer.models[body["model"]]
                    return self._send(200, {
                        "modelfile": "...", "details": {"family": "llama"},
                        "parameters": "stop \"[INST]\"" + (f"\nnum_ctx {ctx}" if ctx else ""),
                        "model_info": {"llama.context_length": outer.trained},
                    })
                if self.path == "/api/create":
                    if outer.create_status != 200:
                        return self._send(outer.create_status, {"error": "cannot create"})
                    outer.models[body["model"]] = None if outer.ignore_num_ctx else body["parameters"]["num_ctx"]
                    return self._send(200, {"status": "success"})
                if self.path == "/v1/chat/completions":
                    if outer.measure_prompts:
                        # Ollama keeps the LAST num_ctx tokens and silently drops the start.
                        text = json.dumps(body["messages"])
                        tokens = len(text) // 4 + len(json.dumps(body.get("tools") or [])) // 4
                        ctx = outer.models.get(body["model"]) or 4096
                        cut = max(0, tokens - ctx)
                        outer.prompts.append({"context": ctx, "tokens": tokens, "truncated": cut > 0,
                                              "text": text[cut * 4:]})
                    return self._send(200, {
                        "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hola"},
                                     "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    })
                self._send(404, {"error": "unknown"})

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def chat_models(self):
        return [b["model"] for m, p, b in self.requests if p == "/v1/chat/completions"]

    def creates(self):
        return [b for m, p, b in self.requests if p == "/api/create"]


@pytest.fixture
def ollama():
    servers = []

    def make(models, **kw):
        s = FakeOllama(models, **kw)
        servers.append(s)
        return s

    yield make
    for s in servers:
        s.httpd.shutdown()


def _turn(client):
    return asyncio.run(client.messages.create(
        model="ignored", max_tokens=10, messages=[{"role": "user", "content": "hi"}]))


def _local(url, model=""):
    return OpenAICompatibleClient(base_url=url, api_key="x", model=model, discover_model=True)


def test_default_context_model_gets_a_32k_copy_once_and_every_turn_uses_it(ollama):
    server = ollama({"ministral-3:3b": None})
    client = _local(server.url, "ministral-3:3b")
    _turn(client)
    _turn(client)
    derived = "ministral-3:3b-bede-ctx32k"
    assert server.chat_models() == [derived, derived]
    assert server.creates() == [{"model": derived, "from": "ministral-3:3b",
                                 "parameters": {"num_ctx": CONTEXT_TOKENS}, "stream": False}]
    assert server.models[derived] == CONTEXT_TOKENS


def test_a_model_already_set_high_enough_is_sent_unchanged(ollama):
    server = ollama({"granite3.3:8b": 65536})
    _turn(_local(server.url, "granite3.3:8b"))
    assert server.chat_models() == ["granite3.3:8b"]
    assert server.creates() == []


def test_a_model_set_too_low_is_raised(ollama):
    """granite4.2's own Modelfile sets num_ctx 8192, which is still too few."""
    server = ollama({"granite4.2:8b": 8192})
    _turn(_local(server.url, "granite4.2:8b"))
    assert server.chat_models() == ["granite4.2:8b-bede-ctx32k"]


def test_an_existing_copy_is_reused_not_recreated(ollama):
    server = ollama({"ministral-3:3b": None, "ministral-3:3b-bede-ctx32k": CONTEXT_TOKENS})
    _turn(_local(server.url, "ministral-3:3b"))
    assert server.creates() == []
    assert server.chat_models() == ["ministral-3:3b-bede-ctx32k"]


def test_a_model_trained_for_less_gets_what_it_was_trained_for(ollama, caplog):
    server = ollama({"small:1b": None}, trained=24576)
    with caplog.at_level(logging.WARNING, logger="services.adapters.ollama_context"):
        _turn(_local(server.url, "small:1b"))
    assert server.creates()[0]["parameters"] == {"num_ctx": 24576}
    assert server.chat_models() == ["small:1b-bede-ctx24k"]
    assert any("trained for only 24576" in r.getMessage() for r in caplog.records)


def test_a_model_too_short_for_the_first_turn_is_refused_not_sent(ollama):
    server = ollama({"small:1b": None}, trained=8192)
    with pytest.raises(ollama_context.ContextUnavailableError):
        _turn(_local(server.url, "small:1b"))
    assert server.chat_models() == []


def test_a_failed_create_refuses_the_lesson_names_the_fix_and_retries(ollama, caplog):
    """Before, this logged and sent the base model, whose 4,096 tokens cut the
    start of the prompt (the constitution) off. Now nothing is sent."""
    server = ollama({"ministral-3:3b": None}, create_status=500)
    client = _local(server.url, "ministral-3:3b")
    with caplog.at_level(logging.ERROR, logger="services.adapters.ollama_context"):
        for _ in range(2):
            with pytest.raises(ollama_context.ContextUnavailableError):
                _turn(client)
    assert server.chat_models() == []                      # no prompt was ever sent
    assert len(server.creates()) == 2                      # asked again on the next turn
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1                                # logged once
    assert "PARAMETER num_ctx 32768" in errors[0] and "LOCAL_LLM_MODEL=ministral-3:3b-bede-ctx32k" in errors[0]


def test_a_create_that_says_ok_but_leaves_too_little_context_is_refused(ollama):
    server = ollama({"ministral-3:3b": None})
    server.ignore_num_ctx = True                           # creates the copy at the default
    with pytest.raises(ollama_context.ContextUnavailableError):
        _turn(_local(server.url, "ministral-3:3b"))
    assert server.chat_models() == []


def test_the_refusal_is_an_audited_backend_failure_with_the_fix():
    from services.adapters.openai_compatible_adapter import backend_failure_detail
    detail = backend_failure_detail(ollama_context.ContextUnavailableError("x"))
    assert detail.startswith("error=ContextUnavailableError fix=") and "num_ctx 32768" in detail


def test_the_real_tutor_prompt_reaches_the_server_whole_or_not_at_all(ollama):
    """The constitution opens Bede's system prompt, so it is what a small
    context drops first. The stand-in drops the start of an over-long prompt
    exactly as Ollama does; the real adapter path, with the real first-turn
    system prompt and tool list, must either land on a copy whose context
    fits all of it, or refuse."""
    from models.schemas import GradeStage, SessionConfig
    from services import ai_service

    system = ai_service._constitution_preamble() + "\n" + ai_service._build_static_prompt(
        SessionConfig(student_name="Ada", grade="6", grade_stage=GradeStage.independent))
    tools = ai_service.TUTOR_TOOLS
    marker = json.dumps(system[:200])[1:-1]            # as it appears inside the JSON body

    def send(client):
        return asyncio.run(client.messages.create(
            model="ignored", max_tokens=10, system=system, tools=tools,
            messages=[{"role": "user", "content": "[START]"}]))

    server = ollama({"ministral-3:3b": None})              # Ollama's 4,096 default
    server.measure_prompts = True
    send(_local(server.url, "ministral-3:3b"))
    assert server.chat_models() == ["ministral-3:3b-bede-ctx32k"]
    got = server.prompts[-1]
    assert got["context"] == CONTEXT_TOKENS
    assert got["truncated"] is False and got["tokens"] > 4096
    assert marker in got["text"]                           # the constitution arrived

    refused = ollama({"ministral-3:3b": None}, create_status=500)
    refused.measure_prompts = True
    with pytest.raises(ollama_context.ContextUnavailableError):
        send(_local(refused.url, "ministral-3:3b"))
    assert refused.prompts == []                           # nothing was cut and sent


def test_a_server_that_is_not_ollama_is_left_alone_and_asked_once(ollama):
    """vLLM and LM Studio have no /api/show: nothing is created, and the
    question is not repeated every turn."""
    server = ollama({"Qwen/Qwen3-Coder-30B-A3B-Instruct": None}, ollama_api=False)
    client = _local(server.url, "Qwen/Qwen3-Coder-30B-A3B-Instruct")
    _turn(client)
    _turn(client)
    assert [p for m, p, _ in server.requests if p == "/api/show"] == ["/api/show"]
    assert server.creates() == []
    assert server.chat_models() == ["Qwen/Qwen3-Coder-30B-A3B-Instruct"] * 2


def test_discovery_ignores_bedes_own_copy(ollama):
    """LOCAL_LLM_MODEL unset and one model served: after Bede makes its copy
    the server lists two, which must still read as one."""
    server = ollama({"ministral-3:3b": None, "ministral-3:3b-bede-ctx32k": CONTEXT_TOKENS})
    _turn(_local(server.url))
    assert server.chat_models() == ["ministral-3:3b-bede-ctx32k"]


def test_other_providers_are_never_asked(ollama):
    server = ollama({"gpt-4.1-mini": None})
    client = OpenAICompatibleClient(base_url=server.url, api_key="x", model="gpt-4.1-mini")
    _turn(client)
    assert [p for m, p, _ in server.requests] == ["/v1/chat/completions"]


def test_startup_makes_the_copy_before_any_childs_turn(monkeypatch, ollama):
    """The real lifespan hook, with LOCAL_LLM_MODEL set as every installer
    writes it: the copy exists before the first lesson."""
    import main

    server = ollama({"ministral-3:3b": None})
    monkeypatch.setattr(main.settings, "local_llm_base_url", server.url)
    monkeypatch.setattr(main.settings, "local_llm_model", "ministral-3:3b")
    asyncio.run(main._discover_local_model_at_startup())
    assert "ministral-3:3b-bede-ctx32k" in server.models
    assert server.chat_models() == []


@pytest.mark.parametrize("model,derived,base", [
    ("ministral-3:3b", "ministral-3:3b-bede-ctx32k", "ministral-3:3b"),
    ("llama3.1", "llama3.1:latest-bede-ctx32k", "llama3.1"),
    ("hf.co/org/model:Q4_K_M", "hf.co/org/model:Q4_K_M-bede-ctx32k", "hf.co/org/model:Q4_K_M"),
    ("localhost:5000/team/model", "localhost:5000/team/model:latest-bede-ctx32k", "localhost:5000/team/model"),
])
def test_names(model, derived, base):
    assert derived_name(model, 32768) == derived
    assert base_of(derived) == base
    assert base_of(model) is None


def test_without_derived_folds_only_copies_of_served_models():
    assert without_derived({"a:1", "a:1-bede-ctx32k"}) == {"a:1"}
    assert without_derived({"a:1-bede-ctx32k"}) == {"a:1-bede-ctx32k"}   # base gone: keep the copy
    assert without_derived({"llama3.1:latest", "llama3.1:latest-bede-ctx32k"}) == {"llama3.1:latest"}
