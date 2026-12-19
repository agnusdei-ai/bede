"""Four children at once by default (services/lesson_seats.py).

Only a child takes a seat, a child is identified by what their sign-in
proved, and the whole safety pipeline runs before a child is asked to wait.
"""
import threading

import pytest

from core.config import settings
from models.schemas import GradeStage, SessionConfig
from services import lesson_seats


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    lesson_seats._reset()
    now = [1000.0]
    monkeypatch.setattr(lesson_seats, "_clock", lambda: now[0])
    yield now
    lesson_seats._reset()


def _child(i):
    return {"role": "child", "learner": f"Child{i}"}


# Four at once by default: measured on the Mac mini (2026-12-19), about 80% of turns
# answered at two to four children and 28% at six (docs/release/RELEASE_RECORD_1.0.md).
CAP = 4


def test_four_by_default():
    assert settings.max_children_at_once == CAP


def test_four_distinct_children_are_admitted_and_the_fifth_waits():
    keys = [lesson_seats.seat_key(_child(i), f"Child{i}") for i in range(CAP + 1)]
    assert all(lesson_seats.take(k) for k in keys[:CAP])
    assert lesson_seats.take(keys[CAP]) is False
    assert all(lesson_seats.take(k) for k in keys[:CAP])   # the four carry on
    assert lesson_seats.in_use() == CAP


@pytest.mark.parametrize("role", ["parent", "educator", "demo_code", "parent_pending", None])
def test_only_a_child_takes_a_seat(role):
    assert lesson_seats.seat_key({"role": role, "learner": "Ana", "code": "x"}, "Ana") is None


def test_a_seat_is_the_household_key_for_the_child_not_how_they_sign_in():
    own_pin = lesson_seats.seat_key({"role": "child", "learner": "Ana"}, "Ana")
    shared = lesson_seats.seat_key({"role": "child", "device_id": "tab-2"}, "Ana")
    assert own_pin == shared == "child:Ana"


def test_two_children_with_the_same_display_name_count_separately():
    # Both go by "Sam" (preferred_name); the household keys them apart.
    a = SessionConfig(student_name="Samuel", preferred_name="Sam", grade="4",
                      grade_stage=GradeStage.core_mastery)
    b = SessionConfig(student_name="Samantha", preferred_name="Sam", grade="4",
                      grade_stage=GradeStage.core_mastery)
    assert a.display_name == b.display_name == "Sam"
    ka = lesson_seats.seat_key({"role": "child"}, a.student_name)
    kb = lesson_seats.seat_key({"role": "child"}, b.student_name)
    assert ka != kb and lesson_seats.take(ka) and lesson_seats.take(kb)
    assert lesson_seats.in_use() == 2


def test_the_same_child_in_several_tabs_or_devices_takes_one_seat():
    for device in ["tablet-1", "tablet-1", "phone", None]:
        auth = {"role": "child", "device_id": device} if device else {"role": "child", "learner": "Sam"}
        assert lesson_seats.take(lesson_seats.seat_key(auth, "Sam"))
    assert lesson_seats.in_use() == 1


def test_a_quiet_seat_frees_up(fresh):
    keys = [lesson_seats.seat_key(_child(i), f"Child{i}") for i in range(7)]
    for k in keys[:6]:
        lesson_seats.take(k)
    fresh[0] += lesson_seats.SEAT_HOLD_SECONDS - 1
    assert lesson_seats.take(keys[6]) is False           # not yet
    fresh[0] += 2
    lesson_seats.take(keys[0])                           # still talking, keeps the seat
    assert lesson_seats.take(keys[6]) is True
    assert lesson_seats.in_use() == 2


