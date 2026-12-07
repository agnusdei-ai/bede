"""The local adapter refuses a request it cannot show fits the context the
model server actually loaded, and never moves that lesson to a cloud provider
(services/adapters/context_guard.py, router.local_boundary; docs/DECISIONS.md
entry 52).

The Ollama stand-in below follows Ollama's own source (commit 5823000c,
2026-12-04): /api/chat with truncate:false and shift:false counts the whole
rendered request and answers 400 with promptTooLongMessage when it is longer
than the loaded context, and /api/ps reports `context_length` per loaded
model. Its "tokenizer" is a fixed rule (a token per four characters of the
rendered request, plus a few per message), so these tests prove Bede's side
of the contract, not any model's real token counts. No model server and no
model were run; a real installation is still unverified (see
docs/LOCAL_MODEL_COMPARISON.md, "Context length").
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock

import httpx
import pytest

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service
from services.adapters import context_guard as cg
from services.adapters import router
from services.adapters.openai_compatible_adapter import (
    OpenAICompatibleClient,
    backend_failure_detail,
)
from services.adapters.provider_errors import classify, message_for

pytestmark = pytest.mark.real_context_guard

PROMPT_TOO_LONG = (
    "the prompt is longer than the context length currently available to the "
    "model; shorten the prompt, adjust the context length in settings, or use a "
    "model with a longer context length"
)
MODEL = "ministral-3:8b-instruct-2512-q4_K_M"
BASE = "http://ollama.lan:11434/v1"


def fake_count(body: Dict[str, Any]) -> int:
    rendered = json.dumps(body.get("messages", [])) + json.dumps(body.get("tools", []))
    return len(rendered) // 4 + 4 * len(body.get("messages", []))


class OllamaStandIn:
    """Answers the three Ollama endpoints the guard uses."""

    def __init__(self, context: int, version: str = "0.13.1", loaded_name: str = MODEL) -> None:
        self.context = context
        self.version = version
        self.loaded_name = loaded_name
        self.chat_bodies: List[Dict[str, Any]] = []
        self.counts: List[int] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": self.version})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [
                {"name": self.loaded_name, "model": self.loaded_name, "context_length": self.context},
            ]})
        if path == "/api/chat":
            body = json.loads(request.content)
            self.chat_bodies.append(body)
            assert body["truncate"] is False and body["shift"] is False
            count = fake_count(body)
            self.counts.append(count)
            if count >= self.context:
                return httpx.Response(400, json={"error": PROMPT_TOO_LONG})
            return httpx.Response(200, json={
                "message": {"role": "assistant", "content": "o"},
                "done": True, "done_reason": "length",
                "prompt_eval_count": count, "eval_count": 1,
            })
        return httpx.Response(404, text="not found")


class VllmStandIn:
    def __init__(self, max_model_len: Any, tokenize: bool = True, count: Any = None) -> None:
        self.max_model_len = max_model_len
        self.tokenize = tokenize
        #: When set, /tokenize answers this instead of the real count (a
        #: server that under-counts, or a malformed reply).
        self.count = count
        self.tokenize_bodies: list = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(404, text="404 page not found")
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": MODEL, "object": "model", "max_model_len": self.max_model_len},
            ]})
        if path == "/tokenize" and self.tokenize:
            self.tokenize_bodies.append(json.loads(request.content))
            count = fake_count(json.loads(request.content)) if self.count is None else self.count
            return httpx.Response(200, json={"count": count, "max_model_len": self.max_model_len})
        return httpx.Response(404, text="not found")


def guard_for(stand_in: Any, base: str = BASE) -> cg.ContextGuard:
    http = httpx.AsyncClient(transport=httpx.MockTransport(stand_in.handler))
    return cg.ContextGuard(base, http=http)


def small_request(max_tokens: int = 100) -> Dict[str, Any]:
    return {"model": MODEL, "max_tokens": max_tokens, "messages": [
        {"role": "system", "content": "You are Bede."},
        {"role": "user", "content": "What is seven times eight?"},
    ]}


# ── 1. The guard on its own ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_request_that_fits_reports_the_servers_own_count_and_loaded_context():
    ollama = OllamaStandIn(context=32768)
    report = await guard_for(ollama).check(MODEL, small_request())
    assert report.server == "ollama"
    assert report.prompt_tokens == ollama.counts[-1]
    assert report.loaded_context == 32768
    assert report.needed == ollama.counts[-1] + 100
    body = ollama.chat_bodies[-1]
    assert body["options"] == {"num_predict": 1} and body["stream"] is False


@pytest.mark.asyncio
async def test_a_prompt_longer_than_the_loaded_context_is_refused_not_truncated():
    ollama = OllamaStandIn(context=4096)
    request = small_request()
    request["messages"][0]["content"] = "rule " * 20000
    with pytest.raises(cg.LocalContextTooSmallError) as caught:
        await guard_for(ollama).check(MODEL, request)
    assert caught.value.loaded == 4096
    assert caught.value.reason == "prompt_longer_than_context"


@pytest.mark.asyncio
async def test_the_reply_allowance_counts_toward_the_fit():
    """A prompt that fits with no room left for the reply is refused: the
    server would otherwise cut the reply short to make room."""
    ollama = OllamaStandIn(context=10_000)
    request = small_request(max_tokens=500)
    count = fake_count({"messages": cg._native_messages(request["messages"])})
    ollama.context = count + 499
    with pytest.raises(cg.LocalContextTooSmallError) as caught:
        await guard_for(ollama).check(MODEL, request)
    assert caught.value.needed == count + 500
    assert caught.value.loaded == count + 499
    ollama.context = count + 500
    report = await guard_for(ollama).check(MODEL, request)
    assert report.needed == report.loaded_context


@pytest.mark.asyncio
async def test_the_context_is_read_from_what_the_server_loaded_for_this_model():
    ollama = OllamaStandIn(context=32768, loaded_name="some-other-model:latest")
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard_for(ollama).check(MODEL, small_request())
    assert caught.value.reason == "loaded_context_unknown"


@pytest.mark.asyncio
async def test_an_ollama_too_old_to_refuse_truncation_is_not_trusted():
    ollama = OllamaStandIn(context=131072, version="0.12.5")
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard_for(ollama).check(MODEL, small_request())
    assert caught.value.reason == "ollama_too_old"
    assert ollama.chat_bodies == []


@pytest.mark.asyncio
async def test_an_unrecognised_server_is_refused_never_waved_through():
    def nothing(request):
        return httpx.Response(404, text="not found")
    guard = cg.ContextGuard(BASE, http=httpx.AsyncClient(transport=httpx.MockTransport(nothing)))
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard.check(MODEL, small_request())
    assert caught.value.reason == "server_not_recognised"


@pytest.mark.asyncio
async def test_the_count_uses_the_same_thinking_choice_and_pictures_as_the_real_call():
    ollama = OllamaStandIn(context=32768)
    request = small_request()
    request["reasoning_effort"] = "none"
    request["messages"][1]["content"] = [
        {"type": "text", "text": "Look at my drawing"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
    ]
    request["tools"] = [{"type": "function", "function": {"name": "t", "parameters": {}}}]
    await guard_for(ollama).check(MODEL, request)
    body = ollama.chat_bodies[-1]
    assert body["think"] is False
    # Ollama's OpenAI endpoint makes one message per part (openai.FromChatRequest),
    # so the count does too; tests/test_ollama_message_parity.py holds the rule
    # to vectors from Ollama's own code.
    assert body["messages"][1:3] == [{"role": "user", "content": "Look at my drawing"},
                                     {"role": "user", "content": "", "images": ["QUJD"]}]
    assert body["tools"] == request["tools"]


@pytest.mark.asyncio
async def test_vllm_counts_with_the_same_template_switch_as_the_real_call():
    vllm = VllmStandIn(max_model_len=32768)
    request = small_request()
    request["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
    await guard_for(vllm, "http://vllm.lan:8000/v1").check(MODEL, request)
    assert vllm.tokenize_bodies[-1]["chat_template_kwargs"] == {"enable_thinking": False}


@pytest.mark.asyncio
async def test_vllm_uses_max_model_len_and_its_own_tokenizer():
    vllm = VllmStandIn(max_model_len=4096)
    request = small_request()
    report = await guard_for(vllm, "http://vllm.lan:8000/v1").check(MODEL, request)
    assert report.server == "vllm" and report.loaded_context == 4096
    request["messages"][0]["content"] = "rule " * 20000
    with pytest.raises(cg.LocalContextTooSmallError):
        await guard_for(vllm, "http://vllm.lan:8000/v1").check(MODEL, request)


@pytest.mark.asyncio
async def test_a_vllm_refusal_on_the_real_call_is_a_context_error_not_a_failover():
    """A server whose count said the call fits and then refuses it anyway:
    vLLM's own 400 is the second line, and the adapter reports it as the
    same context error, never a failover."""
    import openai

    client = OpenAICompatibleClient(base_url="http://vllm.lan:8000/v1", model=MODEL, context_guard=True)
    client._context_guard = guard_for(VllmStandIn(max_model_len=4096, count=10), "http://vllm.lan:8000/v1")
    refusal = openai.BadRequestError(
        "Error code: 400 - This model's maximum context length is 4096 tokens. "
        "However, you requested 9000 tokens.",
        response=httpx.Response(400, request=httpx.Request("POST", "http://vllm.lan:8000/v1/chat/completions")),
        body=None,
    )
    client._openai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=AsyncMock(side_effect=refusal))))
    with pytest.raises(cg.LocalContextTooSmallError):
        await client.messages.create(system="s", messages=[{"role": "user", "content": "hi"}], max_tokens=10)


@pytest.mark.asyncio
@pytest.mark.parametrize("stand_in, reason", [
    (VllmStandIn(max_model_len=4096, tokenize=False), "tokenize_status_404"),
    (VllmStandIn(max_model_len=4096, count="1200"), "count_malformed"),
    (VllmStandIn(max_model_len=4096, count=True), "count_malformed"),
    (VllmStandIn(max_model_len=4096, count=0), "count_malformed"),
    (VllmStandIn(max_model_len=4096, count=-5), "count_malformed"),
], ids=["no-tokenize", "string", "bool", "zero", "negative"])
async def test_a_vllm_server_that_cannot_count_is_refused_before_the_call(stand_in, reason):
    """Owner direction 2026-12-06: a missing or malformed count fails
    closed. Before this the guard let an uncounted call through and relied
    on the server's own 400 afterwards."""
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard_for(stand_in, "http://vllm.lan:8000/v1").check(MODEL, small_request())
    assert caught.value.reason == reason
    assert caught.value.server == "vllm"


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [None, "4096", True, 0, -1, 4096.0],
                         ids=["null", "string", "bool", "zero", "negative", "float"])
