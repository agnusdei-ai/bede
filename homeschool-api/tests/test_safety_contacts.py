"""Both parents' safety contacts: parent-only, encrypted, on this install only."""
import asyncio

import pytest

from core import safety_contacts
from core.database import EncryptionConfig
from core.safety_contacts import InvalidContacts, SafetyContacts, checked
from tests.test_parent_profile import _db, _h, _reset_rate_limiter, ctx  # noqa: F401

REAL_LOAD = safety_contacts.load  # before conftest replaces it for each test
URL = "/household/safety-contacts"
BOTH = {"first_email": "a@example.test", "first_called": "Mom, Mommy",
        "second_email": "b@example.test", "second_called": "Dad"}


@pytest.fixture
def sent(monkeypatch):
    import services.email_service as email

    mails = []

    async def send(to, **kw):
        mails.append((to, kw))
        return True

    monkeypatch.setattr(email, "send_email", send)
    return mails


def test_only_a_parent_can_read_or_change_them(ctx):  # noqa: F811
    for headers in ({}, _h("child")):
        assert ctx.get(URL, headers=headers).status_code in (401, 403)
        assert ctx.put(URL, json=BOTH, headers=headers).status_code in (401, 403)


def test_they_are_saved_encrypted_and_read_back(ctx, sent):  # noqa: F811
    saved = ctx.put(URL, json=BOTH, headers=_h())
    assert saved.status_code == 200, saved.text
    got = ctx.get(URL, headers=_h()).json()
    assert {k: got[k] for k in BOTH} == BOTH
    assert isinstance(got["email_works"], bool)

    async def raw(s):
        return (await s.get(EncryptionConfig, "safety_contacts")).value

    stored = str(_db(ctx, raw))
    assert "example.test" not in stored and "Mommy" not in stored


def test_an_address_taken_off_is_told_and_a_kept_one_is_not(ctx, sent):  # noqa: F811
    ctx.put(URL, json=BOTH, headers=_h())
    sent.clear()
    ctx.put(URL, json={**BOTH, "second_email": "c@example.test"}, headers=_h())
    assert [to for to, _ in sent] == ["b@example.test"]


def test_a_refused_save_changes_nothing(ctx, sent):  # noqa: F811
    ctx.put(URL, json=BOTH, headers=_h())
    r = ctx.put(URL, json={**BOTH, "second_email": "A@example.test"}, headers=_h())
    assert r.status_code == 422 and "different email" in r.json()["detail"]
    assert ctx.get(URL, headers=_h()).json()["second_email"] == "b@example.test"


@pytest.mark.parametrize("change", [
    {"first_email": "not an address"},
    {"second_email": "b@example.test, x@example.test"},
    {"second_called": ""},
    {"second_called": "mom"},
])
def test_contacts_that_could_misroute_an_alert_are_refused(change):
    with pytest.raises(InvalidContacts):
        checked(SafetyContacts(**{**BOTH, **change}))


def test_an_alert_uses_the_settings_file_when_the_database_cannot_answer(monkeypatch):
    import core.database as database

    def broken():
        raise RuntimeError("down")

    monkeypatch.setattr(database, "AsyncSessionLocal", broken)
    monkeypatch.setattr(safety_contacts.settings, "parent_email", "env@example.test")
    assert asyncio.run(REAL_LOAD()).first_email == "env@example.test"


def test_an_alert_uses_the_saved_contacts(ctx, sent):  # noqa: F811
    ctx.put(URL, json=BOTH, headers=_h())
    assert asyncio.run(REAL_LOAD()) == SafetyContacts(**BOTH)
