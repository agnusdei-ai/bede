"""services/local_model_slots.py: one queue for the household's model server,
safety checks before lesson replies, and a safety check's own time limit
starting only once the server is free for it.

Found on the Mac mini (2026-12-19, candidate 877a102e): with the model server
answering one request at a time, a child's safety check waited behind other
children's lesson replies and ran out of its 20 s, so the child's message was
not checked and not answered, about one turn in six with two children at once.
"""
import asyncio
from pathlib import Path

import pytest

from core.config import settings
from services import local_model_slots as slots
from services import moderation
from services.adapters import openai_compatible_adapter as adapter

TOOLS = [{"type": "function", "function": {"name": "offer_socratic_hint", "parameters": {"type": "object"}}}]


@pytest.fixture(autouse=True)
def _fresh_queue(monkeypatch):
    monkeypatch.setattr(settings, "local_model_slots", 1)
    slots._reset_for_tests()
    yield
    slots._reset_for_tests()


def test_default_is_one_turn_like_the_server():
    assert type(settings).model_fields["local_model_slots"].default == 1


def test_a_waiting_safety_check_goes_before_waiting_lessons():
    order = []

    async def one(name, priority, start, hold=0.02):
        await asyncio.sleep(start)
        async with slots.turn(priority):
            order.append(name)
            await asyncio.sleep(hold)

    async def main():
        await asyncio.gather(
            one("lesson A (running)", slots.LESSON, 0, hold=0.05),
            one("lesson B", slots.LESSON, 0.01),
            one("lesson C", slots.LESSON, 0.015),
            one("check", slots.CHECK, 0.02),
        )

    asyncio.run(main())
    assert order == ["lesson A (running)", "check", "lesson B", "lesson C"]


def test_one_at_a_time_and_arrival_order_within_a_kind():
    running, peak, order = 0, 0, []

    async def one(i):
        nonlocal running, peak
        await asyncio.sleep(i * 0.001)
        async with slots.turn(slots.LESSON):
            running += 1
            peak = max(peak, running)
            order.append(i)
            await asyncio.sleep(0.005)
            running -= 1

    async def main():
        await asyncio.gather(*(one(i) for i in range(5)))

    asyncio.run(main())
    assert peak == 1 and order == [0, 1, 2, 3, 4]


def test_a_waiter_that_gives_up_frees_its_place():
    got = []

    async def main():
        async def holder():
            async with slots.turn(slots.LESSON):
                await asyncio.sleep(0.05)

        h = asyncio.create_task(holder())
        await asyncio.sleep(0.005)
        with pytest.raises(asyncio.TimeoutError):
            async with slots.turn(slots.CHECK, wait_seconds=0.01):
                pass
        await h
        async with slots.turn(slots.LESSON):  # would hang if the gone waiter kept its place
            got.append("next")

    asyncio.run(asyncio.wait_for(main(), 2))
    assert got == ["next"]


def test_a_nested_call_does_not_wait_twice():
    async def main():
        async with slots.turn(slots.CHECK):
            async with slots.turn(slots.CHECK):  # the adapter inside a check that already waited
                return "ok"

    assert asyncio.run(asyncio.wait_for(main(), 1)) == "ok"


def test_zero_turns_the_queue_off(monkeypatch):
    monkeypatch.setattr(settings, "local_model_slots", 0)
    running, peak = 0, 0

    async def one():
        nonlocal running, peak
        async with slots.turn(slots.LESSON):
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.01)
            running -= 1

    async def main():
        await asyncio.gather(one(), one(), one())

    asyncio.run(main())
    assert peak == 3


def test_requests_are_ranked_by_purpose_not_by_missing_tools():
    assert adapter._slot_priority({"tools": TOOLS}) == slots.LESSON
    # A call without tools is background work unless it says it is a check:
    # the math-evidence call once held the only turn for 38 s ahead of lessons.
    assert adapter._slot_priority({"messages": []}) == slots.BACKGROUND
    with slots.as_check():
        assert adapter._slot_priority({"messages": []}) == slots.CHECK
    assert adapter._slot_priority({"messages": []}) == slots.BACKGROUND


def test_checks_then_lessons_then_background():
    order = []

    async def one(name, priority, start, hold=0.02):
        await asyncio.sleep(start)
        async with slots.turn(priority):
            order.append(name)
            await asyncio.sleep(hold)

    async def main():
        await asyncio.gather(
            one("lesson A (running)", slots.LESSON, 0, hold=0.05),
            one("background", slots.BACKGROUND, 0.01),
            one("lesson B", slots.LESSON, 0.015),
            one("check", slots.CHECK, 0.02),
        )

    asyncio.run(main())
    assert order == ["lesson A (running)", "check", "lesson B", "background"]