async def test_a_vllm_model_limit_that_is_missing_or_malformed_is_refused_before_the_call(limit):
    """Owner direction 2026-12-06: a missing or malformed model-limit
    (max_model_len) response fails closed as unverified, never as a fit and
    never as a context of one token. Nothing is counted or asked for."""
    stand_in = VllmStandIn(max_model_len=limit)
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard_for(stand_in, "http://vllm.lan:8000/v1").check(MODEL, small_request())
    assert caught.value.reason == "loaded_context_unknown"
    assert caught.value.server == "vllm"
    assert stand_in.tokenize_bodies == []


@pytest.mark.asyncio
async def test_a_vllm_models_list_without_this_model_is_refused():
    class Other(VllmStandIn):
        def handler(self, request):
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [
                    {"id": "another-model", "object": "model", "max_model_len": 32768}]})
            return super().handler(request)
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard_for(Other(max_model_len=32768), "http://vllm.lan:8000/v1").check(MODEL, small_request())
    assert caught.value.reason == "loaded_context_unknown"


@pytest.mark.asyncio
async def test_a_vllm_models_list_that_cannot_be_read_is_refused():
    class Broken(VllmStandIn):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.calls = 0

        def handler(self, request):
            if request.url.path == "/v1/models":
                self.calls += 1
                if self.calls > 1:  # recognised as vLLM first, then the read fails
                    return httpx.Response(500, text="boom")
            return super().handler(request)
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard_for(Broken(max_model_len=4096), "http://vllm.lan:8000/v1").check(MODEL, small_request())
    assert caught.value.reason == "loaded_context_unknown"


