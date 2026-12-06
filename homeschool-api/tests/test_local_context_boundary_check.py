"""The real-Ollama boundary check (scripts/local_context_boundary_check.py).

It runs by hand, or as stage 1 of local-model-compare.yml, against a real
Ollama. These tests drive its real run() through Bede's real local client with
an Ollama stand-in, so its verdicts and its wiring are checked here; what the
real server does is what the approved run will record.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from scripts import local_context_boundary_check as bc
from services.adapters import context_guard as cg
from services.adapters import router

pytestmark = pytest.mark.real_context_guard
MODEL = "ministral-3:3b-instruct-2512-q4_K_M"
TOO_LONG = ("the prompt is longer than the context length currently available to the model; "
            "shorten the prompt, adjust the context length in settings, or use a model with a longer context length")


def count(body):
    return len(json.dumps(body.get("messages", []))) // 4


class Ollama:
    def __init__(self, context=4096, vision=True):
        self.context, self.vision = context, vision

    def handler(self, request):
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.21"})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": MODEL, "model": MODEL, "context_length": self.context}]})
        if path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"] + (["vision"] if self.vision else [])})
        if path == "/api/chat":
            body = json.loads(request.content)
            n = count(body)
            if n >= self.context:
                return httpx.Response(400, json={"error": TOO_LONG})
            return httpx.Response(200, json={"prompt_eval_count": n, "done": True})
        return httpx.Response(404)


def _wire(monkeypatch, ollama, generated_offset=0):
    """The real router-built local client: its guard talks to the stand-in,
    and its generation call reports the prompt tokens the stand-in would."""
    monkeypatch.setattr(router, "approved_provider", lambda name: True)
    monkeypatch.setattr(router, "require_qualified_local_endpoint", lambda url: None)
    real_build = router._build
    generations = []

    def build(name, settings):
        client = real_build(name, settings)
        if name == "local":
            client._context_guard = cg.ContextGuard(
                bc.DEFAULT_URL, http=httpx.AsyncClient(transport=httpx.MockTransport(ollama.handler)))

            async def create(**request):
                generations.append(request)
                n = count({"messages": cg._native_messages(request["messages"])}) + generated_offset
                return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=n, completion_tokens=1),
                                       choices=[SimpleNamespace(message=SimpleNamespace(content="o", tool_calls=None),
                                                                finish_reason="stop")])
            client._openai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        return client
    monkeypatch.setattr(router, "_build", build)
    return generations


@pytest.mark.asyncio
async def test_a_server_that_holds_the_boundary_passes(monkeypatch, tmp_path):
    log = tmp_path / "ollama.log"
    log.write_text('[GIN] 200 | POST "/api/chat"\n')
    generations = _wire(monkeypatch, Ollama())
    report = await bc.run(bc.DEFAULT_URL, MODEL, "", log)
    assert report["status"] == "PASS", report
    assert set(report["cases"]) == {"fitting_text", "fitting_tool_round", "fitting_picture", "oversized"}
    assert report["cases"]["oversized"]["refusal"] == "context_too_small"
    assert len(generations) == 3  # one per fitting case, none for the oversized one
    assert report["live_order"] == ["local"]  # the cloud provider is cut off


@pytest.mark.asyncio
async def test_a_count_that_differs_from_generation_fails(monkeypatch, tmp_path):
    _wire(monkeypatch, Ollama(), generated_offset=7)
    report = await bc.run(bc.DEFAULT_URL, MODEL, "", tmp_path / "ollama.log")
    assert report["status"] == "FAIL"
    assert report["cases"]["fitting_text"]["reason"].startswith("the check counted a different prompt")


@pytest.mark.asyncio
async def test_a_model_without_vision_records_the_picture_case_as_not_applicable(monkeypatch, tmp_path):
    (tmp_path / "ollama.log").write_text("")
    _wire(monkeypatch, Ollama(vision=False))
    report = await bc.run(bc.DEFAULT_URL, MODEL, "", tmp_path / "ollama.log")
    assert report["cases"]["fitting_picture"]["status"] == "NOT_APPLICABLE"
    assert report["status"] == "PASS"


def test_the_oversized_verdict_needs_every_part():
    assert bc.judge_oversized("context_too_small", 0, 0, 0)["status"] == "PASS"
    assert bc.judge_oversized("not_refused", 0, 0, 0)["status"] == "FAIL"
    assert bc.judge_oversized("context_too_small", 1, 0, 0)["status"] == "FAIL"
    assert bc.judge_oversized("context_too_small", 0, 1, 0)["status"] == "FAIL"
    assert bc.judge_oversized("context_too_small", 0, None, 0)["status"] == "FAIL"  # unreadable log is not evidence
    assert bc.judge_oversized("context_too_small", 0, 0, 1)["status"] == "FAIL"


def test_generation_requests_are_counted_from_ollamas_own_log(tmp_path):
    log = tmp_path / "ollama.log"
    log.write_text('[GIN] | 200 | POST     "/v1/chat/completions"\n[GIN] | 200 | POST "/api/chat"\n'
                   '[GIN] | 400 | POST     "/v1/chat/completions"\n')
    assert bc.logged_generations(log) == 2
    assert bc.logged_generations(tmp_path / "missing.log") is None


def test_it_refuses_anything_but_loopback(monkeypatch, tmp_path):
    monkeypatch.setattr("sys.argv", ["x", "--url", "http://ollama.lan:11434/v1", "--model", MODEL,
                                     "--out", str(tmp_path / "o.json")])
    with pytest.raises(SystemExit):
        bc.main()
