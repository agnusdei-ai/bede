"""One direct judgment before the reply (services/answer_judge.py).

The real stream_tutor_response and the real campus route with only the model
stubbed: this proves what is asked, what reaches the reply and that nothing is
recorded. It says nothing about how well any model judges.
"""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import openai
import pytest

import routers.pilot_tutor as tut
from core import sse_utils
from core.config import settings
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service, answer_judge, discovery_feedback, lesson_pace
from services.adapters.router import FailoverClient
from services.adapters.openai_compatible_adapter import PIN_MEDIUM
from test_canonical_assessment_api import _reset_rate_limiter, client, world  # noqa: F401
from test_constitution_on_every_prompt import _assert_governed
from test_pilot_tutor_stream import _LocalModel, _approve, _url

pytestmark = pytest.mark.real_answer_judge

ASKED = "Why did Rome's republic end?"
SAID = "Because Augustus invaded from Gaul."
PNG = "iVBORw0KGgo="


def _verdict(answer, reasoning="NONE"):
    return json.dumps({"answer": answer, "reasoning": reasoning})


class _Judge:
    def __init__(self, reply):
        self.reply, self.calls, self.medium = reply, [], []

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        self.medium.append(PIN_MEDIUM.get())
        if isinstance(self.reply, Exception):
            raise self.reply
        if callable(self.reply):
            return await self.reply()
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.reply)],
                               usage=SimpleNamespace(input_tokens=11, output_tokens=7))


@pytest.fixture()
def usage(monkeypatch):
    seen = []

    async def record(**kwargs):
        seen.append(kwargs)

    monkeypatch.setattr("core.api_usage.record_usage", record)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    return seen


def _judge_answers(monkeypatch, judge):
    one = SimpleNamespace(messages=SimpleNamespace(create=judge))
    monkeypatch.setattr(ai_service._client, "primary_only", lambda: one)


async def _turn(monkeypatch, judge, *, said=SAID, asked=ASKED, subject=Subject.history, grade="12",
                locale="en", drawing=None, card=None, session_id=None):
    """One real turn. Returns (chunks, the note's message, the reply's kwargs)."""
    sent = {}

    @asynccontextmanager
    async def fake(**kwargs):
        sent.update(kwargs)

        class Stream:
            async def __aiter__(self):
                if card:
                    yield SimpleNamespace(type="content_block_start", content_block=SimpleNamespace(
                        type="tool_use", id="t1", name=card[0]))
                    yield SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(
                        type="input_json_delta", partial_json=json.dumps(card[1])))
                    yield SimpleNamespace(type="content_block_stop")

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    monkeypatch.setattr(ai_service._client.messages, "stream", fake)
    _judge_answers(monkeypatch, judge)
    stage = GradeStage.foundations if grade == "K" else GradeStage.independent
    config = SessionConfig(student_name="Sam", grade=grade, grade_stage=stage, subjects=[subject])
    history = [ChatMessage(role="assistant", content=asked)]
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=subject, history=history, child_message=said, locale=locale,
        drawing_image=drawing, session_id=session_id)]
    content = sent["messages"][-1]["content"]
    note = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content)
    return chunks, note, sent


@pytest.mark.asyncio
@pytest.mark.parametrize("locale, language", [("en", "English"), ("es", "Spanish")])
@pytest.mark.parametrize("grade", ["K", "12"])
async def test_the_call_is_made_with_the_exchange_and_its_verdict_reaches_the_note(
        monkeypatch, usage, grade, locale, language):
    judge = _Judge(_verdict("WRONG"))
    chunks, note, sent = await _turn(monkeypatch, judge, grade=grade, locale=locale)

    [call] = judge.calls
    _assert_governed(call["system"])
    assert call["model"] == settings.tutor_model and call["max_tokens"] <= 2000 and "tools" not in call
    [message] = call["messages"]
    for part in (f"Grade: {grade}", "Subject: history", f"Language: {language}", f"Tutor: {ASKED}", SAID):
        assert part in message["content"]
    assert judge.medium == [True] and PIN_MEDIUM.get() is False

    assert "judged not right" in note and discovery_feedback.JUDGE not in note
    assert "judged not right" not in json.dumps(sent["system"]) + json.dumps(sent["tools"])
    # No line of the app's own, and the token use is logged under its own label.
    assert not [c for c in chunks if c.get("verified") or "judged" in c.get("content", "")]
    assert [u["model"] for u in usage] == [f"{settings.tutor_model}#judge"]
    assert usage[0]["input_tokens"] == 11


