"""Bede opens a lesson without claiming to remember one it was never told about.

The public demo keeps nothing between visits, and a family's first lesson in a
subject has nothing behind it, so "Now, where were we?" would be untrue there.
"""
from datetime import date

import pytest

from models.schemas import SessionConfig, Subject, grade_to_stage
from services import ai_service


def _config_for(grade):
    return SessionConfig(student_name="Sam", grade=grade, grade_stage=grade_to_stage(grade))


@pytest.mark.parametrize("grade", ["K", "4", "8", "11"])
def test_the_opening_rule_forbids_a_memory_bede_was_not_given(grade):
    rules = ai_service._build_static_prompt(_config_for(grade))
    rule = rules[rules.index('9. When the child\'s message is exactly "[START]"'):rules.index("\n10. ")]
    assert "never speak as if there was one" in rule
    assert '"Now, where were we?"' in rule and '"welcome back"' in rule


@pytest.mark.asyncio
async def test_without_a_saved_place_the_lesson_names_none():
    assert ai_service._bookmark_note(None) == ""
    assert "Where this subject left off" not in await ai_service._build_subject_prompt(_config_for("4"), Subject.history)


def test_a_saved_place_is_still_named():
    note = ai_service._bookmark_note({"note": "They had just met Leif Erikson.", "updated_at": date(2026, 12, 1)},
                                     today=date(2026, 12, 2))
    assert "They had just met Leif Erikson." in note and "last time" in note
