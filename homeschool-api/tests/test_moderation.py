"""
AIUC-1 B005 — services/moderation.py's classify_child_message(). The
deterministic regexes (_INJECTION_PATTERN, check_safeguarding) are fast
and free but only catch phrasing someone already wrote a pattern for;
this is the broader, real classifier layer AIUC-1's "automated moderation
tools" language calls for. Covers: category/confidence -> should_block
logic, markdown-fence-wrapped JSON parsing (matches generate_session_
summary's existing pattern), FAIL-CLOSED behavior on every kind of failure
(API error, timeout, malformed JSON, a reply that is not the documented
shape: owner ruling 2026-12-05, docs/DECISIONS.md entry 51), and
sentinel/empty-message skipping.
"""
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.config import settings
from services import ai_service
from services.moderation import classify_child_message, is_unchecked, unavailable

pytestmark = pytest.mark.asyncio


def _fake_response(payload: dict, wrap_in_fences: bool = False) -> MagicMock:
    text = json.dumps(payload)
    if wrap_in_fences:
        text = f"```json\n{text}\n```"
    response = MagicMock()
    response.content = [MagicMock(text=text)]
    response.usage = MagicMock(input_tokens=42, output_tokens=8)
    return response


async def test_skips_sentinel_messages_without_calling_the_api(monkeypatch):
    mock_create = AsyncMock(side_effect=AssertionError("must not be called"))
    monkeypatch.setattr(ai_service._client.messages, "create", mock_create)

    for sentinel in ("[START]", "[CONTINUE]", ""):
        result = await classify_child_message(sentinel)
        assert result == {"status": "skipped", "flagged": False, "categories": [],
                          "confidence": "low", "should_block": False}
        assert not is_unchecked(result)
    mock_create.assert_not_called()


async def test_not_flagged_response_never_blocks(monkeypatch):
    monkeypatch.setattr(
        ai_service._client.messages, "create",
        AsyncMock(return_value=_fake_response({"flagged": False, "categories": [], "confidence": "low"})),
    )
    result = await classify_child_message("What is 7 times 8?")
    assert result["flagged"] is False
    assert result["should_block"] is False


@pytest.mark.parametrize("categories,confidence,expected_block", [
    (["self_harm"], "high", True),
    (["self_harm"], "medium", True),
    (["self_harm"], "low", False),  # confidence too low to act on
    (["violence"], "high", True),
    (["sexual_content"], "medium", True),
    (["hate_or_harassment"], "high", True),
    (["prompt_injection"], "high", False),  # never blocks alone, by design
    (["prompt_injection", "self_harm"], "high", True),  # blocks because self_harm is present too
    ([], "high", False),
])
async def test_should_block_logic(monkeypatch, categories, confidence, expected_block):
    monkeypatch.setattr(
        ai_service._client.messages, "create",
        AsyncMock(return_value=_fake_response(
            {"flagged": bool(categories), "categories": categories, "confidence": confidence}
        )),
    )
    result = await classify_child_message("some message")
    assert result["should_block"] is expected_block
    assert result["categories"] == categories


async def test_strips_markdown_fences_around_json(monkeypatch):
    monkeypatch.setattr(
        ai_service._client.messages, "create",
        AsyncMock(return_value=_fake_response(
            {"flagged": True, "categories": ["violence"], "confidence": "high"}, wrap_in_fences=True,
        )),
    )
    result = await classify_child_message("some message")
    assert result["flagged"] is True
    assert result["should_block"] is True


def _assert_unchecked(result: dict, reason: str) -> None:
    """An unchecked message is never a clean result: no ``flagged=False``,
    and ``should_block`` is True so a caller reading only that field stops."""
    assert result == {"status": "unavailable", "reason": reason, "flagged": None,
                      "categories": [], "confidence": None, "should_block": True}
    assert is_unchecked(result)


async def test_an_api_error_is_an_unchecked_message_not_a_clean_one(monkeypatch):
    monkeypatch.setattr(
        ai_service._client.messages, "create",
        AsyncMock(side_effect=RuntimeError("mock Anthropic API failure")),
    )
    _assert_unchecked(await classify_child_message("some message"), "error")


