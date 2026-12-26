"""The local-model load settings (core/config.py): the safety verdict's and the
lesson's reasoning level, and the cap on lesson replies generated at once.
Each is off, or the previous behavior, by default."""
import asyncio

import pytest

from core.config import settings
from services.adapters import openai_compatible_adapter as adapter
from services.adapters.openai_compatible_adapter import BRIEF_VERDICT, _build_request

TOOLS = [{"name": "offer_socratic_hint", "description": "x", "input_schema": {"type": "object"}}]
KW = {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 600}


def _verdict(model="gpt-oss:20b"):
    token = BRIEF_VERDICT.set(True)
    try:
        return _build_request(model, dict(KW))
    finally:
        BRIEF_VERDICT.reset(token)


def test_defaults_keep_todays_requests():
    assert settings.local_verdict_reasoning == "low"
    assert settings.local_lesson_reasoning == ""
    assert settings.local_lesson_concurrency == 0
    assert _verdict()["reasoning_effort"] == "low"
    assert _build_request("gpt-oss:20b", {**KW, "tools": TOOLS})["reasoning_effort"] == "low"


def test_verdict_reasoning_follows_the_setting(monkeypatch):
    monkeypatch.setattr(settings, "local_verdict_reasoning", "none")
    assert _verdict()["reasoning_effort"] == "none"
    assert "reasoning_effort" not in _verdict("ministral-3:3b")


def test_lesson_reasoning_can_be_forced(monkeypatch):
    monkeypatch.setattr(settings, "local_lesson_reasoning", "none")
    assert _build_request("gpt-oss:20b", {**KW, "tools": TOOLS})["reasoning_effort"] == "none"
    assert "reasoning_effort" not in _build_request("ministral-3:3b", {**KW, "tools": TOOLS})


def test_no_gate_by_default_or_without_tools(monkeypatch):
    assert adapter._lesson_gate({"tools": TOOLS}) is None
    monkeypatch.setattr(settings, "local_lesson_concurrency", 2)
    assert adapter._lesson_gate({"messages": []}) is None
    assert adapter._lesson_gate({"tools": TOOLS}) is not None


def test_the_gate_holds_lessons_to_the_limit_and_frees_on_exit_and_on_failure(monkeypatch):
    monkeypatch.setattr(settings, "local_lesson_concurrency", 2)
    monkeypatch.setattr(adapter, "_LESSON_GATES", {})
    running, peak = 0, 0

    class Ctx(adapter._StreamContext):
        def __init__(self, fail=False):
            super().__init__(client=None, request={"tools": TOOLS})
            self.fail = fail

        async def _enter(self):
            if self.fail:
                raise ConnectionError("down")
            return self

        async def __aexit__(self, *exc):
            self._release()

    async def lesson():
        nonlocal running, peak
        async with Ctx():
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.01)
            running -= 1

    async def main():
        with pytest.raises(ConnectionError):
            async with Ctx(fail=True):
                pass
        await asyncio.gather(*(lesson() for _ in range(6)))
        return adapter._LESSON_GATES[2]._value

    assert asyncio.run(main()) == 2   # the failed open gave its place back
    assert peak == 2