@pytest.mark.asyncio
async def test_a_vllm_tokenize_that_cannot_be_reached_is_refused():
    class Broken(VllmStandIn):
        def handler(self, request):
            if request.url.path == "/tokenize":
                raise httpx.ConnectError("refused", request=request)
            return super().handler(request)
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        await guard_for(Broken(max_model_len=4096), "http://vllm.lan:8000/v1").check(MODEL, small_request())
    assert caught.value.reason == "tokenize_failed_ConnectError"


def test_what_the_adult_is_told_names_the_fix_and_never_the_request():
    exc = cg.LocalContextTooSmallError(
        "prompt_longer_than_context", server="ollama", model=MODEL, needed=22001, loaded=4096,
    )
    detail = backend_failure_detail(exc)
    assert "context_needed=22001" in detail and "context_loaded=4096" in detail
    assert "OLLAMA_CONTEXT_LENGTH" in detail
    problem = classify(exc)
    assert problem.code == "context_too_small"
    assert "OLLAMA_CONTEXT_LENGTH" in message_for("context_too_small")
    assert "did not send the lesson anywhere else" in message_for("context_too_small")
    assert classify(cg.LocalContextUnverifiedError("ollama_too_old")).code == "context_unverified"


# ── 2. The invocation: the router-built local adapter calls it ──────────

