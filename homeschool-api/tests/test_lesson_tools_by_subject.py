"""A local model is offered only the tools the app accepts in this lesson."""
import pytest

from models.schemas import Subject
from services import ai_service
from services.adapters import router
from services.adapters.openai_compatible_adapter import THINK_LONGER, _build_request

ALL = [t["name"] for t in ai_service.TUTOR_TOOLS]


def _names(subject):
    return {t["name"] for t in ai_service._tools_for(subject)}


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setattr(router, "current_primary_adapter", lambda *a: "local")


def test_every_subject_bound_tool_exists():
    assert set(ai_service._tool_subjects()) <= set(ALL)


def test_every_evidence_tool_is_bound_to_a_subject_and_reaches_it(local):
    for name in (n for n in ALL if n.startswith("record_")):
        subjects = ai_service._tool_subjects()[name]
        assert subjects and all(name in _names(s) for s in subjects)


def test_a_math_lesson_keeps_its_own_tools_and_drops_the_rest(local):
    names = _names(Subject.mathematics)
    assert {"record_skill_evidence", "invite_practice", "offer_socratic_hint",
            "invite_handwriting", "suggest_next_subject"} <= names
    assert not {"record_music_evidence", "invite_logic_practice"} & names
    assert len(names) < len(ALL) / 2


def test_a_cloud_provider_keeps_every_tool(monkeypatch):
    monkeypatch.setattr(router, "current_primary_adapter", lambda *a: "anthropic")
    assert _names(Subject.mathematics) == set(ALL)


def test_gpt_oss_thinks_briefly_on_a_lesson_turn():
    tools = [{"name": "t", "description": "d", "input_schema": {"type": "object"}}]
    kwargs = {"messages": [{"role": "user", "content": "hi"}]}
    assert _build_request("gpt-oss:20b", {**kwargs, "tools": tools})["reasoning_effort"] == "low"
    assert "reasoning_effort" not in _build_request("gpt-oss:20b", kwargs)
    assert "reasoning_effort" not in _build_request("ministral-3:3b", {**kwargs, "tools": tools})


def test_a_local_model_that_is_not_configured_changes_nothing(monkeypatch):
    """The default order names `local` first even for a family with only a cloud key."""
    monkeypatch.setattr(router.provider_state, "effective_order", lambda order: order)
    monkeypatch.setattr(router, "_is_configured", lambda name, settings: name == "anthropic")
    assert _names(Subject.mathematics) == set(ALL)


def test_the_parents_switch_gives_longer_thought_and_room_to_answer():
    tools = [{"name": "t", "description": "d", "input_schema": {"type": "object"}}]
    kwargs = {"messages": [{"role": "user", "content": "hi"}], "tools": tools, "max_tokens": 500}
    THINK_LONGER.set(True)
    try:
        longer = _build_request("gpt-oss:20b", kwargs)
    finally:
        THINK_LONGER.set(False)
    usual = _build_request("gpt-oss:20b", kwargs)
    assert (longer["reasoning_effort"], longer["max_tokens"]) == ("medium", 2000)
    assert (usual["reasoning_effort"], usual["max_tokens"]) == ("low", 500)
