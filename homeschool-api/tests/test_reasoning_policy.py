import pytest

from services import reasoning_policy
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
    # A real question after it is answered, not consented to.
    assert choose("yes", "Are you ready? Is nine a prime number?").reason == "answer"


def test_help_and_drawings_are_medium():
    assert choose("I don't get it", TUTOR, needs_help=True).reason == "support"
    assert choose("here", TUTOR, has_drawing=True).reason == "drawing"


def test_precedence_slow_sitting_then_parent_then_the_turn():
    assert choose("hi", TUTOR, parent_medium=True).level == "medium"
    assert choose("12", TUTOR, parent_medium=True, slow_sitting=True).level == "low"


# ── Who may shift it, and how far (owner, 2026-12-14) ─────────────────────────

def test_the_learners_choice_outranks_everything_and_never_passes_medium():
    assert choose("hi", TUTOR, child_choice="deeper").level == "medium"
    assert choose("12", TUTOR, child_choice="deeper", slow_sitting=True).level == "medium"
    assert choose("12", TUTOR, child_choice="quicker", parent_medium=True).level == "low"
    assert choose("12", TUTOR, child_choice="quicker").reason == "child_choice"
    for choice in ("high", "max", "deepest", "", None):
        assert choose("12", TUTOR, child_choice=choice).level in ("low", "medium")
    assert choose("12", TUTOR, child_choice="high").reason == "answer"


def test_the_parents_quicker_choice_is_low_for_every_reply():
    assert choose("12, because 4 and 4 and 4", TUTOR, parent_quicker=True).level == "low"
    assert choose("here", TUTOR, has_drawing=True, parent_quicker=True).reason == "parent_quicker"


def test_no_path_reaches_a_level_above_medium():
    from services import reasoning_policy
    import itertools
    for child, pq, pm, slow, draw, help_ in itertools.product(
            (None, "quicker", "deeper", "high"), (False, True), (False, True), (False, True),
            (False, True), (False, True)):
        level = reasoning_policy.choose("12", TUTOR, child_choice=child, parent_quicker=pq,
                                        parent_medium=pm, slow_sitting=slow, has_drawing=draw,
                                        needs_help=help_).level
        assert level in (reasoning_policy.LOW, reasoning_policy.MEDIUM)



@pytest.mark.parametrize("said,expected", [
    ("um", True), ("hmm...", True), ("uh m", True), ("?", True),
    ("", False), ("[CONTINUE]", False), ("7", False), ("no", False), ("He flew", False),
    ("G", False), ("m", False), ("b)", False), ("B?", False), ("um, B", False), ("'a'", False), ("<", False),
])
def test_what_counts_as_no_answer(said, expected):
    assert reasoning_policy.is_not_an_answer(said) is expected


@pytest.mark.parametrize("said,expected", [
    ("G", True), ("m", True), ("b)", True), ("um, B", True), ("'a'", True), ("<", True), ("I", True),
    ("um", False), ("?", False), ("7", False), ("no", False), ("la a", False), ("[START]", False),
])
def test_what_is_a_single_letter(said, expected):
    assert reasoning_policy.is_single_letter(said) is expected


def test_a_filler_sound_is_reasoned_about_lightly():
    assert reasoning_policy.choose("um", "What happened next?").reason == "no_answer"
    assert reasoning_policy.choose("G", "What happened next?").reason == "answer"
