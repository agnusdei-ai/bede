"""Code gives a verdict only when it is sure; otherwise the model judges."""
import pytest

from services.answer_check import check

BASKETS = "If you have 3 baskets with 4 apples each, how many apples do you have in all?"


@pytest.mark.parametrize("asked, said, number, explained", [
    (BASKETS, "12 apples, because each basket has 4 and there are 3 of them.", "12", True),
    (BASKETS, "It's 12! I added 4 and 4 and 4.", "12", True),
    (BASKETS, "I figured it out! It is 12, because 3 groups of 4 is 12.", "12", True),
    (BASKETS, "twelve", "12", False),
    ("If one basket holds 4 apples, how many apples are in 3 baskets?", "12", "12", False),
    ("If each box holds 6 eggs, how many eggs are there in 2 boxes?", "12", "12", False),
    ("What is half of 10?", "5, because if you split 10 into two fair piles each one has 5.", "5", True),
    ("Now, what is 3 × 4?", "3 times 4 is 12", "12", False),
    ("What is 3 groups of 4?", "I think it's 12", "12", False),
    ("¿Cuánto es 7 + 5?", "12, porque conté", "12", True),
])
def test_right_answers(asked, said, number, explained):
    verdict = check(asked, said)
    assert verdict is not None and verdict.correct
    assert (verdict.said, verdict.explained) == (number, explained)


@pytest.mark.parametrize("said", [
    "It is 7, because 3 and 4 is 7.", "I think it is 16. I counted the baskets wrong maybe.", "7",
])
def test_wrong_answers(said):
    assert check("What is 3 groups of 4?", said.split(",")[0].split(". ")[0]).correct is False
    assert check(BASKETS, said) is None  # a word problem is never called wrong


@pytest.mark.parametrize("asked, said", [
    (BASKETS, "I don't know how to start."),
    (BASKETS, "is it 12?"),
    (BASKETS, "3 groups of 4"),
    (BASKETS, "it is 12... no, it is 16"),
    ("There are 3 baskets with 4 apples each. How many baskets are there?", "3"),
    ("There are 3 baskets with 4 apples each. You eat 2. How many apples are left?", "10"),
    ("If one basket holds 4 apples, how many baskets hold 12 apples?", "3"),
    ("If one basket holds 4 apples, how many apples are in 3 boxes?", "12"),
    ("If one basket holds 4 apples and you have 2 pears, how many apples are in 3 baskets?", "12"),
    ("Why is 3 × 4 the same as 4 × 3?", "12"),
    ("What is 3 × 4 minus 2?", "10"),
    ("Tell me about your apples.", "12"),
    ("What did the Romans build?", "12"),
])
def test_anything_in_doubt_is_left_to_the_model(asked, said):
    assert check(asked, said) is None


@pytest.mark.parametrize("question, said, correct", [
    ("What is 600 + 600?", "1,200", True),
    ("What is 7 divided by 2?", "3.5", True),
    ("What is 3 + 4?", "7.5", False),
    ("What is 3 + 4?", "7.0", True),
])
def test_commas_and_decimals_are_one_number(question, said, correct):
    assert check(question, said).correct is correct


@pytest.mark.parametrize("question, said", [
    ("What is 100 + 100?", "two hundred"),
    ("What is 600 + 600?", "it's 1 thousand 200"),
    ("What is 3 + 4?", "it's 7 and a half"),
    ("What is 1 + 0?", "it's 1/2"),
    ("What is 2 + 1?", "it is 3 quarters"),
    ("What is 10 + 11?", "it's twenty one"),
])
def test_no_verdict_on_part_of_a_number(question, said):
    assert check(question, said) is None


@pytest.mark.parametrize("said", [
    "4, 8, 12", "4, 8", "four, eight, twelve", "4... 8... 12", "um, 4, 8", "4. 8. 12", "4, then 8, then 12",
    "4, 8 y 12", "cuatro, ocho y doce", "4, luego 8, luego 12", "4, y luego 8",
])
def test_counting_up_is_not_read_as_its_first_number(said):
    assert check("What is 3 groups of 4?", said) is None


@pytest.mark.parametrize("asked,said", [
    ("What is 3 groups of 4?", "3 groups of 4 is 12"),
    ("What is 4 + 4?", "4 + 4 is 8"),
])
def test_repeating_the_question_is_not_an_explanation(asked, said):
    verdict = check(asked, said)
    assert verdict.correct and not verdict.explained


@pytest.mark.parametrize("said", ["12, because 3 groups of 4", "4 + 4 + 4 is 12", "12. I counted them"])
def test_a_real_reason_still_counts(said):
    assert check("What is 3 groups of 4?", said).explained


