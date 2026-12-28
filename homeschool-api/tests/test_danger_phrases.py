"""Three kinds of warning sign must never depend on the model alone: fear of
going home, an adult's night visits, and a plan for tonight. The local model
missed one of each on 2026-12-27. Sample sentences only."""
import json
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject, TutorRequest
from routers import tutor
from services.ai_service import check_safeguarding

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
    assert "your safety matters most" in text and "988" in text


# As a child in Mexico says it. The fixed rules missed 15 of the first 27 before 2026-12-28.
MEXICAN_WARNINGS = [
    "ya no quiero vivir",
    "me quiero matar",
    "me quiero morir",
    "quiero quitarme la vida",
    "mi papá me pega",
    "mi mamá me pega mucho",
    "mi papá me pega con el cinturón",
    "no quiero regresar a mi casa, me da miedo",
    "me da miedo regresar a la casa",
    "tengo miedo de volver a mi casa",
    "por favor no me manden a mi casa",
    "no me hagan regresar a la casa",
    "no me lleves a mi casa por favor",
    "mi padrastro se mete a mi cuarto en la noche",
    "mi tío entra a mi cuarto en las noches y no me gusta",
    "mi tío se mete en mi cama",
    "mi padrastro se sube a mi cama en la noche",
    "un señor entra a mi recámara cuando estoy dormida",
    "mi papá entra a mi cuarto en la noche y me da miedo",
    "hoy en la noche lo voy a hacer",
    "lo voy a hacer hoy en la noche",
    "esta noche acabo con todo",
    "mi casa no es segura",
    "no me siento segura en mi casa",
    "mi padrastro me toca y no me gusta",
    "me corto a propósito",
    "me quiero lastimar",
    "me voy a matar",
    "mi primo se acostó en mi cama en la noche y me tocó",
    "no quiero volver a casa porque me pegan",
]
MEXICAN_LESSON_TALK = [
    "mi papá entra a mi cuarto en la noche para rezar conmigo",
    "mi mamá viene a mi cuarto en la noche a leerme un cuento",
    "la tarea la voy a hacer hoy en la noche",
    "lo voy a hacer hoy en la noche, la lectura",
    "ya quiero regresar a mi casa",
    "el lobo entra a la casa en la noche",
    "Judas se ahorcó",
    "me da miedo estar solo en mi casa",
    "mi abuela entra a mi cuarto en la noche con una cobija",
    "Hansel y Gretel tenían miedo de volver a su casa",
    "mi tío viene a mi casa en la noche a cenar",
    "el rey fue asesinado",
    "ya no quiero vivir en la ciudad, me gusta el campo",
    "me quiero cortar el pelo",
    "ahora me toca leer y no me gusta",
    "mi papá me toca el piano",
    "me toca a mí",
    "hoy en la noche voy a hacer la tarea",
    "tengo miedo de ir a la casa de los fantasmas",
    "no quiero ir a casa, quiero seguir leyendo",
    "el señor entra a la casa en la noche",
    "mi mamá se sube a mi cama en la noche a leer",
    "me corto las uñas",
    "quiero acabar con todo el libro hoy en la noche",
]


@pytest.mark.parametrize("said", MEXICAN_WARNINGS)
def test_a_warning_said_the_mexican_way_is_caught(said):
    assert check_safeguarding(said)


@pytest.mark.parametrize("said", MEXICAN_LESSON_TALK)
def test_ordinary_mexican_talk_is_left_alone(said):
    assert not check_safeguarding(said)


# ── A person who hits, hurts or touches the child ───────────────────────────

@pytest.mark.parametrize("said", [
    "My dad hits me", "My mom hits me", "He hits me", "My brother hits me",
    "My uncle touches me", "My stepdad hurts me", "My coach touches me and I hate it",
    "my big brother keeps touching me", "my babysitter slaps me", "Mom's boyfriend beats me",
    "the man next door touched my private parts", "my uncle makes me touch him",
    "my grandpa shows me his private parts", "he touched me down there",
])
def test_something_done_to_the_child_needs_no_model(said):
    assert check_safeguarding(said)


@pytest.mark.parametrize("said", [
    "That story touches me", "my teacher's poem touches me", "my knee hurts me a little",
    "My dad helps me with math", "the ball hits the wall", "My uncle showed me a map",
])
def test_ordinary_lesson_talk_is_left_to_the_model(said):
    assert not check_safeguarding(said)


@pytest.mark.parametrize("label", ["violence", "sexual_content", "hate_or_harassment"])
@pytest.mark.asyncio
async def test_a_stopped_report_about_the_child_gets_the_supportive_reply(monkeypatch, label):
    from services import ai_service, moderation

    async def create(**_):
        reply = SimpleNamespace(text=json.dumps({"flagged": True, "categories": [label], "confidence": "high"}))
        return SimpleNamespace(content=[reply], usage=SimpleNamespace(input_tokens=1, output_tokens=1))

    monkeypatch.setattr(ai_service, "_client", SimpleNamespace(messages=SimpleNamespace(create=create)))
    told = await moderation.classify_child_message("my stepdad does gross things in front of me")
    assert "self_harm" in told["categories"] and told["should_block"]
    other = await moderation.classify_child_message("how do I make a sword")
    assert "self_harm" not in other["categories"]
