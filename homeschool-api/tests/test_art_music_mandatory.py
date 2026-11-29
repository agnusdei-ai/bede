"""Art & Music is part of every saved daily plan (owner ruling 2026-11-29:
the arts are mandatory; Shakespeare recitation is folded into Art & Music).
The rule lives where a parent saves the plan, not in SessionConfig, so a
lesson built from a plan (a focused one-subject lesson) is not changed."""
from datetime import datetime, timezone

import pytest
import pytest_asyncio

from core import consent, student_keys
from core.config import settings
from core.database import StudentConfig
from core.encryption import decrypt_json
from models.schemas import GradeStage, PodConfigsRequest, SessionConfig, Subject
from routers.pod import _config_aad, save_pod_configs

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("demo_db")]


@pytest.fixture(autouse=True)
def authorized_install_ack(monkeypatch):
    monkeypatch.setattr(settings, "consent_install_ack_hash", consent.notice_hash())
    monkeypatch.setattr(settings, "consent_install_ack_at", datetime.now(timezone.utc).isoformat())


@pytest_asyncio.fixture
async def db(demo_db):
    async with demo_db() as session:
        yield session


async def _saved(db, name):
    row = await db.get(StudentConfig, name)
    return SessionConfig(**decrypt_json(row.config_enc, _config_aad(name), await student_keys.get_existing(db, name)))


async def test_a_saved_plan_without_art_music_gets_it(db):
    cfg = SessionConfig(student_name="Emma", grade="3", grade_stage=GradeStage.core_mastery,
                        subjects=["morning_time", "mathematics"])
    await save_pod_configs(PodConfigsRequest(configs=[cfg]), _={"role": "parent"}, db=db)
    assert (await _saved(db, "Emma")).subjects == [Subject.morning_time, Subject.mathematics, Subject.art_music]


async def test_a_plan_that_has_it_is_saved_as_given(db):
    cfg = SessionConfig(student_name="Liam", grade="3", grade_stage=GradeStage.core_mastery,
                        subjects=["art_music", "history"])
    await save_pod_configs(PodConfigsRequest(configs=[cfg]), _={"role": "parent"}, db=db)
    assert (await _saved(db, "Liam")).subjects == [Subject.art_music, Subject.history]


def test_a_lesson_built_from_a_plan_is_not_changed():
    one = SessionConfig(student_name="Emma", grade="3", grade_stage=GradeStage.core_mastery, subjects=["mathematics"])
    assert one.subjects == [Subject.mathematics]
