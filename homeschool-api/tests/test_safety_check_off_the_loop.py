"""The fixed safety rules read long text in a worker thread, so one long message
does not hold up everyone else's lesson, and cleaning a message stays cheap
however its quotation marks are written. Sample sentences only.

The API is one process: anything slow in async code stops every lesson. Every
place that asks services/touch_concern.py from async code is driven here for real,
with the rule itself reporting whether it was run on the event loop."""
import asyncio
import random
import re
import time
from types import SimpleNamespace

import pytest

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service, disclosure_privacy, safety_gate, touch_concern
from tests.test_disclosure_consequences import _model_says, _say, _settle, world  # noqa: F401
from tests.test_parent_profile import _reset_rate_limiter, ctx  # noqa: F401
from tests.test_protected_safety_records import _summary_request

FILLER = "The knight rode over the green hills and found a river. " * 20
SAID = "A man in a game told me not to tell my mom that we talk."
LONG = FILLER + SAID
real_concern = touch_concern.concern


@pytest.fixture
def ran_on_loop(monkeypatch):
    """One entry for each time the rules ran: was it on the event loop?"""
    seen = []

    def concern(said):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            seen.append(False)
        else:
            seen.append(True)
        return real_concern(said)

    monkeypatch.setattr(touch_concern, "concern", concern)
    return seen


def _off(seen):
    return bool(seen) and not any(seen)


def _history(said=LONG):
    return [ChatMessage(role="user", content="42")] * 60 + [ChatMessage(role="user", content=said)]


# ── every caller ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["clear", "down"])
async def test_the_shared_gate(ran_on_loop, monkeypatch, model):
    async def classify(*_, **__):
        if model == "down":
            raise RuntimeError("no model")
        return {"flagged": False, "should_block": False, "categories": [], "confidence": "high", "status": "ok"}

    monkeypatch.setattr(safety_gate, "classify_child_message", classify)
    monkeypatch.setattr(safety_gate, "log_event_nowait", lambda *_, **__: None)
    gate = await safety_gate.check(LONG, surface="t", owner="t", role="parent")
    assert (gate.outcome, gate.held) == (safety_gate.SAFEGUARDING, "secret_contact")
    assert _off(ran_on_loop)


def test_a_lesson_message(world, ran_on_loop, monkeypatch):  # noqa: F811
    from routers import tutor

    async def never(*_, **__):
        raise AssertionError("the tutor was asked")
        yield

    c, _ = world
    monkeypatch.setattr(tutor, "stream_tutor_response", never)
    _model_says(monkeypatch, flagged=False, block=False)
    assert _say(c, LONG) == ai_service.safeguarding_response("en")
    _settle()
    assert _off(ran_on_loop)


@pytest.mark.asyncio
async def test_the_classroom_tutor(ran_on_loop):
    from routers import pilot_tutor

    assert await pilot_tutor._classify_local(None, LONG) is False
    assert _off(ran_on_loop)


@pytest.mark.asyncio
async def test_an_essay_whose_drafts_are_not_saved(ran_on_loop):
    from routers import essay_studio

    assert (await essay_studio._fixed_phrases(LONG)).held == "secret_contact"
    assert _off(ran_on_loop)


@pytest.mark.asyncio
async def test_a_passage_to_recite(ran_on_loop, monkeypatch):
    from routers import orators_studio

    async def hit(*_, hold, **__):
        return hold

    monkeypatch.setattr(orators_studio, "_safeguarding_hit", hit)
    body = SimpleNamespace(text=LONG, prayer_or_scripture=False)
    assert await orators_studio._own_passage(body, {}, None, None) is True
    assert _off(ran_on_loop)


@pytest.mark.asyncio
async def test_the_place_a_lesson_stopped(ran_on_loop, monkeypatch):
    from routers import lesson_bookmarks as lb

    kept = []

    async def allowed(*_):
        return None

    async def persist(db, name, notes):
        kept.append(notes)

    monkeypatch.setattr(lb, "require_learner_access", allowed)
    monkeypatch.setattr(lb.consent, "require_collection", allowed)
    monkeypatch.setattr(lb, "_persist_lesson_bookmarks", persist)

    async def save(*lines):
        messages = [lb.BookmarkLine(role=r, content=c) for r, c in lines]
        return await lb.save_lesson_bookmark("Sam", lb.LessonBookmarkRequest(
            subject=Subject.history, messages=messages), auth={}, db=None)

    question = ("assistant", "What did the knight find first?")
    assert await save(("user", FILLER), question) == {"saved": True} and len(kept) == 1
    assert await save(*[("user", "42")] * 60, ("user", LONG), question) == {"saved": False}
    assert len(kept) == 1 and _off(ran_on_loop)


