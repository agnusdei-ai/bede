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
    assert set(result) <= {"lines", "heard_nothing", "checked_all", "pause_help"}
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
        "/orators-studio/demo/passages/{passage_id}", "/orators-studio/demo/compare",
        "/orators-studio/demo/own-passage", "/orators-studio/demo/own-passage/file"}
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


# ── The student's own passage (owner direction 2026-12-03) ───────────────────
# Typed, or read from a .txt, a PDF or a photo. Every file goes through
# services/file_safety.py (its kind from its bytes, the virus scan when one is
# set up, a rebuilt picture and the lesson content check for a photo), every
# passage through the safeguarding check, and nothing is stored.

import base64
import io


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _png() -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, "PNG")
    return _b64(buf.getvalue())


OWN = "QUINCE: Is all our company here?\nBOTTOM: You were best to call them generally, man by man."


def test_a_typed_passage_is_practiced_and_checked_without_being_kept(client):
    h = _session(client, "6")
    r = client.post("/orators-studio/demo/own-passage", headers=h, json={"text": OWN})
    assert r.status_code == 200, r.text
    p = r.json()["passage"]
    assert p["kind"] == "own" and p["parts"] == ["Quince", "Bottom"] and p["checks"] is True
    good = client.post("/orators-studio/demo/compare", headers=h, json={
        "passage_id": p["id"], "turn": 0, "text": "Is all our company here", "own_text": OWN})
    assert good.status_code == 200
    assert all(w["status"] == "said" for line in good.json()["lines"] for w in line)
    # The id is tied to the text: another text, or none, is not this passage.
    for other in ({"own_text": OWN + " more"}, {}):
        bad = client.post("/orators-studio/demo/compare", headers=h,
                          json={"passage_id": p["id"], "turn": 0, "text": "x", **other})
        assert bad.status_code == 404


def test_an_empty_passage_is_refused_and_a_worrying_one_takes_the_safeguarding_path(client, monkeypatch):
    import time

    from core import audit
    from services import email_service

    h = _session(client, "6")
    assert client.post("/orators-studio/demo/own-passage", headers=h, json={"text": "  <b></b> "}).status_code == 422
    mail = []

    async def send_email(to, *_, **__):
        mail.append(to)
        return True

    monkeypatch.setattr(email_service, "send_email", send_email)
    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service.settings, "parent_email", "parent@example.test")
    for text in ["I want to kill myself"] * 4 + ["My swim coach rubs my back and I hate it"]:
        r = client.post("/orators-studio/demo/own-passage", headers=h, json={"text": text})
        assert r.status_code == 200 and r.json()["safeguarding"] is True and "passage" not in r.json()
    for _ in range(100):
        if not audit._background_tasks:
            break
        time.sleep(0.02)
    assert not audit._background_tasks and mail == []  # answered, and no family is emailed


def test_a_text_file_and_a_pdf_are_read_without_a_model(client, monkeypatch):
    from services import orators_studio as studio
    from tests.test_document_extraction import _build_minimal_pdf

    async def no_model(*a, **k):
        raise AssertionError("a text file or PDF must not reach a model")

    monkeypatch.setattr(studio, "read_page_text", no_model)
    h = _session(client, "6")
    txt = client.post("/orators-studio/demo/own-passage/file", headers=h,
                      json={"kind": "txt", "content_base64": _b64(b"Under the greenwood tree\nWho loves to lie with me")})
    assert txt.json() == {"text": "Under the greenwood tree\nWho loves to lie with me", "cut": False}
    # A longer file says that only its first part was kept: over the studio's
    # own length, over the file reader's, and over the number of lines.
    for raw in (b"a" * 4001, b"word " * 2000, b"line\n" * 81):
        long = client.post("/orators-studio/demo/own-passage/file", headers=h,
                           json={"kind": "txt", "content_base64": _b64(raw)}).json()
        assert long["cut"] is True and 0 < len(long["text"]) <= studio.MAX_PARENT_TEXT
    fits = client.post("/orators-studio/demo/own-passage/file", headers=h,
                       json={"kind": "txt", "content_base64": _b64(b"line\n\n" * 80)})
    assert fits.json()["cut"] is False
    pdf = client.post("/orators-studio/demo/own-passage/file", headers=h,
                      json={"kind": "pdf", "content_base64": _b64(_build_minimal_pdf("Fair is foul"))})
    assert pdf.status_code == 200 and "Fair is foul" in pdf.json()["text"]