def _local_settings(**kw):
    base = dict(
        bede_force_adapter="", bede_adapter_order="local,anthropic",
        anthropic_api_key="sk-ant", local_llm_base_url=BASE, local_llm_api_key="x",
        local_llm_model=MODEL, local_llm_thinking_off_via="", openai_api_key="",
        openai_model="gpt-4.1-mini", mistral_api_key="", mistral_model="m",
        bede_offline_installation=False, local_model_cloud_fallback=False,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_only_the_local_adapter_is_built_with_the_guard(monkeypatch):
    monkeypatch.setattr(router, "approved_provider", lambda name: True)
    monkeypatch.setattr(router, "require_qualified_local_endpoint", lambda url: None)
    s = _local_settings(openai_api_key="sk-openai")
    assert router._build("local", s)._context_guard is not None
    assert router._build("openai", s)._context_guard is None


def _chunk(text: Optional[str] = None, tool: Optional[Dict[str, Any]] = None,
           finish: Optional[str] = None) -> Any:
    tool_calls = None
    if tool is not None:
        tool_calls = [SimpleNamespace(index=0, id="call_1", function=SimpleNamespace(
            name=tool["name"], arguments=json.dumps(tool["input"])))]
    delta = SimpleNamespace(content=text, tool_calls=tool_calls)
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=delta, finish_reason=finish)])


class _Stream:
    def __init__(self, chunks):
        self._chunks = chunks

    def __aiter__(self):
        async def gen():
            for c in self._chunks:
                yield c
        return gen()

    async def close(self):
        return None