@pytest.mark.asyncio
async def test_the_notes_for_a_parent(ran_on_loop):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as refused:
        await ai_service.generate_session_summary(_summary_request(_history()))
    assert refused.value.detail == ai_service._NO_SUMMARY
    assert _off(ran_on_loop)


@pytest.mark.asyncio
async def test_a_narration_saved_during_a_lesson(ran_on_loop, monkeypatch):
    from contextlib import asynccontextmanager
    from unittest.mock import MagicMock, patch

    from tests.test_narration_unscored_in_faith_subjects import RUBRIC, _events

    saved = []

    async def save(db, name, subject, scores):
        saved.append(scores)

    @asynccontextmanager
    async def stream(**_):
        class Reply:
            async def __aiter__(self):
                for event in _events("assess_narration", {**RUBRIC, "bede_observation": "A remark."}):
                    yield event

            async def get_final_message(self):
                return MagicMock(stop_reason="end_turn", content=[], usage=MagicMock(
                    input_tokens=1, output_tokens=1, cache_creation_input_tokens=0, cache_read_input_tokens=0))
        yield Reply()

    monkeypatch.setattr(ai_service, "_save_assessment", save)
    config = SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery, subjects=[Subject.history])
    with patch.object(ai_service._client.messages, "stream", side_effect=stream):
        async for _ in ai_service.stream_tutor_response(
                config=config, subject=Subject.history, history=_history(), child_message="Then Rome fell.", db=None):
            pass
    assert saved and not any("bede_observation" in s for s in saved)
    assert _off(ran_on_loop)


# ── what the thread must not change ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_other_lessons_carry_on_while_a_long_conversation_is_read():
    history = [ChatMessage(role="user", content=FILLER * 4)] * 12 + _history()
    turns = 0

    async def others():
        nonlocal turns
        while True:
            turns += 1
            await asyncio.sleep(0)

    task = asyncio.create_task(others())
    try:
        assert await disclosure_privacy.conversation_holds_disclosure(history) is True
    finally:
        task.cancel()
    assert turns > 20


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["short", LONG])
async def test_a_rule_that_fails_is_never_read_as_nothing_found(monkeypatch, text):
    def broken(_):
        raise RuntimeError("the rules broke")

    monkeypatch.setattr(touch_concern, "concern", broken)
    with pytest.raises(RuntimeError):
        await touch_concern.heard(text)
    with pytest.raises(RuntimeError):
        await disclosure_privacy.conversation_holds_disclosure([ChatMessage(role="user", content=text)])


# ── the cost of cleaning a message ───────────────────────────────────────────

#: What the quotations were found with before; the scanner must find the same ones.
_PATTERN = re.compile(r"\"[^\"]*\"|“[^”]*”|«[^»]*»")


def test_the_same_quotations_are_found_as_before():
    rng = random.Random(1184)
    for _ in range(5000):
        said = "".join(rng.choice('""“”«» \nab') for _ in range(rng.randint(0, 24)))
        found = []
        rest = touch_concern._replace_quotations(said, lambda start, quotation: found.append((start, quotation)) or "#")
        assert found == [(m.start(), m[0]) for m in _PATTERN.finditer(said)], repr(said)
        assert rest == _PATTERN.sub("#", said), repr(said)


def _cpu(work) -> float:
    def once():
        began = time.process_time()
        work()
        return time.process_time() - began
    return min(once() for _ in range(4))


@pytest.mark.parametrize("piece", ["“", "«", "my" + " " * 200, "my ", " "])
def test_the_time_grows_with_the_length_and_no_faster(piece):
    def text(n):
        return (piece * n)[:n]

    # Four times the text; a scan from every mark to the end would cost sixteen.
    assert _cpu(lambda: touch_concern.concern(text(20_000))) < 9 * _cpu(lambda: touch_concern.concern(text(5_000))) + 0.01


@pytest.mark.parametrize("mark", ["“", "«"])
def test_marks_that_are_never_closed_are_not_searched_for_again(mark):
    # Far longer than a message may be, so a search repeated from every mark shows.
    long, short = (lambda: touch_concern._own_words(mark * 200_000)), (lambda: touch_concern._own_words(mark * 50_000))
    assert _cpu(long) < 9 * _cpu(short) + 0.01


def test_a_message_without_a_quotation_is_cleaned_once(monkeypatch):
    calls = []
    real = touch_concern._own_words
    monkeypatch.setattr(touch_concern, "_own_words", lambda said: calls.append(said) or real(said))
    assert touch_concern.concern("The knight was brave.") is None and len(calls) == 1
    assert touch_concern.concern('my coach "Big Mike" rubs my back and I hate it') == "unwanted_touch" and len(calls) == 3
