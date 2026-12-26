"""A local model rarely calls record_skill_evidence, so the exchange is asked about after the reply."""
import asyncio
from types import SimpleNamespace

import pytest

from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service

CONFIG = SessionConfig(student_name="Ava", grade="3", grade_stage=GradeStage.core_mastery,
                       subjects=[Subject.mathematics])
SEEN = {}


def _answer(monkeypatch, text):
    async def create(**kwargs):
        SEEN.update(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])

    monkeypatch.setattr(ai_service, "_client", SimpleNamespace(messages=SimpleNamespace(create=create)))


def _turns(*turns):
    return [ChatMessage(role=role, content=content) for role, content in turns]


ASKED = _turns(("assistant", "What is 6 times 7?"))


def _check(monkeypatch, text, history=ASKED, said="42"):
    _answer(monkeypatch, text)
    return asyncio.run(ai_service._math_evidence_in(CONFIG, history, said))


def test_a_listed_skill_is_kept_and_the_constitution_leads_the_prompt(monkeypatch):
    found = _check(monkeypatch, '{"probe_id": "probe.oa.multiplication_facts", "outcome": "correct"}')
    assert found == {"probe_id": "probe.oa.multiplication_facts", "outcome": "correct"}
    assert SEEN["system"].startswith(ai_service._constitution_preamble())


@pytest.mark.parametrize("text", [
    '{"probe_id": "none", "outcome": "incorrect"}',
    '{"probe_id": "probe.made.up", "outcome": "correct"}',
    '{"probe_id": "probe.oa.multiplication_facts", "outcome": "brilliant"}',
    '{"outcome": "correct"}', '[1, 2]', 'no idea', '',
])
def test_anything_else_records_nothing(monkeypatch, text):
    assert _check(monkeypatch, text) is None


def test_a_failed_check_never_raises(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("model down")

    monkeypatch.setattr(ai_service, "_math_evidence_in", boom)
    asyncio.run(ai_service._save_math_evidence_after_reply(CONFIG, ASKED, "a", None, None))


def test_what_is_found_is_saved_once(monkeypatch):
    import core.database

    saved = []

    class Session:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *exc):
            return False

    async def record(db, demo_code, config, subject, tool_input, session_id=None):
        saved.append(tool_input)
        return True

    monkeypatch.setattr(core.database, "AsyncSessionLocal", Session)
    monkeypatch.setattr(ai_service, "_record_skill_evidence", record)
    _answer(monkeypatch, '{"probe_id": "probe.oa.multiplication_facts", "outcome": "correct"}')
    asyncio.run(ai_service._save_math_evidence_after_reply(CONFIG, ASKED, "42", None, None))
    assert saved == [{"probe_id": "probe.oa.multiplication_facts", "outcome": "correct"}]


@pytest.mark.parametrize("analogy", [None, "", "None", "null", "n/a"])
def test_a_hint_card_never_reads_none(analogy):
    card = ai_service._process_tool_use("offer_socratic_hint", {"hint_question": "How many in one basket?", "analogy": analogy})
    assert "None" not in card and "null" not in card and "n/a" not in card


RIGHT = '{"helped": false, "probe_id": "probe.oa.multiplication_facts", "outcome": "correct"}'


def test_a_right_answer_after_help_is_never_recorded_as_alone(monkeypatch):
    asked = _turns(("assistant", "What is 6 times 7?"), ("user", "Can I have a hint?"), ("assistant", "Try 6 times 6."))
    assert _check(monkeypatch, RIGHT, asked)["outcome"] == "hint_dependent"
    assert _check(monkeypatch, RIGHT.replace("false", "true"))["outcome"] == "hint_dependent"
    assert _check(monkeypatch, RIGHT)["outcome"] == "correct"


def test_a_wrong_answer_after_help_stays_wrong(monkeypatch):
    wrong = RIGHT.replace("false", "true").replace('"correct"', '"incorrect"')
    # "41" really is wrong; code checks the arithmetic and would count a
    # right answer the model called wrong.
    assert _check(monkeypatch, wrong, said="41")["outcome"] == "incorrect"


@pytest.mark.parametrize("said", ["Can I have a hint?", "please help me", "¿Me das una pista?", "I still don't get it", "no sé"])
def test_asking_for_help_records_nothing_and_asks_no_model(monkeypatch, said):
    SEEN.clear()
    assert _check(monkeypatch, RIGHT, said=said) is None
    assert not SEEN


def test_an_answer_that_mentions_help_is_still_looked_at(monkeypatch):
    assert _check(monkeypatch, RIGHT, said="I helped myself and got 42")["outcome"] == "correct"


def test_the_check_is_pinned_to_medium():
    from services.adapters.openai_compatible_adapter import PIN_MEDIUM, _build_request

    kwargs = {"messages": [{"role": "user", "content": "hi"}]}
    PIN_MEDIUM.set(True)
    try:
        assert _build_request("gpt-oss:20b", kwargs)["reasoning_effort"] == "medium"
    finally:
        PIN_MEDIUM.set(False)


@pytest.mark.parametrize("history,said,model,recorded", [
    (ASKED, "41", "correct", "incorrect"),
    (ASKED, "41", "partial", "incorrect"),
    (ASKED, "42", "incorrect", "correct"),
    (_turns(("assistant", "What is 6 times 7?"), ("user", "41"),
            ("assistant", ai_service._HINT_CARD_PREFIX + " Try six sevens.")), "42", "correct", "hint_dependent"),
])
def test_code_checked_arithmetic_and_hints_outrank_the_model(monkeypatch, history, said, model, recorded):
    text = '{"helped": false, "probe_id": "probe.oa.multiplication_facts", "outcome": "%s"}' % model
    assert _check(monkeypatch, text, history=history, said=said)["outcome"] == recorded


@pytest.mark.parametrize("history,said", [
    (_turns(("assistant", "How many tens are in 12 + 8?")), "2"),
    (_turns(("assistant", "What is 3 x 10?")), "3 tens, thirty"),
    (_turns(("assistant", "Round to the nearest ten. What is 47 + 36?")), "80"),
    (_turns(("assistant", "Multiply your answer by 10."), ("assistant", "What is 3 + 4?")), "70"),
    (_turns(("assistant", "First add 2 to each number."), ("user", "[CONTINUE]"),
            ("assistant", "What is 3 + 4?")), "11"),
    (_turns(("assistant", "What is 13 ÷ 4?")), "3"),
])
def test_beyond_a_bare_sum_the_models_correct_is_never_stored_as_wrong(monkeypatch, history, said):
    assert _check(monkeypatch, RIGHT, history=history, said=said)["outcome"] == "correct"


@pytest.mark.parametrize("asked,said", [
    ("Round to the nearest ten. What is 47 + 36?", "83"),
    ("What is 47 + 36?", "83, because that is what I got"),
])
def test_beyond_a_bare_exchange_the_models_wrong_stands(monkeypatch, asked, said):
    wrong = RIGHT.replace('"correct"', '"incorrect"')
    found = _check(monkeypatch, wrong, history=_turns(("assistant", asked)), said=said)
    assert found["outcome"] == "incorrect"
