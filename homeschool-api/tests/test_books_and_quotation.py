"""Which books Bede discusses and how he quotes them (owner rulings
2026-11-29): stay with the plan's books, pass any other book to the parent
without judgment, and quote short passages, exactly when verified and
plainly marked as from memory otherwise."""
from models.schemas import SessionConfig
from services.ai_service import _build_static_prompt


def _prompt(**kw):
    return _build_static_prompt(SessionConfig(student_name="Ada", grade="6", grade_stage="6-8", **kw))


def test_the_real_static_prompt_carries_the_rule():
    p = _prompt()
    assert "<books_and_quotation>" in p
    assert "stay with the books in this session's plan" in p


def test_an_off_plan_book_goes_to_the_parent_without_judgment():
    p = _prompt()
    assert "good one to talk about with their parent" in p
    assert "do not judge the book" in p
    assert "Do not summarize it, teach its ideas, or" in p


def test_the_familys_own_reading_still_counts_in_book_companion_mode():
    p = _prompt(companion_mode="book_companion")
    assert "any book the child says their family is reading" in p
    assert "<books_and_quotation>" in p


def test_quotes_are_short_and_remembered_wording_is_never_passed_off_as_exact():
    p = _prompt()
    assert "never a page or a chapter" in p
    assert "quote it exactly" in p
    assert "say so plainly" in p
    assert "find the line in their own copy" in p
    assert "Never present remembered wording as the book's exact text." in p
