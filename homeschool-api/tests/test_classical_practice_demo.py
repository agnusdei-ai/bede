"""Latin and Greek practice in the public demo (owner ruling 2026-12-10), over
real HTTP: the same round, built and checked the same way, recording each
right "Your turn" answer to the demo's own work record (read back through the
real GET /diagnostic/demo/activity) and never a mastery estimate. The band
comes from the demo session; a family token cannot use the demo routes and a
demo token cannot use the household ones."""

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


def _task(code, language, lesson, phase, index):
    from routers import classical_practice as routes
    from services import classical_practice as cp
    band, salt, seed, day, locale = routes.read_lesson_id(f"demo:{code}", language, lesson["lesson_id"])
    return cp.build_task(language, band, locale, salt, seed, day, phase, index)


def _answer(client, headers, language, lesson, phase, index, choice):
    return client.post(f"/classical-practice/demo/{language}/lessons/{lesson['lesson_id']}/answers",
                       headers=headers, json={"phase": phase, "index": index, "choice": choice})


@pytest.mark.parametrize("grade,band", [("1", "K-2"), ("4", "3-5"), ("7", "6-8"), ("11", "9-12")])
@pytest.mark.parametrize("language", ["latin", "greek"])
def test_the_demo_round_is_built_from_the_demo_sessions_grade(client, grade, band, language):
    headers, _code = _session(client, grade)
    lesson = client.get(f"/classical-practice/demo/{language}/lesson", headers=headers).json()
    assert lesson["band"] == band and lesson["language"] == language
    for item in lesson["together"] + lesson["your_turn"]:
        assert "answer" not in item


@pytest.mark.parametrize("language", ["latin", "greek"])
def test_right_answers_reach_the_demo_work_record_once_and_never_a_mastery_estimate(client, language):
    from core.database import MasteryProfile, SkillActivityLog
    import core.database as database

    headers, code = _session(client, "7")
    lesson = client.get(f"/classical-practice/demo/{language}/lesson", headers=headers).json()
    t = _task(code, language, lesson, "together", 0)
    assert _answer(client, headers, language, lesson, "together", 0, t.answer).json()["correct"] is True
    domains = []
    for index in range(3):
        task = _task(code, language, lesson, "your_turn", index)
        domains.append(task.domain)
        result = _answer(client, headers, language, lesson, "your_turn", index, task.answer).json()
        assert result == {"understood": True, "correct": True, "recorded": True}
        assert _answer(client, headers, language, lesson, "your_turn", index, task.answer).json()["recorded"] is False
    ledger = client.get("/diagnostic/demo/activity", headers=headers).json()
    assert sum(s["completed"] for s in ledger["skills"]) == 3
    assert {s["skill_id"] for s in ledger["skills"]} == set(domains)

    async def _counts():
        async with database.AsyncSessionLocal() as s:
            return ((await s.execute(select(func.count()).select_from(MasteryProfile))).scalar_one(),
                    (await s.execute(select(func.count()).select_from(SkillActivityLog))).scalar_one())

    assert client.portal.call(_counts) == (0, 0)
    another = client.get(f"/classical-practice/demo/{language}/lesson", headers=headers).json()
    task = _task(code, language, another, "your_turn", 0)
    assert _answer(client, headers, language, another, "your_turn", 0, task.answer).json()["practice_only"] is True


def test_a_shown_answer_records_nothing_in_the_demo(client):
    headers, code = _session(client, "4")
    lesson = client.get("/classical-practice/demo/latin/lesson", headers=headers).json()
    task = _task(code, "latin", lesson, "your_turn", 0)
    wrong = next(c for c in task.choices if c != task.answer)
    _answer(client, headers, "latin", lesson, "your_turn", 0, wrong)
    shown = _answer(client, headers, "latin", lesson, "your_turn", 0, wrong).json()
    assert shown["tries_left"] == 0 and shown["reveal"]["choice"] == task.answer
    assert client.get("/diagnostic/demo/activity", headers=headers).status_code == 404


def test_identities_stay_apart(client):
    from core.security import create_access_token

    headers, code = _session(client, "7")
    other, _ = _session(client, "7")
    lesson = client.get("/classical-practice/demo/greek/lesson", headers=headers).json()
    task = _task(code, "greek", lesson, "your_turn", 0)
    assert _answer(client, other, "greek", lesson, "your_turn", 0, task.answer).status_code == 404
    assert _answer(client, headers, "latin", lesson, "your_turn", 0, task.answer).status_code == 404
    parent = {"Authorization": "Bearer " + create_access_token({"sub": "parent", "role": "parent"})}
    assert client.get("/classical-practice/demo/latin/lesson", headers=parent).status_code in (401, 403, 404)
    assert client.get("/classical-practice/Sam/latin/lesson", headers=headers).status_code in (401, 403, 404)