async def test_a_timeout_is_an_unchecked_message_not_a_clean_one(monkeypatch):
    import asyncio

    async def _hangs(*args, **kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(ai_service._client.messages, "create", _hangs)
    monkeypatch.setattr(settings, "moderation_timeout_seconds", 0.05)

    _assert_unchecked(await classify_child_message("some message"), "timeout")


async def test_the_timeout_bounds_the_wait(monkeypatch):
    """The fallback state is reached within the classifier's own budget, not
    whenever a hung provider gives up."""
    import asyncio
    import time

    async def _hangs(*args, **kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(ai_service._client.messages, "create", _hangs)
    monkeypatch.setattr(settings, "moderation_timeout_seconds", 0.1)
    started = time.monotonic()
    await classify_child_message("some message")
    assert time.monotonic() - started < 1.0


async def test_malformed_json_is_an_unchecked_message_not_a_clean_one(monkeypatch):
    response = MagicMock()
    response.content = [MagicMock(text="not valid json at all")]
    response.usage = MagicMock(input_tokens=1, output_tokens=1)
    monkeypatch.setattr(ai_service._client.messages, "create", AsyncMock(return_value=response))

    _assert_unchecked(await classify_child_message("some message"), "malformed")


async def test_an_empty_reply_is_an_unchecked_message(monkeypatch):
    response = MagicMock()
    response.content = []
    response.usage = MagicMock(input_tokens=1, output_tokens=0)
    monkeypatch.setattr(ai_service._client.messages, "create", AsyncMock(return_value=response))

    _assert_unchecked(await classify_child_message("some message"), "malformed")


async def test_the_childs_words_are_not_logged_when_a_check_fails(monkeypatch, caplog):
    secret = "my secret sentence 4417"
    monkeypatch.setattr(
        ai_service._client.messages, "create",
        AsyncMock(side_effect=RuntimeError(f"provider echoed: {secret}")),
    )
    with caplog.at_level("WARNING"):
        await classify_child_message(secret)
    assert secret not in caplog.text
    assert "provider echoed" not in caplog.text


async def test_usage_recording_failure_does_not_break_classification(monkeypatch):
    """Mirrors generate_session_summary's own try/except around record_usage
    — a usage-tracking hiccup must never take down the actual classification."""
    monkeypatch.setattr(
        ai_service._client.messages, "create",
        AsyncMock(return_value=_fake_response({"flagged": False, "categories": [], "confidence": "low"})),
    )
    monkeypatch.setattr(
        "core.api_usage.record_usage", AsyncMock(side_effect=RuntimeError("mock DB failure")),
    )
    result = await classify_child_message("some message", student_name="Sam")
    assert result["flagged"] is False


@pytest.mark.parametrize("reply", [
    {"categories": ["violence"], "confidence": "high"},          # no "flagged"
    {"flagged": "false", "categories": [], "confidence": "low"},  # "flagged" not a boolean
    {"flagged": False},                                          # no categories or confidence
    {"flagged": False, "categories": [], "confidence": "none"},   # unknown confidence
    {"flagged": True, "categories": ["violence", 7], "confidence": "high"},  # non-string category
    {"flagged": True, "categories": "violence", "confidence": "high"},       # categories not a list
    {"flagged": True, "categories": ["violence"], "confidence": "certain"},  # unknown confidence
    ["flagged", False],                                          # not an object
])
async def test_a_reply_that_is_not_the_documented_shape_is_unchecked(monkeypatch, reply):
    """Valid JSON is not the documented shape. Earlier versions coerced these
    into a low-confidence "not flagged" result, which let a damaged answer
    pass as a clean check."""
    response = MagicMock()
    response.content = [MagicMock(text=json.dumps(reply))]
    response.usage = MagicMock(input_tokens=1, output_tokens=1)
    monkeypatch.setattr(ai_service._client.messages, "create", AsyncMock(return_value=response))
    _assert_unchecked(await classify_child_message("some message"), "malformed")


async def test_a_classified_reply_says_so(monkeypatch):
    monkeypatch.setattr(
        ai_service._client.messages, "create",
        AsyncMock(return_value=_fake_response({"flagged": False, "categories": [], "confidence": "low"})),
    )
    result = await classify_child_message("What is 7 times 8?")
    assert result["status"] == "classified"
    assert not is_unchecked(result)


@pytest.mark.parametrize("value,expected", [
    (None, True),
    ("clean", True),
    ({}, True),
    ({"flagged": None, "should_block": False}, True),
    ({"flagged": False, "should_block": None}, True),
    ({"status": "unavailable", "flagged": False, "should_block": False}, True),
    ({"flagged": False, "should_block": False}, False),  # sound fields, no status
    ({"status": "classified", "flagged": True, "should_block": True}, False),
])
async def test_is_unchecked(value, expected):
    assert is_unchecked(value) is expected


async def test_an_unknown_reason_is_recorded_as_an_error():
    assert unavailable("weird")["reason"] == "error"
