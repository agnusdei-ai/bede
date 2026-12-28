"""Code decides right or wrong only for a plain sum answered with a plain number."""
import pytest

from services.answer_check import check


@pytest.mark.parametrize("asked", [
    "What is 84 divided by 4?", "What's 84 ÷ 4?", "How much is 84 ÷ 4?", "84 ÷ 4 = ?",
    "What is 84 divided by 4, and how did you get it?", "What is 84 ÷ 4 and how did you work it out?",
    "What is 84 divided by 4? How did you figure that out?", "What is 84 ÷ 4, and how do you know?",
    "Great job! Now, what is 84 ÷ 4?", "Yes, 12 is right. What is 84 ÷ 4?",
    "¿Cuánto es 84 dividido entre 4?", "¿Cuánto es 84 ÷ 4, y cómo lo resolviste?",
    "¿Cuánto es 84 dividido por 4? ¿Cómo llegaste a esa respuesta?", "Muy bien. ¿Cuánto son 84 ÷ 4?",
])
@pytest.mark.parametrize("said, correct", [
    ("21", True), ("19", False), ("It's 19.", False), ("um, 19", False), ("es 19", False), ("¡21!", True),
])
def test_a_plain_sum_and_a_plain_number_are_judged(asked, said, correct):
    verdict = check(asked, said)
    assert verdict is not None and verdict.correct is correct


@pytest.mark.parametrize("asked, said, correct", [
    ("What is 3 + 4?", "seven", True), ("What is 3 x 4?", "eleven", False), ("What is 9 - 4?", "5", True),
    ("What is 600 + 600?", "1,200", True), ("What is 7 divided by 2?", "3.5", True),
    ("What is 3 + 4?", "7.5", False), ("What is 3 + 4?", "7.0", True),
    ("¿Cuánto es once más 2?", "trece", True),
])
def test_numbers_in_words_commas_and_decimals(asked, said, correct):
    assert check(asked, said).correct is correct


@pytest.mark.parametrize("asked, said", [
    # The question is more than one plain sum.
    ("What is -3 + 5?", "2"), ("What is -3 + 5?", "-8"),
    ("What is 3 + 4²?", "19"), ("What is 3 + 4²?", "49"),
    ("How many tens are in 3 x 10?", "3"), ("How many tens are in 3 x 10?", "30"),
    ("Round to the nearest ten. What is 47+36?", "80"), ("Round to the nearest ten.\nWhat is 47+36?", "83"),
    ("Redondea a la decena. ¿Cuánto es 47 más 36?", "80"),
    ("What is 3 groups of 4?", "11"), ("What is half of 10?", "5"), ("What is double 6?", "12"),
    ("There are 3 baskets with 4 apples each. How many apples are there?", "12"),
    ("What is the area of a rectangle 3 by 4?", "12"), ("Which is bigger, 1/3 or 1/4?", "1/3"),
    ("What is 2 + 3 + 4?", "9"), ("What is 3 + 4 x 2?", "11"), ("What is (3 + 4)?", "7"),
    ("What is 3 + 4 minus 2?", "5"), ("What is 3 + 4, and then double it?", "14"),
    ("What is 3 + 4 apples?", "7"), ("What is 3 + 4? Count on your fingers.", "7"),
    ("What is 3 + 4 in base 5?", "12"), ("What is 1.000 + 2.000?", "3000"),
    ("¿Cuánto es 1,500 + 2?", "1502"), ("What is 5 ÷ 0?", "0"), ("What did the Romans build?", "12"),
    # A remainder may be meant.
    ("What is 13 ÷ 4?", "3"),
    # The answer is more than one plain number.
    ("What is 3 x 4?", "3 groups of 4 is 12"), ("What is 3 x 4?", "12, because 4 and 4 and 4"),
    ("What is 3 x 4?", "12 apples"), ("What is 3 x 4?", "is it 12?"), ("What is 3 x 4?", "12?"),
    ("What is 3 x 4?", "4, 8, 12"), ("What is 3 x 4?", "it is 12... no, 16"),
    ("What is 3 + 4?", "it's 7 and a half"), ("What is 1 + 0?", "1/2"), ("What is 10 + 11?", "twenty one"),
    ("What is 3 - 5?", "-2"), ("What is 3 x 4?", "7 x 8 is 54"),
])
def test_everything_else_is_left_to_the_model(asked, said):
    assert check(asked, said) is None


def test_no_question_no_verdict():
    assert check(None, "7") is None and check("", "7") is None
