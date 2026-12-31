"""
The weekly parent report (services/weekly_report.py): records only, the
parent's chosen parts and order, and nothing a child should not have written
about them.
"""
from types import SimpleNamespace

import pytest

import core.database as database
from core import report_settings, student_keys
from core.database import (
    LessonBookmark,
    PracticeSetRecord,
    StudentConfig,
)
from core.encryption import encrypt_json, student_aad
from models.schemas import SessionConfig, Subject
from routers.pod import _config_aad
from services import weekly_report
from services.diagnostic import activity

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("demo_db")]

NAME = "Sample Learner One"


async def _seed(db, **config):
    key = await student_keys.get_or_create(db, NAME)
    plan = SessionConfig(student_name=NAME, grade="3", grade_stage="3-5",
                         subjects=[Subject.mathematics, Subject.history, Subject.art_music], **config)
    db.add(StudentConfig(student_name=NAME, config_enc=encrypt_json(
        plan.model_dump(mode="json"), _config_aad(NAME), key)))
    db.add(LessonBookmark(student_name=NAME, subject="mathematics", bookmark_enc=encrypt_json(
        {"note": "AI-WRITTEN PLACE MARKER"}, student_aad("lesson_bookmarks", "bookmark_enc", NAME), key)))
    db.add(PracticeSetRecord(student_name=NAME, assessment_id=1, status="draft", detail_enc=b"x"))
    await db.commit()
    await activity.record_activity(db, NAME, "mathematics", "oa.add_within_20", "Adding within 20",
                                   "correct", distinction="noteworthy")
    await activity.record_activity(db, NAME, "mathematics", "oa.add_within_20", "Adding within 20",
                                   "partial")


async def test_the_report_holds_the_weeks_records_and_the_parents_own_notes():
    async with database.AsyncSessionLocal() as db:
        await _seed(db, current_unit="Counting coins")
        report = await weekly_report.build(db, NAME)
    content = report["content"]
    assert report["sections"] == list(report_settings.SECTIONS)
    assert content["waiting"] == {"quiz_readings": 0, "practice_sets": 1, "essay_readings": 0}
    assert content["done"] == [{"label": "Adding within 20", "subject_area": "mathematics",
                                "completed": 2, "unaided": 1, "with_a_hint": 1, "with_help": 0}]
    assert content["standout"] == ["Adding within 20"]
    assert content["coming_up"] == [{"subject": None, "note": "Counting coins"}]
    assert "AI-WRITTEN" not in str(report)
    assert not {"score", "percent", "rank", "minutes"} & set(str(report).lower().split("'"))


async def test_the_parents_layout_decides_what_is_in_it_and_in_what_order():
    async with database.AsyncSessionLocal() as db:
        await _seed(db)
        assert await report_settings.set_sections(db, ["done", "waiting", "nonsense", "done"]) == ["done", "waiting"]
        report = await weekly_report.build(db, NAME)
    assert report["sections"] == ["done", "waiting"]
    assert set(report["content"]) == {"done", "waiting"}


async def test_a_layout_cannot_be_emptied_and_no_plan_means_no_report():
    async with database.AsyncSessionLocal() as db:
        assert await report_settings.set_sections(db, []) == list(report_settings.SECTIONS)
        assert await weekly_report.build(db, "Nobody") is None


class _Model:
    def __init__(self, reply):
        self.reply, self.calls, self.messages = reply, [], self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.reply)])


async def test_a_parents_words_become_known_sections_only():
    model = _Model('Sure. {"sections": ["done", "scores", "waiting"]}')
    assert await weekly_report.propose_layout(model, "Put work first", ["waiting", "done"]) == ["done", "waiting"]
    assert "waiting, done" in model.calls[0]["system"]


@pytest.mark.parametrize("reply", ["I can't do that.", '{"sections": []}', '{"sections": ["grades"]}', '{"x": 1}'])
async def test_an_unclear_answer_changes_nothing(reply):
    with pytest.raises(weekly_report.LayoutUnclear):
        await weekly_report.propose_layout(_Model(reply), "?", ["done"])
