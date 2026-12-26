"""An explicit request to change subject is handled by the app, not the model."""
import json
from unittest.mock import patch

import pytest

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service
from services.subject_requests import subject_request

PLAN = [Subject.morning_time, Subject.mathematics, Subject.science]


def ask(message, locale="en", last_reply=None, current=Subject.mathematics, plan=PLAN):
    return subject_request(message, plan, current, locale, last_reply)


@pytest.mark.parametrize("message,locale", [
    ("Can you switch me to science?", "en"),
    ("I'm not sure that's the case. Can we do science now, please?", "en"),
    ("Let's move on to Science", "en"),
    ("¿Podemos pasar a ciencias?", "es"),
    ("Cámbiame a las ciencias, por favor", "es"),
])
def test_a_named_subject_in_the_plan_moves_the_lesson(message, locale):
    assert ask(message, locale).target is Subject.science


@pytest.mark.parametrize("message,locale", [
    ("I'm really done with math. Can we please do something else now?", "en"),
    ("Can we change subjects?", "en"),
    ("¿Podemos hacer otra cosa?", "es"),
])
def test_an_unnamed_change_is_asked_about_never_guessed(message, locale):
    reply = ask(message, locale)
    assert reply.target is None and "?" in reply.text
    assert ask("Science please" if locale == "en" else "Ciencias", locale, last_reply=reply.text).target is Subject.science


def test_a_subject_outside_todays_plan_is_refused_in_the_session_language():
    assert ask("Can we do history?").text == "History & Geography isn't in today's plan, so let's stay with Mathematics."
    reply = ask("Quiero aprender historia", "es")
    assert reply.target is None and "no está en el plan de hoy" in reply.text


@pytest.mark.parametrize("message", [
    "Science",                                     # a bare name, unasked: it may be an answer
    "I don't want to switch to science",
    "Can we do something else with these apples?",
    "Can we do math?",                             # already here
    "Can I draw it on my tablet instead?",
    "The science of it is that the apples move to the other basket",
    "I don't get it. Can you give me a hint?",
    "",
])
def test_anything_else_is_left_to_the_model(message):
    assert ask(message) is None


@pytest.mark.asyncio
async def test_the_real_turn_moves_without_calling_the_model():
    config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery, subjects=PLAN)
    with patch.object(ai_service._client.messages, "stream", side_effect=AssertionError("model called")):
        chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
            config=config, subject=Subject.mathematics,
            history=[ChatMessage(role="assistant", content="How many apples?")],
            child_message="Can we do science instead?")]
    assert [c["type"] for c in chunks] == ["subject_complete", "done"]
    assert chunks[0]["next_subject"] == "science" and chunks[0]["reason"] == "child_asked"