def _local_client(monkeypatch, stand_in, rounds):
    """The router-built local adapter, its model call answered by `rounds`
    in order, its guard talking to `stand_in`."""
    monkeypatch.setattr(router, "approved_provider", lambda name: True)
    monkeypatch.setattr(router, "require_qualified_local_endpoint", lambda url: None)
    client = router._build("local", _local_settings())
    client._context_guard = guard_for(stand_in)
    sent: List[Dict[str, Any]] = []

    async def create(**request):
        sent.append(request)
        return _Stream(rounds[min(len(sent) - 1, len(rounds) - 1)])

    client._openai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client, sent


def _config() -> SessionConfig:
    return SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                         subjects=[Subject.mathematics])


async def _turn(history, message="What is seven times eight?") -> List[Dict[str, Any]]:
    out = []
    async for chunk in ai_service.stream_tutor_response(
        config=_config(), subject=Subject.mathematics, history=history, child_message=message,
    ):
        out.append(json.loads(chunk))
    return out


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)


@pytest.mark.asyncio
async def test_a_non_streamed_call_is_checked_too(monkeypatch):
    """The moderation check, session summary and Essay Studio coaching use
    create(), not stream(); each is checked the same way."""
    ollama = OllamaStandIn(context=4096)
    client, sent = _local_client(monkeypatch, ollama, [_TEXT_ROUND])
    with pytest.raises(cg.LocalContextTooSmallError):
        await client.messages.create(
            system="rule " * 20000, messages=[{"role": "user", "content": "hi"}], max_tokens=100,
        )
    assert sent == [] and len(ollama.counts) == 1


_TEXT_ROUND = [_chunk("Let's count by eights together."), _chunk(finish="stop")]


@pytest.mark.asyncio
async def test_a_real_tutoring_turn_is_checked_before_the_model_sees_it(monkeypatch, quiet):
    ollama = OllamaStandIn(context=131072)
    client, sent = _local_client(monkeypatch, ollama, [_TEXT_ROUND])
    monkeypatch.setattr(ai_service, "_client", client)
    await _turn([])
    assert len(ollama.counts) == 1 and len(sent) == 1
    # The count was of the real request: Bede's whole prompt and every tool.
    assert ollama.chat_bodies[0]["messages"][0]["role"] == "system"
    assert len(ollama.chat_bodies[0]["tools"]) == len(sent[0]["tools"])
    assert ollama.chat_bodies[0]["messages"] == cg._native_messages(sent[0]["messages"])


@pytest.mark.asyncio
async def test_bedes_tutoring_prompt_at_ollamas_small_default_never_reaches_the_model(monkeypatch, quiet):
    """4,096 is Ollama's documented default below 24 GiB of VRAM. Bede's
    tutoring request does not fit it under this stand-in's counting rule,
    and the model is never called with a cut-down version."""
    ollama = OllamaStandIn(context=4096)
    client, sent = _local_client(monkeypatch, ollama, [_TEXT_ROUND])
    monkeypatch.setattr(ai_service, "_client", client)
    with pytest.raises(cg.LocalContextTooSmallError):
        await _turn([])
    assert sent == []


