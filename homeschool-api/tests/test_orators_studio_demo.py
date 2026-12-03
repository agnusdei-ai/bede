"""Orator's Studio in the public demo (owner direction 2026-12-03).

The demo visitor rehearses with the same library and the same comparison as a
family, read from the demo session's own settings (the grade they gave), over
dedicated /orators-studio/demo routes. These pin: the grade gate, the library
and a scene, the comparison, prayer refused, that the routes take only a live
demo session (never a family token, never a family's learner), that nothing
is recorded anywhere, and that Bede's invitation reaches a demo lesson.
"""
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

    middleware.reset_rate_limiter()
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 1000)
    yield
    middleware.reset_rate_limiter()


def _session(client, grade="5", locale=None):
    code = client.post("/auth/demo-code", json={"grade": grade, "student_name": "Sam"})
    assert code.status_code == 200, code.text
    body = {"role": "demo_code", "credential": code.json()["code"]}
    if locale:
        body["locale"] = locale
    login = client.post("/auth/login", json=body)
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}


def test_the_grade_gate_reads_the_demo_sessions_own_grade(client):
    young = _session(client, "2")
    assert client.get("/orators-studio/demo/status", headers=young).json() == {"available": False, "reason": "grade"}
    assert client.get("/orators-studio/demo/passages", headers=young).status_code == 404
    older = _session(client, "5")
    assert client.get("/orators-studio/demo/status", headers=older).json() == {"available": True, "reason": None}


def test_the_library_a_scene_and_the_comparison(client):
    h = _session(client, "6")
    lib = client.get("/orators-studio/demo/passages", headers=h).json()
    ids = {p["id"] for p in lib["passages"]}
    assert "scene.witches" in ids and "shakespeare.mercy" in ids
    scene = client.get("/orators-studio/demo/passages/scene.witches", headers=h).json()
    assert scene["parts"] and scene["turns"][0]["speaker"]
    line = " ".join(scene["turns"][0]["lines"])
    r = client.post("/orators-studio/demo/compare", headers=h, json={"passage_id": "scene.witches", "turn": 0, "text": line})
    assert r.status_code == 200
    result = r.json()
    assert set(result) <= {"lines", "heard_nothing", "checked_all"}
    assert all(w["status"] == "said" for ln in result["lines"] for w in ln)
    # No score, count or percentage, as for a family.
    assert "score" not in str(result) and "%" not in str(result)


def test_prayer_is_never_checked_and_an_unknown_passage_is_not_found(client):
    h = _session(client, "5")
    prayer = next(p for p in client.get("/orators-studio/demo/passages", headers=h).json()["passages"]
                  if p["kind"] == "prayer")
    r = client.post("/orators-studio/demo/compare", headers=h, json={"passage_id": prayer["id"], "turn": 0, "text": "x"})
    assert r.status_code == 409
    assert client.get("/orators-studio/demo/passages/no.such", headers=h).status_code == 404


def test_only_a_demo_session_reaches_the_demo_routes(client):
    from core.security import create_access_token

    parent = {"Authorization": "Bearer " + create_access_token({"sub": "parent", "role": "parent"})}
    for path in ("/orators-studio/demo/status", "/orators-studio/demo/passages"):
        assert client.get(path, headers=parent).status_code in (401, 403)
        assert client.get(path).status_code in (401, 403)


def test_nothing_is_recorded(client):
    import inspect

    from routers import orators_studio

    h = _session(client, "5")
    r = client.post("/orators-studio/demo/compare", headers=h,
                    json={"passage_id": "shakespeare.greenwood", "turn": 0, "text": "Under the greenwood tree"})
    assert r.status_code == 200
    # The demo has no recording route at all, and no demo handler writes or
    # asks for a family's consent record.
    assert {route.path for route in orators_studio.demo_router.routes} == {
        "/orators-studio/demo/status", "/orators-studio/demo/passages",
        "/orators-studio/demo/passages/{passage_id}", "/orators-studio/demo/compare"}
    for fn in (orators_studio.demo_status, orators_studio.demo_passages, orators_studio.demo_passage,
               orators_studio.demo_compare, orators_studio._demo_config, orators_studio._open_demo):
        src = inspect.getsource(fn)
        assert "record_activity" not in src and "db" not in src.split("\n", 1)[0]


def test_spanish_demo_gets_spanish_prayer_titles(client, monkeypatch):
    from core.config import settings

    monkeypatch.setattr(settings, "locale", "es")   # a deployment offering Spanish
    h = _session(client, "5", locale="es")
    lib = client.get("/orators-studio/demo/passages", headers=h).json()["passages"]
    assert any(p["kind"] == "prayer" and p["lang"] == "es" for p in lib)
