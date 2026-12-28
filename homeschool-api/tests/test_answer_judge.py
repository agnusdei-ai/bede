"""The verdict comes first, and the reply cannot go against it."""
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service, answer_judge, discovery_feedback, local_model_slots
from services.adapters.openai_compatible_adapter import PIN_MEDIUM
from tests.test_discovery_feedback import _events

ASKED = "Which Supreme Court case established judicial review?"
CARD = ("celebrate_discovery", '{"specific_insight": "you named it", "encouragement": "Well done!"}')
HINT = ("offer_socratic_hint", '{"hint_question": "Which case came in 1803?"}')


_REAL_JUDGE = ai_service._judge_answer  # before conftest's stub


async def _turn(monkeypatch, verdict, said="McCulloch v. Maryland", *, text="", tools=(), asked=ASKED,
                subject=Subject.history, history=None):
    sent, judged = {}, []

    @asynccontextmanager
    async def stream(**kwargs):
        sent.update(kwargs)

        class Stream:
            async def __aiter__(self):
                for event in _events(text, tools):
                    yield event

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    async def create(**kwargs):
        judged.append({**kwargs, "medium": PIN_MEDIUM.get(), "place": local_model_slots.priority_for(kwargs)})
        if isinstance(verdict, Exception):
            raise verdict
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps({"verdict": verdict}))],
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1))

    monkeypatch.setattr(ai_service._client.messages, "stream", stream)
    monkeypatch.setattr(ai_service._client.messages, "create", create)
    monkeypatch.setattr(ai_service, "_judge_answer", _REAL_JUDGE)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="12", grade_stage=GradeStage.independent, subjects=[subject])
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=subject, child_message=said,
        history=history or [ChatMessage(role="assistant", content=asked)])]
    shown = "".join(c.get("content", "") for c in chunks)
    return shown, [c["tool"] for c in chunks if c["type"] == "tool"], sent["messages"][-1]["content"], judged


@pytest.mark.asyncio
async def test_a_wrong_answer_is_never_affirmed_or_celebrated(monkeypatch):
    shown, tools, note, judged = await _turn(
        monkeypatch, "wrong", text="That’s right—that case set the precedent. Which year was it?", tools=[CARD, HINT])
    assert shown.startswith(discovery_feedback._LINES["en"]["wrong"])
    assert "right—" not in shown and "Which year was it?" in shown
    assert tools == ["offer_socratic_hint"] and "not correct" in note
    assert len(judged) == 1 and "tools" not in judged[0]
    assert judged[0]["medium"] and judged[0]["place"] == local_model_slots.LESSON
    assert not PIN_MEDIUM.get()


@pytest.mark.asyncio
async def test_a_wrong_answer_with_nothing_left_to_say_still_gets_help(monkeypatch):
    shown, tools, _, _ = await _turn(monkeypatch, "wrong", text="Well done!", tools=[CARD])
    assert tools == ["offer_socratic_hint"] and "Well done" not in shown


@pytest.mark.asyncio
async def test_a_right_answer_is_told_so_and_never_hinted_or_doubted(monkeypatch):
    shown, tools, note, _ = await _turn(monkeypatch, "right", "Marbury v. Madison", text="Not quite.", tools=[HINT])
    assert shown.startswith(discovery_feedback._LINES["en"]["judged_right"])
    assert "Not quite" not in shown and "How do you know?" in shown
    assert tools == [] and "it is correct" in note


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict, words, celebrated", [
    ("partial", "only partly right", False), ("unsure", "nobody could tell", False),
    ("open", "no single right answer", True)])
async def test_other_verdicts_say_neither(monkeypatch, verdict, words, celebrated):
    shown, tools, note, _ = await _turn(monkeypatch, verdict, text="Tell me more.", tools=[CARD])
    assert words in note and "Tell me more." in shown
    lines = discovery_feedback._LINES["en"]
    assert not shown.startswith(lines["judged_right"] + lines["wrong"])
    assert ("celebrate_discovery" in tools) is celebrated


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [RuntimeError("down"), "perhaps", "not_an_answer"])
async def test_without_a_verdict_the_model_is_told_to_work_it_out(monkeypatch, verdict):
    shown, _, note, _ = await _turn(monkeypatch, verdict, text="Tell me more.")
    assert shown == "Tell me more." and "judge it first" in note


@pytest.mark.asyncio
@pytest.mark.parametrize("said, asked", [
    ("[START]", ASKED), ("ok", ASKED), ("hello", ASKED), ("can I have a hint", ASKED), ("um", ASKED),
    ("The king", "Let us read on.")])
async def test_only_an_answer_to_a_question_is_judged(monkeypatch, said, asked):
    assert (await _turn(monkeypatch, "wrong", said, asked=asked, text="Go on."))[3] == []


@pytest.mark.asyncio
async def test_code_settles_a_bare_sum_and_nothing_wider_on_its_own(monkeypatch):
    maths = {"subject": Subject.mathematics}
    shown, _, _, judged = await _turn(monkeypatch, "wrong", "12", asked="What is 3 x 4?", text="How?", **maths)
    assert judged == [] and shown.startswith("Yes, 12 is right.")
    shown, _, _, judged = await _turn(monkeypatch, "wrong", "8", asked="What is -3 + 5?", text="Try again.", **maths)
    assert len(judged) == 1 and "8 is right" not in shown


def test_the_judge_sees_the_end_of_the_lesson_and_only_known_verdicts_count():
    said = answer_judge.transcript([ChatMessage(role="assistant", content=ASKED)], "x" * 900)
    assert said.startswith("Tutor: Which") and said.count("x") == 600
    assert answer_judge.parse('Here: {"verdict": "right"}') == "right"
    assert [answer_judge.parse(t) for t in ("", "right", '{"verdict": "RIGHTISH"}', '{"verdict": ["right"]}')] == [None] * 4


@pytest.mark.parametrize("correct, text, kept", [
    (False, "Yes! That is it. Why?", "That is it. Why?"),
    (False, "You're right that it ended. Who signed it?", "Who signed it?"),
    (False, "Good start. Who signed it?", "Good start. Who signed it?"),
    (False, "Right idea to look at dates. Which came first?", "Right idea to look at dates. Which came first?"),
    (False, "Exactly", ""), (True, "That's not right. Look again.", "Look again."),
    (True, "Correct! That treaty changed Europe.", "That treaty changed Europe."),
    (True, "Yes, and there is more to find in it.", "Yes, and there is more to find in it.")])
def test_an_opening_that_contradicts_the_verdict_is_dropped(correct, text, kept):
    guard = discovery_feedback.OpeningGuard(discovery_feedback.Verdict(correct, "", False))
    assert ("".join(guard.feed(ch) for ch in text) + guard.finish()).strip() == kept
