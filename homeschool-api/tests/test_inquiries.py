"""Business inquiry delivery is independent of demo auth and never an open relay."""
import re
from pathlib import Path
from typing import get_args
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from models.inquiries import GradeBand, InquiryRequest
from routers import inquiries
from services import email_service, inquiry_service


def payload(audience="homeschool"):
    value = {
        "audience": audience, "name": "Test Owner", "email": "owner@example.org",
        "role": "Parent / guardian", "learners": 3, "grades": ["K–2", "3–5"],
        "interests": ["Plan and pricing", "Implementation"],
        "timing": "Next school term", "deployment": "Need guidance", "consent": True,
    }
    if audience != "homeschool":
        value.update(organization="Sample Learning Community", educators=4, sites=1)
    if audience == "coop":
        value["families"] = 12
    return value


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(inquiries.router)
    monkeypatch.setattr(inquiries, "inquiry_configured", lambda audience: True)
    return TestClient(app)


@pytest.mark.parametrize("audience", ["homeschool", "coop", "charter_school"])
def test_each_audience_can_send_without_demo_auth(client, monkeypatch, audience):
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(inquiries, "send_inquiry", send)
    response = client.post("/inquiries", json=payload(audience))
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert send.await_args.args[0].audience == audience


@pytest.mark.parametrize("changes", [
    {"audience": "unknown"}, {"consent": False}, {"email": "not an email"},
    {"learners": 0}, {"learners": 2.5}, {"notes": "x" * 1201},
    {"grades": []}, {"interests": []}, {"grades": ["K–2", "K–2"]},
    {"grades": ["7–9"]}, {"grades": ["9-12"]}, {"grades": ["K–12"]},
    {"grades": ["K–2", "3–5", "6–8", "9–12", "9–12"]},
    {"to": "third-party@example.org"}, {"audience": "charter_school"},
    {"email": "owner@example.org\r\nBcc: third-party@example.org"},
])
def test_invalid_scope_or_recipient_injection_never_sends(client, monkeypatch, changes):
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(inquiries, "send_inquiry", send)
    response = client.post("/inquiries", json={**payload(), **changes})
    assert response.status_code == 422
    send.assert_not_awaited()


def test_coop_requires_participating_families(client):
    data = payload("coop")
    del data["families"]
    assert client.post("/inquiries", json=data).status_code == 422


def test_honeypot_and_delivery_failures_never_claim_success(client, monkeypatch):
    send = AsyncMock(return_value=False)
    monkeypatch.setattr(inquiries, "send_inquiry", send)
    assert client.post("/inquiries", json={**payload(), "website": "bot"}).status_code == 400
    send.assert_not_awaited()
    assert client.post("/inquiries", json=payload()).status_code == 502
    monkeypatch.setattr(inquiries, "inquiry_configured", lambda audience: False)
    assert client.post("/inquiries", json=payload()).status_code == 503
    assert send.await_count == 1


@pytest.mark.parametrize("audience,recipient", [
    ("homeschool", "bede@agnusdei.ai"),
    ("coop", "info@agnusdei.ai"),
    ("charter_school", "info@agnusdei.ai"),
])
@pytest.mark.asyncio
async def test_fixed_owner_routing_and_reply_address(monkeypatch, audience, recipient):
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(inquiry_service, "send_email", send)
    monkeypatch.setattr(inquiry_service, "email_configured", lambda: True)
    req = InquiryRequest(**payload(audience))
    assert await inquiry_service.send_inquiry(req) is True
    assert send.await_args.args[0] == recipient
    assert send.await_args.kwargs["reply_to"] == "owner@example.org"
    assert req.timing in send.await_args.kwargs["html_body"]
    assert "3" in send.await_args.kwargs["html_body"]


def test_email_escapes_every_user_supplied_value():
    req = InquiryRequest(**{**payload(), "name": "<script>unsafe()</script>", "notes": "<b>not markup</b>"})
    body = inquiry_service.build_inquiry_email(req)
    assert "<script>" not in body
    assert "&lt;script&gt;unsafe()&lt;/script&gt;" in body
    assert "&lt;b&gt;not markup&lt;/b&gt;" in body


@pytest.mark.asyncio
async def test_unconfigured_mail_provider_does_not_attempt_send(monkeypatch):
    send = AsyncMock()
    monkeypatch.setattr(inquiry_service, "send_email", send)
    monkeypatch.setattr(inquiry_service, "email_configured", lambda: False)
    assert await inquiry_service.send_inquiry(InquiryRequest(**payload())) is False
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_shared_provider_passes_validated_reply_to(monkeypatch):
    response = MagicMock()
    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service, "_get_http_client", lambda: client)
    assert await email_service.send_email(
        "info@agnusdei.ai", "Sample test", "<p>Test</p>", reply_to="owner@example.org"
    )
    data = client.post.await_args.kwargs["json"]
    assert data["to"] == ["info@agnusdei.ai"]
    assert data["reply_to"] == "owner@example.org"


INQUIRY_PAGE = Path(__file__).resolve().parents[2] / "site" / "inquire" / "index.html"


def test_the_form_offers_exactly_the_grade_bands_the_api_accepts():
    """Bede is K-12 (owner ruling 2026-11-19). A band on the page the API
    does not accept is refused with a 422 at the moment someone presses send,
    and a band the API accepts but the page never offers is a grade nobody
    can ask about, so the two lists must be the same, in the same order."""
    offered = re.findall(
        r'<input name="grades" type="checkbox" value="([^"]+)"', INQUIRY_PAGE.read_text(encoding="utf-8")
    )
    assert offered == list(get_args(GradeBand))
    assert offered[-1] == "9–12"


@pytest.mark.parametrize("grades", [["9–12"], ["K–2", "3–5", "6–8", "9–12"]])
def test_upper_school_and_every_band_together_are_accepted(client, monkeypatch, grades):
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(inquiries, "send_inquiry", send)
    response = client.post("/inquiries", json={**payload("charter_school"), "grades": grades})
    assert response.status_code == 200
    assert send.await_args.args[0].grades == grades


def test_a_change_to_only_the_inquiry_page_still_runs_this_suite():
    """test.yml computes relevant=false for a pull request that touches
    nothing its change filter names, and skips api-tests. The form-agreement
    test above reads site/inquire/index.html, so that directory has to be a
    whole alternative in the filter's own regex. A comment naming it does not
    count (the vacuous pass test_decision_register.py records)."""
    workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    line = next(l for l in workflow.splitlines() if "grep -qE" in l and "^(" in l)
    pattern = re.search(r"grep -qE '\^\(([^)]+)\)'", line).group(1)
    assert "site/inquire/" in pattern.split("|")
    assert re.match("^(" + pattern + ")", "site/inquire/index.html")
