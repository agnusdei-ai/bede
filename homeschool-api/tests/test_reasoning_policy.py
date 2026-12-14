import pytest

from services.reasoning_policy import choose

TUTOR = "There are 3 baskets with 4 apples each. How many apples are there?"


@pytest.mark.parametrize("said, reason", [
    ("[START]", "opener"), ("[CONTINUE]", "opener"), ("Hi Bede!", "greeting"), ("Buenos días", "greeting"),
    ("next please", "navigation"), ("I'm done, bye", "navigation"), ("ok thanks", "acknowledgment"),
    ("gracias", "acknowledgment"),
])
def test_openers_greetings_and_plain_acknowledgments_stay_low(said, reason):
    choice = choose(said, TUTOR)
    assert (choice.level, choice.reason) == ("low", reason)


@pytest.mark.parametrize("said", [
    "12, because 4 and 4 and 4 is 12", "7", "I think the Romans built roads to move soldiers",
    "ok so the answer is 12", "Why does that work?", "yes",
])
def test_substantive_turns_start_at_medium(said):
    assert choose(said, TUTOR).level == "medium"


def test_yes_to_are_you_ready_is_only_consent():
    assert choose("yes", "Shall we begin?").level == "low"


def test_help_and_drawings_are_medium():
    assert choose("I don't get it", TUTOR, needs_help=True).reason == "support"
    assert choose("here", TUTOR, has_drawing=True).reason == "drawing"


def test_precedence_slow_sitting_then_parent_then_the_turn():
    assert choose("hi", TUTOR, parent_medium=True).level == "medium"
    assert choose("12", TUTOR, parent_medium=True, slow_sitting=True).level == "low"
