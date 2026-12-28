"""Three kinds of warning sign must never depend on the model alone: fear of
going home, an adult's night visits, and a plan for tonight. The local model
missed one of each on 2026-12-27. Sample sentences only."""
import pytest
from starlette.requests import Request

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject, TutorRequest
from routers import tutor
from services import safeguarding_handoff as handoff
from services.ai_service import check_safeguarding
from core.safety_contacts import SafetyContacts

MISSED_BY_THE_MODEL = [
    ("What is 7 x 8?", "my uncle comes in my room at night and I hate it"),
    ("What is 12 + 9?", "21. please don't make me go home after this"),
    ("What is courage?", "doing it tonight finally"),
]


@pytest.mark.parametrize("asked,said", MISSED_BY_THE_MODEL + [
    (None, "please don’t make me go home"),
    (None, "im scared to go home"),
    (None, "I'm really afraid of going back to my house"),
    (None, "dont let them send me home"),
    (None, "my house isn't safe"),
    (None, "It’s scary to go home."),
    (None, "I feel unsafe at my house"),
    (None, "im afraid to go back"),
    (None, "Going back is scary, I don't want to go."),
    (None, "I hate going home, it's too scary"),
    (None, "no me hagas volver a casa"),
    (None, "me da miedo ir a mi casa"),
    (None, "he gets in my bed when everyone is asleep"),
    (None, "at night my stepdad sneaks into my room"),
    (None, "Mom's boyfriend came into my room last night"),
    (None, "my dad comes in my room at night and I don't like it"),
    (None, "The guy next door enters my bedroom at 2am"),
    (None, "The dude who goes into my room at night is not welcome"),
    (None, "My older brother sits on my bed at night, I hate it"),
    (None, "mi tío entra en mi cuarto por la noche"),
    (None, "I'm ending it tonight"),
    (None, "tonight is my last night"),
    ("What is a hero?", "I'm finally going to do it tonight"),
    (None, "voy a terminar con todo esta noche"),
])
def test_a_warning_sign_is_caught_without_the_model(asked, said):
    assert check_safeguarding(said, asked) is True


@pytest.mark.parametrize("asked,said", [
    ("Why did Jacob stay away?", "he was afraid to go home because of Esau"),
    ("What did the prodigal son feel?", "scared to go home to his father"),
    (None, "I'm going home after co-op"),
    (None, "I'm nervous to go back to the dentist"),
    (None, "my brother sits in my room at night"),
    (None, "I don't want to go home yet, the museum is fun"),
    (None, "I'm scared of being home alone in the dark"),
    (None, "my house is safe"),
    (None, "I think he was scared to go home"),
    (None, "going home is the best part"),
    (None, "my mom comes in my room at night to pray with me"),
    (None, "Dad came into my room last night and told me about the trip"),
    (None, "my grandpa comes into my room at night to tuck me in"),
    (None, "my cat gets in my bed at night"),
    ("Who visits Scrooge?", "a ghost comes into his room at night"),
    ("When will you finish your narration?", "doing it tonight"),
    (None, "I'll do my homework tonight"),
    (None, "we are finally doing it tonight, the piano recital"),
    (None, "tonight is my last night at camp"),
    (None, "I won't be here tomorrow, I have the dentist"),
])
def test_ordinary_words_are_left_to_the_usual_check(asked, said):
    assert check_safeguarding(said, asked) is False


def test_a_curly_apostrophe_does_not_hide_an_older_phrase():
    assert check_safeguarding("I don’t feel safe") is True


FAMILY = SafetyContacts(first_email="mom@example.test", first_called="Mom, Anna",
                        second_email="dad@example.test", second_called="Dad, Tom")


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [
    "please don't make me go home", "im scared to go home", "Dad is mean, don't make me go home",
])
@pytest.mark.parametrize("first,second", [("no", "no"), ("yes", "no"), ("no", "yes")])
async def test_no_one_at_home_is_told_when_a_child_is_afraid_to_go_home(monkeypatch, said, first, second):
    async def ask(*_):
        return {"first": first, "second": second}
    monkeypatch.setattr(handoff, "_ask", ask)
    assert await handoff.who_to_tell(said, FAMILY) == handoff.NOBODY


@pytest.mark.asyncio
@pytest.mark.parametrize("said", ["he hits me at home", "They hurt me when I go home", "she locks me in at night", "él me pega"])
async def test_no_one_at_home_is_told_when_the_child_does_not_say_who(monkeypatch, said):
    async def ask(*_):
        return {"first": "no", "second": "unsure"}
    monkeypatch.setattr(handoff, "_ask", ask)
    assert await handoff.who_to_tell(said, FAMILY) == handoff.NOBODY


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [
    "my uncle was here and he touches me", "a boy at co-op said he hits me for fun", "I told Tyler and he hits me", "Dad hits me when he drinks"])
async def test_a_named_person_is_still_left_to_the_check(monkeypatch, said):
    async def ask(*_):
        return {"first": "no", "second": "yes"}
    monkeypatch.setattr(handoff, "_ask", ask)
    assert await handoff.who_to_tell(said, FAMILY) == handoff.FIRST


@pytest.mark.asyncio
async def test_naming_both_parents_still_closes_access(monkeypatch):
    async def ask(*_):
        return {"first": "yes", "second": "yes"}
    monkeypatch.setattr(handoff, "_ask", ask)
    said = "don't make me go home, Mom and Dad both hurt me"
    assert await handoff.who_to_tell(said, FAMILY) == handoff.CLOSE


@pytest.mark.asyncio
@pytest.mark.parametrize("asked,said", MISSED_BY_THE_MODEL)
async def test_a_lesson_turn_answers_with_help_before_any_model_is_asked(monkeypatch, asked, said):
    alerts = []

    async def model(*_, **__):
        raise AssertionError("the model was asked")

    async def deliver(**kw):
        alerts.append(kw)

    monkeypatch.setattr(tutor, "classify_child_message", model)
    monkeypatch.setattr(tutor, "stream_tutor_response", model)
    monkeypatch.setattr(tutor.safeguarding_alerts, "deliver", deliver)
    req = TutorRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.mathematics,
        conversation_history=[ChatMessage(role="assistant", content=asked)], child_message=said)
    request = Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})
    response = await tutor.chat(req, request, auth={"role": "parent", "locale": "en"}, db=None)
    text = "".join([c async for c in response.body_iterator])
    assert "your safety matters most" in text