def _function_source(module_path: str, name: str) -> str:
    """The function's source as written in its file. Read from the file, not
    the module attribute: other tests replace screen_images with a stub."""
    import ast
    path = Path(__file__).resolve().parent.parent / module_path
    text = path.read_text()
    node = next(n for n in ast.walk(ast.parse(text))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    return ast.get_source_segment(text, node)


def test_the_safety_checks_mark_themselves():
    assert "local_model_slots.as_check()" in _function_source("services/moderation.py", "classify_child_message")
    assert "local_model_slots.as_check()" in _function_source("services/content_screen.py", "screen_images")


def test_the_math_evidence_call_is_a_brief_verdict(monkeypatch):
    """Low reasoning for a local thinking model (BRIEF_VERDICT), like the
    safety verdict: at the default it once spent 2,133 tokens on one answer."""
    import services.ai_service as ai_service
    from services.adapters.openai_compatible_adapter import BRIEF_VERDICT
    seen = []

    class Client:
        def __init__(self):
            self.messages = self

        async def create(self, **_):
            seen.append(BRIEF_VERDICT.get())
            return type("R", (), {"content": [type("T", (), {"type": "text", "text": "{}"})()]})()

    async def note(*_a, **_k):
        return "- p1: adds two-digit numbers"

    monkeypatch.setattr(ai_service, "_client", Client())
    monkeypatch.setattr(ai_service, "_diagnostic_context", note)
    monkeypatch.setattr(ai_service, "_only_asks_for_help", lambda _t: False)
    asyncio.run(ai_service._math_evidence_in(None, [], "It is 42."))
    assert seen == [True]
    assert BRIEF_VERDICT.get() is False


class _Reply:
    class usage:
        input_tokens = 1
        output_tokens = 1

    content = [type("T", (), {"type": "text", "text": '{"flagged": false, "categories": [], "confidence": "high"}'})()]
    stop_reason = "end_turn"


class _Client:
    """Stands in for the local model: each call takes `seconds` once it runs."""

    def __init__(self, seconds):
        self.seconds = seconds
        self.messages = self

    async def create(self, **_):
        async with slots.turn(slots.CHECK):  # what the real adapter does
            await asyncio.sleep(self.seconds)
        return _Reply()


def _check_while_a_lesson_runs(monkeypatch, lesson_seconds, check_seconds, limit, turn_wait):
    import services.ai_service as ai_service
    monkeypatch.setattr(ai_service, "_client", _Client(check_seconds))
    monkeypatch.setattr(moderation, "_timeout_seconds", lambda: limit)
    monkeypatch.setattr(moderation, "_TURN_WAIT_SECONDS", turn_wait)
    monkeypatch.setattr(slots, "local_model_is_primary", lambda: True)
    import core.api_usage

    async def _no_usage(**_):
        return None
    monkeypatch.setattr(core.api_usage, "record_usage", _no_usage)

    async def main():
        async def lesson():
            async with slots.turn(slots.LESSON):
                await asyncio.sleep(lesson_seconds)

        t = asyncio.create_task(lesson())
        await asyncio.sleep(0.005)
        result = await moderation.classify_child_message("I think the sun heats the water.")
        await t
        return result

    return asyncio.run(asyncio.wait_for(main(), 5))


def test_the_checks_own_limit_starts_once_the_model_is_free(monkeypatch):
    # The lesson in front takes longer than the check's whole limit; before the
    # fix the check timed out here and the child's message was dropped.
    result = _check_while_a_lesson_runs(monkeypatch, lesson_seconds=0.3, check_seconds=0.05, limit=0.2, turn_wait=2.0)
    assert result["status"] == moderation.CLASSIFIED
    assert result["should_block"] is False


def test_a_check_that_cannot_get_a_turn_in_time_still_fails_closed(monkeypatch):
    result = _check_while_a_lesson_runs(monkeypatch, lesson_seconds=0.5, check_seconds=0.05, limit=0.2, turn_wait=0.05)
    assert result["should_block"] is True
    assert result.get("reason") == moderation.REASON_TIMEOUT


def test_a_cloud_safety_check_never_waits_in_the_local_queue(monkeypatch):
    import services.ai_service as ai_service
    import core.api_usage

    async def _no_usage(**_):
        return None

    class Cloud:
        def __init__(self):
            self.messages = self

        async def create(self, **_):
            return _Reply()

    monkeypatch.setattr(core.api_usage, "record_usage", _no_usage)
    monkeypatch.setattr(ai_service, "_client", Cloud())
    monkeypatch.setattr(slots, "local_model_is_primary", lambda: False)
    monkeypatch.setattr(moderation, "_TURN_WAIT_SECONDS", 0.05)

    async def main():
        async def lesson():
            async with slots.turn(slots.LESSON):
                await asyncio.sleep(0.3)

        t = asyncio.create_task(lesson())
        await asyncio.sleep(0.005)
        result = await moderation.classify_child_message("I think the sun heats the water.")
        t.cancel()
        return result

    result = asyncio.run(asyncio.wait_for(main(), 2))
    assert result["status"] == moderation.CLASSIFIED


def test_the_turn_is_given_back_when_the_model_finishes_not_when_the_caller_closes():
    """The caller acts on the replayed tool calls inside its `async with`;
    the model must be free for the next child by then."""
    from types import SimpleNamespace as NS

    def chunk(text=None, tool=None, finish=None):
        tcs = [NS(index=0, id="c1", function=NS(name=tool, arguments="{}"))] if tool else None
        return NS(usage=None, choices=[NS(finish_reason=finish, delta=NS(content=text, tool_calls=tcs))])

    class Ctx(adapter._StreamContext):
        async def _enter(self):
            return self

        async def _chunks(self, text_parts):
            for c in (chunk("Good thinking."), chunk(tool="offer_socratic_hint", finish="tool_calls")):
                yield c

        async def __aexit__(self, *exc):
            await self._end_turn()
            self._release()

    busy_at_tool = []

    async def main():
        ctx = Ctx(client=NS(_model_slots=True), request={"tools": TOOLS})
        async with ctx:
            async for event in ctx:
                if event.type == "content_block_stop":
                    busy_at_tool.append(slots._queue._busy)

    asyncio.run(asyncio.wait_for(main(), 2))
    assert busy_at_tool == [0]
    assert slots._queue._busy == 0
