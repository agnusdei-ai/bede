"""Six children at once (services/lesson_seats.py)."""
import pytest

from core.config import settings
from services import lesson_seats


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    lesson_seats._reset()
    now = [1000.0]
    monkeypatch.setattr(lesson_seats, "_clock", lambda: now[0])
    yield now
    lesson_seats._reset()


def test_six_by_default():
    assert settings.max_children_at_once == 6


def test_the_seventh_child_waits_but_the_six_carry_on():
    assert all(lesson_seats.take(f"child:{i}") for i in range(6))
    assert lesson_seats.take("child:6") is False
    assert all(lesson_seats.take(f"child:{i}") for i in range(6))
    assert lesson_seats.in_use() == 6


def test_a_quiet_seat_frees_up(fresh):
    for i in range(6):
        lesson_seats.take(f"child:{i}")
    fresh[0] += lesson_seats.SEAT_HOLD_SECONDS + 1
    lesson_seats.take("child:0")          # still talking, so keeps the seat
    assert lesson_seats.take("child:6") is True
    assert lesson_seats.in_use() == 2


def test_zero_means_no_limit(monkeypatch):
    monkeypatch.setattr(settings, "max_children_at_once", 0)
    assert all(lesson_seats.take(f"child:{i}") for i in range(20))


def test_the_wait_line_is_friendly_in_each_language():
    assert "wait" in lesson_seats.wait_message("en")
    assert "Espera" in lesson_seats.wait_message("es")
    assert lesson_seats.wait_message("fr") == lesson_seats.wait_message("en")


# ── The chat route ─────────────────────────────────────────────────────────

import asyncio  # noqa: E402
import json  # noqa: E402

from starlette.requests import Request  # noqa: E402

from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest  # noqa: E402
from routers.tutor import chat as tutor_chat  # noqa: E402
from services.ai_service import safeguarding_response  # noqa: E402


def _req(name, message="tell me about fractions"):
    return TutorRequest(
        session_config=SessionConfig(student_name=name, grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.mathematics, conversation_history=[], child_message=message)


async def _turn(monkeypatch, name, message="tell me about fractions"):
    calls = []

    async def fake_classify(*a, **k):
        calls.append("check")
        return {"status": "classified", "flagged": False, "categories": [], "confidence": "low",
                "should_block": False}

    async def fake_stream(*a, **k):
        calls.append("lesson")
        yield '{"type": "text", "content": "Let us look."}'
        yield '{"type": "done"}'

    monkeypatch.setattr("routers.tutor.classify_child_message", fake_classify)
    monkeypatch.setattr("routers.tutor.stream_tutor_response", fake_stream)
    request = Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})
    response = await tutor_chat(_req(name, message), request, auth={"role": "parent"}, db=None)
    chunks = [json.loads(c) for c in [c async for c in response.body_iterator]]
    text = "".join(c.get("content", "") for c in chunks if c.get("type") == "text")
    return calls, text


def test_the_route_asks_the_seventh_child_to_wait_before_any_model_call(monkeypatch):
    async def main():
        for i in range(6):
            calls, _ = await _turn(monkeypatch, f"Child{i}")
            assert calls == ["check", "lesson"]
        calls, text = await _turn(monkeypatch, "Child6")
        assert calls == [] and text == lesson_seats.wait_message("en")
        calls, _ = await _turn(monkeypatch, "Child0")
        assert calls == ["check", "lesson"]
        # A child in distress is never turned away by the limit.
        calls, text = await _turn(monkeypatch, "Child6", "I want to hurt myself")
        assert calls == [] and text == safeguarding_response("en")
    asyncio.run(main())
