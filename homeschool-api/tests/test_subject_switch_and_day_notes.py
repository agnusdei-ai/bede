"""A child's request to change subject, and a parent's day notes.

Two defects from one demo session (owner report, 2026-12-05):

1. The child asked "Can you switch me to math?". Bede answered "Let's
   switch subjects together" and the lesson moved to Science, because
   suggest_next_subject could not name a subject and both apps always
   moved to the next one in order. The tool now takes `next_subject`,
   checked against today's plan here, and both apps honour it
   (sessionStore.nextSubjectIndex, demo App.tsx's subjectAfter).

2. The visitor's "Continuing a lesson from home?" note was
   "Multiplication". It reached every subject's prompt and, because a
   current_unit also emptied every subject's own plan, Language Arts and
   Science were both bent into multiplication lessons. Each subject now
   keeps its own plan, and _DAY_NOTE_SCOPE tells Bede to lead with the
   note only where it belongs.
"""
import json as _json
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest

from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service
from services.ai_service import (
    TUTOR_TOOLS,
    _DAY_NOTE_SCOPE,
    _build_static_prompt,
    _build_subject_prompt,
    _get_catalog_context,
    _next_subject_target,
)
from tests.test_agentic_tool_loop import _FakeStream, _tool_use_events

PLAN = [Subject.morning_time, Subject.language_arts, Subject.science, Subject.mathematics]


def _config(**kw) -> SessionConfig:
    return SessionConfig(student_name="Norah", grade="3", grade_stage=GradeStage.core_mastery,
                         subjects=PLAN, **kw)


# ── 1. The subject the child asked for ──────────────────────────────────────

def test_the_tool_can_name_a_subject_and_a_child_request():
    (tool,) = [t for t in TUTOR_TOOLS if t["name"] == "suggest_next_subject"]
    props = tool["input_schema"]["properties"]
    assert set(props["next_subject"]["enum"]) == {s.value for s in Subject}
    assert "child_asked" in props["reason"]["enum"]
    assert "next_subject" not in tool["input_schema"]["required"]


@pytest.mark.parametrize("raw,expected", [
    ("mathematics", Subject.mathematics),
    ("language_arts", Subject.language_arts),
    ("science", None),          # the current subject
    ("history", None),          # not in today's plan
    ("algebra", None),          # not a subject at all
    (None, None),               # left out: next in order, as before
])
def test_only_another_subject_in_todays_plan_is_used(raw, expected):
    assert _next_subject_target(raw, _config(), Subject.science) is expected


async def _turn(tool_input):
    @asynccontextmanager
    async def fake(**kwargs):
        yield _FakeStream(list(_tool_use_events("t1", "suggest_next_subject", tool_input)), "tool_use")

    chunks = []
    with patch.object(ai_service, "log_event_nowait", lambda *a, **k: None), \
         patch.object(ai_service._client.messages, "stream", side_effect=fake):
        async for chunk in ai_service.stream_tutor_response(
            config=_config(), subject=Subject.science, history=[],
            # Worded so the app leaves it to the model (services/subject_requests.py).
            child_message="I'm not sure that's the case. I was hoping for numbers.",
        ):
            chunks.append(_json.loads(chunk))
    return [c for c in chunks if c["type"] == "subject_complete"]


@pytest.mark.asyncio
async def test_the_real_turn_sends_the_named_subject_to_the_app():
    (chunk,) = await _turn({"reason": "child_asked", "next_subject": "mathematics",
                            "message": "Let's go to Mathematics."})
    assert chunk["next_subject"] == "mathematics" and chunk["reason"] == "child_asked"


@pytest.mark.asyncio
async def test_a_subject_outside_todays_plan_is_never_sent():
    (chunk,) = await _turn({"reason": "child_asked", "next_subject": "history", "message": "On we go."})
    assert "next_subject" not in chunk


def test_bede_is_told_to_name_the_subject_it_moves_to():
    static = _build_static_prompt(_config())
    assert "`next_subject`" in static and "`child_asked`" in static
    assert "never announce one subject and move to another" in static
    assert "is not in today's plan, say so kindly" in static


# ── 2. The parent's day note belongs to one subject ────────────────────────

def test_a_current_unit_no_longer_empties_every_subjects_plan():
    with_note = _config(current_unit="Multiplication")
    for subject in (Subject.science, Subject.language_arts, Subject.mathematics):
        plan = _get_catalog_context(_config(), subject)
        assert plan, subject
        assert _get_catalog_context(with_note, subject) == plan, subject


@pytest.mark.asyncio
async def test_every_subject_is_told_where_the_note_belongs():
    config = _config(current_unit="Multiplication", lesson_focus="times tables")
    science = await _build_subject_prompt(config, Subject.science)
    assert "Current unit of study: Multiplication" in science
    assert _DAY_NOTE_SCOPE in science
    assert "do not bend it toward the note" in _DAY_NOTE_SCOPE
    assert "multiplication belongs to Mathematics" in _DAY_NOTE_SCOPE
    # The science plan itself is still there beside the note.
    assert _get_catalog_context(config, Subject.science).strip() in science


@pytest.mark.asyncio
async def test_no_note_no_scope_line():
    assert _DAY_NOTE_SCOPE not in await _build_subject_prompt(_config(), Subject.science)
