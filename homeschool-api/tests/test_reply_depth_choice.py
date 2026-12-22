"""Who may shift how long Bede thinks, and the ceiling (owner, 2026-12-14): the
parent chooses Automatic, Quicker or Deeper; the learner may choose for their own
sitting unless the parent switched that off; nothing passes medium. The wiring is
checked through the real route and stream, with the level read where the adapter
reads it."""
from __future__ import annotations

import inspect

import pytest

from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest
from services import ai_service


def _cfg(**over):
    return SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                         subjects=[Subject.history], **over)


def test_the_parent_choice_is_three_way_and_cleaned_never_rejected():
    assert _cfg().reply_depth == "auto" and _cfg().student_reply_choice is True
    assert _cfg(reply_depth="quicker").reply_depth == "quicker"
    assert _cfg(reply_depth="high").reply_depth == "auto"
    # The earlier on/off switch still means Deeper, and the two stay in step.
    assert _cfg(deeper_replies=True).reply_depth == "deeper"
    assert _cfg(reply_depth="deeper").deeper_replies is True
    assert _cfg(reply_depth="quicker", deeper_replies=True).deeper_replies is False


@pytest.mark.parametrize("sent, kept", [("quicker", "quicker"), ("deeper", "deeper"), ("high", None),
                                        ("medium", None), (None, None), ("", None)])
def test_the_learners_choice_is_only_quicker_or_deeper(sent, kept):
    req = TutorRequest(session_config=_cfg(), current_subject=Subject.history, child_message="hi",
                       reply_depth=sent)
    assert req.reply_depth == kept


def test_the_route_passes_the_learners_choice_and_the_stream_reads_the_permission():
    from routers import tutor
    assert "child_reply_depth=req.reply_depth" in inspect.getsource(tutor)
    src = inspect.getsource(ai_service.stream_tutor_response)
    assert "child_choice=child_reply_depth if config.student_reply_choice else None" in src
    assert "parent_quicker=config.reply_depth == reasoning_policy.QUICKER" in src
