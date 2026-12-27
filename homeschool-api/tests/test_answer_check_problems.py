"""Whole problems code can judge, and sums a child states wrongly."""
import pytest

from services.answer_check import check, false_sum

AREA = "A garden is 6 feet long and 4 feet wide. How many square feet is it?"
DIVIDE = "What is 84 divided by 4, and how did you get it?"
ROUND = "Round 3,468 to the nearest hundred. How did you decide?"
PIE = "Which is more, 1/3 or 1/4 of the same pie, and why?"


@pytest.mark.parametrize("asked, said", [
    (AREA, "20, I added all the sides."),
    (AREA, "It's 10."),
    (DIVIDE, "12."),
    (ROUND, "3,400, I just took off the end."),
    (ROUND, "3400"),
    (PIE, "1/4, because 4 is bigger than 3."),
    ("What is 47 rounded to the nearest ten?", "40"),
    ("Which is smaller, 1/2 or 1/8?", "1/2"),
])
def test_a_wrong_answer_is_called_wrong(asked, said):
    verdict = check(asked, said)
    assert verdict is not None and not verdict.correct and verdict.strict


@pytest.mark.parametrize("asked, said", [
    (AREA, "24, because there are 4 rows of 6."),
    (AREA, "24 square feet"),
    (ROUND, "3,500, because 68 is more than 50."),
    (PIE, "1/3, because cutting into three makes bigger pieces than four."),
    ("What is 45 rounded to the nearest ten?", "50"),
    ("Which is less, 1/3 or 1/4?", "1/4"),
])
def test_a_right_answer_is_never_called_wrong(asked, said):
    verdict = check(asked, said)
    assert verdict is not None and verdict.correct


@pytest.mark.parametrize("asked, said", [
    (DIVIDE, "21. 80 divided by 4 is 20, and 4 divided by 4 is 1."),
    (AREA, "20, no wait, 24"),
    (AREA, "20 plus 4 more"),
    (AREA, "I don't know."),
    (AREA, "is it 20?"),
    (AREA, "2 dozen"),
    (ROUND, "35 hundred"),
    (ROUND, "3400 or 3500"),
    (PIE, "1/4 is smaller so 1/3"),
    ("Answer in square inches. " + AREA, "3456"),
    ("A garden is 6 feet long and 4 feet wide. How many feet of fence go around it?", "20"),
    ("A garden is 2 yards long and 4 feet wide. How many square feet is it?", "8"),
])
def test_doubt_is_still_left_to_the_model(asked, said):
    assert check(asked, said) is None


@pytest.mark.parametrize("said, right", [
    ("Since 7 times 8 is 54, what is 7 times 9?", "56"),
    ("3 + 4 = 8", "7"),
    ("I know 84 divided by 4 is 12", "21"),
])
def test_a_sum_stated_wrongly_is_caught(said, right):
    assert false_sum(said)[2] == right


@pytest.mark.parametrize("said", [
    "7 times 8 is 56", "3 x 4 + 2 is 14", "2 + 3 x 4 is 14", "13 divided by 4 is 3",
    "3 + 4 is 4 + 3", "what is 7 times 9?", "7 x 8 is not 54", "12 - 4 is 8", "5 x 100 is 5 hundred",
])
def test_a_sum_that_is_right_or_unclear_is_left_alone(said):
    assert false_sum(said) is None
