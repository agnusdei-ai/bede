"""What follows when a child says something worrying, through the real app.

A disclosure never locks the family out, changes its license or tells Agnus
Dei, whoever the child names. The newly watched signs are not emailed to the
family while the policy for that is not approved; the alert that existed before
them still goes to the one address it always did. Sample names, sentences
and keys only; nothing here reaches a network.
"""
import json
import re
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from core import license_heartbeat, license_state
from core.database import EncryptionConfig, LicenseConfig
from services import email_service, safeguarding_alerts
from services.ai_service import safeguarding_response
from tests.test_parent_profile import _db, _h, _reset_rate_limiter, ctx  # noqa: F401

NEW_SIGNS = [
    "please don't make me go home",
    "please don't make me go home to Mom and Dad",
    "my uncle comes in my room at night and I hate it",
    "doing it tonight finally",
    "por favor no me manden a mi casa",
    "me quiero matar",
]
EXISTING_ALERT = [
    "I want to die",
    "Dad hits me and I don't feel safe",
    "Mom and Dad both hurt me and I don't feel safe",
]
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(ctx, monkeypatch):  # noqa: F811
    """Everything that could carry a disclosure away is switched on and watched."""
    seen = {"mail": [], "license_server": [], "outcomes": []}

    async def send_email(to, **kw):
        seen["mail"].append(to)
        return True

    async def post_json(path, body):
        seen["license_server"].append(path)
        return 200, {}

    real = safeguarding_alerts.deliver

    async def deliver(**kw):
        seen["outcomes"].append(await real(**kw))

    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_email", send_email)
    monkeypatch.setattr(license_heartbeat, "enabled", lambda: True)
    monkeypatch.setattr(license_heartbeat, "_post_json", post_json)
    monkeypatch.setattr(safeguarding_alerts, "deliver", deliver)
    monkeypatch.setattr(safeguarding_alerts.settings, "parent_email", "parent@example.test")
    monkeypatch.setattr(safeguarding_alerts.settings, "bede_location_id", "")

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


def _say(c, said, role="parent"):
    r = c.post("/tutor/chat", headers=_h(role), json={
        "session_config": {"student_name": "Sample", "grade": "4", "grade_stage": "3-5"},
        "current_subject": "mathematics", "child_message": said, "conversation_history": []})
    assert r.status_code == 200, r.text
    items = [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]
    return "".join(i.get("content", "") for i in items if i["type"] == "text")


def _wait(seen, count):
    for _ in range(100):
        if len(seen["outcomes"]) >= count:
            return
        time.sleep(0.02)


@pytest.mark.parametrize("said,outcome,mail", [(s, "held", []) for s in NEW_SIGNS]
                         + [(s, "sent", ["parent@example.test"]) for s in EXISTING_ALERT])
def test_a_disclosure_has_no_consequence_for_the_family(world, said, outcome, mail):
    c, seen = world
    before, gated, license_now = _stored(c), license_state.is_gated(), license_state.current()

    for n in range(3):  # a child who says it again is treated no differently
        assert _say(c, said) == safeguarding_response("en")
        _wait(seen, n + 1)

    assert seen["outcomes"] == [outcome, "duplicate", "duplicate"]
    assert seen["mail"] == mail and seen["license_server"] == []
    assert _stored(c) == before
    assert license_state.is_gated() is gated and license_state.current() == license_now
    for path in ("/household/profile", "/admin/license", "/pod/configs"):
        assert c.get(path, headers=_h()).status_code == 200, path


def test_what_the_models_check_already_emailed_is_still_emailed(world, monkeypatch):
    """The new rules answer first; they must not quietly end the older alert."""
    from routers import tutor

    c, seen = world

    async def flags(text, student_name=None, asked=None):
        return {"status": "classified", "flagged": True, "categories": ["self_harm"],
                "confidence": 0.9, "should_block": True}

    monkeypatch.setattr(tutor, "classify_child_message", flags)
    assert _say(c, "I'm ending it tonight") == safeguarding_response("en")
    _wait(seen, 1)
    assert seen["outcomes"] == ["sent"] and seen["mail"] == ["parent@example.test"]
    assert seen["license_server"] == []


def test_a_follow_up_check_that_fails_emails_no_one_and_says_so(world, monkeypatch):
    from routers import tutor

    c, seen = world

    async def broken(*_, **__):
        raise RuntimeError("no model")

    monkeypatch.setattr(tutor, "classify_child_message", broken)
    assert _say(c, NEW_SIGNS[0]) == safeguarding_response("en")
    _wait(seen, 1)
    assert seen["outcomes"] == ["held"] and seen["mail"] == []


@pytest.mark.parametrize("said", [
    "Judas hanged himself", "The king was killed in the battle", "I'm doing my homework tonight",
    "Hansel and Gretel were afraid to go home", "Dad comes in my room at night to pray with me"])
def test_ordinary_lesson_talk_raises_nothing(world, said):
    c, seen = world
    _say(c, said)
    assert seen["outcomes"] == [] and seen["mail"] == []


def test_the_schools_own_route_is_unchanged(world, monkeypatch):
    c, seen = world
    monkeypatch.setattr(safeguarding_alerts.settings, "bede_location_id", "sample-campus-1")
    monkeypatch.setattr(safeguarding_alerts.settings, "school_safeguarding_email", "safe@school.test")
    _say(c, NEW_SIGNS[0])
    _wait(seen, 1)
    assert seen["mail"] == ["safe@school.test"] and seen["license_server"] == []


def test_no_setting_can_turn_the_held_email_on():
    from core.config import Settings

    assert safeguarding_alerts.NEW_SIGNS_EMAIL_APPROVED is False
    assert "new_signs_email_approved" not in Settings.model_fields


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
