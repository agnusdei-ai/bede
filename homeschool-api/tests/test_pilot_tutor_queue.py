"""The campus tutor says it is busy, rather than reporting a broken model,
when its turn never gets the model slot (core/sse_utils.QueueWaitTimeout)."""
import core.sse_utils as sse
import routers.pilot_tutor as tut
from core.audit import AuditEvent
from core.config import settings
from services import local_model_slots as slots
from services.adapters.openai_compatible_adapter import OpenAICompatibleClient
from test_canonical_assessment_api import _reset_rate_limiter, client, world  # noqa: F401
from test_pilot_tutor_stream import _approve


def test_a_queued_out_campus_turn_is_not_a_backend_failure(world, monkeypatch):
    _approve(world)
    calls = []

    async def safe(*_args, **_kwargs):
        return None

    monkeypatch.setattr(settings, "local_llm_base_url", "http://127.0.0.1:8766/v1")
    monkeypatch.setattr(settings, "local_model_slots", 1)
    monkeypatch.setattr(sse, "STREAM_QUEUE_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(sse, "STREAM_TURN_TIMEOUT_SECONDS", 5.0)
    monkeypatch.setattr(tut, "_classify_local", safe)
    monkeypatch.setattr(tut, "log_event_nowait", lambda event, **kw: calls.append(event))
    monkeypatch.setattr(tut, "resolve_local_only", lambda: OpenAICompatibleClient(
        base_url="http://127.0.0.1:9/v1", model="stub", model_slots=True))
    slots._reset_for_tests()
    slots._queue._busy = 1  # another learner's reply holds the only slot
    try:
        r = world.client.post(f"/pilot/me/learners/{world.learner_one}/tutoring/chat",
                              json={"child_message": "Sample answer", "subject": "reading"},
                              headers=world.teacher_one.headers)
    finally:
        slots._reset_for_tests()
    assert r.status_code == 200, r.text
    assert sse.busy_message() in r.text
    assert calls == [AuditEvent.MODEL_QUEUE_TIMEOUT]
