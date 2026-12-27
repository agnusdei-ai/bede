"""Outside a bare sum, code says nothing and the model is told to judge.

Drives the real stream_tutor_response (and, at the end, the real /tutor/chat
route) with only the model stubbed, so it proves what is sent and what code
says, never how well a model judges.
"""
import json
from contextlib import asynccontextmanager

import pytest

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service, discovery_feedback
from tests.test_lesson_journey_grade3_math import (  # noqa: F401 (fixtures)
    _Model, _fresh_limits, _set_up, _sign_in, _turn as _http_turn, ctx,
)

GRADES = (("1", GradeStage.foundations), ("4", GradeStage.core_mastery),
          ("7", GradeStage.independent), ("10", GradeStage.independent))
JUDGE = discovery_feedback.JUDGE
PNG = "iVBORw0KGgo="


async def _send(monkeypatch, subject, grade, stage, locale, asked, said, drawing=None):
    sent = {}

    @asynccontextmanager
    async def fake(**kwargs):
        sent.update(kwargs)

        class Stream:
            async def __aiter__(self):
                for event in ():
                    yield event

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    monkeypatch.setattr(ai_service._client.messages, "stream", fake)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    # The course subjects need an adult-selected curriculum at setup; the turn
    # itself must still carry the note at every grade, so validation is skipped.
    course = subject in (Subject.spanish, Subject.computing, Subject.movement_health)
    build = SessionConfig.model_construct if course else SessionConfig
    config = build(student_name="Sam", grade=grade, grade_stage=stage, subjects=[subject])
    history = [ChatMessage(role="assistant", content=asked)] if asked else []
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=subject, history=history, child_message=said, locale=locale,
        drawing_image=drawing)]
    content = sent["messages"][-1]["content"]
    note = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content)
    return chunks, note, sent


def _code_lines(chunks):
    return [c for c in chunks if c.get("verified")]


@pytest.mark.asyncio
@pytest.mark.parametrize("locale, asked, said", [
    ("en", "How many tens are in 3 x 10?", "30"),
    ("es", "¿Cuántas decenas hay en 3 por 10?", "30"),
])
@pytest.mark.parametrize("grade, stage", GRADES)
@pytest.mark.parametrize("subject", list(Subject))
async def test_every_subject_and_grade_gets_the_note_and_code_stays_silent(
        monkeypatch, subject, grade, stage, locale, asked, said):
    chunks, note, sent = await _send(monkeypatch, subject, grade, stage, locale, asked, said)
    assert JUDGE in note and not _code_lines(chunks)
    # The note rides on the child's message only.
    assert JUDGE not in json.dumps(sent["system"]) and JUDGE not in json.dumps(sent.get("tools"))


@pytest.mark.asyncio
@pytest.mark.parametrize("locale, asked, right, wrong", [
    ("en", "What is 84 divided by 4, and how did you get it?", "Yes, 21 is right.", "19 isn't quite right."),
    ("es", "¿Cuánto es 84 dividido entre 4, y cómo lo resolviste?",
     "Sí, 21 es correcto.", "19 todavía no es correcto."),
])
@pytest.mark.parametrize("grade, stage", GRADES)
async def test_a_plain_sum_is_judged_by_code_in_math(monkeypatch, grade, stage, locale, asked, right, wrong):
    for said, line in (("21", right), ("19", wrong)):
        chunks, note, _ = await _send(monkeypatch, Subject.mathematics, grade, stage, locale, asked, said)
        assert chunks[0]["content"] == line + " " and chunks[0]["verified"]
        assert "the app checked this answer" in note
    chunks, note, _ = await _send(monkeypatch, Subject.science, grade, stage, locale, asked, "19")
    assert JUDGE in note and not _code_lines(chunks)


@pytest.mark.asyncio
@pytest.mark.parametrize("asked, said", [
    ("What is -3 + 5?", "-8"), ("What is 3 + 4²?", "49"), ("How many tens are in 3 x 10?", "3"),
    ("Round to the nearest ten. What is 47+36?", "80"), ("What is 3 groups of 4?", "11"),
    ("What is 3 x 4?", "3 x 4 is 13"),
])
async def test_beyond_a_plain_sum_no_line_is_said(monkeypatch, asked, said):
    chunks, note, _ = await _send(monkeypatch, Subject.mathematics, "4", GradeStage.core_mastery, "en", asked, said)
    assert JUDGE in note and not _code_lines(chunks) and "the app checked" not in note
    shown = " ".join(c.get("content", "") for c in chunks)
    assert "is right" not in shown and "quite right" not in shown


