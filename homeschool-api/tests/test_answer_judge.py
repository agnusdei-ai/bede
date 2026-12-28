"""The verdict comes first, and the reply cannot go against it."""
import asyncio
import json
import re
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import openai
import pytest

import routers.pilot_tutor as tut
from core import sse_utils
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service, answer_judge, discovery_feedback, local_model_slots
from services.adapters.router import FailoverClient
from test_canonical_assessment_api import _reset_rate_limiter, client, world  # noqa: F401
from test_pilot_tutor_stream import _LocalModel, _approve, _url
from services.adapters.openai_compatible_adapter import PIN_MEDIUM
from tests.test_discovery_feedback import _events

ASKED = "Which Supreme Court case established judicial review?"
CARD = ("celebrate_discovery", '{"specific_insight": "you named it", "encouragement": "Well done!"}')
HINT = ("offer_socratic_hint", '{"hint_question": "Which case came in 1803?"}')


_REAL_JUDGE = ai_service._judge_answer  # before conftest's stub


async def _turn(monkeypatch, verdict, said="McCulloch v. Maryland", *, text="", tools=(), asked=ASKED,
                subject=Subject.history, history=None):
    sent, judged = {}, []

    @asynccontextmanager
    async def stream(**kwargs):
        sent.update(kwargs)

        class Stream:
            async def __aiter__(self):
                for event in _events(text, tools):
                    yield event

            async def get_final_message(self):
                raise AttributeError

        yield Stream()

    async def create(**kwargs):
        judged.append({**kwargs, "medium": PIN_MEDIUM.get()})
        if isinstance(verdict, Exception):
            raise verdict
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps({"verdict": verdict}))],
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1))

    monkeypatch.setattr(ai_service._client.messages, "stream", stream)
    monkeypatch.setattr(ai_service._client.messages, "create", create)
    # The verdict goes to the first provider only, so that is the one stubbed.
    monkeypatch.setattr(ai_service._client, "primary_only", lambda: ai_service._client)
    monkeypatch.setattr(ai_service, "_judge_answer", _REAL_JUDGE)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="12", grade_stage=GradeStage.independent, subjects=[subject])
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=subject, child_message=said,
        history=history or [ChatMessage(role="assistant", content=asked)])]
    shown = "".join(c.get("content", "") for c in chunks)
    return shown, [c["tool"] for c in chunks if c["type"] == "tool"], sent["messages"][-1]["content"], judged


@pytest.mark.asyncio
async def test_a_wrong_answer_is_never_affirmed_or_celebrated(monkeypatch):
    shown, tools, note, judged = await _turn(
        monkeypatch, "wrong", text="That’s right—that case set the precedent. Which year was it?", tools=[CARD, HINT])
    assert shown.startswith(discovery_feedback._LINES["en"]["thinking"])
    assert "right—" not in shown and "Which year was it?" in shown
    assert tools == ["offer_socratic_hint"] and "does not hold up" in note
    assert discovery_feedback.NO_VERDICT in note
    assert len(judged) == 1 and "tools" not in judged[0]
    assert judged[0]["medium"]
    assert not PIN_MEDIUM.get()


@pytest.mark.asyncio
async def test_a_wrong_answer_with_nothing_left_to_say_still_gets_help(monkeypatch):
    shown, tools, _, _ = await _turn(monkeypatch, "wrong", text="Well done!", tools=[CARD])
    assert tools == ["offer_socratic_hint"] and "Well done" not in shown


@pytest.mark.asyncio
async def test_a_right_answer_is_taken_further_and_never_hinted_or_doubted(monkeypatch):
    shown, tools, note, _ = await _turn(monkeypatch, "right", "Marbury v. Madison", text="Not quite.", tools=[HINT])
    assert shown.startswith(discovery_feedback._LINES["en"]["thinking"])
    assert "Not quite" not in shown
    assert any(shown.endswith(q) for q in discovery_feedback._LINES["en"]["next"])
    assert tools == [] and "appears to hold up" in note and discovery_feedback.NO_VERDICT in note


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict, words, celebrated", [
    ("partial", "part does not", False), ("unsure", "nobody could tell", False),
    ("open", "no single right answer", True)])