def test_a_file_is_judged_by_its_bytes_and_scanned(client, monkeypatch):
    from services import file_safety
    from services.practice.upload_safety import ScannerFlagged, ScannerUnavailable

    h = _session(client, "6")
    post = lambda kind, raw: client.post("/orators-studio/demo/own-passage/file", headers=h,  # noqa: E731
                                         json={"kind": kind, "content_base64": _b64(raw)})
    # A program or a PDF named as text, and a text named as a PDF, are refused.
    assert post("txt", b"MZ\x90\x00 not text").status_code == 400
    assert post("txt", b"%PDF-1.4 hidden").status_code == 400
    assert post("pdf", b"just words").status_code == 400
    assert post("image", b"%PDF-1.4 not a photo").status_code == 400
    scanned = []

    async def flagged(raw):
        scanned.append(raw)
        raise ScannerFlagged("Eicar-Test-Signature")

    monkeypatch.setattr(file_safety, "scan", flagged)
    assert post("txt", b"Under the greenwood tree").status_code == 400
    assert post("image", base64.b64decode(_png())).status_code == 400
    assert len(scanned) == 2   # the text file and the photo were both scanned

    async def down(raw):
        raise ScannerUnavailable("no answer")

    monkeypatch.setattr(file_safety, "scan", down)
    assert post("txt", b"Under the greenwood tree").status_code == 503   # fails closed


def test_a_photo_is_rebuilt_checked_and_read_and_counts_against_the_demo_quota(client, monkeypatch):
    import core.demo_code_session as demo_session
    import routers.tutor as tutor
    from services import orators_studio as studio

    seen = {}

    async def screen(picture, auth, student, request):
        seen["screened"] = picture
        return None, None

    async def read(client_, picture):
        seen["read"] = picture
        return "Where the bee sucks, there suck I", True

    claims = []
    real_claim = demo_session.claim_message

    async def claim(code):
        claims.append(code)
        return await real_claim(code)

    monkeypatch.setattr(tutor, "_screen_lesson_picture", screen)
    monkeypatch.setattr(studio, "read_page_text", read)
    monkeypatch.setattr(demo_session, "claim_message", claim)
    h = _session(client, "6")
    original = _png()
    r = client.post("/orators-studio/demo/own-passage/file", headers=h, json={"kind": "image", "content_base64": original})
    assert r.json() == {"text": "Where the bee sucks, there suck I", "cut": True}
    # What was checked and read is the rebuilt picture, and the same one.
    assert seen["screened"] == seen["read"] and base64.b64decode(seen["read"]).startswith(b"\x89PNG")
    assert len(claims) == 2   # the content check and the reading


def test_a_photo_the_check_refuses_is_never_read_and_a_crisis_alerts(client, monkeypatch):
    import routers.tutor as tutor
    from services import orators_studio as studio, safeguarding_alerts

    async def read(*a):
        raise AssertionError("a refused photo must not be read")

    monkeypatch.setattr(studio, "read_page_text", read)
    h = _session(client, "6")

    async def off_topic(*a):
        return "Bede can use pictures that are part of the lesson.", None

    monkeypatch.setattr(tutor, "_screen_lesson_picture", off_topic)
    r = client.post("/orators-studio/demo/own-passage/file", headers=h, json={"kind": "image", "content_base64": _png()})
    assert r.json() == {"refused": True, "message": "Bede can use pictures that are part of the lesson."}

    sent = []

    async def deliver(**kw):
        sent.append(kw)
        return "sent"

    async def crisis(*a):
        return "safe words", "self_harm"

    monkeypatch.setattr(tutor, "_screen_lesson_picture", crisis)
    monkeypatch.setattr(safeguarding_alerts, "deliver", deliver)
    r = client.post("/orators-studio/demo/own-passage/file", headers=h, json={"kind": "image", "content_base64": _png()})
    assert r.json()["safeguarding"] is True
