"""The qualification model stubs against the real context guard.

Both stubs (scripts/qualification/ai_stub.py and
browser_journeys/model_stub.py) run here as real processes on loopback, and
the real ContextGuard and OpenAICompatibleClient talk to them over real HTTP
through the guard's normal vLLM path. Nothing in the guard is switched off
or relaxed for them: they are recognised the way any vLLM server is, by
``max_model_len`` on /v1/models.

What this establishes: the harness and the guard agree. A request that fits
reaches the stub's answer; one that does not is refused before any answer is
asked for; the reply reserve is counted; the count and the answer carry the
same chat-template settings; a page picture is counted as a picture, not as
its base64 length; the stubs name themselves.

What it does not establish: that a real vLLM tokenizer or Ollama counts
these requests the same way. The stubs' counts are their own estimate
(stub_tokens.prompt_tokens). That parity needs the real runtime.

Missing or malformed counts and model limits are refused by the guard itself
(test_local_context_guard.py: loaded_context_unknown, count_malformed,
tokenize_status_404, tokenize_failed_*); the stubs always answer both, so
those cases use a stand-in there.
"""
from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from services.adapters import context_guard as cg
from services.adapters.openai_compatible_adapter import OpenAICompatibleClient

REPO = Path(__file__).resolve().parents[2]
QUAL = REPO / "scripts" / "qualification"
sys.path.insert(0, str(QUAL))
import stub_tokens  # noqa: E402

pytestmark = pytest.mark.real_context_guard

MODEL = "sample-stub"
THINKING_OFF = {"enable_thinking": False}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Stub:
    def __init__(self, name: str, tmp: Path) -> None:
        self.name = name
        self.port = _free_port()
        env = dict(os.environ, STUB_NONSTREAM_DELAY_S="0-0", STUB_FIRST_TOKEN_DELAY_S="0-0",
                   STUB_CHUNK_DELAY_S="0-0")
        if name == "ai_stub":
            self.log = tmp / "ai-stub-requests.jsonl"
            cmd = [sys.executable, str(QUAL / "ai_stub.py"), "--port", str(self.port), "--log", str(self.log)]
        else:
            self.log = tmp / "stub.jsonl"
            cmd = [sys.executable, str(QUAL / "browser_journeys" / "model_stub.py"), str(self.port), str(tmp)]
        self.proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"{name} exited: {self.proc.stderr.read().decode()[-500:]}")
            try:
                httpx.get(f"{self.base}/models", timeout=1, trust_env=False)
                return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError(f"{name} did not start")

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def entries(self) -> list:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]

    def tokenize_entries(self) -> list:
        return [e for e in self.entries()
                if e.get("kind") == "tokenize" or str(e.get("path", "")).rstrip("/") == "/tokenize"]

    def completion_entries(self) -> list:
        return [e for e in self.entries()
                if (e.get("kind") not in (None, "tokenize"))
                or str(e.get("path", "")).rstrip("/").endswith("/chat/completions")]

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


@pytest.fixture(params=["ai_stub", "model_stub"])
def stub(request, tmp_path, monkeypatch):
    # The OpenAI SDK honours proxy settings; loopback must not go through one.
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    s = Stub(request.param, tmp_path)
    yield s
    s.stop()


def _client(stub: Stub) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(base_url=stub.base, model=MODEL, context_guard=True,
                                  thinking_off_via="chat_template_kwargs")


def _openai_request(text: str, max_tokens: int) -> dict:
    return {"model": MODEL, "max_tokens": max_tokens,
            "extra_body": {"chat_template_kwargs": THINKING_OFF},
            "messages": [{"role": "system", "content": "You are a test."},
                         {"role": "user", "content": text}]}