async def test_other_verdicts_say_neither(monkeypatch, verdict, words, celebrated):
    said = "It was the court case where Marshall wrote for them all"
    shown, tools, note, _ = await _turn(monkeypatch, verdict, said, text="Tell me more.", tools=[CARD])
    assert words in note and "Tell me more." in shown
    lines = discovery_feedback._LINES["en"]
    assert not shown.startswith(lines["thinking"])
    assert ("celebrate_discovery" in tools) is celebrated


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [RuntimeError("down"), "perhaps", "not_an_answer"])
async def test_without_a_verdict_the_model_is_told_to_work_it_out(monkeypatch, verdict):
    shown, _, note, _ = await _turn(monkeypatch, verdict, text="Tell me more.")
    assert shown == "Tell me more." and "work out the right answer yourself" in note


@pytest.mark.asyncio
@pytest.mark.parametrize("said, asked", [
    ("[START]", ASKED), ("ok", ASKED), ("hello", ASKED), ("can I have a hint", ASKED), ("um", ASKED),
    ("The king", "Let us read on.")])
async def test_only_an_answer_to_a_question_is_judged(monkeypatch, said, asked):
    assert (await _turn(monkeypatch, "wrong", said, asked=asked, text="Go on."))[3] == []


@pytest.mark.asyncio
async def test_code_settles_a_bare_sum_and_nothing_wider_on_its_own(monkeypatch):
    math = {"subject": Subject.mathematics}
    shown, _, _, judged = await _turn(monkeypatch, "wrong", "12", asked="What is 3 x 4?", text="How?", **math)
    assert judged == [] and "is right" not in shown and "How?" in shown
    shown, _, _, judged = await _turn(monkeypatch, "wrong", "8", asked="What is -3 + 5?", text="Try again.", **math)
    assert len(judged) == 1 and "8 is right" not in shown


def test_the_judge_sees_the_end_of_the_lesson_and_only_known_verdicts_count():
    said = answer_judge.transcript([ChatMessage(role="assistant", content=ASKED)], "x" * 900)
    assert said.startswith("Tutor: Which") and said.count("x") == 600
    assert answer_judge.parse('Here: {"verdict": "right"}') == "right"
    assert [answer_judge.parse(t) for t in ("", "right", '{"verdict": "RIGHTISH"}', '{"verdict": ["right"]}')] == [None] * 4


@pytest.mark.parametrize("text, kept", [
    ("Yes! That is it. Why?", "That is it. Why?"),
    ("You're right that it ended. Who signed it?", "Who signed it?"),
    ("Good start. Who signed it?", "Good start. Who signed it?"),
    ("Right idea to look at dates. Which came first?", "Right idea to look at dates. Which came first?"),
    ("Exactly", ""), ("That's not right. Look again.", "Look again."),
    ("Correct! That treaty changed Europe.", "That treaty changed Europe."),
    ("Yes, and there is more to find in it. What?", "What?")])
def test_an_opening_that_grades_the_answer_is_dropped(text, kept):
    guard = discovery_feedback.OpeningGuard(True)
    assert ("".join(guard.feed(ch) for ch in text) + guard.finish()).strip() == kept


# ── what the combined build adds ────────────────────────────────────────────

def test_the_judge_is_told_an_opinion_is_never_right_or_wrong():
    rules = answer_judge._rules()
    assert "An opinion or a favourite is never right or wrong, at any age." in rules
    assert "favourite part" in rules and 'is always "open"' in rules


@pytest.mark.parametrize("reply", [
    '{"verdict": "right", "note": "praise it"}', '["right"]', '{"answer": "right"}', '{"verdict": 1}',
    '{"verdict": "right"} {"verdict": "wrong"}',
])
def test_only_the_closed_form_is_a_verdict(reply):
    assert answer_judge.parse(reply) is None
    assert answer_judge.parse('```json\n{"verdict": "wrong"}\n```') == "wrong"


INVENTED = ("celebrate_discovery", json.dumps({
    "specific_insight": "You multiplied 80 by 0.25.", "encouragement": "Well done!",
    "next_question": "What would a quarter of 100 be?"}))


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict, said", [
    ("right", "20"), ("open", "20"), ("right", "it's twenty"), ("right", "Marbury v. Madison")])
