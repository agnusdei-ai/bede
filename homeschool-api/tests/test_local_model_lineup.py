"""The approved local model lineup and its failover chain (docs/DECISIONS.md entry 59).

Two halves, because a pin nobody checks and a chain nobody calls are the same
defect:

* the reviewed pins file (data/approved_local_models.json): exact digests read
  from the registry, the owner's order, and the drift check that watches them;
* the failover chain (LOCAL_LLM_FALLBACK_MODELS): the REAL adapter, driven over
  real HTTP against a stand-in OpenAI-compatible server that fails model one,
  then model two, for each kind of failure, with every request recorded.

Nothing here reaches the internet or downloads a model.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from core.config import Settings
from services.adapters import openai_compatible_adapter as adapter
from services.adapters.openai_compatible_adapter import (
    LocalModelsAllFailedError,
    OpenAICompatibleClient,
    backend_failure_detail,
    local_model_report,
)
from services.adapters.router import _build, resolve_local_only
from tests.test_locuto_ipc_boot import _settings_kwargs


def _governed() -> str:
    """A system prompt that carries the constitution, as every real turn does."""
    from services.ai_service import _constitution_preamble
    return _constitution_preamble()


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qualification"))
import check_model_manifest_drift as drift  # noqa: E402

PINS = ROOT / "homeschool-api" / "data" / "approved_local_models.json"
DRIFT_WORKFLOW = ROOT / ".github" / "workflows" / "local-model-drift.yml"
M1, M2, M3 = "gpt-oss:20b", "ministral-3:14b", "gemma4:26b-a4b-it-qat"
CHAIN = [M2, M3]
HEX64 = re.compile(r"^[0-9a-f]{64}$")


# ── The pins file ────────────────────────────────────────────────────────────

def _pins() -> dict:
    return json.loads(PINS.read_text(encoding="utf-8"))


def test_the_lineup_is_the_owners_order_and_says_nothing_is_qualified():
    doc = _pins()
    assert doc["failover_order"] == ["primary", "second", "failback"]
    assert [m["role"] for m in doc["models"]] == ["primary", "second", "failback"]
    assert [m["ollama_tag"] for m in doc["models"]] == [M1, M2, M3]
    assert doc["qualified"] is False
    for m in doc["models"]:
        assert m["memory_estimate"]["status"].startswith("ESTIMATE")
        assert "registry publishes no signature" in m["provenance"]


def test_every_digest_is_64_hex_and_every_size_is_positive():
    for m in _pins()["models"]:
        assert HEX64.match(m["manifest_sha256"]), m["ollama_tag"]
        assert HEX64.match(m["config"]["digest"]) and m["config"]["size"] > 0
        assert m["manifest_bytes"] > 0 and m["weights_bytes"] > 0
        assert m["layers"] and {l["kind"] for l in m["layers"]} >= {"model", "license", "params"}
        for layer in m["layers"]:
            assert HEX64.match(layer["digest"]) and layer["size"] > 0
        assert len({l["digest"] for l in m["layers"]}) == len(m["layers"])
        assert m["weights_bytes"] == sum(l["size"] for l in m["layers"] if l["kind"] in ("model", "projector"))


def test_the_drift_workflow_lists_all_three_in_the_same_order():
    wf = yaml.safe_load(DRIFT_WORKFLOW.read_text())
    runs = [s["run"] for s in wf["jobs"]["drift"]["steps"] if "run" in s]
    lineup = [r for r in runs if "--lineup" in r]
    assert len(lineup) == 1
    assert lineup[0].split("--lineup", 1)[1].split() == [m["ollama_tag"] for m in _pins()["models"]]


def test_the_drift_check_reads_the_pins_file_whole_and_judges_it():
    pins = drift.lineup_pins()
    assert [p["tag"] for p in pins] == [M1, M2, M3]
    for pin, m in zip(pins, _pins()["models"]):
        assert pin["manifest"] == m["manifest_sha256"] and len(pin["manifest"]) == 64
        assert pin["layers"] == [l["digest"] for l in m["layers"]]
    # The same layers and config under a different manifest file: named, never
    # silently accepted. Then one layer replaced: a different model.
    pin = pins[0]
    manifest = {"config": {"digest": "sha256:" + pin["config"]},
                "layers": [{"digest": "sha256:" + d} for d in pin["layers"]]}
    good, line = drift.judge(pin, json.dumps(manifest).encode())
    assert not good and "manifest_only" in line
    manifest["layers"][0]["digest"] = "sha256:" + "0" * 64
    good, line = drift.judge(pin, json.dumps(manifest).encode())
    assert not good and "layer_set_changed" in line


def test_the_lineup_check_refuses_a_workflow_list_that_disagrees_with_the_file(capsys):
    assert drift.main(["--lineup", M1, M2]) == 1
    assert "LINEUP_MISMATCH" in capsys.readouterr().out
    assert drift.main(["--lineup", M2, M1, M3]) == 1


def test_the_print_mode_is_manifest_only():
    code = re.sub(r'(?s)""".*?"""', "", (ROOT / "scripts/qualification/print_model_manifests.py").read_text())
    assert "/blobs/" not in code and "POST" not in code and "data=" not in code
    assert code.count("/manifests/") == 1 and "/tags/list" in code


# ── The stand-in server ──────────────────────────────────────────────────────

class _Server:
    """OpenAI-compatible: each model has a behaviour. Records every chat
    request's model name and every request path."""

    def __init__(self, behaviours: dict[str, str]):
        self.behaviours = behaviours
        self.requests: list[tuple[str, str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code, data: bytes, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append(("GET", self.path, ""))
                self._send(200, json.dumps({"object": "list", "data": []}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                model = body["model"]
                outer.requests.append(("POST", self.path, model))
                how = outer.behaviours.get(model, "ok")
                if how == "404":
                    return self._send(404, json.dumps({"error": {"message": "model not found"}}).encode())
                if how == "500":
                    return self._send(500, json.dumps({"error": {"message": "model requires more system memory"}}).encode())
                if how == "401":
                    return self._send(401, json.dumps({"error": {"message": "no"}}).encode())
                if how == "slow":
                    time.sleep(2.0)
                if body.get("stream"):
                    return self._stream(model, how)
                content = "" if how == "empty" else f"answer from {model}"
                self._send(200, json.dumps({
                    "id": "x", "object": "chat.completion", "created": 0, "model": model,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }).encode())

            def _stream(self, model, how):
                def chunk(delta, finish=None):
                    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": model,
                            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                if how == "empty":
                    chunks = [chunk({"role": "assistant"}), chunk({}, "stop")]
                elif how == "reasoning_then_text":
                    chunks = [chunk({"role": "assistant", "reasoning": "thinking"}),
                              chunk({"content": f"answer from {model}"}), chunk({}, "stop")]
                else:
                    chunks = [chunk({"role": "assistant", "content": f"answer from {model}"}), chunk({}, "stop")]
                data = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks)
                if how != "cut":
                    data += "data: [DONE]\n\n"
                self._send(200, data.encode(), "text/event-stream")

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def chats(self) -> list[str]:
        return [m for v, p, m in self.requests if v == "POST" and p.endswith("/chat/completions")]

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def make_server():
    servers = []

    def make(behaviours):
        s = _Server(behaviours)
        servers.append(s)
        return s

    yield make
    for s in servers:
        s.close()


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    for d in (adapter._ANSWERED, adapter._DISCOVERED_MODELS):
        d.clear()
    adapter._LOGGED_SWITCHES.clear()
    monkeypatch.setattr(adapter, "FALLBACK_MODEL_WAIT_SECONDS", 0.4)
    yield
    adapter._ANSWERED.clear()
    adapter._LOGGED_SWITCHES.clear()


def _client(url, fallbacks=CHAIN, model=M1):
    return OpenAICompatibleClient(base_url=url, api_key="not-needed", model=model,
                                  discover_model=True, fallback_models=fallbacks)


def _create(client):
    return asyncio.run(client.messages.create(system=_governed(), max_tokens=8, messages=[{"role": "user", "content": "hola"}]))


def _stream(client) -> str:
    async def go():
        text = ""
        async with client.messages.stream(system=_governed(), max_tokens=8, messages=[{"role": "user", "content": "hola"}]) as s:
            async for ev in s:
                if getattr(ev, "delta", None) is not None and getattr(ev.delta, "text", None):
                    text += ev.delta.text
        return text
    return asyncio.run(go())


# ── The chain, for each kind of failure, on both call shapes ─────────────────

@pytest.mark.parametrize("kind", ["404", "500", "slow", "empty"])
def test_a_model_level_failure_moves_to_the_second_model(make_server, kind):
    server = make_server({M1: kind})
    assert _stream(_client(server.url)) == f"answer from {M2}"
    assert server.chats() == [M1, M2]
    server2 = make_server({M1: kind})
    reply = _create(_client(server2.url))
    assert reply.content[0].text == f"answer from {M2}"
    assert server2.chats() == [M1, M2]


@pytest.mark.parametrize("second", ["404", "500", "slow", "empty"])
def test_when_the_second_fails_too_the_third_answers(make_server, second):
    server = make_server({M1: "404", M2: second})
    assert _stream(_client(server.url)) == f"answer from {M3}"
    assert server.chats() == [M1, M2, M3]
    assert adapter._ANSWERED[server.url] == (M3, True)
    server2 = make_server({M1: "500", M2: second})
    assert _create(_client(server2.url)).content[0].text == f"answer from {M3}"
    assert server2.chats() == [M1, M2, M3]


def test_reasoning_pieces_before_the_text_do_not_count_as_failure(make_server):
    server = make_server({M1: "reasoning_then_text"})
    assert _stream(_client(server.url)) == f"answer from {M1}"
    assert server.chats() == [M1]
    assert adapter._ANSWERED[server.url] == (M1, False)


def test_all_three_failing_raises_one_error_naming_models_only(make_server):
    server = make_server({M1: "404", M2: "500", M3: "empty"})
    with pytest.raises(LocalModelsAllFailedError) as caught:
        _stream(_client(server.url))
    assert isinstance(caught.value, ConnectionError)  # failover treats it as an unreachable local server
    assert caught.value.models_tried == (M1, M2, M3)
    detail = backend_failure_detail(caught.value)
    assert "cause=local_model_fallback" in detail and f"models={M1},{M2},{M3}" in detail
    assert "hola" not in detail
    with pytest.raises(LocalModelsAllFailedError):
        _create(_client(make_server({M1: "404", M2: "404", M3: "404"}).url))


def test_the_audit_detail_is_unchanged_for_any_other_error():
    assert backend_failure_detail(RuntimeError("child words")) == "error=RuntimeError"


def test_a_switch_is_logged_once_with_model_names_only(make_server, caplog):
    server = make_server({M1: "404"})
    with caplog.at_level(logging.WARNING, logger=adapter.log.name):
        _stream(_client(server.url))
        _stream(_client(server.url))
    lines = [r.getMessage() for r in caplog.records if "did not answer" in r.getMessage()]
    assert lines == [f"Local model {M1} did not answer; trying {M2}."]


# ── What must NOT happen ─────────────────────────────────────────────────────

def test_nothing_restarts_once_a_reply_has_begun(make_server):
    """The first model sends text and then its stream is cut. The child has
    seen words, so the second model is never asked."""
    server = make_server({M1: "cut"})
    assert _stream(_client(server.url)) == f"answer from {M1}"
    assert server.chats() == [M1]


@pytest.mark.parametrize("kind", ["401"])
def test_a_failure_that_is_not_about_the_model_is_not_retried_on_another(make_server, kind):
    import openai
    server = make_server({M1: kind})
    with pytest.raises(openai.AuthenticationError):
        _stream(_client(server.url))
    assert server.chats() == [M1]


def test_a_refused_connection_is_not_retried_on_another_model():
    import openai
    # Nothing listens on this port: swapping models cannot help.
    with pytest.raises(openai.APIConnectionError):
        _stream(_client("http://127.0.0.1:9/v1"))


def test_the_empty_setting_is_the_old_behaviour_exactly(make_server):
    import openai
    server = make_server({M1: "404"})
    plain = _client(server.url, fallbacks=())
    with pytest.raises(openai.NotFoundError):
        _stream(plain)
    assert server.chats() == [M1]
    assert plain._fallbacks == ()
    # And an ordinary answer is a single request on the one model.
    ok = make_server({})
    assert _stream(_client(ok.url, fallbacks=())) == f"answer from {M1}"
    assert ok.chats() == [M1]
    assert adapter._ANSWERED == {}


def test_the_real_router_builds_the_chain_and_never_leaves_the_local_server(make_server):
    """Through resolve_local_only and the real settings the api container builds:
    the chain is the setting's, it stays on the one host, and when every model
    fails the error is raised, never a hop to another provider."""
    server = make_server({M1: "404", M2: "404", M3: "404"})
    kwargs = _settings_kwargs("api")
    kwargs.update(local_llm_base_url=server.url, local_llm_model=M1,
                  local_llm_fallback_models=f"{M2}, {M3}", bede_adapter_order="local",
                  openai_api_key="sk-must-never-be-used", mistral_api_key="must-never-be-used")
    settings = Settings(**kwargs)
    assert settings.local_llm_fallback_model_list == [M2, M3]
    client = resolve_local_only(settings)
    assert client._fallbacks == (M2, M3)
    with pytest.raises(LocalModelsAllFailedError):
        _create(client)
    assert server.chats() == [M1, M2, M3]
    # Only Bede's own local server, and only its chat and read-only /api/show paths.
    assert {p for _, p, _ in server.requests} <= {"/v1/chat/completions", "/api/show"}
    # The failover client's local adapter is the same build.
    assert _build("local", settings)._fallbacks == (M2, M3)


# ── The setting ──────────────────────────────────────────────────────────────

def _settings(**over):
    kwargs = _settings_kwargs("api")
    kwargs.update(local_llm_base_url="http://127.0.0.1:11434/v1", bede_adapter_order="local")
    kwargs.update(over)
    return Settings(**kwargs)


def test_the_setting_defaults_to_empty_and_compose_passes_it():
    assert Settings.model_fields["local_llm_fallback_models"].default == ""
    assert _settings_kwargs("api")["local_llm_fallback_models"] == ""
    assert _settings().local_llm_fallback_model_list == []


@pytest.mark.parametrize("over", [
    {"local_llm_fallback_models": M2},                                          # needs LOCAL_LLM_MODEL
    {"local_llm_model": M1, "local_llm_fallback_models": f"{M1},{M2}"},         # lists the main model again
    {"local_llm_model": M1, "local_llm_fallback_models": f"{M2},{M2}"},         # duplicate
    {"local_llm_model": M1, "local_llm_fallback_models": "bad name with spaces"},
    {"local_llm_model": M1, "local_llm_fallback_models": "a:1,b:2,c:3,d:4,e:5"},  # more than 4
    {"local_llm_model": M1, "local_llm_fallback_models": "https://evil.example/x"},
])
def test_a_bad_setting_stops_boot_with_a_message_naming_it(over):
    with pytest.raises(Exception) as caught:
        _settings(**over)
    assert "LOCAL_LLM_FALLBACK_MODELS" in str(caught.value)


def test_a_valid_setting_is_cleaned_and_ordered():
    s = _settings(local_llm_model=M1, local_llm_fallback_models=f" {M2} , {M3} ,")
    assert s.local_llm_fallback_models == f"{M2},{M3}"
    assert s.local_llm_fallback_model_list == [M2, M3]


# ── What the parent is told ──────────────────────────────────────────────────

def test_the_parent_status_says_which_model_answered_in_plain_words(make_server):
    from routers import admin

    server = make_server({M1: "404"})
    s = admin.settings
    saved = (s.local_llm_base_url, s.local_llm_model, s.local_llm_fallback_models)
    try:
        s.local_llm_base_url, s.local_llm_model, s.local_llm_fallback_models = server.url, M1, f"{M2},{M3}"
        before = admin._ai_provider_status_payload()["local_model"]
        assert before["answering"] is None and before["chain"] == [M1, M2, M3]
        _stream(_client(server.url))
        after = admin._ai_provider_status_payload()["local_model"]
        assert after["answering"] == M2 and after["using_fallback"] is True
        assert "didn't answer" in after["message"] and M2 in after["message"]
        assert "sha256" not in after["message"]
        s.local_llm_fallback_models = ""
        assert admin._ai_provider_status_payload()["local_model"] is None
    finally:
        s.local_llm_base_url, s.local_llm_model, s.local_llm_fallback_models = saved


def test_the_report_for_a_main_model_that_answered():
    adapter._ANSWERED["u"] = (M1, False)
    assert local_model_report("u", M1, CHAIN)["message"] == f"Bede is using its main model, {M1}."
    assert local_model_report("u", M1, ())["message"] == ""


# ── The surfaces that must stay as they were ─────────────────────────────────

def test_the_chain_lives_only_in_the_local_adapter_and_touches_no_gate():
    router = (ROOT / "homeschool-api/services/adapters/router.py").read_text()
    assert router.count("fallback_models=") == 1  # only the local build passes it
    moderation = (ROOT / "homeschool-api/services/moderation.py").read_text()
    assert "moderation_timeout_seconds" in moderation and "fallback_models" not in moderation and "LOCAL_LLM_FALLBACK" not in moderation
    boundary = (ROOT / "homeschool-api/core/offline_boundary.py").read_text()
    assert "fallback_models" not in boundary and "LOCAL_LLM_FALLBACK" not in boundary


def test_a_failing_model_is_asked_once_not_retried_by_the_sdk(make_server):
    """The chain is the retry. Without max_retries=0 the SDK asks a model that
    answers 500 three times (loading gigabytes each time) before the next one."""
    server = make_server({M1: "500", M2: "500"})
    assert _create(_client(server.url)).content[0].text == f"answer from {M3}"
    assert server.chats() == [M1, M2, M3]
    server2 = make_server({M1: "500"})
    assert _stream(_client(server2.url)) == f"answer from {M2}"
    assert server2.chats() == [M1, M2]


def test_the_lineup_pins_the_registry_digest_and_does_not_invent_an_on_disk_one():
    doc = _pins()
    assert "REGISTRY" in doc["_manifest_note"] and "first pull records it" in doc["_manifest_note"]
    for m in doc["models"]:
        assert m["on_disk_manifest_sha256"] is None, m["ollama_tag"]
    # The comparison's two pins keep both facts apart and recorded.
    from model_pin import ON_DISK_MANIFEST, REGISTRY_MANIFEST  # noqa: E402
    assert REGISTRY_MANIFEST["ministral-3:3b-instruct-2512-q4_K_M"].startswith("f04aa1c7")
    assert ON_DISK_MANIFEST["ministral-3:3b-instruct-2512-q4_K_M"].startswith("1814c22f")
    assert "gemma4:e2b-it-qat" not in ON_DISK_MANIFEST


# ── Pinned for testing only (docs/DECISIONS.md entry 62) ─────────────────────

def test_a_testing_pin_is_never_in_the_lineup_and_says_so():
    doc = _pins()
    testing = doc["pinned_for_testing"]
    assert [m["ollama_tag"] for m in testing] == ["ministral-3:8b"]
    lineup = {m["ollama_tag"] for m in doc["models"]}
    for m in testing:
        assert m["ollama_tag"] not in lineup
        assert m["status"].startswith("PINNED FOR TESTING ONLY")
        assert "registry publishes no signature" in m["provenance"]
        assert "role" not in m  # a role would read as a place in the failover order


def test_every_testing_digest_is_64_hex_and_every_size_is_positive():
    for m in _pins()["pinned_for_testing"]:
        assert HEX64.match(m["manifest_sha256"]), m["ollama_tag"]
        assert HEX64.match(m["config"]["digest"]) and m["config"]["size"] > 0
        for layer in m["layers"]:
            assert HEX64.match(layer["digest"]) and layer["size"] > 0
        assert m["weights_bytes"] == sum(l["size"] for l in m["layers"] if l["kind"] == "model")


def test_the_drift_workflow_checks_the_testing_pins_in_the_same_order():
    wf = yaml.safe_load(DRIFT_WORKFLOW.read_text())
    runs = [s["run"] for s in wf["jobs"]["drift"]["steps"] if "run" in s]
    step = [r for r in runs if "--testing" in r]
    assert len(step) == 1
    assert step[0].split("--testing", 1)[1].split() == [m["ollama_tag"] for m in _pins()["pinned_for_testing"]]
    assert [p["tag"] for p in drift.testing_pins()] == ["ministral-3:8b"]


def test_the_testing_check_refuses_a_workflow_list_that_disagrees_with_the_file(capsys):
    assert drift.main(["--testing"]) == 1
    assert "TESTING_MISMATCH" in capsys.readouterr().out
    assert drift.main(["--testing", "ministral-3:14b"]) == 1


def test_no_install_path_reads_the_testing_pins():
    # The adapter and the installers must not pick a testing pin up.
    for rel in ("homeschool-api/services/adapters/openai_compatible_adapter.py",
                "packaging/unix/install.sh", "packaging/windows/Setup-Bede.ps1"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "pinned_for_testing" not in text and "ministral-3:8b" not in text, rel
