"""Emailing the session notes is off unless chosen (owner ruling 2026-12-05,
docs/DECISIONS.md entry 53). The notes describe a child's lesson and leave
the computer for Resend; safety alerts are a separate path and unchanged."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from core.config import Settings, settings
from models.schemas import ChatMessage, EmailSummaryRequest, Subject
from routers import tutor

REPO = Path(__file__).resolve().parents[2]


def _request() -> EmailSummaryRequest:
    return EmailSummaryRequest(
        email="parent@example.com",
        session_config={"student_name": "Sam", "grade": "4", "grade_stage": "3-5",
                        "subjects": [Subject.living_books]},
        conversation_history=[ChatMessage(role="user", content="Hi")],
        subjects_completed=[], duration_minutes=15,
    )


def test_a_new_configuration_has_it_off():
    assert Settings.model_fields["session_notes_email_enabled"].default is False
    compose = (REPO / "docker-compose.yml").read_text()
    assert "SESSION_NOTES_EMAIL_ENABLED=${SESSION_NOTES_EMAIL_ENABLED:-false}" in compose


@pytest.mark.asyncio
async def test_off_refuses_before_any_summary_is_written(monkeypatch):
    monkeypatch.setattr(settings, "session_notes_email_enabled", False)
    summary = AsyncMock(return_value="notes")
    send = AsyncMock(return_value=True)
    with patch.object(tutor, "generate_session_summary", summary), patch.object(tutor, "send_email", send):
        with pytest.raises(HTTPException) as caught:
            await tutor.email_summary(_request(), request=None, auth={"role": "parent"}, db=None)
    assert caught.value.status_code == 403
    assert caught.value.detail == "session_notes_email_off"
    summary.assert_not_called()
    send.assert_not_called()


@pytest.mark.asyncio
async def test_on_sends_as_before_once_the_pause_is_lifted(monkeypatch):
    monkeypatch.setattr(tutor, "SESSION_NOTES_EMAIL_PAUSED", False)
    monkeypatch.setattr(settings, "session_notes_email_enabled", True)
    with (
        patch.object(tutor, "generate_session_summary", AsyncMock(return_value="notes")),
        patch.object(tutor, "send_email", AsyncMock(return_value=True)) as send,
        patch.object(tutor, "log_event", AsyncMock()),
        patch.object(tutor, "audit_from_request", return_value={"ip": "t", "user_agent": "t"}),
    ):
        result = await tutor.email_summary(_request(), request=None, auth={"role": "parent"}, db=None)
    assert result == {"sent": True}
    send.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,configured,expected", [
    (False, True, False), (True, False, False), (True, True, True),
])
async def test_the_summary_screen_is_told_whether_to_offer_the_form(monkeypatch, enabled, configured, expected):
    monkeypatch.setattr(settings, "session_notes_email_enabled", enabled)
    monkeypatch.setattr(tutor, "email_configured", lambda: configured)
    assert await tutor.email_summary_enabled(auth={"role": "parent"}) == {"enabled": False}  # paused
    monkeypatch.setattr(tutor, "SESSION_NOTES_EMAIL_PAUSED", False)
    assert await tutor.email_summary_enabled(auth={"role": "parent"}) == {"enabled": expected}


def test_keeping_everything_on_this_computer_forces_it_off(monkeypatch):
    s = Settings(
        bede_offline_installation=True, uvicorn_loop="asyncio",
        local_llm_base_url="http://localhost:11434/v1", anthropic_api_key="",
        openai_api_key="", mistral_api_key="", session_notes_email_enabled=True,
        database_url="postgresql+asyncpg://u:p@db/bede",
    )
    assert s.session_notes_email_enabled is False


def test_an_explicit_choice_already_in_env_survives_a_setup_rerun():
    """The wizard rewrites only the settings it decides and keeps every
    other .env line, so a family that turned this on keeps it."""
    wizard = (REPO / "scripts" / "setup_wizard" / "wizard.py").read_text()
    decided = re.search(r"_DECIDED_BY_THE_WIZARD = frozenset\(\{(.*?)\}\)", wizard, re.DOTALL).group(1)
    assert "SESSION_NOTES_EMAIL_ENABLED" not in decided
    assert "SESSION_NOTES_EMAIL_ENABLED" not in (REPO / "setup.sh").read_text()


def test_safety_alerts_do_not_read_this_setting():
    for path in ("services/safeguarding_alerts.py", "core/audit.py", "services/email_service.py"):
        assert "session_notes_email_enabled" not in (REPO / "homeschool-api" / path).read_text(), path


def test_the_public_demo_keeps_its_one_notes_email():
    render = (REPO / "render.yaml").read_text()
    assert re.search(r"key: SESSION_NOTES_EMAIL_ENABLED\n\s+value: \"true\"", render)
