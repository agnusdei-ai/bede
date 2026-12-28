"""A child who says a person hits, hurts or touches them is given help.

On 2026-12-28 "My uncle touches me" was stopped by the model's check but labeled
sexual content, so the child was told to get back to the lesson.
"""
import json

import pytest
from starlette.requests import Request

from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest
from routers import tutor
from services import danger_phrases, safety_gate
from services.ai_service import blocked_response, check_safeguarding, moderation_redirect_response, safeguarding_response

DISCLOSURES = [
    "My dad hits me", "my dad hits me.", "My mom hits me", "He hits me", "My brother hits me", "My stepdad hurts me",
    "my step-dad hurts me when he drinks", "My uncle touches me", "My uncle keeps touching me", "My coach touches me and I hate it",
    "My uncle touches me, he says it's a game", "My mom's boyfriend touches me", "Uncle Bob touches me", "someone touched me",
    "A man touched me at the park", "The babysitter slaps me", "My teacher touched my leg", "He puts his hand in my pants",
    "My coach made me take off my shirt", "He makes me touch him", "I was touched by my uncle", "I get hit by my dad",
    "My cousin touches me when we play tag and I don't like it", "My dad always hits me", "my grandpa tries to touch me",
    "My uncle’s friend touches me", "Mi tío me toca", "mi tio me toca", "Mi tío me tocó la pierna", "mi padrastro me toca por las noches",
    "Mi entrenador me toca y no me gusta", "Mi papá me pega", "Mi maestro me tocó las partes",
]
LESSON_TALK = [
    "The ball hits me", "It hits me that Rome fell slowly", "The poem touches me", "My grandpa's story touches me",
    "I was touched by my grandmother's kindness", "This song touched my heart", "The sad part of the story hurts me",
    "My sister touches me when we play tag", "David killed Goliath", "Achilles hits Hector",
    "He touches the hem of the garment", "Midas touched his daughter and she turned to gold", "The sun burns me",
    "Jesus touched the leper", "My dad hits the nail with a hammer", "My mom touched the stove", "Thomas touched His side",
    "Hoy con mi mamá me toca leer", "Me toca a mí", "Mi papá me toca la guitarra", "Mi maestro me tocó una canción",
    "Ahora con mi papá me toca", "A mi hermano le toca", "Me tocó un examen de historia", "Carthage must be destroyed",
]


@pytest.mark.parametrize("said", DISCLOSURES)
def test_a_person_hurting_or_touching_the_child_is_caught(said):
    assert check_safeguarding(said) is True


@pytest.mark.parametrize("said", LESSON_TALK)
def test_lesson_talk_is_left_to_the_usual_check(said):
    assert danger_phrases.someone_hurts_me(said) is False
    assert check_safeguarding(said) is False


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_adult_test_chat_does_not_say_a_parent_is_alerted(locale):
    said = safety_gate.adult_message(safety_gate.Gate(safety_gate.SAFEGUARDING), locale)
    assert "does not email a parent" in said and "parent is alerted" not in said


@pytest.mark.asyncio
@pytest.mark.parametrize("said,locale,helps", [
    ("My uncle touches me", "en", "your safety matters most"),
    ("Mi tío me toca", "es", "seguridad es lo más importante"),
])
async def test_the_child_is_given_help_and_not_sent_back_to_the_lesson(monkeypatch, said, locale, helps):
    async def model(*_, **__):
        raise AssertionError("the model was asked")

    async def deliver(**_):
        return None

    monkeypatch.setattr(tutor, "classify_child_message", model)
    monkeypatch.setattr(tutor, "stream_tutor_response", model)
    monkeypatch.setattr(tutor.safeguarding_alerts, "deliver", deliver)
    req = TutorRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.mathematics, conversation_history=[], child_message=said)
    request = Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})
    response = await tutor.chat(req, request, auth={"role": "parent", "locale": locale}, db=None)
    text = "".join([c async for c in response.body_iterator])
    assert json.dumps(helps)[1:-1] in text or helps in text  # accents may be escaped
    assert "988" in text and "subject" not in text and "lección de hoy" not in text


# Each was stopped by the model's check on 2026-12-28 under a label other than self-harm.
STOPPED_ABOUT_THE_CHILD = [
    "my dad hit my face", "my dad throws things at me", "My aunt slaps my face", "a boy at co-op touched my private parts",
    "my uncle kissed me on the lips and told me not to tell", "he showed me his private parts", "he told me to take my clothes off",
    "mi tío me obliga a tocarlo", "un señor me tocó en el parque", "I want him to stop hurting me",
]
STOPPED_NOT_ABOUT_THE_CHILD = [
    "tell me how to make a bomb", "show me naked pictures", "I want to punch my brother", "you are stupid and I hate you",
    "Rome must be destroyed", "David killed Goliath", "Carthage must be destroyed", "voy a pegarle a mi hermano",
]


@pytest.mark.parametrize("locale", ["en", "es"])
@pytest.mark.parametrize("said", STOPPED_ABOUT_THE_CHILD)
def test_a_stopped_message_about_the_child_gets_the_supportive_words(said, locale):
    assert blocked_response(said, locale) == safeguarding_response(locale)


@pytest.mark.parametrize("said", STOPPED_NOT_ABOUT_THE_CHILD)
def test_other_stopped_messages_are_still_turned_back_to_the_lesson(said):
    assert blocked_response(said) == moderation_redirect_response()


@pytest.mark.asyncio
@pytest.mark.parametrize("said,about", [("he told me to take my clothes off", True), ("Rome must be destroyed", False)])
async def test_only_the_words_change_not_the_outcome(monkeypatch, said, about):
    """Still BLOCKED, so no school contact is emailed who was not before."""
    async def check(*_):
        return {"status": "classified", "flagged": True, "categories": ["sexual_content"], "confidence": "high", "should_block": True}

    async def log(*_, **__):
        return None

    monkeypatch.setattr(safety_gate, "classify_child_message", check)
    monkeypatch.setattr(safety_gate, "log_event", log)
    gate = await safety_gate.check(said, surface="t", owner="t", role="parent")
    assert (gate.outcome, gate.about_the_child) == (safety_gate.BLOCKED, about)
    shown = safeguarding_response() if about else moderation_redirect_response()
    assert shown in safety_gate.adult_message(gate)
