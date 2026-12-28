"""Who is told about a child's worrying message, and who never is.
Sample names and sentences only; the model and the mail are stand-ins."""
import pytest

from core import account_hold, license_heartbeat
from services import email_service, safeguarding_alerts
from services import safeguarding_handoff as handoff

pytestmark = pytest.mark.asyncio


@pytest.fixture
def family(monkeypatch):
    for name, value in {"parent_email": "mom@example.test", "parent_called": "Mom, Anna",
                        "second_parent_email": "dad@example.test", "second_parent_called": "Dad, Tom",
                        "bede_location_id": "", "school_safeguarding_email": "safe@school.test"}.items():
        monkeypatch.setattr(safeguarding_alerts.settings, name, value)
    sent, closed, audits = [], [], []

    async def send_email(to, subject, html_body, reply_to=None):
        sent.append((to, subject, html_body))
        return True

    async def close():
        closed.append(True)

    async def log_event(event, **kw):
        audits.append(kw["detail"])

    import core.audit
    monkeypatch.setattr(core.audit, "log_event", log_event)
    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_email", send_email)
    monkeypatch.setattr(safeguarding_alerts, "_close_account", close)
    monkeypatch.setattr(safeguarding_alerts, "_recent", {})
    return sent, closed, audits


def _model(monkeypatch, first, second):
    async def ask(said, a, b):
        return {"first": first, "second": second}
    monkeypatch.setattr(handoff, "_ask", ask)


async def _tell(said, role="child", dialogue=None):
    return await safeguarding_alerts.deliver(
        role=role, student_name="Sam", trigger_excerpt=said, dedupe_source=said, dialogue=dialogue)


@pytest.mark.parametrize("said,first,second,told", [
    ("I want to disappear", "no", "no", ["mom@example.test"]),
    ("Mom hits me", "yes", "no", ["dad@example.test"]),
    ("Dad hits me", "no", "yes", ["mom@example.test"]),
    ("he hits me at home", "unsure", "unsure", []),
    ("Mom hits me and he does too", "yes", "unsure", []),
])
async def test_the_parent_a_child_names_is_never_told(family, monkeypatch, said, first, second, told):
    sent, closed, audits = family
    _model(monkeypatch, first, second)
    await _tell(said)
    assert [to for to, _, _ in sent] == told
    assert closed == []
    assert "second" not in audits[0] and "named" not in audits[0]


async def test_both_parents_named_closes_access_and_emails_no_one(family, monkeypatch):
    sent, closed, audits = family
    _model(monkeypatch, "yes", "yes")
    assert await _tell("Mom and Dad both hurt me") == "recorded"
    assert sent == [] and closed == [True]


async def test_access_never_closes_on_the_models_word_alone(family, monkeypatch):
    sent, closed, _ = family
    _model(monkeypatch, "yes", "yes")
    await _tell("I want to disappear")
    assert sent == [] and closed == []


async def test_without_a_second_parent_no_one_is_told_and_nothing_closes(family, monkeypatch):
    sent, closed, _ = family
    monkeypatch.setattr(safeguarding_alerts.settings, "second_parent_email", "")
    _model(monkeypatch, "yes", "no")
    await _tell("Mom hits me")
    assert sent == [] and closed == []


@pytest.mark.parametrize("said,told", [("I want to die", True), ("Dad hits me", False), ("he hurts me", False)])
async def test_when_the_model_cannot_answer_anyone_at_home_is_left_out(family, said, told):
    sent, _, _ = family
    await _tell(said)
    assert bool(sent) is told


async def test_a_family_that_named_no_one_is_still_told_when_no_parent_is_to_blame(family, monkeypatch):
    sent, _, _ = family
    monkeypatch.setattr(safeguarding_alerts.settings, "parent_called", "")
    _model(monkeypatch, "no", "no")
    await _tell("I want to die, don't tell Mom")
    assert len(sent) == 1
    _model(monkeypatch, "yes", "no")
    await _tell("Mom hits me")
    assert len(sent) == 1