def _history(turns: int, child_chars: int) -> List[ChatMessage]:
    out: List[ChatMessage] = []
    for i in range(turns):
        out.append(ChatMessage(role="user", content=("word " * (child_chars // 5))[:child_chars] or "hi"))
        out.append(ChatMessage(role="assistant", content=f"Good thinking about part {i}. What comes next?"))
    return out


@pytest.mark.asyncio
async def test_a_long_conversation_that_outgrows_the_context_is_stopped(monkeypatch, quiet):
    ollama = OllamaStandIn(context=131072)
    client, sent = _local_client(monkeypatch, ollama, [_TEXT_ROUND])
    monkeypatch.setattr(ai_service, "_client", client)
    await _turn(_history(2, 40))
    short_count = ollama.counts[-1]
    # Long answers fill the conversation the prompt carries (the last 20
    # messages); set the context between the short and long requests.
    ollama.context = short_count + 2000
    await _turn(_history(2, 40))
    with pytest.raises(cg.LocalContextTooSmallError):
        await _turn(_history(10, 6000))
    assert ollama.counts[-1] > short_count
    assert len(sent) == 2


@pytest.mark.asyncio
async def test_each_round_of_a_multi_round_tool_turn_is_checked(monkeypatch, quiet):
    """A picture the tutor asks for comes back as a tool result and the
    model is called again with a longer request. That second request is
    checked too, and stopped when it no longer fits."""
    tool_round = [_chunk(tool={"name": "show_visual_aid", "input": {"visual_aid_id": "no-such-aid"}}),
                  _chunk(finish="tool_calls")]
    ollama = OllamaStandIn(context=131072)
    client, sent = _local_client(monkeypatch, ollama, [tool_round, _TEXT_ROUND])
    monkeypatch.setattr(ai_service, "_client", client)
    await _turn([])
    assert len(sent) == 2 and len(ollama.counts) == 2
    first, second = ollama.counts
    assert second > first

    ollama2 = OllamaStandIn(context=first + 500)  # max_tokens is 500: round 1 just fits
    client2, sent2 = _local_client(monkeypatch, ollama2, [tool_round, _TEXT_ROUND])
    monkeypatch.setattr(ai_service, "_client", client2)
    with pytest.raises(cg.LocalContextTooSmallError):
        await _turn([])
    assert len(sent2) == 1  # round 2 never reached the model


# ── 3. Never moved to a cloud provider ───────────────────────────────────

@pytest.mark.asyncio
async def test_a_context_refusal_never_fails_over_even_when_a_cloud_backup_is_authorized(monkeypatch):
    s = _local_settings(local_model_cloud_fallback=True)
    fc = router.FailoverClient(s)
    local = SimpleNamespace(messages=SimpleNamespace(create=AsyncMock(
        side_effect=cg.LocalContextTooSmallError("prompt_longer_than_context", loaded=4096))))
    cloud = SimpleNamespace(messages=SimpleNamespace(create=AsyncMock(return_value="cloud answer")))
    fc._built = {"local": local, "anthropic": cloud}
    with pytest.raises(cg.LocalContextTooSmallError) as caught:
        await fc.messages.create(system="s", messages=[], max_tokens=10)
    cloud.messages.create.assert_not_called()
    assert router.provider_failures(caught.value) == (("local", "context_too_small"),)


def test_nothing_after_local_is_tried_unless_cloud_fallback_was_authorized():
    s = _local_settings()
    assert router.local_boundary(["local", "anthropic"], s) == ["local"]
    assert router.local_boundary(["openai", "local", "anthropic"], s) == ["openai", "local"]
    assert router.local_boundary(["openai", "mistral"], s) == ["openai", "mistral"]
    s.local_model_cloud_fallback = True
    assert router.local_boundary(["local", "anthropic"], s) == ["local", "anthropic"]


@pytest.mark.asyncio
async def test_an_unreachable_local_model_does_not_send_the_lesson_to_the_cloud(monkeypatch):
    fc = router.FailoverClient(_local_settings())
    local = SimpleNamespace(messages=SimpleNamespace(create=AsyncMock(side_effect=ConnectionError("down"))))
    cloud = SimpleNamespace(messages=SimpleNamespace(create=AsyncMock(return_value="cloud answer")))
    fc._built = {"local": local, "anthropic": cloud}
    with pytest.raises(ConnectionError):
        await fc.messages.create(system="s", messages=[], max_tokens=10)
    # The breaker now has local cooling down; the next turn still must not
    # reach the cloud provider listed after it.
    with pytest.raises(ConnectionError):
        await fc.messages.create(system="s", messages=[], max_tokens=10)
    cloud.messages.create.assert_not_called()


def test_the_setting_reaches_the_container_and_defaults_off():
    from core.config import Settings

    assert Settings.model_fields["local_model_cloud_fallback"].default is False
    from pathlib import Path

    compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text()
    assert "LOCAL_MODEL_CLOUD_FALLBACK=${LOCAL_MODEL_CLOUD_FALLBACK:-false}" in compose


# ── Recovery: what an adult sees in Setup's Check, and the local-only note ──

def _check_settings(**kw):
    return _local_settings(tutor_model="claude-x", **kw)


@pytest.mark.asyncio
async def test_check_reports_a_stopped_lesson_until_the_model_is_loaded_with_enough(monkeypatch):
    """A lesson stopped for its context is reported by Check with the numbers,
    stays reported while the model is still too small, and clears once the
    adult has loaded it with enough. Nothing is sent anywhere else."""
    monkeypatch.setattr(router, "_last_local_refusal", None)
    small = OllamaStandIn(context=4096)
    client, sent = _local_client(monkeypatch, small, [_TEXT_ROUND])
    failover = router.FailoverClient(_check_settings())
    monkeypatch.setattr(failover, "_live_order", lambda: ["local"])
    monkeypatch.setattr(failover, "_adapter", lambda name: client)
    big = {"system": "rule " * 20000, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 500}
    with pytest.raises(cg.LocalContextTooSmallError):
        await failover.messages.create(**big)
    assert sent == []
    remembered = router._last_local_refusal
    assert remembered["code"] == "context_too_small" and remembered["loaded"] == 4096

    async def tiny(**request):  # the probe still goes through the guard
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(
            message=SimpleNamespace(content="o", tool_calls=None), finish_reason="stop")])
    client._openai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=tiny)))
    monkeypatch.setattr(router, "_build", lambda name, s: client)
    results = await router.check_providers(_check_settings(bede_adapter_order="local"))
    local = next(r for r in results if r["provider"] == "local")
    assert local["ok"] is False and local["code"] == "context_too_small"
    assert "4096" in local["detail"] and "Check again" in local["message"]

    small.context = 65536  # the adult raised OLLAMA_CONTEXT_LENGTH and restarted Ollama
    results = await router.check_providers(_check_settings(bede_adapter_order="local"))
    assert next(r for r in results if r["provider"] == "local")["ok"] is True
    assert router._last_local_refusal is None


