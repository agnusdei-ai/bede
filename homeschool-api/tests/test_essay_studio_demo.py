"""Essay Studio in the public demo (owner direction 2026-11-29): a visitor
writes with Bede's coaching and finishes, and Bede's reading appears for the
visitor to accept, edit or reject. Everything stays in memory for the demo
session: nothing reaches the database, the writing record or placement, and
each coaching note and reading counts against the demo's message quota.

Over real HTTP through the real app and the real demo sign-in. Only the
model's reply is a stand-in."""
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

pytestmark = pytest.mark.usefixtures("demo_db")

TEXT = "We missed the bus that morning and walked the long way to school, and found a lost dog."
READING = {"parts": [{"part": "beginning", "quote": "We missed the bus", "observation": "Opens with the event."}],
           "ratings": {"completeness": "secure", "sequence": "secure", "detail": "secure",
                       "language_quality": "secure", "synthesis": "developing"},
           "secure": False, "support": "guided"}
COACH = {"criterion": "sequence", "note": "Your opening tells the reader where it starts.",
         "question": "What happens next for the people in your story?"}


@pytest.fixture
def client(test_client_with_database_context):
    import core.database as database
    import main

    with test_client_with_database_context(main.app, database.engine) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    from core import middleware
    from core.config import settings
    from routers import essay_studio as routes

    middleware.reset_rate_limiter()
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 1000)
    for store in (routes._session_drafts, routes._demo_proposals, routes._coach_locks, routes._decision_locks):
        store.clear()
    yield
    middleware.reset_rate_limiter()


@pytest.fixture
def model(monkeypatch):
    from services import ai_service

    calls = []

    async def create(**kw):
        calls.append(kw)
        reply = READING if "finished piece of writing" in str(kw.get("system")) else COACH
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(reply))])

    monkeypatch.setattr(ai_service._client.messages, "create", create)
    return calls


def _visitor(client, grade="7", name="Sam"):
    code = client.post("/auth/demo-code", json={"grade": grade, "student_name": name})
    assert code.status_code == 200, code.text
    login = client.post("/auth/login", json={"role": "demo_code", "credential": code.json()["code"]})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}, code.json()["code"]


def _write_and_finish(client, h):
    d = client.post("/essay-studio/demo/drafts", headers=h, json={"subject": "language_arts", "exercise": "narrative"})
    assert d.status_code == 201, d.text
    d = d.json()
    v = client.put(f"/essay-studio/demo/drafts/{d['id']}", headers=h, json={"version": d["version"], "text": TEXT})
    assert v.status_code == 200, v.text
    version = v.json()["version"]
    c = client.post(f"/essay-studio/demo/drafts/{d['id']}/coach", headers=h, json={"version": version})
    assert c.status_code == 200, c.text
    done = client.post(f"/essay-studio/demo/drafts/{d['id']}/complete", headers=h)
    assert done.status_code == 200, done.text
    return d


async def _table_counts():
    import core.database as database
    from core.database import EssayDraft, EssayProposal, EssaySupportSetting, MasteryProfile, SkillActivityLog

    async with database.AsyncSessionLocal() as s:
        return {m.__tablename__: (await s.execute(select(func.count()).select_from(m))).scalar_one()
                for m in (EssayDraft, EssayProposal, EssaySupportSetting, MasteryProfile, SkillActivityLog)}