async def test_a_bare_answer_is_never_given_a_method(monkeypatch, verdict, said):
    shown, tools, _, _ = await _turn(monkeypatch, verdict, said, tools=[INVENTED])
    # The app asks its own Socratic question after a right one, else the stock hint.
    assert tools == ([] if verdict == "right" else ["offer_socratic_hint"])
    assert "multiplied" not in shown and "Well done" not in shown
    assert "quarter of 100" not in shown  # nothing from a refused card is shown


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["right", "open", None])
async def test_a_refused_cards_question_cannot_claim_a_method(monkeypatch, verdict):
    card = ("celebrate_discovery", json.dumps({
        "specific_insight": "you found it", "encouragement": "Well done!",
        "next_question": "You multiplied 80 by 0.25 to get that. Why does that work?"}))
    shown, tools, _, _ = await _turn(monkeypatch, verdict, "20", tools=[card])
    assert tools != ["celebrate_discovery"] and "multiplied" not in shown


@pytest.mark.asyncio
async def test_a_narration_summary_is_fed_back_not_replaced(monkeypatch):
    async def save(*args):
        return {"overall": "sample rubric summary"}

    monkeypatch.setattr(ai_service, "_save_assessment", save)
    _, shown, calls = await _two_rounds(
        monkeypatch, "open", ("", [("assess_narration", "{}")]), ("What happened next?", ()))
    result = calls[1][-1]["content"][0]["content"]
    assert "sample rubric summary" in result and discovery_feedback.NOT_SHOWN not in result
    assert len(calls) == 2 and "What happened next?" in shown


@pytest.mark.asyncio
async def test_a_stated_method_can_still_be_celebrated(monkeypatch):
    _, tools, _, _ = await _turn(monkeypatch, "right", "I halved 80 and then halved it again", tools=[INVENTED])
    assert tools == ["celebrate_discovery"]


def _rounds(monkeypatch, *rounds):
    """Each round is (text, tools), with the provider's own final message."""
    calls = []

    @asynccontextmanager
    async def stream(**kwargs):
        text, tools = rounds[min(len(calls), len(rounds) - 1)]
        calls.append([*kwargs["messages"]])

        class Stream:
            async def __aiter__(self):
                for event in _events(text, tools):
                    yield event

            async def get_final_message(self):
                blocks = [SimpleNamespace(type="text", text=text)] if text else []
                blocks += [SimpleNamespace(type="tool_use", id=f"call_{i}", name=name, input=json.loads(args))
                           for i, (name, args) in enumerate(tools)]
                return SimpleNamespace(content=blocks, stop_reason="tool_use" if tools else "end_turn", usage=None)

        yield Stream()

    return stream, calls


async def _two_rounds(monkeypatch, verdict, *rounds, said="McCulloch v. Maryland", locale="en"):
    stream, calls = _rounds(monkeypatch, *rounds)

    async def judge(*args):
        return verdict

    monkeypatch.setattr(ai_service, "_judge_answer", judge)
    monkeypatch.setattr(ai_service._client.messages, "stream", stream)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="12", grade_stage=GradeStage.independent,
                           subjects=[Subject.history])
    chunks = [json.loads(c) async for c in ai_service.stream_tutor_response(
        config=config, subject=Subject.history, history=[ChatMessage(role="assistant", content=ASKED)],
        child_message=said, locale=locale)]
    return chunks, "".join(c.get("content", "") for c in chunks), calls


@pytest.mark.asyncio
async def test_a_reply_with_nothing_to_show_is_asked_once_more_for_its_own_question(monkeypatch):
    chunks, shown, calls = await _two_rounds(
        monkeypatch, "wrong", ("", [CARD]), ("That's right. When did that case happen?", ()))
    assert len(calls) == 2 and discovery_feedback.NOT_SHOWN in calls[1][-1]["content"][0]["content"]
    assert "When did that case happen?" in shown and "That's right" not in shown
    assert discovery_feedback.line("support", "en") not in shown


