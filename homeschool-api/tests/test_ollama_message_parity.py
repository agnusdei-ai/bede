"""The context check counts the prompt Ollama will actually render.

Bede's lesson call goes to Ollama's OpenAI-compatible endpoint, which turns the
request into native chat messages with ``openai.FromChatRequest`` and hands
them to the same chat handler, template and tokenizer as ``/api/chat``. The
check counts on ``/api/chat`` (where ``truncate`` and ``shift`` can be turned
off), so ``context_guard._native_messages`` must produce exactly what that
conversion produces. ``tests/fixtures/ollama_message_parity.json`` holds what
Ollama's own code (the message loop copied verbatim from the pinned tag by
``scripts/ollama_message_parity.py``) makes of the requests Bede's adapter
really sends; these tests hold the Python to it, and the inputs to the adapter.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from services.adapters import context_guard as cg

FIXTURE = Path(__file__).parent / "fixtures" / "ollama_message_parity.json"
DATA = json.loads(FIXTURE.read_text())


def test_the_vectors_name_the_ollama_code_they_came_from():
    assert re.fullmatch(r"v\d+\.\d+\.\d+", DATA["ollama_tag"])
    assert re.fullmatch(r"[0-9a-f]{40}", DATA["ollama_commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", DATA["openai_go_sha256"])
    assert {c["name"] for c in DATA["cases"]} == {"text_turn", "drawing_turn", "tool_round_two"}


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["name"])
def test_the_count_converts_messages_exactly_as_ollama_does(case):
    assert cg._native_messages(case["openai_messages"]) == case["ollama_messages"]


def test_the_vectors_are_of_the_requests_bede_sends_today():
    """If the adapter changes the shape of what it sends, the vectors describe
    a request Bede no longer makes; regenerate them with the script."""
    from scripts.ollama_message_parity import build_inputs

    assert [{"name": c["name"], "openai_messages": c["openai_messages"]} for c in DATA["cases"]] == build_inputs()


def test_a_drawing_turn_becomes_two_messages_not_one():
    drawing = next(c for c in DATA["cases"] if c["name"] == "drawing_turn")
    user = [m for m in drawing["ollama_messages"] if m["role"] == "user"]
    assert len(user) == 2 and user[1]["content"] == "" and user[1]["images"]


@pytest.mark.parametrize("message", [
    {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function",
                                                         "function": {"name": "t", "arguments": "{}"}}]},
    {"role": "tool", "content": "{}", "tool_call_id": "1"},
    {"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": "AA=="}}]},
    {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "https://example.org/a.png"}}]},
    {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/gif;base64,R0lG"}}]},
    {"role": "user", "content": [{"type": "video", "url": "x"}]},
    {"role": "user", "content": {"text": "not a list"}},
], ids=["tool_calls", "tool_role", "audio", "web_image", "gif", "unknown_part", "object_content"])
def test_shapes_bede_never_sends_are_refused_not_approximated(message):
    with pytest.raises(cg.LocalContextUnverifiedError) as caught:
        cg._native_messages([message])
    assert caught.value.reason.startswith("request_shape_unsupported_")
