"""The answer-to-feedback path, through the real lesson stream."""
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from services import discovery_feedback

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service

pytestmark = pytest.mark.asyncio

ASKED = "What is 3 x 4?"
HINT = ("offer_socratic_hint", '{"hint_question": "What if there were no baskets?"}')


@pytest.fixture(autouse=True)
def _judge(monkeypatch, _no_answer_judge):
    """The model's verdict agrees where code finds the answer right."""
    check = ai_service.answer_check.check  # the real one, whatever a test puts in its place

    async def judge(history, said, name):
        found = check(history[-1].content, said)
        return "right" if found is not None and found.correct else None

    monkeypatch.setattr(ai_service, "_judge_answer", judge)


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


async def test_an_explained_answer_is_left_to_the_model(monkeypatch):
    chunks, shown, tools, sent = await _turn(monkeypatch, "It's 12! I added 4 and 4 and 4.", tools=[HINT])
    assert not any(c.get("verified") for c in chunks) and "is right" not in shown
    assert tools == ["offer_socratic_hint"]
    assert "work out the right answer yourself" in sent["messages"][-1]["content"]


async def test_a_right_answer_with_no_reason_is_asked_on(monkeypatch):
    _, shown, tools, _ = await _turn(monkeypatch, "12", tools=[HINT])
    assert "is right" not in shown and shown.startswith(discovery_feedback._LINES["en"]["thinking"])
    assert any(q in shown for q in discovery_feedback._LINES["en"]["sum_next"])
    assert tools == []


async def test_a_wrong_answer_keeps_its_hint_and_cannot_be_celebrated(monkeypatch):
    card = ("celebrate_discovery", '{"specific_insight": "you counted", "encouragement": "Yes!"}')
    chunks, shown, tools, sent = await _turn(monkeypatch, "16", tools=[card, HINT], asked="What is 3 x 4?")
    assert tools == ["offer_socratic_hint"] and "is right" not in shown
    assert chunks[0]["verified"] and chunks[0]["content"].strip() in discovery_feedback._LINES["en"]["thinking"]
    assert "does not hold up" in sent["messages"][-1]["content"]


@pytest.mark.parametrize("asked, said", [
    ("How many tens are in 3 x 10?", "3"),
    ("Round to the nearest ten. What is 47 + 36?", "80"),
    ("What is 3 x 10?", "3 tens"),
])
async def test_beyond_a_bare_sum_the_model_is_not_told_the_answer_is_wrong(monkeypatch, asked, said):
    _, _, _, sent = await _turn(monkeypatch, said, asked=asked, text="Tell me more.")
    note = sent["messages"][-1]["content"]
    assert "work out the right answer yourself" in note and "does not hold up" not in note


async def test_an_instruction_in_an_earlier_message_of_bedes_turn_counts(monkeypatch):
    sent = {}
    history = [ChatMessage(role="assistant", content="Round to the nearest ten."),
               ChatMessage(role="assistant", content="What is 47 + 36?")]
    assert ai_service._tutor_turn(history) == "Round to the nearest ten.\nWhat is 47 + 36?"
    real = ai_service.answer_check.check
    monkeypatch.setattr(ai_service.answer_check, "check",
                        lambda *a, **k: sent.setdefault("verdict", real(*a, **k)))

    @asynccontextmanager
    async def fake(**kwargs):
        class Stream:
            async def __aiter__(self):
                for event in _events("Yes."):
                    yield event

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    monkeypatch.setattr(ai_service._client.messages, "stream", fake)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery,
                           subjects=[Subject.mathematics])
    async for _ in ai_service.stream_tutor_response(
            config=config, subject=Subject.mathematics, history=history, child_message="80"):
        pass
    assert "verdict" in sent and sent["verdict"] is None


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
    assert "work out the right answer yourself" in sent["messages"][-1]["content"]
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


@pytest.mark.parametrize("said", ["G", "g."])
async def test_a_single_letter_is_never_celebrated_and_the_model_judges_it(monkeypatch, said):
    shown, tools, sent = await _living_books_turn(monkeypatch, said)
    assert "celebrate_discovery" not in tools and "Toothless surprises" not in shown
    assert discovery_feedback.SINGLE_LETTER in sent["messages"][-1]["content"]
    assert discovery_feedback.line("support", "en") in shown


@pytest.mark.parametrize("said", ["um", "Hmm...", "?", "uh m"])
async def test_a_stray_sound_is_never_celebrated(monkeypatch, said):
    shown, tools, sent = await _living_books_turn(monkeypatch, said)
    assert "celebrate_discovery" not in tools
    assert "Toothless surprises" not in shown and "great spot" not in shown
    assert discovery_feedback.NO_ANSWER_NOTE in sent["messages"][-1]["content"]
    # The child still gets something to answer.
    assert discovery_feedback.line("support", "en") in shown


@pytest.mark.parametrize("said", ["He flew", "no", "Toothless"])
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


async def test_a_bare_number_is_never_given_a_method_by_a_card(monkeypatch):
    history = [ChatMessage(role="assistant", content="✨ Lovely."), ChatMessage(role="user", content="12"),
               ChatMessage(role="assistant", content=ASKED)]
    card = ("celebrate_discovery", '{"specific_insight": "you added equal groups"}')
    shown, tools, _ = await _turn_after(monkeypatch, history, "12",
                                        tools=[card], subject=Subject.mathematics)
    # Only a number was said, so no card may claim how it was reached.
    assert tools == [] and "added equal groups" not in shown
    assert any(q in shown for q in discovery_feedback._LINES["en"]["sum_next"])


# The 1.0 journey: grade 3, "3 x 4", then "5 x 6".
GROUPS = "What is 3 x 4?"
BOASTFUL = ("celebrate_discovery", '{"specific_insight": "You made equal groups.", "encouragement": "Yes!"}')


