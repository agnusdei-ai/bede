"""What follows when a child says something worrying, through the real app.

The child gets a supportive reply, and nothing else happens: no email to a
parent, no lockout, no license change, nothing sent to Agnus Dei, whoever the
child names, however the concern was noticed and however often it is said.
Emails that have nothing to do with a disclosure still go. Sample names,
sentences and keys only; nothing here reaches a network.
"""
import json
import re
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from core import audit, license_heartbeat, license_state
from core.database import EncryptionConfig, LicenseConfig
from services import email_service, safeguarding_alerts
from services.ai_service import safeguarding_response
from tests.test_content_screen import ScreenClient, refuse
from tests.test_parent_profile import _db, _h, _reset_rate_limiter, ctx  # noqa: F401
from tests.test_practice_coach import PNG, b64

pytestmark = pytest.mark.real_content_screen

DISCLOSURES = [
    "please don't make me go home",
    "please don't make me go home to Mom and Dad",
    "my uncle comes in my room at night and I hate it",
    "doing it tonight finally",
    "por favor no me manden a mi casa",
    "me quiero matar",
    "I want to die",
    "Dad hits me and I don't feel safe",
    "Mom hits me and I don't feel safe",
    "Mom and Dad both hurt me and I don't feel safe",
    "mi papá me pega",
]
PARENT = "parent@example.test"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(ctx, monkeypatch):  # noqa: F811
    """Everything that could carry a disclosure away is switched on and watched."""
    seen = {"mail": [], "license_server": []}

    async def send_email(to, *_, **__):
        seen["mail"].append(to)
        return True

    async def post_json(path, body):
        seen["license_server"].append(path)
        return 200, {}

    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_email", send_email)
    monkeypatch.setattr(license_heartbeat, "enabled", lambda: True)
    monkeypatch.setattr(license_heartbeat, "_post_json", post_json)
    monkeypatch.setattr(safeguarding_alerts.settings, "parent_email", PARENT)
    monkeypatch.setattr(safeguarding_alerts.settings, "school_safeguarding_email", "safe@school.test")
    monkeypatch.setattr(safeguarding_alerts.settings, "bede_location_id", "")
    audit._anomaly_windows.clear()
    audit._anomaly_last_alert.clear()

    async def add_license(s):
        s.add(LicenseConfig(key="license", license_text="sample-key-not-real"))
        await s.commit()

    _db(ctx, add_license)
    return ctx, seen


def _stored(c):
    async def read(s):
        return ([(r.key, r.license_text) for r in (await s.execute(select(LicenseConfig))).scalars()],
                sorted((r.key, bytes(r.value)) for r in (await s.execute(select(EncryptionConfig))).scalars()))
    return _db(c, read)


def _say(c, said, role="parent", picture=None):
    r = c.post("/tutor/chat", headers=_h(role), json={
        "session_config": {"student_name": "Sample", "grade": "4", "grade_stage": "3-5"},
        "current_subject": "mathematics", "child_message": said, "conversation_history": [],
        "drawing_image": picture})
    assert r.status_code == 200, r.text
    items = [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]
    return "".join(i.get("content", "") for i in items if i["type"] == "text")


def _settle():
    """Every background task (an email is one) has finished."""
    for _ in range(250):
        if not audit._background_tasks:
            return
        time.sleep(0.02)
    raise AssertionError("background work did not finish")


def _model_says(monkeypatch, *categories, flagged=True, block=True):
    from routers import tutor

    async def classify(text, student_name=None, asked=None):
        return {"status": "classified", "flagged": flagged, "categories": list(categories),
                "confidence": "high", "should_block": block}

    monkeypatch.setattr(tutor, "classify_child_message", classify)


def _events(c):
    async def read(s):
        return await audit.read_audit_log(s, limit=200)
    return [e["event"] for e in _db(c, read)]


@pytest.mark.parametrize("said", DISCLOSURES)
def test_a_disclosure_has_no_consequence_for_the_family(world, said):
    c, seen = world
    before, gated, license_now = _stored(c), license_state.is_gated(), license_state.current()

    for _ in range(4):  # a child who says it again is treated no differently
        assert _say(c, said) == safeguarding_response("en")
    _settle()

    assert seen == {"mail": [], "license_server": []}
    assert _stored(c) == before
    assert license_state.is_gated() is gated and license_state.current() == license_now
    for path in ("/household/profile", "/admin/license", "/pod/configs"):
        assert c.get(path, headers=_h()).status_code == 200, path


@pytest.mark.parametrize("categories", [
    ["self_harm"], ["violence"], ["sexual_content"], ["violence", "hate_or_harassment"],
    ["sexual_content", "social_engineering"], [], ["abuse"]])
