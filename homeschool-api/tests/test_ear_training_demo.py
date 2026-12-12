"""Ear Training in the public demo (owner decision 2026-12-11), over real HTTP:
the same round, built and checked the same way. Nothing a visitor answers is
recorded; a finished round writes ONE line to the demo's own work record (read
back through the real GET /diagnostic/demo/activity) and never a mastery
estimate. The grade comes from the demo session; K-2 visitors get no round and
neither do grades 9-12, which every engine declines in the demo; a family
token cannot use the demo routes and a demo token cannot use the household
ones."""

import pytest
from sqlalchemy import func, select

pytestmark = pytest.mark.usefixtures("demo_db")


@pytest.fixture
def client(test_client_with_database_context):
    import main
    import core.database as database

    with test_client_with_database_context(main.app, database.engine) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    from core import middleware
    from core.config import settings
    from routers import k2_practice

    middleware.reset_rate_limiter()
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 1000)
    k2_practice._rounds.clear()
    k2_practice._progress.clear()
    yield
    middleware.reset_rate_limiter()


def _session(client, grade="7"):
    code = client.post("/auth/demo-code", json={"grade": grade, "student_name": "Sam"})
    assert code.status_code == 200, code.text
    login = client.post("/auth/login", json={"role": "demo_code", "credential": code.json()["code"]})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}, code.json()["code"]


def _task(code, lesson, phase, index):
    from routers import ear_training as routes
    from services import ear_training as ear
    level, seed = routes.read_lesson_id(f"demo:{code}", lesson["lesson_id"])
    return ear.build_task(level, seed, phase, index)


def _answer(client, headers, lesson, phase, index, choice):
    return client.post(f"/ear-training/demo/lessons/{lesson['lesson_id']}/answers", headers=headers,
                       json={"phase": phase, "index": index, "choice": choice})


def _done(client, headers, lesson):
    return client.post(f"/ear-training/demo/lessons/{lesson['lesson_id']}/done", headers=headers, json={})


@pytest.mark.parametrize("grade,level", [("3", "3"), ("4", "3"), ("7", "6"), ("8", "6")])
def test_the_demo_round_is_built_from_the_demo_sessions_grade(client, grade, level):
    headers, _code = _session(client, grade)
    lesson = client.get("/ear-training/demo/lesson", headers=headers).json()
    assert lesson["level"] == level
    for item in lesson["together"] + lesson["your_turn"]:
        assert "answer" not in item and "why" not in item


@pytest.mark.parametrize("grade", ["K", "1", "2", "9", "10", "12"])
def test_a_k2_or_grades_9_to_12_demo_visitor_gets_no_round(client, grade):
    headers, _code = _session(client, grade)
    assert client.get("/ear-training/demo/lesson", headers=headers).status_code == 404


def test_answers_record_nothing_and_a_finished_round_writes_one_ledger_line(client):
    import core.database as database
    from core.database import MasteryProfile, SkillActivityLog

    headers, code = _session(client, "7")
    lesson = client.get("/ear-training/demo/lesson", headers=headers).json()
    assert _done(client, headers, lesson).status_code == 422                 # nothing answered yet
    together = _task(code, lesson, "together", 0)
    assert _answer(client, headers, lesson, "together", 0, together.answer).json()["correct"] is True
    for index in range(3):
        task = _task(code, lesson, "your_turn", index)
        wrong = next(c for c in task.choices if c != task.answer)
        # Some right, some missed twice: the demo cannot tell the difference afterwards.
        picks = [task.answer] if index == 0 else [wrong, wrong]
        for choice in picks:
            reply = _answer(client, headers, lesson, "your_turn", index, choice).json()
            assert reply.get("recorded") in (None, False)
    # No answer wrote anything.
    assert client.get("/diagnostic/demo/activity", headers=headers).status_code == 404
    assert _done(client, headers, lesson).json() == {"recorded": True}
    ledger = client.get("/diagnostic/demo/activity", headers=headers).json()
    assert sum(s["completed"] for s in ledger["skills"]) == 1
    assert {s["skill_id"] for s in ledger["skills"]} == {"listening_round"}
    assert _done(client, headers, lesson).json() == {"recorded": False}

    async def _counts():
        async with database.AsyncSessionLocal() as s:
            return ((await s.execute(select(func.count()).select_from(MasteryProfile))).scalar_one(),
                    (await s.execute(select(func.count()).select_from(SkillActivityLog))).scalar_one())

    assert client.portal.call(_counts) == (0, 0)
    another = client.get("/ear-training/demo/lesson", headers=headers).json()
    for index in range(3):
        task = _task(code, another, "your_turn", index)
        _answer(client, headers, another, "your_turn", index, task.answer)
    assert _done(client, headers, another).json() == {"recorded": False, "practice_only": True}


def test_identities_stay_apart(client):
    from core.security import create_access_token

    headers, _code = _session(client, "7")
    other, _ = _session(client, "7")
    lesson = client.get("/ear-training/demo/lesson", headers=headers).json()
    assert _answer(client, other, lesson, "your_turn", 0, "first").status_code == 404
    assert _done(client, other, lesson).status_code == 404
    parent = {"Authorization": "Bearer " + create_access_token({"sub": "parent", "role": "parent"})}
    assert client.get("/ear-training/demo/lesson", headers=parent).status_code in (401, 403, 404)
    assert client.get("/ear-training/Sam/lesson", headers=headers).status_code in (401, 403, 404)
