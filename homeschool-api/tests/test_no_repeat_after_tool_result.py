"""
A turn that calls the model twice must not show the child the same reply twice.

Reported from the public demo (Nature Study): Bede's reply appeared twice in
one bubble. The turn had called show_visual_aid, whose result goes back to
the model (Nature Study has no pictures, so the lookup missed), and in that
second round the model wrote its whole reply again. Both rounds streamed
into the same bubble.

These tests drive the REAL stream_tutor_response loop with the fake stream
from test_agentic_tool_loop.py, so they check the guard where it is invoked,
not only services/repeat_guard.py on its own.
"""
import json as _json

import pytest

from services import ai_service
from services.repeat_guard import RepeatGuard, strip_repeat
from tests.test_agentic_tool_loop import (  # noqa: F401  (audit_calls is a fixture)
    _config,
    _run_turn,
    _text_events,
    _tool_use_events,
    audit_calls,
)

REPLY = (
    "✨ Excellent! You thought of moths, which often have colors and patterns on their "
    "wings that look just like tree bark or leaves. You're really noticing how animals use "
    "their bodies to stay safe! What do you think would happen to a moth if its wings didn't "
    "match the places where it rests?"
)
MISSING_AID = ("show_visual_aid", {"visual_aid_id": "not-a-real-id"})


def _text(chunks) -> str:
    return "".join(c["content"] for c in chunks if c["type"] == "text")


@pytest.mark.asyncio
async def test_a_second_round_that_repeats_the_reply_is_not_shown_again(audit_calls):
    round1 = list(_text_events(REPLY)) + list(_tool_use_events("t0", *MISSING_AID))
    round2 = list(_text_events(REPLY))
    chunks, calls = await _run_turn([(round1, "tool_use"), (round2, "end_turn")])

    assert calls == 2, "the picture miss must still get its second round"
    assert _text(chunks) == REPLY
    assert chunks[-1] == {"type": "done"}


@pytest.mark.asyncio
async def test_a_repeated_recap_is_dropped_but_a_new_question_is_kept(audit_calls):
    new = "Can you think of a bird that hides the same way?"
    round1 = list(_text_events(REPLY)) + list(_tool_use_events("t0", *MISSING_AID))
    round2 = list(_text_events(REPLY + " " + new))
    chunks, _ = await _run_turn([(round1, "tool_use"), (round2, "end_turn")])

    text = _text(chunks)
    assert text.count("Excellent! You thought of moths") == 1
    assert text.endswith(new)


@pytest.mark.asyncio
async def test_a_genuinely_new_second_round_is_kept_whole(audit_calls):
    later = "That picture isn't here, so let's describe a moth on bark together instead."
    round1 = list(_text_events(REPLY)) + list(_tool_use_events("t0", *MISSING_AID))
    round2 = list(_text_events(later))
    chunks, _ = await _run_turn([(round1, "tool_use"), (round2, "end_turn")])

    assert _text(chunks) == REPLY + " " + later


@pytest.mark.asyncio
async def test_held_text_comes_before_a_card_in_the_same_round(audit_calls):
    later = "Let's think about it a different way."
    round1 = list(_text_events(REPLY)) + list(_tool_use_events("t0", *MISSING_AID))
    round2 = list(_text_events(later)) + list(_tool_use_events("t1", "offer_socratic_hint", {"hint_question": "Where do moths rest?"}))
    chunks, _ = await _run_turn([(round1, "tool_use"), (round2, "end_turn")])

    kinds = [c["type"] for c in chunks]
    later_at = next(i for i, c in enumerate(chunks) if c["type"] == "text" and later in c["content"])
    card_at = kinds.index("tool")
    assert later_at < card_at


@pytest.mark.asyncio
async def test_the_first_round_still_streams_as_it_arrives(audit_calls):
    """Only later rounds are held; an ordinary turn streams delta by delta."""
    round1 = list(_text_events("First part. ")) + list(_text_events("Second part."))
    chunks, calls = await _run_turn([(round1, "end_turn")])

    assert calls == 1
    assert [c["content"] for c in chunks if c["type"] == "text"] == ["First part. ", "Second part."]


def test_rule_14_tells_the_model_not_to_repeat_itself():
    prompt = ai_service._build_static_prompt(_config())
    assert "Never repeat or restate anything you already said earlier in this turn" in prompt


def test_a_short_word_alone_is_not_treated_as_a_repeat():
    assert strip_repeat("Great! Now try the next one.", "Great! Well done.") == "Great! Now try the next one."


def test_an_emoji_and_punctuation_do_not_hide_a_repeat():
    assert strip_repeat("✨ " + REPLY.replace("✨ ", ""), REPLY) == ""


def test_release_records_what_it_kept():
    guard = RepeatGuard()
    guard.said(REPLY)
    guard.hold(REPLY)
    assert guard.release() == ""
    guard.hold("A new sentence about moths and bark.")
    assert guard.release() == " A new sentence about moths and bark."
    guard.hold("A new sentence about moths and bark.")
    assert guard.release() == ""