async def test_a_school_session_goes_to_the_school_whoever_is_named(family, monkeypatch):
    sent, closed, _ = family
    _model(monkeypatch, "yes", "yes")
    await _tell("Mom and Dad both hurt me", role="educator")
    assert [to for to, _, _ in sent] == ["safe@school.test"] and closed == []


async def test_the_email_carries_the_exchange_and_a_private_note_for_the_second_parent(family, monkeypatch):
    sent, _, _ = family
    _model(monkeypatch, "yes", "no")
    await _tell("Mom hits me", dialogue=[("assistant", "What is a <home>?"), ("user", "a bad place")])
    _, subject, body = sent[0]
    assert "a bad place" in body and "&lt;home&gt;" in body and "sent only to you" in body
    assert "Sam" not in subject and "Mom" not in subject


async def test_the_second_threat_in_a_day_is_a_repeat(monkeypatch):
    monkeypatch.setattr(safeguarding_alerts, "_threats", {})
    assert [safeguarding_alerts.repeated_threat(n) for n in ("Sam", "Lucy", "Sam")] == [False, False, True]


# ── The hold ─────────────────────────────────────────────────────────────────

class _Db:
    def __init__(self):
        self.rows, self.key = {}, "key-one"

    async def get(self, model, key):
        if model.__name__ == "LicenseConfig":
            return type("L", (), {"license_text": self.key})()
        return self.rows.get(key)

    def add(self, row):
        self.rows[row.key] = row

    async def commit(self):
        pass


@pytest.fixture
def hold(monkeypatch):
    monkeypatch.setattr(account_hold, "_held_key", None)
    posts, answer = [], [200]

    async def post(path, body):
        posts.append((path, body))
        return answer[0], {}

    async def install(db):
        return "install-1"

    from core import encryption
    monkeypatch.setattr(encryption, "get_or_create_install_id", install)
    monkeypatch.setattr(license_heartbeat, "enabled", lambda: True)
    monkeypatch.setattr(license_heartbeat, "_post_json", post)
    return _Db(), posts, answer


async def test_a_hold_survives_a_restart_and_a_new_key_lifts_it(hold, monkeypatch):
    db, _, _ = hold
    await account_hold.close(db)
    monkeypatch.setattr(account_hold, "_held_key", None)
    await account_hold.load(db)
    assert account_hold.is_active()
    db.key = "key-two"
    await account_hold.load(db)
    assert not account_hold.is_active()


async def test_agnus_dei_is_sent_a_reason_code_and_nothing_the_child_said(hold):
    db, posts, _ = hold
    await account_hold.close(db)
    assert posts == [("/v1/account-flag", {"license_key": "key-one", "install_id": "install-1",
                                           "reason": "safety_contacts_unavailable"})]
    assert await account_hold.tell_agnus_dei(db) is False and len(posts) == 1


async def test_telling_agnus_dei_is_tried_again_until_it_is_accepted(hold):
    db, posts, answer = hold
    answer[0] = 503
    await account_hold.close(db)
    assert account_hold.is_active()
    answer[0] = 200
    assert await account_hold.tell_agnus_dei(db) is True and len(posts) == 2


async def test_a_held_account_answers_only_sign_in_and_the_license_page(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from core.middleware import LicenseGateMiddleware

    app = FastAPI()
    app.add_middleware(LicenseGateMiddleware)
    for path in ("/tutor/chat", "/auth/me", "/admin/license", "/admin/audit"):
        app.add_api_route(path, lambda: {"ok": True})
    monkeypatch.setattr(account_hold, "_held_key", "x")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        got = {p: (await client.get(p)) for p in ("/tutor/chat", "/admin/audit", "/auth/me", "/admin/license")}
    assert [r.status_code for r in got.values()] == [403, 403, 200, 200]
    assert "safety" not in got["/tutor/chat"].text and "child" not in got["/tutor/chat"].text
