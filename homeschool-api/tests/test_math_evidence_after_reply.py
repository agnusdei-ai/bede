"""A local model rarely calls record_skill_evidence, so the exchange is asked about after the reply."""
import asyncio
from types import SimpleNamespace

import pytest

from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service

CONFIG = SessionConfig(student_name="Ava", grade="3", grade_stage=GradeStage.core_mastery,
                       subjects=[Subject.mathematics])
SEEN = {}


def _answer(monkeypatch, text):
    async def create(**kwargs):
        SEEN.update(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])

    monkeypatch.setattr(ai_service, "_client", SimpleNamespace(messages=SimpleNamespace(create=create)))


def _check(monkeypatch, text):
    _answer(monkeypatch, text)
    return asyncio.run(ai_service._math_evidence_in(CONFIG, "What is 6 times 7?", "42"))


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
    asyncio.run(ai_service._save_math_evidence_after_reply(CONFIG, "q", "a", None, None))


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
    asyncio.run(ai_service._save_math_evidence_after_reply(CONFIG, "What is 6 times 7?", "42", None, None))
    assert saved == [{"probe_id": "probe.oa.multiplication_facts", "outcome": "correct"}]


@pytest.mark.parametrize("analogy", [None, "", "None", "null", "n/a"])
def test_a_hint_card_never_reads_none(analogy):
    card = ai_service._process_tool_use("offer_socratic_hint", {"hint_question": "How many in one basket?", "analogy": analogy})
    assert "None" not in card and "null" not in card and "n/a" not in card