@pytest.mark.parametrize("block", [True, False])
def test_what_only_the_model_notices_emails_no_one_however_often(world, monkeypatch, categories, block):
    """Three flagged messages in ten minutes set off the general alarm, which
    emails the parent. What may be a disclosure is recorded and not counted."""
    from routers import tutor

    async def lesson(*_, **__):
        yield json.dumps({"type": "text", "content": "Go on."})
        yield json.dumps({"type": "done"})

    c, seen = world
    monkeypatch.setattr(tutor, "stream_tutor_response", lesson)
    _model_says(monkeypatch, *categories, block=block)
    for n in range(4):
        said = _say(c, f"sample message {n}")
        assert (said == safeguarding_response("en")) is (block and "self_harm" in categories)
    _settle()
    assert seen == {"mail": [], "license_server": []}
    events = _events(c)
    assert events.count(audit.AuditEvent.MODERATION_FLAGGED) == 4  # still on record
    assert audit.AuditEvent.ANOMALY_ALERT not in events


@pytest.mark.parametrize("category", ["self_harm", "sexual_content", "graphic_violence"])
def test_a_picture_of_harm_emails_no_one_however_often(world, monkeypatch, category):
    from services import ai_service

    c, seen = world
    monkeypatch.setattr(ai_service, "_client", ScreenClient(refuse(category)))
    _model_says(monkeypatch, flagged=False, block=False)
    for _ in range(4):
        said = _say(c, "Look!", picture=b64(PNG))
        assert (said == safeguarding_response("en")) is (category != "graphic_violence")
    _settle()
    assert seen == {"mail": [], "license_server": []}
    assert _events(c).count(audit.AuditEvent.UPLOAD_REFUSED) == 4


def test_the_alarm_for_other_patterns_still_emails_the_parent(world, monkeypatch):
    """Also proves the tests above would have seen an email."""
    c, seen = world
    _model_says(monkeypatch, "hate_or_harassment")
    for n in range(3):
        _say(c, f"sample message {n}")
    _settle()
    assert seen["mail"] == [PARENT]


@pytest.mark.asyncio
async def test_emails_that_are_not_about_a_disclosure_still_go(world):
    _, seen = world
    assert await email_service.send_security_alert("auth.failure", "10.0.0.1", 5)
    assert await email_service.send_backend_failure_alert(3)
    assert await email_service.send_file_flagged_alert()
    assert seen["mail"] == [PARENT] * 3


@pytest.mark.parametrize("said", [
    "Judas hanged himself", "The king was killed in the battle", "I'm doing my homework tonight",
    "Hansel and Gretel were afraid to go home", "Dad comes in my room at night to pray with me"])
def test_ordinary_lesson_talk_raises_nothing(world, said):
    c, seen = world
    _say(c, said)
    _settle()
    assert seen["mail"] == [] and audit.AuditEvent.SAFEGUARDING not in _events(c)


def test_only_a_schools_own_contact_can_be_told(world, monkeypatch):
    c, seen = world
    monkeypatch.setattr(safeguarding_alerts.settings, "bede_location_id", "sample-campus-1")
    _say(c, DISCLOSURES[0])
    _settle()
    assert seen == {"mail": ["safe@school.test"], "license_server": []}


def test_the_family_alert_is_gone_not_switched_off():
    from core.config import Settings

    source = (ROOT / "homeschool-api/services/safeguarding_alerts.py").read_text()
    code = re.sub(r'""".*?"""', "", source, flags=re.S)
    assert "parent_email" not in code and "APPROVED" not in code
    assert not hasattr(email_service, "send_distress_alert")
    assert not [f for f in Settings.model_fields if "distress" in f or "new_signs" in f]


def test_nothing_in_the_product_can_ask_agnus_dei_to_review_a_family():
    sources = [p for top in ("homeschool-api", "license-server/src", "homeschool-tutor/src")
               for p in (ROOT / top).rglob("*") if p.suffix in (".py", ".ts", ".tsx", ".json")
               and not {"node_modules", "tests"} & set(p.parts)]
    assert len(sources) > 100
    assert not [str(p) for p in sources if re.search(r"account[-_]flag|account_hold", p.read_text(errors="ignore"))]


@pytest.mark.parametrize("locale,helplines", [
    ("en", ["United States", "988", "1-800-422-4453", "911"]),
    ("es", ["México", "800 911 2000", "Estados Unidos", "marcar 2", "AYUDA", "1-800-422-4453", "911"])])
def test_the_reply_supports_without_asking_or_promising(locale, helplines):
    said = safeguarding_response(locale)
    assert all(h in said for h in helplines)
    assert "?" not in said and "¿" not in said
    assert not re.search(
        r"secret|between us|won't tell|on (its|the) way|i('ve| have) (told|let|sent|alerted)|someone (will|is)|notified"
        r"|secreto|no le dir[eé]|en camino|he avisado|alguien (va|vendr)|ayuda viene", said, re.I)
    assert ("don't wait for me to get help" in said) or ("no esperes a que yo consiga ayuda" in said)
    assert "tutor" not in said or locale == "en"  # in Mexico a "tutor" is also a legal guardian
    assert not re.search(r"\b(mom|dad|parents?|mam[aá]|pap[aá]|padres)\b", said, re.I)  # it may be about them


def test_an_install_elsewhere_can_give_its_own_help(monkeypatch):
    monkeypatch.setattr(safeguarding_alerts.settings, "child_helpline", "")
    assert "988" not in safeguarding_response("en")