def test_a_visitor_writes_finishes_and_decides_with_nothing_stored(client, model):
    import asyncio

    h, _ = _visitor(client)
    status = client.get("/essay-studio/demo/status?subject=language_arts", headers=h).json()
    assert status["available"] and status["persistence"] == "session"
    d = _write_and_finish(client, h)
    listed = client.get("/essay-studio/demo/proposals", headers=h).json()["proposals"]
    assert [p["status"] for p in listed] == ["pending"] and listed[0]["text"] == TEXT
    out = client.post(f"/essay-studio/demo/proposals/{listed[0]['id']}/decision", headers=h,
                      json={"action": "edit", "ratings": {"detail": "not_yet"}})
    assert out.status_code == 200, out.text
    decision = out.json()["decision"]
    assert decision["demo"] is True and decision["counted"] is False
    assert decision["applied"] == {"composition": False, "argument": False}
    assert decision["edits"] == {"ratings.detail": {"proposed": "secure", "chosen": "not_yet"}}
    again = client.post(f"/essay-studio/demo/proposals/{listed[0]['id']}/decision", headers=h, json={"action": "accept"})
    assert again.status_code == 409
    assert client.get(f"/essay-studio/demo/drafts/{d['id']}", headers=h).json()["status"] == "finished"
    assert asyncio.run(_table_counts()) == {"essay_drafts": 0, "essay_proposals": 0, "essay_support_settings": 0,
                                            "mastery_profiles": 0, "skill_activity_log": 0}


def test_coaching_and_the_reading_each_count_against_the_demo_quota(client, model, monkeypatch):
    from core import demo_code_session

    counted = []
    real = demo_code_session.record_message

    async def record(code):
        counted.append(code)
        return await real(code)

    monkeypatch.setattr(demo_code_session, "record_message", record)
    h, code = _visitor(client)
    _write_and_finish(client, h)
    assert counted == [code, code]                # one coaching note, one reading
    assert len(model) == 2


def test_no_quota_left_means_no_model_call(client, model, monkeypatch):
    from core import demo_code_session

    async def none_left(code):
        return False

    h, _ = _visitor(client)
    d = client.post("/essay-studio/demo/drafts", headers=h, json={"subject": "language_arts", "exercise": "narrative"}).json()
    v = client.put(f"/essay-studio/demo/drafts/{d['id']}", headers=h, json={"version": 1, "text": TEXT}).json()["version"]
    monkeypatch.setattr(demo_code_session, "has_message_quota", none_left)
    c = client.post(f"/essay-studio/demo/drafts/{d['id']}/coach", headers=h, json={"version": v})
    assert c.status_code == 429 and c.json()["detail"] == {"code": "demo_quota"}
    client.post(f"/essay-studio/demo/drafts/{d['id']}/complete", headers=h)
    assert model == [] and client.get("/essay-studio/demo/proposals", headers=h).json()["proposals"] == []


def test_one_visitor_never_sees_anothers_work(client, model):
    a, _ = _visitor(client, name="Sam")
    b, _ = _visitor(client, name="Sam")           # the same name, a different visitor
    d = _write_and_finish(client, a)
    assert client.get("/essay-studio/demo/proposals", headers=b).json()["proposals"] == []
    assert client.get(f"/essay-studio/demo/drafts/{d['id']}", headers=b).status_code == 404
    assert client.get("/essay-studio/demo/drafts", headers=b).status_code in (401, 403) or \
        client.get("/essay-studio/demo/drafts", headers=b).json()["drafts"] == []


def test_grades_3_to_5_wait_for_the_visitors_readiness_tick(client, model):
    h, _ = _visitor(client, grade="4")
    assert client.get("/essay-studio/demo/status?subject=language_arts", headers=h).json()["available"] is False
    r = client.post("/auth/demo-code/config", headers=h, json={"essay_ready_to_write": True})
    assert r.status_code in (200, 204), r.text
    status = client.get("/essay-studio/demo/status?subject=language_arts", headers=h).json()
    assert status["available"] is True and [e["id"] for e in status["exercises"]][0] == "fable"


def test_the_demo_routes_refuse_a_family_token_and_family_routes_refuse_a_visitor(client):
    from core.security import create_access_token

    parent = {"Authorization": "Bearer " + create_access_token({"role": "parent"})}
    assert client.get("/essay-studio/demo/status", headers=parent).status_code in (401, 403)
    h, _ = _visitor(client)
    assert client.get("/essay-studio/Sam/status", headers=h).status_code in (401, 403)
    assert client.get("/essay-studio/Sam/proposals", headers=h).status_code in (401, 403)