@pytest.mark.asyncio
@pytest.mark.parametrize("asked, said", [
    ("Are you ready? What is 3 + 4?", "yes"),
    ("Ready for a hard one? Is nine a prime number?", "yes"),
    ("Do you want to begin? Then tell me who built the ark.", "great"),
    ("What is the opposite of go?", "stop"),
    ("What do we say for good morning in French?", "hello"),
])
async def test_a_reply_that_sounds_like_small_talk_still_gets_the_note(monkeypatch, asked, said):
    _, note, _ = await _send(monkeypatch, Subject.language_arts, "4", GradeStage.core_mastery, "en", asked, said)
    assert JUDGE in note


@pytest.mark.asyncio
@pytest.mark.parametrize("locale, asked, said", [
    ("en", "Which article goes before 'apple'?", "a"),
    ("en", "Which pronoun fills the blank: ___ am happy?", "I"),
    ("en", "What letter does 'igloo' start with?", "i"),
    ("en", "Which vowel do you hear in 'cat'?", "a"),
    ("es", "¿Qué letra falta en 'cas_'?", "a"),
    ("es", "¿Qué palabra une 'pan' con 'queso'?", "y"),
])
async def test_a_one_letter_answer_to_a_letter_question_is_an_answer(monkeypatch, locale, asked, said):
    _, note, _ = await _send(monkeypatch, Subject.language_arts, "1", GradeStage.foundations, locale, asked, said)
    assert JUDGE in note and discovery_feedback.NO_ANSWER_NOTE not in note


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", [
    "Can you remember a part where Toothless does something clever?",
    "What happened next?", "In your own words, why did he leave?",
])
async def test_a_stray_letter_is_still_no_answer(monkeypatch, asked):
    _, note, _ = await _send(monkeypatch, Subject.living_books, "4", GradeStage.core_mastery, "en", asked, "G")
    assert discovery_feedback.NO_ANSWER_NOTE in note


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "es"])
@pytest.mark.parametrize("grade, stage", GRADES)
@pytest.mark.parametrize("said", ["Here is my work", "."])
async def test_a_drawing_or_photo_gets_the_note_and_no_code_line(monkeypatch, grade, stage, locale, said):
    chunks, note, _ = await _send(monkeypatch, Subject.mathematics, grade, stage, locale,
                                  "What is 3 x 4?", said, drawing=PNG)
    assert JUDGE in note and not _code_lines(chunks)


@pytest.mark.asyncio
async def test_a_first_message_gets_the_note_and_an_opener_does_not(monkeypatch):
    _, note, _ = await _send(monkeypatch, Subject.history, "4", GradeStage.core_mastery, "en", None,
                             "Rome was built in a day")
    assert JUDGE in note
    for said in ("[START]", "[CONTINUE]"):
        _, note, _ = await _send(monkeypatch, Subject.history, "4", GradeStage.core_mastery, "en",
                                 "What happened next?", said)
        assert note == said


def test_the_note_says_what_is_not_to_be_marked():
    for words in ("opinion", "feeling", "belief", "open interpretation", "factual claim is still judged",
                  "never what anyone believes", "work out the right answer yourself", "ask how they got it"):
        assert words in JUDGE
    campus = discovery_feedback.campus_note()
    assert JUDGE in campus
    assert not any(tool["name"] in campus for tool in ai_service.TUTOR_TOOLS)


@pytest.mark.real_consent
@pytest.mark.parametrize("role", ["child", "demo"])
def test_the_real_route_sends_the_note_and_checks_only_a_plain_sum(ctx, monkeypatch, role):  # noqa: F811
    model = _Model(monkeypatch)
    sent = []
    stream = ai_service._client.messages.stream

    def recording(**kwargs):
        sent.append(kwargs["messages"][-1]["content"])
        return stream(**kwargs)

    monkeypatch.setattr(ai_service._client.messages, "stream", recording)
    if role == "child":
        _set_up(ctx)
        headers = _sign_in(ctx)
    else:
        r = ctx.post("/auth/demo-code", json={"student_name": "Ada", "grade": "3"})
        assert r.status_code == 200, r.text
        r = ctx.post("/auth/login", json={"role": "demo_code", "credential": r.json()["code"]})
        assert r.status_code == 200, r.text
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def turn(asked, said):
        model.script.append(("Tell me more.", []))
        chunks = _http_turn(ctx, headers, f"note-{role}", [{"role": "assistant", "content": asked}], said,
                            f"note-{role}-{len(sent)}-turn")
        return [c["content"] for c in chunks if c.get("verified")]

    assert turn("How many tens are in 3 x 10?", "3") == []
    assert JUDGE in sent[-1]
    assert turn("What is 84 divided by 4, and how did you get it?", "19") == ["19 isn't quite right. "]
    assert turn("What is 84 divided by 4?", "21") == ["Yes, 21 is right. "]