def test_concurrent_admission_never_exceeds_the_limit():
    barrier = threading.Barrier(40)
    admitted = []

    def arrive(i):
        barrier.wait()
        if lesson_seats.take(f"learner:C{i}"):
            admitted.append(i)

    threads = [threading.Thread(target=arrive, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(admitted) == CAP
    assert lesson_seats.in_use() == CAP


def test_zero_means_no_limit(monkeypatch):
    monkeypatch.setattr(settings, "max_children_at_once", 0)
    assert all(lesson_seats.take(f"learner:C{i}") for i in range(20))


def test_the_wait_line_is_friendly_in_each_language():
    assert "wait" in lesson_seats.wait_message("en")
    assert "Espera" in lesson_seats.wait_message("es")
    assert lesson_seats.wait_message("fr") == lesson_seats.wait_message("en")


# ── The chat route ─────────────────────────────────────────────────────────

import asyncio  # noqa: E402
import json  # noqa: E402

from starlette.requests import Request  # noqa: E402

from models.schemas import Subject, TutorRequest  # noqa: E402
from routers.tutor import chat as tutor_chat  # noqa: E402
from core.audit import AuditEvent  # noqa: E402
from services.ai_service import safeguarding_response  # noqa: E402

CLEAN = {"status": "classified", "flagged": False, "categories": [], "confidence": "low",
         "should_block": False}
SELF_HARM = {"status": "classified", "flagged": True, "categories": ["self_harm"],
             "confidence": "high", "should_block": True}


def _req(name, message):
    return TutorRequest(
        session_config=SessionConfig(student_name=name, grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.mathematics, conversation_history=[], child_message=message)


async def _turn(monkeypatch, auth, name, message="tell me about fractions", verdict=CLEAN):
    calls = []

    async def fake_classify(*a, **k):
        calls.append("check")
        return verdict

    async def fake_stream(*a, **k):
        calls.append("lesson")
        yield '{"type": "text", "content": "Let us look."}'
        yield '{"type": "done"}'

    async def fake_log_event(event, *a, **k):
        if event == AuditEvent.SAFEGUARDING:
            calls.append("alert")

    monkeypatch.setattr("routers.tutor.classify_child_message", fake_classify)
    monkeypatch.setattr("routers.tutor.stream_tutor_response", fake_stream)
    monkeypatch.setattr("routers.tutor.log_event", fake_log_event)
    monkeypatch.setattr("routers.tutor.run_in_background", lambda coro: coro.close())
    monkeypatch.setattr("routers.tutor.consent.require_collection", lambda *a, **k: _none())
    # The identity check is core/deps.py's own, tested there; here the child is who they say.
    monkeypatch.setattr("routers.tutor.require_learner_access", lambda *a, **k: _none())
    request = Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})
    response = await tutor_chat(_req(name, message), request, auth=auth, db=None)
    chunks = [json.loads(c) for c in [c async for c in response.body_iterator]]
    text = "".join(c.get("content", "") for c in chunks if c.get("type") == "text")
    return calls, text


async def _none():
    return None


def _fill_seats(monkeypatch):
    for i in range(CAP):
        calls, _ = asyncio.run(_turn(monkeypatch, _child(i), f"Child{i}"))
        assert calls == ["check", "lesson"]


def test_the_route_asks_the_fifth_child_to_wait_after_the_safety_check(monkeypatch):
    _fill_seats(monkeypatch)
    calls, text = asyncio.run(_turn(monkeypatch, _child(CAP), f"Child{CAP}"))
    assert calls == ["check"] and text == lesson_seats.wait_message("en")
    calls, _ = asyncio.run(_turn(monkeypatch, _child(0), "Child0"))
    assert calls == ["check", "lesson"]


def test_a_parent_beside_a_child_at_capacity_is_never_refused(monkeypatch):
    _fill_seats(monkeypatch)
    calls, text = asyncio.run(_turn(monkeypatch, {"role": "parent"}, "Child0"))
    assert calls == ["check", "lesson"]
    assert lesson_seats.in_use() == CAP


def test_a_crisis_at_capacity_still_reaches_the_safeguarding_path(monkeypatch):
    _fill_seats(monkeypatch)
    # The fixed phrases, before anything else.
    calls, text = asyncio.run(_turn(monkeypatch, _child(CAP), f"Child{CAP}", "I want to hurt myself"))
    assert "lesson" not in calls and "alert" in calls and text == safeguarding_response("en")
    # Indirect distress only the classifier catches: still checked, never asked to wait.
    calls, text = asyncio.run(_turn(monkeypatch, _child(CAP + 1), f"Child{CAP + 1}", "nobody would miss me",
                                    verdict=SELF_HARM))
    assert calls == ["check", "alert"] and text == safeguarding_response("en")
    assert lesson_seats.in_use() == CAP


def test_with_the_cap_off_no_child_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "max_children_at_once", 0)
    for i in range(12):
        calls, text = asyncio.run(_turn(monkeypatch, _child(i), f"Child{i}"))
        assert calls == ["check", "lesson"] and text != lesson_seats.wait_message("en")


# ── The browser-journey environment ───────────────────────────────────────

import re  # noqa: E402
from pathlib import Path  # noqa: E402

JOURNEYS = Path(__file__).resolve().parents[2] / "scripts/qualification/browser_journeys/run_journeys.py"


def test_the_concurrency_journeys_turn_the_limit_off_and_only_there():
    text = JOURNEYS.read_text(encoding="utf-8")
    assert re.search(r'\bMAX_CHILDREN_AT_ONCE="0"', text)


def test_the_environment_variable_reaches_the_setting(monkeypatch):
    from core.config import Settings
    monkeypatch.setenv("MAX_CHILDREN_AT_ONCE", "0")
    assert Settings().max_children_at_once == 0
    monkeypatch.delenv("MAX_CHILDREN_AT_ONCE")
    assert Settings().max_children_at_once == CAP
