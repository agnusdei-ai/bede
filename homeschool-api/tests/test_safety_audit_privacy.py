import asyncio
import json
import re

import pytest
from starlette.requests import Request

from core.audit import AuditEvent
from models.schemas import GradeStage, SandboxDemoChatRequest, SessionConfig, Subject, TutorRequest
from routers import sandbox, tutor
from services import email_service, moderation, safeguarding_alerts


def request():
    return Request({"type": "http", "client": ("127.0.0.1", 1), "headers": []})


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["pattern", "moderation", "picture"])
async def test_tutor_safeguarding_audit_omits_content_but_alert_is_unchanged(monkeypatch, source):
    message = "private message marker"
    events, sent, tasks = [], [], []

    async def audit(event, **kwargs):
        events.append((event, kwargs))

    async def send(student, timestamp, excerpt, **kwargs):
        sent.append((student, excerpt, kwargs))
        return True

    async def classify(*args, **kwargs):
        return {
            "flagged": source == "moderation",
            "categories": ["self_harm"] if source == "moderation" else [],
            "confidence": "high", "should_block": source == "moderation",
        }

    async def file_check(image, locale):
        return image, None

    async def screen(*args):
        return "picture refused", "self-harm"

    monkeypatch.setattr(tutor, "log_event", audit)
    monkeypatch.setattr(tutor, "log_event_nowait", lambda *args, **kwargs: None)
    monkeypatch.setattr(tutor, "run_in_background", lambda coro: tasks.append(asyncio.create_task(coro)))
    monkeypatch.setattr(tutor, "check_safeguarding", lambda text, asked=None: source == "pattern")
    monkeypatch.setattr(tutor, "classify_child_message", classify)
    monkeypatch.setattr(tutor, "_check_lesson_file", file_check)
    monkeypatch.setattr(tutor, "_screen_lesson_picture", screen)
    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_distress_alert", send)
    monkeypatch.setattr(safeguarding_alerts.settings, "parent_email", "parent@example.test")
    monkeypatch.setattr(safeguarding_alerts.settings, "bede_location_id", "")
    req = TutorRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.science, child_message=message, conversation_history=[],
        drawing_image="sample-image" if source == "picture" else None,
    )
    response = await tutor.chat(req, request(), auth={"role": "parent"}, db=None)
    chunks = [json.loads(chunk) async for chunk in response.body_iterator]
    await asyncio.gather(*tasks)

    [detail] = [kw["detail"] for event, kw in events if event == AuditEvent.SAFEGUARDING]
    assert detail == f"trigger={source}" + (" category=self-harm" if source == "picture" else "")
    assert message not in detail
    assert sent[0][1] == ("[picture: self-harm]" if source == "picture" else message)
    assert sent[0][2]["to_address"] == "parent@example.test"
    assert chunks[-1]["type"] == "done"
    assert chunks[0]["content"] == ("picture refused" if source == "picture" else tutor.safeguarding_response("en"))


@pytest.mark.asyncio
async def test_sandbox_demo_safeguarding_audit_omits_message(monkeypatch):
    from services import ai_service

    events = []

    async def claim(code):
        return True

    async def audit(event, **kwargs):
        events.append((event, kwargs))

    monkeypatch.setattr(sandbox, "demo_code_claim_message", claim)
    monkeypatch.setattr(ai_service, "check_safeguarding", lambda text, asked=None: True)
    monkeypatch.setattr(sandbox, "log_event", audit)
    response = await sandbox.demo_chat(
        SandboxDemoChatRequest(message="private message marker"), request(),
        auth={"role": "demo_code", "code": "sample"},
    )
    chunks = [json.loads(chunk) async for chunk in response.body_iterator]
    assert events[0][0] == AuditEvent.SAFEGUARDING
    assert events[0][1]["detail"] == "trigger=pattern source=sandbox_demo"
    assert chunks == [
        {"type": "text", "content": sandbox.safeguarding_response("en")},
        {"type": "done"},
    ]


@pytest.mark.asyncio
async def test_classifier_cannot_put_message_in_category_audit(monkeypatch):
    events = []

    async def audit(event, **kwargs):
        events.append((event, kwargs))

    async def classify(*args, **kwargs):
        return {"flagged": True, "categories": ["violence", "private message marker"],
                "confidence": "high", "should_block": True}

    monkeypatch.setattr(tutor, "log_event", audit)
    monkeypatch.setattr(tutor, "log_event_nowait", lambda *args, **kwargs: None)
    monkeypatch.setattr(tutor, "check_safeguarding", lambda text, asked=None: False)
    monkeypatch.setattr(tutor, "classify_child_message", classify)
    req = TutorRequest(session_config=SessionConfig(student_name="Sam", grade="4",
                                                    grade_stage=GradeStage.core_mastery),
                       current_subject=Subject.science, child_message="private message marker",
                       conversation_history=[])
    response = await tutor.chat(req, request(), auth={"role": "parent"}, db=None)
    chunks = [json.loads(chunk) async for chunk in response.body_iterator]
    [detail] = [kw["detail"] for event, kw in events if event == AuditEvent.MODERATION_FLAGGED]
    assert detail == "categories=violence confidence=high blocked=True"
    assert chunks[0]["content"] == tutor.moderation_redirect_response("en")


def test_audit_categories_match_classifier_prompt():
    categories = set(re.findall(r"^- ([a-z_]+):", moderation._SYSTEM_PROMPT, re.MULTILINE))
    assert categories == moderation.AUDIT_CATEGORIES
    assert len(categories) == 9


@pytest.mark.asyncio
async def test_classifier_failure_log_omits_exception_message(monkeypatch, caplog):
    from services import ai_service

    class Messages:
        async def create(self, **kwargs):
            raise RuntimeError("private message marker")

    class Client:
        messages = Messages()

    monkeypatch.setattr(ai_service, "_client", Client())
    result = await moderation.classify_child_message("private message marker")
    assert result == moderation.unavailable("error")
    assert result["should_block"] is True
    assert "RuntimeError" in caplog.text
    assert "private message marker" not in caplog.text