@pytest.mark.asyncio
async def test_a_right_answer_gets_the_models_own_question_not_a_stock_one(monkeypatch):
    chunks, shown, calls = await _two_rounds(
        monkeypatch, "right", ("", [HINT]), ("What could the court not do before that case?", ()))
    assert len(calls) == 2 and "whose answer holds up" in calls[1][-1]["content"][0]["content"]
    assert shown.endswith("What could the court not do before that case?")


GRADES = re.compile(r"\b(right|wrong|correct|incorrect|not (?:quite|there|yet|it))\b|es correcto|tienes raz|todav[ií]a no", re.I)


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["right", "wrong", "partial", "unsure"])
@pytest.mark.parametrize("locale", ["en", "es"])
async def test_the_child_is_never_shown_the_verdict(monkeypatch, verdict, locale):
    # Owner, 2026-12-28: a Socratic teacher does not grade each answer.
    for text in ("You're right! What followed from it?", "Not quite. What followed from it?"):
        _, shown, _ = await _two_rounds(monkeypatch, verdict, (text, []), locale=locale)
        assert "What followed from it?" in shown and not GRADES.search(shown), shown


def test_the_opening_line_cannot_give_the_verdict_away():
    import inspect
    assert list(inspect.signature(discovery_feedback.opening).parameters) == ["locale"]
    for locale in discovery_feedback._LINES:
        for said in discovery_feedback._LINES[locale]["thinking"]:
            assert not GRADES.search(said)


def test_a_child_is_not_left_believing_a_false_fact():
    from services.answer_check import Verdict
    for note in (discovery_feedback.turn_note(Verdict(correct=False, said="")),
                 discovery_feedback.turn_note(None), discovery_feedback.turn_note(None, judged="partial")):
        assert "look it up" in note and "tried this same question twice" in note
    assert "never build on it as true" in discovery_feedback.turn_note(Verdict(correct=False, said=""))


def test_bede_never_asks_how_do_you_know():
    from services.answer_check import Verdict
    lines = [q for lines in discovery_feedback._LINES.values() for v in lines.values()
             for q in ((v,) if isinstance(v, str) else v)]
    assert not [q for q in lines if re.search(r"how (do|did) you|c[oó]mo lo", q, re.I)]
    for verdict in (Verdict(correct=True, said=""), Verdict(correct=True, said="12"), None):
        note = discovery_feedback.turn_note(verdict)
        assert discovery_feedback.SOCRATIC_NEXT in note and "ask how they" not in note.lower()


@pytest.mark.asyncio
async def test_the_stock_line_only_after_that_second_try(monkeypatch):
    _, shown, calls = await _two_rounds(monkeypatch, "wrong", ("", [CARD]))
    assert len(calls) == 2 and shown.endswith(discovery_feedback.line("support", "en"))


@pytest.mark.asyncio
async def test_a_reply_with_something_to_show_is_not_asked_again(monkeypatch):
    for verdict, rounds in (("wrong", ("Which year was it?", [CARD])), ("wrong", ("", [HINT])),
                            ("right", ("What followed from it?", [HINT]))):
        _, _, calls = await _two_rounds(monkeypatch, verdict, rounds)
        assert len(calls) == 1


_ENGLISH = [s for v in discovery_feedback._LINES["en"].values() for s in ((v,) if isinstance(v, str) else v)]


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict, rounds, expected", [
    ("wrong", ("", [("offer_socratic_hint", '{"hint_question": "¿En qué año fue?"}')]), ["thinking"]),
    ("right", ("", []), ["thinking", "next"]),
    ("wrong", ("", [CARD]), ["thinking", "support"]),
    ("partial", ("", [CARD]), ["support"]),
])
async def test_every_line_the_app_writes_in_a_spanish_session_is_spanish(monkeypatch, verdict, rounds, expected):
    chunks, shown, _ = await _two_rounds(monkeypatch, verdict, rounds, said="El caso de McCulloch", locale="es")
    spanish = discovery_feedback._LINES["es"]
    for name in expected:
        assert any(option in shown for option in ((spanish[name],) if isinstance(spanish[name], str) else spanish[name]))
    assert not [line for line in _ENGLISH if line.split("{")[0] and line.split("{")[0] in shown]
    for card in (c for c in chunks if c.get("tool") == "offer_socratic_hint"):
        assert "Let me ask" not in card["content"] and "Tell me" not in card["content"]