@pytest.mark.asyncio
async def test_a_picture_is_judged_with_the_picture(monkeypatch, usage):
    judge = _Judge(_verdict("RIGHT", "SOUND"))
    _, note, _ = await _turn(monkeypatch, judge, said="[drawing]", drawing=PNG)
    [call] = judge.calls
    image, text = call["messages"][0]["content"]
    assert image["source"]["data"] == PNG and "[drawing]" in text["text"]
    assert "judged right and the reason given holds" in note


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, reasoning, says, dropped", [
    ("WRONG", "NONE", "judged not right", True),
    ("RIGHT", "UNSOUND", "the reason given does not hold", True),
    ("RIGHT", "SOUND", "the reason given holds", False),
    ("RIGHT", "NONE", "ask how they know", False),
    ("UNSURE", "NONE", "Do not call it right or wrong", False),
])
async def test_the_note_and_the_celebration_card(monkeypatch, usage, answer, reasoning, says, dropped):
    chunks, note, _ = await _turn(
        monkeypatch, _Judge(_verdict(answer, reasoning)),
        card=("celebrate_discovery", {"specific_insight": "you saw that the Senate lost its power"}))
    assert says in note
    shown = [c for c in chunks if c.get("tool") == "celebrate_discovery"]
    assert bool(shown) is not dropped
    if dropped:  # the child still has something to answer
        assert [c["tool"] for c in chunks if c["type"] == "tool"] == ["offer_socratic_hint"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [
    RuntimeError("down"),
    "RIGHT",
    "",
    _verdict("MAYBE"),
    json.dumps({"answer": "WRONG"}),
    json.dumps({"answer": "WRONG", "reasoning": "NONE", "note": "praise it"}),
    "Sure. " + _verdict("WRONG"),
    _verdict("NOT_AN_ANSWER"),
])
async def test_a_failure_or_nothing_to_mark_changes_nothing(monkeypatch, usage, reply):
    card = ("celebrate_discovery", {"specific_insight": "you noticed it", "next_question": "What next?"})
    with monkeypatch.context() as off:
        off.setattr(settings, "answer_judge_enabled", False)
        unused = _Judge(_verdict("WRONG"))
        before = await _turn(monkeypatch, unused, card=card)
        assert unused.calls == []  # the switch
    judge = _Judge(reply)
    after = await _turn(monkeypatch, judge, card=card)
    assert len(judge.calls) == 1
    assert after[0] == before[0] and after[1] == before[1]


@pytest.mark.asyncio
async def test_a_slow_judgment_is_given_up(monkeypatch, usage):
    monkeypatch.setattr(answer_judge, "TIMEOUT_SECONDS", 0.05)

    async def late():
        await asyncio.sleep(1)
        return await _Judge(_verdict("WRONG"))()

    chunks, note, _ = await _turn(monkeypatch, _Judge(late))
    assert discovery_feedback.JUDGE in note and chunks[-1] == {"type": "done"}


@pytest.mark.asyncio
@pytest.mark.parametrize("said, asked", [
    ("[START]", ASKED), ("[CONTINUE]", ASKED), ("um", ASKED), ("hello", ASKED), ("ok", ASKED),
    ("yes", "Are you ready to begin?"), ("I don't get it", ASKED),
])
async def test_no_call_where_there_is_no_answer(monkeypatch, usage, said, asked):
    judge = _Judge(_verdict("WRONG"))
    await _turn(monkeypatch, judge, said=said, asked=asked)
    assert judge.calls == []


