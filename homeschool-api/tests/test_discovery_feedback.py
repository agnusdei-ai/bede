"""The answer-to-feedback path, through the real lesson stream."""
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from services import discovery_feedback

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service

pytestmark = pytest.mark.asyncio

ASKED = "There are 3 baskets with 4 apples each. How many apples are there?"
HINT = ("offer_socratic_hint", '{"hint_question": "What if there were no baskets?"}')


def _events(text="", tools=()):
    events = []
    if text:
        events.append(SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(type="text_delta", text=text)))
    for i, (name, args) in enumerate(tools):
        block = SimpleNamespace(type="tool_use", id=f"call_{i}", name=name)
        events += [
            SimpleNamespace(type="content_block_start", content_block=block),
            SimpleNamespace(type="content_block_delta",
                            delta=SimpleNamespace(type="input_json_delta", partial_json=args)),
            SimpleNamespace(type="content_block_stop"),
        ]
    return events


async def _turn(monkeypatch, said, *, text="", tools=(), asked=ASKED):
    sent = {}

    @asynccontextmanager
    async def fake(**kwargs):
        sent.update(kwargs)

        class Stream:
            async def __aiter__(self):
                for event in _events(text, tools):
                    yield event

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    monkeypatch.setattr(ai_service._client.messages, "stream", fake)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery,
                           subjects=[Subject.mathematics])
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=Subject.mathematics, history=[ChatMessage(role="assistant", content=asked)],
        child_message=said)]
    shown = " ".join(c.get("content", "") for c in chunks)
    return chunks, shown, [c["tool"] for c in chunks if c["type"] == "tool"], sent


async def test_a_right_explained_answer_is_acknowledged_and_celebrated_never_hinted(monkeypatch):
    chunks, shown, tools, sent = await _turn(monkeypatch, "It's 12! I added 4 and 4 and 4.", tools=[HINT])
    assert chunks[0]["content"].startswith("Yes, 12 is right.") and chunks[0]["verified"]
    assert tools == ["celebrate_discovery"]
    assert "no baskets" not in shown
    assert "12 is correct" in sent["messages"][-1]["content"]


async def test_the_models_own_celebration_is_not_doubled(monkeypatch):
    card = ("celebrate_discovery", '{"specific_insight": "you added equal groups", "encouragement": "Well done!"}')
    _, _, tools, _ = await _turn(monkeypatch, "12, because 4 and 4 and 4 is 12", tools=[card])
    assert tools == ["celebrate_discovery"]


async def test_a_right_answer_with_no_reason_is_acknowledged_then_asked_why(monkeypatch):
    _, shown, tools, _ = await _turn(monkeypatch, "12", tools=[HINT])
    assert shown.startswith("Yes, 12 is right.") and "How did you work it out?" in shown
    assert tools == []


async def test_a_wrong_answer_keeps_its_hint_and_cannot_be_celebrated(monkeypatch):
    card = ("celebrate_discovery", '{"specific_insight": "you counted", "encouragement": "Yes!"}')
    chunks, shown, tools, _ = await _turn(monkeypatch, "16", tools=[card, HINT])
    assert tools == ["offer_socratic_hint"] and "is right" not in shown
    assert not any(c.get("verified") for c in chunks)


@pytest.mark.parametrize("args", [
    "{}", '{"hint_question": null}', '{"hint_question": "None"}', '{"hint_question": "Why?",""}', "[]",
])
async def test_an_unusable_hint_call_never_fails_the_turn_or_shows_none(monkeypatch, args):
    _, shown, tools, _ = await _turn(monkeypatch, "I don't get it", tools=[("offer_socratic_hint", args)])
    assert tools == ["offer_socratic_hint"] and "None" not in shown
    assert discovery_feedback.line("support", "en") in shown


async def test_an_answer_code_cannot_check_is_left_to_the_model(monkeypatch):
    _, shown, tools, sent = await _turn(monkeypatch, "because the groups are the same", tools=[HINT],
                                        asked="Why does it work both ways?")
    assert tools == ["offer_socratic_hint"]
    assert "judge it first" in sent["messages"][-1]["content"]
    assert "is right" not in shown


async def test_an_opener_carries_no_note(monkeypatch):
    _, _, _, sent = await _turn(monkeypatch, "[CONTINUE]", text="Take your time.")
    assert sent["messages"][-1]["content"] == "[CONTINUE]"


# Owner report 2026-12-24: in a Living Books lesson the child's message was
# only "G", and Bede showed a celebration card saying they had remembered a
# moment from the story. Nothing had been said, so the praise was invented.
INVENTED = ("celebrate_discovery",
            '{"specific_insight": "You remembered a moment where Toothless surprises everyone.",'
            ' "encouragement": "That is a great spot to notice!"}')


async def _living_books_turn(monkeypatch, said, tools=(INVENTED,)):
    sent = {}

    @asynccontextmanager
    async def fake(**kwargs):
        sent.update(kwargs)

        class Stream:
            async def __aiter__(self):
                for event in _events("", tools):
                    yield event

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    monkeypatch.setattr(ai_service._client.messages, "stream", fake)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery,
                           subjects=[Subject.living_books])
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=Subject.living_books,
        history=[ChatMessage(role="assistant", content="Can you remember a part where Toothless does something clever?")],
        child_message=said)]
    shown = " ".join(c.get("content", "") for c in chunks)
    return shown, [c["tool"] for c in chunks if c["type"] == "tool"], sent