@pytest.mark.asyncio
async def test_a_slow_verdict_is_given_up(monkeypatch):
    monkeypatch.setattr(answer_judge, "TIMEOUT_SECONDS", 0.05)

    async def late(**kwargs):
        await asyncio.sleep(1)

    client = SimpleNamespace(messages=SimpleNamespace(create=late))
    assert await answer_judge.ask(client, "m", history=[], child_said="19", local=False) is None


@pytest.mark.asyncio
async def test_the_wait_is_not_a_stall_and_a_local_call_holds_a_turn(monkeypatch):
    held = []

    async def slow(**kwargs):
        held.append((local_model_slots.held(), kwargs["temperature"]))
        await asyncio.sleep(0.3)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"verdict": "wrong"}')])

    async def turn():
        yield await answer_judge.ask(SimpleNamespace(messages=SimpleNamespace(create=slow)), "m",
                                     history=[], child_said="19", local=True)

    monkeypatch.setattr("core.config.settings.local_model_slots", 1)
    local_model_slots._reset_for_tests()
    assert [x async for x in sse_utils.with_stall_timeout(turn(), timeout_seconds=0.1)] == ["wrong"]
    assert held == [(True, 0)]


@pytest.mark.asyncio
async def test_the_usage_row_is_labelled_so_it_is_not_counted_as_a_tool_round(monkeypatch):
    seen = []

    async def record(**kwargs):
        seen.append(kwargs["model"])

    monkeypatch.setattr("core.api_usage.record_usage", record)
    await _turn(monkeypatch, "right")
    assert seen == ["claude-sonnet-4-6#judge".replace("claude-sonnet-4-6", ai_service.settings.tutor_model)]


@pytest.mark.asyncio
async def test_the_switch_the_pace_and_the_record(monkeypatch):
    excused, saves = [], []
    monkeypatch.setattr(ai_service.lesson_pace, "excuse", lambda sid, seconds: excused.append(sid))
    for name in [n for n in vars(ai_service) if n.startswith("_record_") and n.endswith("_evidence")]:
        monkeypatch.setattr(ai_service, name, lambda *a, _n=name, **k: saves.append(_n))
    assert len((await _turn(monkeypatch, "wrong", subject=Subject.mathematics))[3]) == 1
    assert len(excused) == 1 and saves == []
    monkeypatch.setattr(ai_service.settings, "answer_judge_enabled", False)
    shown, _, note, judged = await _turn(monkeypatch, "wrong")
    assert judged == [] and "work out the right answer yourself" in note and len(excused) == 1


def _provider_error(kind):
    request = httpx.Request("POST", "http://127.0.0.1/v1/chat/completions")
    if kind == "connection":
        return openai.APIConnectionError(request=request)
    cls, status = {"500": (openai.InternalServerError, 500), "400": (openai.BadRequestError, 400)}[kind]
    return cls("refused", response=httpx.Response(status, request=request), body=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["500", "connection", "400"])
async def test_a_failed_verdict_tries_no_backup_and_leaves_the_reply_where_it_was(monkeypatch, kind):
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

    client = FailoverClient(ai_service.settings.model_copy(update={
        "bede_adapter_order": "local,anthropic", "bede_force_adapter": "",
        "local_llm_base_url": "http://127.0.0.1:1/v1", "anthropic_api_key": "sk-test"}))
    client._built = {name: adapter(name) for name in ("local", "anthropic")}
    monkeypatch.setattr(ai_service, "_client", client)
    monkeypatch.setattr(ai_service, "_judge_answer", _REAL_JUDGE)
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    config = SessionConfig(student_name="Sam", grade="12", grade_stage=GradeStage.independent,
                           subjects=[Subject.history])
    async for _ in ai_service.stream_tutor_response(
            config=config, subject=Subject.history, history=[ChatMessage(role="assistant", content=ASKED)],
            child_message="McCulloch v. Maryland"):
        pass
    assert calls == [("local", "judge"), ("local", "reply")]
    assert client._live_order() == ["local", "anthropic"]


