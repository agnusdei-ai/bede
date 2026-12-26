"""A tool call the local server cannot read must not fail the child's turn."""
from types import SimpleNamespace

import pytest

from services.adapters.openai_compatible_adapter import _StreamContext

pytestmark = pytest.mark.asyncio

BROKEN = "error parsing tool call: raw='{\"hint_question\":\"Why?\",\"\"}', err=invalid character"


def _chunk(text=None, finish=None):
    delta = SimpleNamespace(content=text, tool_calls=None)
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=delta, finish_reason=finish)])


def _client(replies, asked):
    async def create(**request):
        asked.append(request)
        reply = replies.pop(0)

        async def stream():
            for item in reply:
                if isinstance(item, Exception):
                    raise item
                yield item

        return stream()

    async def nothing(_request):
        return None

    async def model():
        return "gpt-oss"

    return SimpleNamespace(
        _fallbacks=[], _with_pictures=nothing, _resolved_model=model,
        _openai=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))),
    )


async def _run(replies):
    asked = []
    said = ""
    async with _StreamContext(_client(replies, asked), {"tools": ["t"], "messages": []}) as stream:
        async for event in stream:
            said += getattr(getattr(event, "delta", None), "text", "")
        final = await stream.get_final_message()
    return said, final, asked


async def test_an_unreadable_call_with_nothing_said_is_asked_again():
    said, final, asked = await _run([[RuntimeError(BROKEN)], [_chunk("Twelve.", "stop")]])
    assert said == "Twelve."
    assert len(asked) == 2 and asked[1]["tools"] == ["t"]


async def test_a_second_unreadable_call_is_asked_again_without_tools():
    said, _, asked = await _run([[RuntimeError(BROKEN)], [RuntimeError(BROKEN)], [_chunk("Twelve.", "stop")]])
    assert said == "Twelve."
    assert "tools" not in asked[2]


async def test_words_already_shown_end_the_reply_and_are_not_repeated():
    said, final, asked = await _run([[_chunk("Look again."), RuntimeError(BROKEN)]])
    assert said == "Look again."
    assert len(asked) == 1 and len(final.content) == 1


async def test_any_other_failure_is_still_raised():
    with pytest.raises(RuntimeError, match="connection reset"):
        await _run([[RuntimeError("connection reset")]])