def test_the_stubs_name_themselves(stub):
    # A literal, not the constant: renaming the constant must fail here too.
    assert stub_tokens.STUB_IDENTITY == "qualification-stub"
    entry = httpx.get(f"{stub.base}/models", trust_env=False).json()["data"][0]
    assert entry["owned_by"] == stub_tokens.STUB_IDENTITY
    assert entry["max_model_len"] == stub_tokens.MAX_MODEL_LEN
    tok = httpx.post(f"http://127.0.0.1:{stub.port}/tokenize", trust_env=False,
                     json={"messages": [{"role": "user", "content": "hi"}]}).json()
    assert tok["stub"] == stub_tokens.STUB_IDENTITY
    done = httpx.post(f"{stub.base}/chat/completions", trust_env=False, timeout=10,
                      json={"model": MODEL, "messages": [{"role": "user", "content": "hi"}]}).json()
    assert done["system_fingerprint"] == stub_tokens.STUB_IDENTITY


@pytest.mark.asyncio
async def test_a_fitting_request_is_counted_then_answered(stub):
    reply = await _client(stub).messages.create(
        system="You are a test.", messages=[{"role": "user", "content": "What is two and two?"}],
        max_tokens=100)
    assert reply.content and reply.content[0].text
    kinds = [("tokenize" if e in stub.tokenize_entries() else "answer") for e in stub.entries()
             if e in stub.tokenize_entries() or e in stub.completion_entries()]
    assert kinds == ["tokenize", "answer"], kinds


@pytest.mark.asyncio
async def test_an_oversized_request_is_refused_before_any_answer_is_asked_for(stub):
    with pytest.raises(cg.LocalContextTooSmallError) as caught:
        await _client(stub).messages.create(
            system="You are a test.", messages=[{"role": "user", "content": "word " * 40000}],
            max_tokens=100)
    assert caught.value.server == "vllm"
    assert caught.value.loaded == stub_tokens.MAX_MODEL_LEN
    assert caught.value.needed > stub_tokens.MAX_MODEL_LEN
    assert stub.tokenize_entries(), "the guard never asked the stub for a count"
    assert stub.completion_entries() == [], "an answer was asked for after the refusal"


@pytest.mark.asyncio
async def test_the_reply_reserve_is_part_of_the_check(stub):
    guard = cg.ContextGuard(stub.base)
    text = "a sentence of ordinary length for counting. " * 200
    first = await guard.check(MODEL, _openai_request(text, max_tokens=1))
    prompt = first.prompt_tokens
    room = stub_tokens.MAX_MODEL_LEN - prompt
    assert room > 1
    fits = await guard.check(MODEL, _openai_request(text, max_tokens=room))
    assert fits.prompt_tokens == prompt
    with pytest.raises(cg.LocalContextTooSmallError) as caught:
        await guard.check(MODEL, _openai_request(text, max_tokens=room + 1))
    assert caught.value.needed == stub_tokens.MAX_MODEL_LEN + 1


@pytest.mark.asyncio
async def test_the_count_and_the_answer_use_the_same_template_settings(stub):
    await _client(stub).messages.create(
        system="You are a test.", messages=[{"role": "user", "content": "Name a river."}],
        max_tokens=50)
    counted = [e.get("template_kwargs") for e in stub.tokenize_entries()]
    answered = [e.get("template_kwargs") for e in stub.completion_entries()]
    assert counted == [THINKING_OFF] and answered == [THINKING_OFF], (counted, answered)


@pytest.mark.asyncio
async def test_a_page_picture_is_counted_as_a_picture_not_by_its_encoded_length(stub):
    """The defect that refused every Practice Coach read on #1016's first
    run: the stub counted the base64 bytes of a page photo."""
    photo = base64.b64encode(os.urandom(600_000)).decode()
    guard = cg.ContextGuard(stub.base)
    request = {"model": MODEL, "max_tokens": 2000, "messages": [
        {"role": "system", "content": "Read the page."},
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{photo}"}},
            {"type": "text", "text": "What does this page say?"}]}]}
    report = await guard.check(MODEL, request)
    assert report.prompt_tokens < stub_tokens.IMAGE_PART_TOKENS + 200


def test_both_stubs_count_through_the_one_shared_function():
    for path in (QUAL / "ai_stub.py", QUAL / "browser_journeys" / "model_stub.py"):
        source = path.read_text()
        assert "tokenize_reply(body)" in source, path
        assert "json.dumps(body.get(\"messages\")" not in source, path