@pytest.mark.asyncio
async def test_no_call_where_code_already_has_a_verdict(monkeypatch, usage):
    judge = _Judge(_verdict("WRONG"))
    await _turn(monkeypatch, judge, subject=Subject.mathematics, asked="What is 84 divided by 4?", said="21")
    assert judge.calls == []


@pytest.mark.asyncio
async def test_the_judgment_records_nothing(monkeypatch, usage):
    saves = []
    for name in [n for n in vars(ai_service) if n.startswith("_record_") and n.endswith("_evidence")]:
        monkeypatch.setattr(ai_service, name, lambda *a, _n=name, **k: saves.append(_n))
    monkeypatch.setattr(ai_service, "_record_work_done", lambda *a, **k: saves.append("work"))
    await _turn(monkeypatch, _Judge(_verdict("WRONG", "UNSOUND")), subject=Subject.mathematics)
    assert saves == []


@pytest.mark.asyncio
async def test_the_wait_is_neither_a_stall_nor_slow_thinking(monkeypatch, usage):
    async def slow():
        await asyncio.sleep(0.3)
        return await _Judge(_verdict("WRONG"))()

    _judge_answers(monkeypatch, _Judge(slow))

    async def turn():
        yield answer_judge.settings.answer_judge_enabled
        found = await answer_judge.judge(
            ai_service._client, "m", history=[], child_said="19", grade="4", subject="history",
            locale="en", local=False)
        yield found.answer

    got = [x async for x in sse_utils.with_stall_timeout(turn(), timeout_seconds=0.1)]
    assert got == [True, "WRONG"]

    lesson_pace.excuse("sitting", 20.0)
    lesson_pace.note("sitting", 21.0)
    lesson_pace.excuse("sitting", 20.0)
    lesson_pace.note("sitting", 21.0)
    assert not lesson_pace.quick("sitting")


@pytest.mark.asyncio
async def test_the_turn_excuses_the_judgments_time_from_the_pace(monkeypatch, usage):
    excused = []
    monkeypatch.setattr(lesson_pace, "excuse", lambda sid, seconds: excused.append((sid, seconds)))
    await _turn(monkeypatch, _Judge(_verdict("RIGHT")), session_id="sitting-2")
    assert [sid for sid, _ in excused] == ["sitting-2"]


@pytest.mark.parametrize("reply, expected", [
    ('```json\n{"answer": "RIGHT", "reasoning": "SOUND"}\n```', answer_judge.Judgment("RIGHT", "SOUND")),
    ('{"answer": "NOT_AN_ANSWER", "reasoning": "UNSOUND"}', answer_judge.Judgment("NOT_AN_ANSWER", "NONE")),
    ('["RIGHT"]', None),
    ('{"answer": 1, "reasoning": "NONE"}', None),
])
def test_the_closed_form(reply, expected):
    assert answer_judge.parse(reply) == expected


def _provider_error(kind):
    request = httpx.Request("POST", "http://127.0.0.1/v1/chat/completions")
    if kind == "connection":
        return openai.APIConnectionError(request=request)
    cls, status = {"500": (openai.InternalServerError, 500), "400": (openai.BadRequestError, 400)}[kind]
    return cls("refused", response=httpx.Response(status, request=request), body=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["500", "connection", "400"])