@pytest.mark.parametrize("said", ["G", "g.", "um", "Hmm...", "?", "uh m"])
async def test_a_stray_letter_or_sound_is_never_celebrated(monkeypatch, said):
    shown, tools, sent = await _living_books_turn(monkeypatch, said)
    assert "celebrate_discovery" not in tools
    assert "Toothless surprises" not in shown and "great spot" not in shown
    assert discovery_feedback.NO_ANSWER_NOTE in sent["messages"][-1]["content"]
    # The child still gets something to answer.
    assert discovery_feedback.line("support", "en") in shown


@pytest.mark.parametrize("said", ["He flew", "no", "7", "Toothless"])
async def test_a_real_short_answer_can_still_be_celebrated(monkeypatch, said):
    shown, tools, sent = await _living_books_turn(monkeypatch, said)
    assert tools == ["celebrate_discovery"]
    assert discovery_feedback.NO_ANSWER_NOTE not in sent["messages"][-1]["content"]


# Owner report 2026-12-24, same lesson: every reply was a celebration card,
# "I like the character named Toothless" included.
CARD_WITH_QUESTION = ("celebrate_discovery",
                      '{"specific_insight": "You picked out Toothless.", "encouragement": "Wonderful!",'
                      ' "next_question": "What makes Toothless different from the other dragons?"}')


async def _turn_after(monkeypatch, history, said, tools=(CARD_WITH_QUESTION,), subject=Subject.living_books):
    sent = {}

    @asynccontextmanager
    async def fake(**kwargs):
        sent.update(kwargs)

        class Stream:
            async def __aiter__(self):
                for event in _events("", tools):
                    yield event

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    monkeypatch.setattr(ai_service._client.messages, "stream", fake)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery,
                           subjects=[subject])
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=subject, history=history, child_message=said)]
    shown = " ".join(c.get("content", "") for c in chunks)
    return shown, [c["tool"] for c in chunks if c["type"] == "tool"], sent


async def test_the_note_keeps_celebration_for_real_discoveries(monkeypatch):
    _, _, sent = await _living_books_turn(monkeypatch, "He flew")
    assert discovery_feedback.CELEBRATE_RARELY in sent["messages"][-1]["content"]


async def test_a_celebration_right_after_another_is_held_back_and_its_question_kept(monkeypatch):
    history = [
        ChatMessage(role="assistant", content="What did you like about the story?"),
        ChatMessage(role="user", content="The dragons"),
        ChatMessage(role="assistant", content="✨ That's a great choice! Which character did you like best?"),
    ]
    shown, tools, sent = await _turn_after(monkeypatch, history, "I like the character named Toothless.")
    assert "celebrate_discovery" not in tools
    assert "You picked out Toothless" not in shown and "Wonderful" not in shown
    assert "What makes Toothless different from the other dragons?" in shown
    assert discovery_feedback.CELEBRATED_RECENTLY in sent["messages"][-1]["content"]
    assert discovery_feedback.line("support", "en") not in shown


async def test_a_turn_is_everything_bede_said_not_one_message(monkeypatch):
    # The app keeps a card and the words after it as separate messages. The
    # hold lasts two of Bede's turns however many messages each one took.
    history = [
        ChatMessage(role="assistant", content="✨ Lovely."),
        ChatMessage(role="assistant", content="You heard the dragon's fear."),
        ChatMessage(role="assistant", content="What happened next?"),
        ChatMessage(role="user", content="He flew away"),
        ChatMessage(role="assistant", content="Let's look closer."),
        ChatMessage(role="assistant", content="Where did he go?"),
    ]
    _, tools, _ = await _turn_after(monkeypatch, history, "To the cave in the hills")
    assert "celebrate_discovery" not in tools
    history += [ChatMessage(role="user", content="To the cave"),
                ChatMessage(role="assistant", content="Why there, do you think?")]
    _, tools, _ = await _turn_after(monkeypatch, history, "Because it was safe there")
    assert tools == ["celebrate_discovery"]


async def test_a_celebration_after_a_quiet_stretch_is_shown(monkeypatch):
    history = [
        ChatMessage(role="assistant", content="✨ Lovely. What happened next?"),
        ChatMessage(role="user", content="He flew away"),
        ChatMessage(role="assistant", content="Where did he go?"),
        ChatMessage(role="user", content="To the cave"),
        ChatMessage(role="assistant", content="Why there, do you think?"),
    ]
    shown, tools, sent = await _turn_after(monkeypatch, history, "Because he was hurt and the cave was safe")
    assert tools == ["celebrate_discovery"]
    assert discovery_feedback.CELEBRATED_RECENTLY not in sent["messages"][-1]["content"]


async def test_a_checked_math_celebration_is_never_held_back(monkeypatch):
    # The app checked this answer itself, so its celebration stands even
    # straight after another one.
    history = [ChatMessage(role="assistant", content="✨ Yes! " + ASKED)]
    card = ("celebrate_discovery", '{"specific_insight": "you added equal groups"}')
    shown, tools, _ = await _turn_after(monkeypatch, history, "It's 12! I added 4 and 4 and 4.",
                                        tools=[card], subject=Subject.mathematics)
    assert tools == ["celebrate_discovery"]
    assert "You added equal groups." in shown