def _still_has_a_next_step(shown):
    return discovery_feedback.line("support", "en") in shown


@pytest.mark.parametrize("tools", [
    [BOASTFUL],                                                   # its only card is refused
    [("offer_socratic_hint", "[]")],                              # unusable arguments, no hint text
])
async def test_a_misconception_is_never_left_with_an_empty_reply(monkeypatch, tools):
    _, shown, cards, _ = await _turn(monkeypatch, "7", tools=tools, asked=GROUPS)
    assert "celebrate_discovery" not in cards and "is right" not in shown
    assert _still_has_a_next_step(shown)


@pytest.mark.parametrize("content", [
    [],                                                      # nothing at all
    [SimpleNamespace(type="tool_use", id="t", name="record_skill_evidence", input={})],  # silent work only
])
async def test_a_wrong_answer_with_a_wordless_model_turn_still_gets_a_reply(monkeypatch, content):
    @asynccontextmanager
    async def fake(**kwargs):
        class Stream:
            async def __aiter__(self):
                for event in ():
                    yield event

            async def get_final_message(self):
                return SimpleNamespace(content=content, stop_reason="end_turn", usage=None)

        yield Stream()

    monkeypatch.setattr(ai_service._client.messages, "stream", fake)
    config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery,
                           subjects=[Subject.mathematics])
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=Subject.mathematics, history=[ChatMessage(role="assistant", content=GROUPS)],
        child_message="7")]
    # Something to try again from, never "I can't help with that one".
    assert chunks[0]["content"].strip() in discovery_feedback._LINES["en"]["thinking"]
    assert "".join(c.get("content", "") for c in chunks[1:]) == discovery_feedback.line("support", "en")


async def test_a_partial_count_is_not_called_wrong_as_its_first_number(monkeypatch):
    chunks, shown, _, sent = await _turn(monkeypatch, "4, 8", tools=[HINT], asked=GROUPS)
    note = sent["messages"][-1]["content"]
    assert "does not hold up" not in note and "work out the right answer yourself" in note
    assert not any(c.get("verified") for c in chunks)


async def test_a_stated_sum_is_left_to_the_model(monkeypatch):
    chunks, shown, tools, _ = await _turn(monkeypatch, "3 x 4 is 12", asked=GROUPS)
    assert tools == [] and not any(c.get("verified") for c in chunks)


async def test_assisted_work_after_a_hint_question_is_left_to_the_model(monkeypatch):
    # The hint asks a smaller question, so the first problem's answer is not assumed.
    chunks, shown, _, sent = await _turn(monkeypatch, "12", text="Nicely worked. What is 5 x 6?",
                                         asked="Can you count the dots in your three circles?")
    assert not any(c.get("verified") for c in chunks)
    assert "work out the right answer yourself" in sent["messages"][-1]["content"]


async def test_the_next_problem_after_the_apps_own_praise_is_still_checked(monkeypatch):
    asked = "Yes, 12 is right. Now, what is 5 x 6?"
    chunks, shown, tools, _ = await _turn(monkeypatch, "30", tools=[HINT], asked=asked)
    assert chunks[0]["verified"] and "is right" not in shown and tools == []
    _, shown, tools, _ = await _turn(monkeypatch, "11", tools=[BOASTFUL], asked=asked)
    assert "celebrate_discovery" not in tools and _still_has_a_next_step(shown)


@pytest.mark.parametrize("said", ["[CONTINUE]", "I don't get it", "help me"])
async def test_silence_or_asking_for_help_is_never_celebrated(monkeypatch, said):
    _, shown, tools, _ = await _turn(monkeypatch, said, tools=[BOASTFUL], asked=GROUPS)
    assert "celebrate_discovery" not in tools and "equal groups" not in shown
    assert _still_has_a_next_step(shown)


async def test_a_story_told_back_that_mentions_help_keeps_its_celebration(monkeypatch):
    said = "Toothless flew back down to help Hiccup when the others ran away from him"
    _, tools, _ = await _living_books_turn(monkeypatch, said)
    assert tools == ["celebrate_discovery"]


@pytest.mark.parametrize("said", ["to help his friend", "they help each other"])
async def test_an_answer_about_helping_keeps_its_celebration(monkeypatch, said):
    _, tools, _ = await _living_books_turn(monkeypatch, said)
    assert tools == ["celebrate_discovery"]

# A child message that is not a number answer does not end Bede's turn: the
# instruction given before it still changes what the sum asks.
@pytest.mark.parametrize("said", [
    "what?", "huh?", "what do you mean?", "can you say that again?", "ok", "wait",
    "no entendí", "¿qué?", "what is a ten?", "I don't get the ten part",
    "help, what's the nearest ten?",
])
async def test_a_reply_that_is_no_answer_keeps_the_earlier_instruction(monkeypatch, said):
    history = [ChatMessage(role="assistant", content="Round to the nearest ten. What is 14 + 9?"),
               ChatMessage(role="user", content=said),
               ChatMessage(role="assistant", content="What is 14 + 9?")]
    turn = ai_service._tutor_turn(history)
    assert turn.startswith("Round to the nearest ten.")
    assert ai_service.answer_check.check(turn, "20") is None


@pytest.mark.parametrize("said", ["23", "um, it's 23.", "veintitrés no, 23", "twelve"])
def test_only_a_bare_number_ends_bedes_turn(said):
    history = [ChatMessage(role="assistant", content="Round to the nearest ten."),
               ChatMessage(role="user", content=said),
               ChatMessage(role="assistant", content="What is 14 + 9?")]
    ends = said != "veintitrés no, 23"
    assert (ai_service._tutor_turn(history) == "What is 14 + 9?") is ends
