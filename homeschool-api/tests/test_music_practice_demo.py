"""Music Practice in the public demo (owner decision 2026-12-11), over real
HTTP: the same round, built and checked the same way, recording each right
"Your turn" answer to the demo's own work record (read back through the real
GET /diagnostic/demo/activity) and never a mastery estimate. The grade comes
from the demo session; K-2 visitors get no round and neither do grades 9-12,
which every engine declines in the demo; a family token cannot use the demo
routes and a demo token cannot use the household ones."""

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
    from routers import music_practice as routes
    from services import music_practice as practice
    level, focus, seed = routes.read_lesson_id(f"demo:{code}", lesson["lesson_id"])
    return practice.build_task(level, focus, seed, phase, index)


def _answer(client, headers, lesson, phase, index, choice):
    return client.post(f"/music-practice/demo/lessons/{lesson['lesson_id']}/answers", headers=headers,
                       json={"phase": phase, "index": index, "choice": choice})


def _ledger(client, headers):
    r = client.get("/diagnostic/demo/activity", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("grade,level", [("3", "3"), ("4", "3"), ("7", "6"), ("8", "6")])
def test_the_demo_round_is_built_from_the_demo_sessions_grade(client, grade, level):
    headers, _code = _session(client, grade)
    lesson = client.get("/music-practice/demo/lesson", headers=headers).json()
    assert lesson["level"] == level
    for item in lesson["together"] + lesson["your_turn"]:
        assert "answer" not in item and "why" not in item


@pytest.mark.parametrize("grade", ["K", "1", "2", "9", "10", "12"])
def test_a_k2_or_grades_9_to_12_demo_visitor_gets_no_round(client, grade):
    headers, _code = _session(client, grade)
    assert client.get("/music-practice/demo/lesson", headers=headers).status_code == 404


def test_right_answers_reach_the_demo_work_record_once_and_never_a_mastery_estimate(client):
    from core.database import MasteryProfile, SkillActivityLog
    import core.database as database

    headers, code = _session(client, "7")
    lesson = client.get("/music-practice/demo/lesson", headers=headers).json()
    # Together records nothing.
    t = _task(code, lesson, "together", 0)
    assert _answer(client, headers, lesson, "together", 0, t.answer).json()["correct"] is True
    for index in range(3):
        task = _task(code, lesson, "your_turn", index)
        result = _answer(client, headers, lesson, "your_turn", index, task.answer).json()
        assert result == {"understood": True, "correct": True, "recorded": True}
        again = _answer(client, headers, lesson, "your_turn", index, task.answer).json()
        assert again["recorded"] is False
    ledger = _ledger(client, headers)
    assert sum(s["completed"] for s in ledger["skills"]) == 3
    assert {s["skill_id"] for s in ledger["skills"]} == {"musical_elements"}

    async def _counts():
        async with database.AsyncSessionLocal() as s:
            return ((await s.execute(select(func.count()).select_from(MasteryProfile))).scalar_one(),
                    (await s.execute(select(func.count()).select_from(SkillActivityLog))).scalar_one())

    assert client.portal.call(_counts) == (0, 0)
    # A second round in the same sign-in is practice only.
    another = client.get("/music-practice/demo/lesson", headers=headers).json()
    task = _task(code, another, "your_turn", 0)
    assert _answer(client, headers, another, "your_turn", 0, task.answer).json()["practice_only"] is True


def test_a_shown_answer_records_nothing_in_the_demo(client):
    headers, code = _session(client, "4")
    lesson = client.get("/music-practice/demo/lesson", headers=headers).json()
    task = _task(code, lesson, "your_turn", 0)
    wrong = next(c for c in task.choices if c != task.answer)
    _answer(client, headers, lesson, "your_turn", 0, wrong)
    shown = _answer(client, headers, lesson, "your_turn", 0, wrong).json()
    assert shown["tries_left"] == 0 and shown["reveal"]["choice"] == task.answer
    # Nothing completed, so the demo work record is still empty.
    assert client.get("/diagnostic/demo/activity", headers=headers).status_code == 404


def test_identities_stay_apart(client):
    from core.security import create_access_token

    headers, code = _session(client, "7")
    other, _ = _session(client, "7")
    lesson = client.get("/music-practice/demo/lesson", headers=headers).json()
    # Another demo session cannot answer this one's lesson.
    assert _answer(client, other, lesson, "your_turn", 0, "full").status_code == 404
    # A family token cannot use the demo routes; a demo token cannot use a household one.
    parent = {"Authorization": "Bearer " + create_access_token({"sub": "parent", "role": "parent"})}
    assert client.get("/music-practice/demo/lesson", headers=parent).status_code in (401, 403, 404)
    assert client.get("/music-practice/Sam/lesson", headers=headers).status_code in (401, 403, 404)