# ── the campus tutor ────────────────────────────────────────────────────────

class _CampusModel(_LocalModel):
    def __init__(self, reply):
        super().__init__()
        self.reply, self.judged = reply, []

    async def create(self, **kwargs):
        self.judged.append(kwargs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps({"verdict": self.reply}))])


def _campus(world, monkeypatch, reply, said):
    fake = _CampusModel(reply)
    monkeypatch.setattr(ai_service.settings, "local_llm_base_url", "http://127.0.0.1:8766/v1")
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


@pytest.mark.parametrize("reply", ["right", "wrong", "partial", "unsure", "open", "nonsense", RuntimeError("down")])
def test_the_campus_turn_judges_on_its_local_client_and_never_calls_an_answer_right(world, monkeypatch, reply):
    _approve(world)
    said = "The dog ran because it was a fish"
    fake, saved, r = _campus(world, monkeypatch, reply, said)
    [call] = fake.judged
    assert call["model"] == ai_service.settings.local_llm_model and said in call["messages"][0]["content"]
    content = fake.calls[-1]["messages"][0]["content"]
    assert content == said + discovery_feedback.campus_note(reply if isinstance(reply, str) else None)
    assert "is correct" not in content and "celebrate_discovery" not in content and '"verified"' not in r.text
    assert ("do not say this answer is right" in content) is (reply in ("wrong", "partial", "unsure"))
    # The record holds the child's own words and nothing of the verdict.
    assert saved[-1]["messages"][0]["content"] == said and "do not say" not in json.dumps(saved) + r.text


def test_the_campus_opener_and_the_switch_make_no_call(world, monkeypatch):
    _approve(world)
    fake, _, _ = _campus(world, monkeypatch, "wrong", "[START]")
    assert fake.judged == []
    monkeypatch.setattr(ai_service.settings, "answer_judge_enabled", False)
    fake, _, _ = _campus(world, monkeypatch, "wrong", "The dog ran")
    assert fake.judged == []


@pytest.mark.asyncio
async def test_the_second_try_saves_nothing_twice(monkeypatch):
    saves = []

    async def record(*args, **kwargs):
        saves.append(1)
        return True

    monkeypatch.setattr(ai_service, "_record_history_evidence", record)
    tool = ("record_history_evidence", '{"domain": "chronology", "outcome": "correct"}')
    _, _, calls = await _two_rounds(monkeypatch, "wrong", ("", [tool]), ("", [tool]))
    assert len(calls) == 2 and len(saves) == 1


# ── The model's own planning is never the reply ─────────────────────────────

PLANNING = ("We need to celebrate their discovery: they correctly reasoned by multiplying 8 by 12 equals 96. "
            "But we must not repeat answer. We should celebrate a real discovery.")


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["right", "wrong", "open"])
async def test_the_models_planning_is_never_shown(monkeypatch, verdict):
    shown, tools, _, _ = await _turn(monkeypatch, verdict, "12, because 8 times 12 is 96", text=PLANNING)
    assert "celebrate" not in shown and "they correctly" not in shown
    assert "?" in shown  # the child is still asked something


@pytest.mark.parametrize("said", [
    PLANNING, "The child has answered 12, so I should ask more.", "Okay, the user is asking about Rome.",
    "I should call offer_socratic_hint here.", "The student's answer is correct."])
def test_planning_is_recognized_however_it_is_split(said):
    guard = discovery_feedback.PlanningGuard()
    assert "".join(guard.feed(c) for c in said) + guard.finish() == "" and guard.dropped


@pytest.mark.parametrize("said", [
    "We need to find how many eights make 96. What could you try?", "Let's read the instructions together. What comes first?",
    "The child in the story gave his coat away. Why?", "We can look at their discovery on the map. Where did they land?",
    "Let me ask one question: what would happen if the river ran dry?", "The student in the parable was tired. What did he do?",
    "Necesitamos encontrar cuántos ochos hay en 96. ¿Qué probarías?", "Good", "What a fine thought"])
def test_words_said_to_the_child_pass_whole(said):
    guard = discovery_feedback.PlanningGuard()
    assert "".join(guard.feed(c) for c in said) + guard.finish() == said
