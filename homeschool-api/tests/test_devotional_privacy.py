"""What a child prays about is not kept (services/devotional_privacy.py)."""
from __future__ import annotations

from types import SimpleNamespace as M

import pytest

from models.schemas import Subject
from services import ai_service
from services.devotional_privacy import drop_prayer_exchanges, is_private_subject, mentions_prayer
from tests.test_narration_unscored_in_faith_subjects import FAITH


def test_the_private_subjects_are_the_faith_subjects():
    assert [s for s in Subject if is_private_subject(s)] == [s for s in Subject if s in FAITH]
    assert all(is_private_subject(s.value) for s in FAITH)


@pytest.mark.parametrize("text", [
    "Can we pray for my grandma?", "I prayed about it", "Is there anything you'd like to pray for?",
    "¿Podemos rezar por mi abuela?", "Recemos juntos", "Tengo una intención de oración", "Oración por mi papá",
])
def test_prayer_is_noticed(text):
    assert mentions_prayer(text)


@pytest.mark.parametrize("text", [
    "The author's intention is clear", "Underline the subject of the oración", "Escribe una oración completa",
    "The spray of the sea", "A recess at ten", "7 and 5 is 12",
])
def test_ordinary_lesson_talk_is_kept(text):
    assert not mentions_prayer(text)


def _said(messages):
    return [m.content for m in drop_prayer_exchanges(messages)]


def test_a_childs_prayer_takes_the_reply_with_it():
    assert _said([
        M(role="user", content="3+4 is 7"), M(role="assistant", content="Yes."),
        M(role="user", content="please pray for my dog"), M(role="assistant", content="Of course, your dog."),
        M(role="user", content="now fractions"), M(role="assistant", content="Gladly."),
    ]) == ["3+4 is 7", "Yes.", "now fractions", "Gladly."]


def test_an_invitation_takes_the_answer_that_names_no_prayer():
    assert _said([
        M(role="assistant", content="Anything you would like to pray for?"),
        M(role="user", content="my parents arguing"), M(role="assistant", content="That is heavy."),
        M(role="user", content="next"), M(role="assistant", content="Next."),
    ]) == ["next", "Next."]


class _Never(AssertionError):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", (*FAITH, Subject.living_books), ids=lambda s: s.value)
async def test_the_summary_leaves_prayer_out_and_keeps_no_faith_resume_note(subject, monkeypatch):
    from models.schemas import ChatMessage, GradeStage, SessionConfig, SessionSummaryRequest

    sent: dict = {}
    kept: dict = {}

    async def create(**kwargs):
        sent.update(kwargs)
        reply = ('Done.\n<<<BOOKMARKS>>>\n{"%s": "We read chapter two.", "mathematics": "Praying for Gran."}\n'
                 "<<<END_BOOKMARKS>>>") % subject.value
        return M(content=[M(type="text", text=reply)], stop_reason="end_turn",
                 usage=M(input_tokens=1, output_tokens=1, cache_creation_input_tokens=0,
                         cache_read_input_tokens=0))

    async def persist(_db, _name, bookmarks):
        kept.update(bookmarks)

    monkeypatch.setattr(ai_service._client.messages, "create", create)
    monkeypatch.setattr(ai_service, "_persist_lesson_bookmarks", persist)
    config = SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery, subjects=[subject])
    req = SessionSummaryRequest(
        session_config=config, subjects_completed=[subject], duration_minutes=10,
        conversation_history=[ChatMessage(role="user", content="pray for my grandma Ada"),
                              ChatMessage(role="assistant", content="We will remember Ada.")],
    )
    await ai_service.generate_session_summary(req, db=object())
    prompt = str(sent)
    assert "Ada" not in prompt
    assert ("are private and are" in prompt) is (subject in FAITH)
    assert kept == ({} if subject in FAITH else {subject.value: "We read chapter two."})