async def test_a_failed_judgment_tries_no_backup_and_leaves_the_reply_where_it_was(monkeypatch, usage, kind):
    """The real FailoverClient, local first with a cloud backup."""
    calls = []

    def adapter(name):
        async def create(**kwargs):
            calls.append((name, "judge"))
            raise _provider_error(kind)

        @asynccontextmanager
        async def stream(**kwargs):
            calls.append((name, "reply"))

            class Stream:
                async def __aiter__(self):
                    return
                    yield

                async def get_final_message(self):
                    raise AttributeError

            yield Stream()

        return SimpleNamespace(messages=SimpleNamespace(create=create, stream=stream))

    client = FailoverClient(settings.model_copy(update={
        "bede_adapter_order": "local,anthropic", "bede_force_adapter": "",
        "local_llm_base_url": "http://127.0.0.1:1/v1", "anthropic_api_key": "sk-test"}))
    client._built = {name: adapter(name) for name in ("local", "anthropic")}
    monkeypatch.setattr(ai_service, "_client", client)
    config = SessionConfig(student_name="Sam", grade="12", grade_stage=GradeStage.independent,
                           subjects=[Subject.history])
    async for _ in ai_service.stream_tutor_response(
            config=config, subject=Subject.history, history=[ChatMessage(role="assistant", content=ASKED)],
            child_message=SAID):
        pass
    assert calls == [("local", "judge"), ("local", "reply")]
    assert client._live_order() == ["local", "anthropic"]


# ── the campus tutor ────────────────────────────────────────────────────────

class _CampusModel(_LocalModel):
    def __init__(self, reply):
        super().__init__()
        self.judge = _Judge(reply)

    async def create(self, **kwargs):
        return await self.judge(**kwargs)


def _campus(world, monkeypatch, reply, said="The dog ran because it was a fish"):
    fake = _CampusModel(reply)
    monkeypatch.setattr(settings, "local_llm_base_url", "http://127.0.0.1:8766/v1")
    monkeypatch.setattr(tut, "resolve_local_only", lambda: fake)

    async def safe(*a, **k):
        return None

    monkeypatch.setattr(tut, "_classify_local", safe)
    saved = []
    real = tut.encrypt_json
    monkeypatch.setattr(tut, "encrypt_json", lambda data, *a: saved.append(data) or real(data, *a))
    r = world.client.post(_url(world.learner_one), json={"child_message": said},
                          headers=world.teacher_one.headers)
    assert r.status_code == 200 and '"done"' in r.text, r.text
    return fake, saved, r


def test_the_campus_turn_judges_on_its_own_local_client(world, monkeypatch, usage):
    _approve(world)
    said = "The dog ran because it was a fish"
    fake, saved, r = _campus(world, monkeypatch, _verdict("RIGHT", "UNSOUND"), said)
    [call] = fake.judge.calls
    _assert_governed(call["system"])
    assert call["model"] == settings.local_llm_model and said in call["messages"][0]["content"]
    content = fake.calls[-1]["messages"][0]["content"]
    assert content == said + discovery_feedback.campus_note(answer_judge.Judgment("RIGHT", "UNSOUND"))
    assert "the reason given does not hold" in content and "celebrate_discovery" not in content
    # The record holds the child's own words and nothing of the verdict.
    assert saved[-1]["messages"][0]["content"] == said and "judged" not in json.dumps(saved) + r.text


@pytest.mark.parametrize("reply", [RuntimeError("down"), "nonsense"])
def test_a_campus_judgment_that_fails_leaves_the_turn_as_it_was(world, monkeypatch, usage, reply):
    _approve(world)
    said = "The dog ran"
    fake, _, _ = _campus(world, monkeypatch, reply, said)
    assert len(fake.judge.calls) == 1
    assert fake.calls[-1]["messages"][0]["content"] == said + discovery_feedback.campus_note()


def test_the_campus_opener_and_the_switch_make_no_call(world, monkeypatch, usage):
    _approve(world)
    fake, _, _ = _campus(world, monkeypatch, _verdict("WRONG"), "[START]")
    assert fake.judge.calls == []
    monkeypatch.setattr(settings, "answer_judge_enabled", False)
    fake, _, _ = _campus(world, monkeypatch, _verdict("WRONG"), "The dog ran")
    assert fake.judge.calls == []