@pytest.mark.asyncio
async def test_check_tells_an_existing_installation_why_lessons_no_longer_move_to_the_cloud(monkeypatch):
    monkeypatch.setattr(router, "_last_local_refusal", None)

    async def tiny(**request):
        return SimpleNamespace(content=[], usage=None)
    monkeypatch.setattr(router, "_build", lambda name, s: SimpleNamespace(
        messages=SimpleNamespace(create=tiny)))
    results = await router.check_providers(_check_settings())
    local = next(r for r in results if r["provider"] == "local")
    assert "no longer moves one to anthropic" in local["message"]
    assert "LOCAL_MODEL_CLOUD_FALLBACK=true" in local["message"]
    # A household that allowed the fallback on purpose is not told otherwise.
    results = await router.check_providers(_check_settings(local_model_cloud_fallback=True))
    assert "no longer moves" not in next(r for r in results if r["provider"] == "local")["message"]
    # Nor is one whose cloud provider comes first by its own choice.
    results = await router.check_providers(_check_settings(bede_adapter_order="anthropic,local"))
    assert "no longer moves" not in next(r for r in results if r["provider"] == "local")["message"]


def test_the_adult_wording_calls_it_unsupported_or_unverified_not_unsafe():
    for text in (message_for("context_unverified"), cg.UNVERIFIED_FIX):
        assert "unsupported or could not be verified" in text
        assert "unsafe" not in text.lower()
    assert "kept" in message_for("context_unverified") and "kept the lesson" in message_for("context_too_small")
