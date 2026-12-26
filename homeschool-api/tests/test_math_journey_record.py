"""The grade 3 equal-groups lesson, traced from the child's answers to what the
adult sees: three answers through the real tutor loop into a real database,
each turn sent twice (a reconnect retry), then the parent's own reads.

The model is a stub, so this proves wiring and records, not teaching quality.
"""
import json
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from core.database import DiagnosticEvidenceLog, MasteryProfile, SkillActivityLog
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service, turn_replay
from services.diagnostic import get_mastery_summary
from services.diagnostic.activity import summarize
from tests.test_agentic_tool_loop import _multi_round_stream, _text_events, _tool_use_events

pytestmark = pytest.mark.asyncio

NAME = "Journey Sample"
SKILL = "oa.multiplication_facts"
CONFIG = SessionConfig(student_name=NAME, grade="3", grade_stage=GradeStage.core_mastery,
                       subjects=[Subject.mathematics])
FIRST = "What is 3 groups of 4?"
SECOND = "What is 5 groups of 6?"
HINT = "\N{LEFT-POINTING MAGNIFYING GLASS} Let me ask it this way: Count 4, then 4 more. Then what?"


@pytest_asyncio.fixture
async def db(demo_db):
    turn_replay._reset_for_tests()
    async with demo_db() as session:
        yield session


def _history(*turns):
    return [ChatMessage(role=r, content=c) for r, c in turns]


AFTER_HINT = _history(("assistant", FIRST), ("user", "7"), ("assistant", HINT))
AFTER_HELP = _history(("assistant", FIRST), ("user", "7"), ("assistant", HINT),
                      ("user", "12"), ("assistant", "Yes, 12 is right. " + SECOND))


async def _turn(db, child, history, outcome, turn_id, drawing=None):
    """One turn in which the stub model records `outcome`, whatever is true."""
    fake, _ = _multi_round_stream([(list(_tool_use_events(
        "t1", "record_skill_evidence",
        {"probe_id": f"probe.{SKILL}", "outcome": outcome, "confidence": 1.0},
    )) + list(_text_events("Let us go on.")), "end_turn")])
    with patch.object(ai_service._client.messages, "stream", side_effect=fake):
        async for _chunk in ai_service.stream_tutor_response(
            config=CONFIG, subject=Subject.mathematics, history=history, child_message=child,
            db=db, role="child", drawing_image=drawing,
            evidence_gate=turn_replay.gate_for(f"child:{NAME}", turn_id),
        ):
            pass


async def _record(db):
    mastery = await get_mastery_summary(db, NAME, "mathematics")
    work = await summarize(db, NAME)
    count = lambda model: db.scalar(select(func.count()).select_from(model))
    return mastery, work, await count(SkillActivityLog), await count(DiagnosticEvidenceLog)


async def _assistance(db):
    skills = (await summarize(db, NAME))["skills"]
    return {k: skills[0][k] for k in ("unaided", "with_a_hint", "with_help") if skills[0][k]} if skills else {}


async def test_the_journey_records_each_answer_once_and_truthfully(db):
    # The model claims "correct" every time. The record follows the answers.
    steps = (
        ("7", _history(("assistant", FIRST)), "t-1"),
        ("12", AFTER_HINT, "t-2"),
        ("30", AFTER_HELP, "t-3"),
    )
    observed = []
    for child, history, turn_id in steps:
        for _attempt in range(2):  # the tablet's retry of the same turn
            await _turn(db, child, history, "correct", turn_id)
        row = await db.scalar(select(MasteryProfile))
        _, _, ledger, log = await _record(db)
        observed.append((row.evidence_count, ledger, log))
    assert observed == [(1, 0, 1), (2, 1, 2), (3, 2, 3)]
    assert await _assistance(db) == {"with_help": 1, "unaided": 1}
    mastery, work, _, _ = await _record(db)
    assert mastery["calibration"] is True and mastery["evidence_count"] == 3
    assert work["total"] == 2


async def test_a_wrong_answer_the_model_calls_right_is_no_completed_work(db):
    await _turn(db, "7", _history(("assistant", FIRST)), "correct", "t-1")
    mastery, work, ledger, log = await _record(db)
    assert (ledger, log, work["total"]) == (0, 1, 0)
    levels = [s["level"] for d in mastery["domains"] for s in d["skills"] if s["skill_id"] == SKILL]
    assert levels == ["gap"]


async def test_a_right_answer_the_model_calls_wrong_is_counted(db):
    await _turn(db, "12", _history(("assistant", FIRST)), "incorrect", "t-1")
    assert await _assistance(db) == {"unaided": 1}


async def test_a_request_for_help_before_the_answer_is_not_on_their_own(db):
    history = _history(("assistant", FIRST), ("user", "I don't know"),
                       ("assistant", "Picture three plates with four on each."))
    await _turn(db, "12", history, "correct", "t-1")
    assert await _assistance(db) == {"with_help": 1}


@pytest.mark.parametrize("said", ["[CONTINUE]", "[START]", "g", "um"])
async def test_silence_and_stray_sounds_record_nothing(db, said):
    await _turn(db, said, _history(("assistant", FIRST)), "correct", "t-1")
    _, _, ledger, log = await _record(db)
    assert (ledger, log) == (0, 0)


async def test_a_drawing_with_no_words_still_records(db):
    await _turn(db, "um", _history(("assistant", "Draw 3 groups of 4.")), "correct", "t-1",
                drawing="data:image/png;base64,iVBORw0KGgo=")
    _, _, ledger, log = await _record(db)
    assert (ledger, log) == (1, 1)


async def test_a_drawn_answer_after_a_hint_is_not_on_their_own(db):
    await _turn(db, "[Drawing]", AFTER_HINT, "correct", "t-1", drawing="data:image/png;base64,iVBORw0KGgo=")
    assert await _assistance(db) == {"with_help": 1}


@pytest.mark.parametrize("said", ["what?", "ok", "I don't get the ten part", "help, what's the nearest ten?"])
async def test_a_reply_that_is_no_answer_never_turns_a_right_rounded_answer_wrong(db, said):
    history = _history(("assistant", "Round to the nearest ten. What is 14 + 9?"), ("user", said),
                       ("assistant", "What is 14 + 9?"))
    await _turn(db, "20", history, "correct", "t-1")
    _, _, ledger, _ = await _record(db)
    assert ledger == 1  # the model's "correct" stands


@pytest.mark.parametrize("said", ["what?", "ok", "wait", "what is a ten?", "I don't get the ten part"])
async def test_a_hint_still_counts_after_a_reply_that_is_no_answer(db, said):
    history = _history(("assistant", FIRST), ("assistant", HINT), ("user", said), ("assistant", FIRST))
    await _turn(db, "12", history, "correct", "t-1")
    assert await _assistance(db) == {"with_help": 1}