@pytest.mark.parametrize("asked,answer", [
    ("Yes, 12 is right. Now, what is 5 groups of 6?", "30"),
    ("Sí, 12 es correcto. ¿Cuánto es 5 grupos de 6?", "30"),
])
def test_a_self_contained_question_ignores_earlier_numbers(asked, answer):
    assert check(asked, answer).correct


@pytest.mark.parametrize("asked, answer", [
    ("You had 3 groups of 4. What about this: how many are in 5 groups of 6?", "30"),
    ("You got 8. What is half of 10?", "5"),
])
def test_any_other_earlier_sentence_leaves_the_question_to_the_model(asked, answer):
    assert check(asked, answer) is None


@pytest.mark.parametrize("asked", [
    "You had 10. What is 2 times 3 more than that?",
    "We made 2 rows. What is 5 groups of 6 and 1 more?",
    "You had 10. What is 2 times 5 + 6?",
])
def test_a_question_that_goes_on_past_the_sum_stays_unchecked(asked):
    assert check(asked, "6") is None


@pytest.mark.parametrize("asked,said", [
    ("You have 3 groups of 4 apples. How many groups do you have?", "3"),
    ("Here are 3 groups of 4. How many are in each group?", "4"),
    ("Sam has 5 rows of 6 chairs. How many rows are there?", "5"),
    ("How much is 3 + 4, and then double it?", "14"),
    ("What is 3 groups of 4?", "4, 8, 12"),
    ("What is 3 groups of 4?", "4, 8"),
    ("What is 3 groups of 4?", "I think it's 3 fours, so 12"),
])
def test_no_verdict_that_would_call_a_right_answer_wrong(asked, said):
    # The math record follows a verdict, so a doubtful one must be none at all.
    assert check(asked, said) is None


# A right answer the question's wording makes different from the plain sum, or
# one said in a way the sum alone cannot read. None of these may be called wrong.
@pytest.mark.parametrize("asked, said", [
    ("How many tens are in 12 + 8?", "2"),
    ("How many tens are in 3 x 10?", "3"),
    ("How many fours are in 3 x 4?", "3"),
    ("How many digits are in 25 x 4?", "3"),
    ("What is the remainder for 13 ÷ 4?", "1"),
    ("What is 13 ÷ 4?", "3"),
    ("What is 13 ÷ 4?", "3, remainder 1"),
    ("What is a good estimate for 19 x 21?", "400"),
    ("About how much is 48 + 33?", "80"),
    ("What is 3 x 10?", "3 tens, thirty"),
    ("What is 3 x 10?", "3 tens"),
    ("Round to the nearest ten. What is 47 + 36?", "80"),
    ("Multiply your answer by 10. What is 3 + 4?", "70"),
    ("First add 2 to each number. What is 3 + 4?", "11"),
    ("¿Cuántas decenas hay en 12 + 8?", "2"),
    ("¿Cuántas decenas hay en 3 por 10?", "3"),
    ("¿Cuál es el resto de 13 ÷ 4?", "1"),
    ("¿Cuál es una buena estimación de 19 por 21?", "400"),
    ("¿Cuánto es aproximadamente 48 más 33?", "80"),
    ("Redondea a la decena. ¿Cuánto es 47 más 36?", "80"),
    ("Primero suma 2 a cada número. ¿Cuánto es 3 más 4?", "11"),
    ("¿Cuánto es 3 por 10?", "3 decenas"),
    ("¿Cuánto es 1.000 + 2.000?", "3000"),
])
def test_a_wording_beyond_the_sum_is_never_called_wrong(asked, said):
    assert check(asked, said) is None


@pytest.mark.parametrize("asked", [
    "What is 3 x 4?", "What's 3 times 4?", "How much is 3 × 4?", "What is 3 groups of 4?", "3 x 4 = ?",
    "Great job! Now, what is 3 x 4?", "Yes, 12 is right. What is 3 x 4?",
    "¿Cuánto es 3 por 4?", "¿Cuánto son 3 grupos de 4?", "Muy bien. ¿Cuánto es 3 por 4?",
])
@pytest.mark.parametrize("said", ["11", "It's 11.", "I think it is 11", "es 11"])
def test_a_bare_sum_and_a_bare_number_can_be_called_wrong(asked, said):
    verdict = check(asked, said)
    assert verdict is not None and verdict.strict and not verdict.correct


def test_an_instruction_in_an_earlier_message_of_the_same_turn_counts():
    turn = "Round to the nearest ten.\nWhat is 47 + 36?"
    assert check("What is 47 + 36?", "80", turn=turn) is None
    assert not check("What is 47 + 36?", "83", turn=turn).strict


def test_a_reason_beside_the_number_does_not_overrule_the_model():
    verdict = check("What is 47 + 36?", "83, because 47 and 36 make that")
    assert verdict.correct and not verdict.strict
