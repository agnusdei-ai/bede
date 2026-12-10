"""Two pieces of learning evidence the work ledger did not keep.

1. Answer exposure (B1). When a K-2 round (Sound Time, Number Time) or Map
   Practice SHOWS the child the answer after two misses, nothing used to be
   recorded, so "was shown the answer" looked the same as "never tried". It
   now writes one ledger row with source "answer_shown" and no assistance
   level: never a mastery write, never completed or correct work, counted
   apart by summarize() and by the practice_answers counts. The ledger's
   standing rule stays: an `incorrect` outcome writes no row. Letter Time has
   no answers to show (Bede never checks a child's writing), so it is not
   touched. The public demo writes nothing.

2. Response mode (B3). TutorRequest.input_mode ("typed", "spoken", "drawn")
   is stored in each ledger row written during that lesson turn. An older
   client sends nothing and nothing is stored; the value never reaches a
   prompt.

The routes are driven over real HTTP through main.app, the turn through the
real stream_tutor_response dispatch loop. Each guard was verified by breaking
it (see the PR's test plan).
"""
from __future__ import annotations

import ast
import asyncio
import json as _json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool, StaticPool
from starlette.requests import Request

from core import consent, student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, StudentConfig, get_db
from core.encryption import decrypt_json, encrypt_json, student_aad
from core.security import create_access_token
from models.schemas import SessionConfig, Subject, TutorRequest
from routers import k2_practice as routes
from routers import map_practice as map_routes
from routers.pod import _config_aad
from services import ai_service, map_practice as maps
from services.diagnostic import activity
from services.diagnostic.activity import (
    ACTIVITY_SOURCES,
    ANSWER_SHOWN,
    INPUT_MODES,
    count_from_source,
    record_activity,
    record_answer_shown,
    summarize,
    summarize_records,
)
from services.k2_practice import phonics, practical_math
from tests.test_agentic_tool_loop import _multi_round_stream, _tool_use_events

_API = Path(__file__).resolve().parents[1]


# ── The vocabulary ────────────────────────────────────────────────────────────

def test_answer_shown_is_a_known_source_and_the_modes_are_the_requests():
    assert ANSWER_SHOWN == "answer_shown" and ANSWER_SHOWN in ACTIVITY_SOURCES
    assert INPUT_MODES == ("typed", "spoken", "drawn")
    field = TutorRequest.model_fields["input_mode"]
    assert field.default is None
    for mode in INPUT_MODES:
        assert TutorRequest(session_config=_math_config(),
                            current_subject=Subject.mathematics, child_message="hi",
                            input_mode=mode).input_mode == mode
    with pytest.raises(Exception):
        TutorRequest(session_config=_math_config(),
                     current_subject=Subject.mathematics, child_message="hi", input_mode="handwritten")


def test_an_older_client_that_sends_no_mode_still_validates():
    req = TutorRequest(session_config=_math_config(),
                       current_subject=Subject.mathematics, child_message="hi")
    assert req.input_mode is None


# ── The ledger: rows and summaries ────────────────────────────────────────────

@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        for name, grade, stage in (("Ben", "1", "K-2"), ("Kit", "1", "K-2"), ("Max", "4", "3-5")):
            key = await student_keys.get_or_create(session, name)
            config = SessionConfig(student_name=name, grade=grade, grade_stage=stage)
            session.add(StudentConfig(student_name=name, config_enc=encrypt_json(
                config.model_dump(), _config_aad(name), key)))
        await session.commit()
        routes._progress.clear()
        routes._rounds.clear()
        map_routes._progress.clear()
        yield session
    await engine.dispose()


async def _details(db, name):
    rows = (await db.execute(select(SkillActivityLog).where(
        SkillActivityLog.student_name == name))).scalars().all()
    key = await student_keys.get_existing(db, name)
    return [decrypt_json(r.detail_enc, student_aad(
        "skill_activity_log", "detail_enc", name, r.subject_area, r.skill_id), key) for r in rows]


@pytest.mark.asyncio
async def test_a_shown_answer_row_has_no_assistance_and_no_score(db):
    assert await record_answer_shown(db, "Ben", "phonics", "cvc_blending", "Blending") is True
    (detail,) = await _details(db, "Ben")
    assert detail["source"] == ANSWER_SHOWN
    assert detail["assistance"] is None
    assert detail["quality"] is None and detail["distinction"] is None and detail["speed"] is None
    assert "input_mode" not in detail


@pytest.mark.asyncio
async def test_the_incorrect_rule_stays_no_row(db):
    assert await record_activity(db, "Ben", "phonics", "cvc_blending", "Blending", "incorrect") is False
    assert await _details(db, "Ben") == []


@pytest.mark.asyncio
async def test_summarize_keeps_shown_answers_apart_from_finished_work(db):
    await record_activity(db, "Ben", "phonics", "cvc_blending", "Blending", "correct", source="practice_round")
    await record_answer_shown(db, "Ben", "phonics", "cvc_blending", "Blending")
    await record_answer_shown(db, "Ben", "phonics", "cvc_blending", "Blending")
    await record_answer_shown(db, "Ben", "phonics", "letter_sound", "Letter sounds")
    summary = await summarize(db, "Ben")
    assert summary["total"] == 1 and summary["answers_shown"] == 3
    by_skill = {s["skill_id"]: s for s in summary["skills"]}
    blending, sounds = by_skill["cvc_blending"], by_skill["letter_sound"]
    assert (blending["completed"], blending["answers_shown"], blending["unaided"]) == (1, 2, 1)
    # A skill met only by shown answers has no finished work and no assistance.
    assert (sounds["completed"], sounds["answers_shown"]) == (0, 1)
    assert sounds["unaided"] == sounds["with_a_hint"] == sounds["with_help"] == sounds["scored"] == 0
    assert sounds["last_worked"] is not None
    # Never counted as practice answers (the Progress calibration line).
    assert await count_from_source(db, "Ben", "phonics", "practice_round") == 1
    assert await count_from_source(db, "Ben", "phonics", ANSWER_SHOWN) == 3
    summary_view = await phonics_summary(db, "Ben")
    assert summary_view["practice_answers"] == 1


async def phonics_summary(db, name):
    from services.diagnostic import phonics as phonics_record
    await phonics_record.process_evidence(db, name, "cvc_blending", "correct")
    return await phonics_record.get_phonics_summary(db, name)


@pytest.mark.asyncio
async def test_the_pod_roster_lists_no_one_for_shown_answers_alone(db):
    await record_activity(db, "Ben", "phonics", "cvc_blending", "Blending", "correct")
    await record_answer_shown(db, "Kit", "phonics", "cvc_blending", "Blending")
    await record_answer_shown(db, "Kit", "phonics", "letter_sound", "Letter sounds")
    roster = await activity.pod_activity(db, ["Ben", "Kit"])
    assert [s["skill_id"] for s in roster["skills"]] == ["cvc_blending"]
    assert [w["student_name"] for w in roster["skills"][0]["worked_by"]] == ["Ben"]


def test_initiative_is_untouched_by_shown_answers():
    shown = {"skill_id": "a", "label": "A", "source": ANSWER_SHOWN, "assistance": None}
    summary = summarize_records([("a", "phonics", shown, "2026-12-01T00:00:00")], "Ben", 30)
    signal = activity.initiative_signal(summary)
    assert signal["scored_activities"] == 0 and signal["standout_skills"] == []


def test_input_modes_are_counted_over_finished_work_only_and_missing_stays_missing():
    def row(mode=None, source=None):
        d = {"skill_id": "a", "label": "A", "assistance": "unaided"}
        if mode:
            d["input_mode"] = mode
        if source:
            d["source"] = source
        return ("a", "mathematics", d, "2026-12-01T00:00:00")

    summary = summarize_records(
        [row("typed"), row("spoken"), row("spoken"), row("drawn"), row(), row("chanted"),
         row(source=ANSWER_SHOWN)], "Ben", 30)
    (entry,) = summary["skills"]
    assert entry["completed"] == 6
    assert entry["input_modes"] == {"typed": 1, "spoken": 2, "drawn": 1}


@pytest.mark.asyncio
async def test_record_activity_stores_only_a_known_mode(db):
    await record_activity(db, "Ben", "mathematics", "oa.add_within_20", "Add", "correct", input_mode="spoken")
    await record_activity(db, "Ben", "mathematics", "oa.add_within_20", "Add", "correct", input_mode="shouted")
    await record_activity(db, "Ben", "mathematics", "oa.add_within_20", "Add", "correct")
    modes = sorted(d.get("input_mode", "-") for d in await _details(db, "Ben"))
    assert modes == ["-", "-", "spoken"]


# ── Shown answers through the routes (no HTTP): overlap and round limits ───────

PARENT = {"role": "parent", "sub": "parent", "iat": 1000, "exp": 9000}


async def _phonics_send(db, name, lesson, index, choice, auth=PARENT):
    return await routes.answer(name, lesson["lesson_id"],
                               routes.PhonicsAnswer(phase="your_turn", index=index, choice=choice),
                               auth=auth, db=db)


def _ptask(name, lesson, index):
    level, domain, seed, _audio = routes.read_lesson_id(name, lesson["lesson_id"])
    return phonics.build_task(level, domain, seed, "your_turn", index)


def _wrong(task):
    return next(c for c in task.choices if c != task.accept_choice)


@pytest.mark.asyncio
async def test_two_overlapping_second_misses_write_one_row(db):
    lesson = await routes.new_lesson("Ben", auth=PARENT, db=db)
    task = _ptask("Ben", lesson, 0)
    await _phonics_send(db, "Ben", lesson, 0, _wrong(task))
    results = await asyncio.gather(*[_phonics_send(db, "Ben", lesson, 0, _wrong(task)) for _ in range(3)])
    assert sum("reveal" in r for r in results) >= 1
    assert await count_from_source(db, "Ben", "phonics", ANSWER_SHOWN) == 1


@pytest.mark.asyncio
async def test_a_shown_answer_belongs_to_the_recorded_round_and_its_limit(db):
    """It claims the sign-in's round like a right answer, counts toward
    MAX_RECORDED_ANSWERS, and in a second lesson of the same sign-in writes
    nothing (practice only)."""
    first = await routes.new_lesson("Ben", auth=PARENT, db=db)
    for index in range(phonics.YOUR_TURN_TASKS):
        task = _ptask("Ben", first, index)
        await _phonics_send(db, "Ben", first, index, _wrong(task))
        await _phonics_send(db, "Ben", first, index, _wrong(task))
    assert await count_from_source(db, "Ben", "phonics", ANSWER_SHOWN) == phonics.YOUR_TURN_TASKS
    entry = routes._rounds[next(iter(routes._rounds))]
    assert entry["count"] == routes.MAX_RECORDED_ANSWERS
    another = await routes.new_lesson("Ben", auth=PARENT, db=db)
    task = _ptask("Ben", another, 0)
    await _phonics_send(db, "Ben", another, 0, _wrong(task))
    shown = await _phonics_send(db, "Ben", another, 0, _wrong(task))
    assert "reveal" in shown
    right = await _phonics_send(db, "Ben", another, 1, _ptask("Ben", another, 1).accept_choice)
    assert right.get("practice_only") is True
    assert len(await _details(db, "Ben")) == phonics.YOUR_TURN_TASKS


@pytest.mark.asyncio
async def test_a_shown_answer_after_two_right_ones_fills_the_round(db):
    lesson = await routes.new_lesson("Ben", auth=PARENT, db=db)
    for index in (0, 1):
        assert (await _phonics_send(db, "Ben", lesson, index, _ptask("Ben", lesson, index).accept_choice))["recorded"]
    task = _ptask("Ben", lesson, 2)
    await _phonics_send(db, "Ben", lesson, 2, _wrong(task))
    await _phonics_send(db, "Ben", lesson, 2, _wrong(task))
    details = await _details(db, "Ben")
    assert sorted(d.get("source") for d in details) == ["answer_shown", "practice_round", "practice_round"]


# ── Shown answers over real HTTP ──────────────────────────────────────────────

@pytest.fixture
def http(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/exposure.sqlite"

    async def _create():
        eng = create_async_engine(url, poolclass=NullPool)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await eng.dispose()

    asyncio.run(_create())
    engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database_module, "AsyncSessionLocal", factory)
    monkeypatch.setattr(database_module, "engine", engine)
    if encryption_module._DATA_KEY is None:
        from Crypto.Random import get_random_bytes
        monkeypatch.setattr(encryption_module, "_DATA_KEY", get_random_bytes(32))
    student_keys.clear_cache()
    routes._rounds.clear()
    routes._progress.clear()
    map_routes._progress.clear()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        headers = {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}
        configs = [dict(student_name="Ben", grade="1", grade_stage="K-2",
                        subjects=["language_arts", "mathematics", "history"])]
        r = c.post("/pod/configs", headers=headers,
                   json={"configs": configs, "consent_notice_hash": consent.notice_hash()})
        assert r.status_code == 204, r.text

        def details(name="Ben"):
            async def _q():
                async with factory() as s:
                    return await _details(s, name)
            return c.portal.call(_q)

        def profiles(name="Ben"):
            async def _q():
                async with factory() as s:
                    rows = (await s.execute(select(MasteryProfile).where(
                        MasteryProfile.student_name == name))).scalars().all()
                    key = await student_keys.get_existing(s, name)
                    return {r.subject_area: (r.evidence_count, decrypt_json(r.profile_enc, student_aad(
                        "mastery_profiles", "profile_enc", name, r.subject_area), key)) for r in rows}
            return c.portal.call(_q)

        yield c, headers, details, profiles
        main.app.dependency_overrides.pop(get_db, None)
    student_keys.clear_cache()


def _post(c, headers, path, index, choice):
    return c.post(path, headers=headers, json={"phase": "your_turn", "index": index, "choice": choice})


@pytest.mark.parametrize("area", ["phonics", "math"])
def test_http_a_shown_answer_writes_one_row_and_leaves_the_estimate_alone(http, area):
    c, headers, details, profiles = http
    lesson = c.get(f"/k2-practice/Ben/{area}/lesson", headers=headers)
    assert lesson.status_code == 200, lesson.text
    lesson = lesson.json()
    path = f"/k2-practice/Ben/{area}/lessons/{lesson['lesson_id']}/answers"
    level, item, seed, _audio = routes.read_lesson_id(
        "Ben", lesson["lesson_id"], area="phonics" if area == "phonics" else "math")
    build = phonics.build_task if area == "phonics" else practical_math.build_task
    tasks = [build(level, item, seed, "your_turn", i) for i in range(2)]

    # A right answer first, so there is an estimate to leave alone.
    right = _post(c, headers, path, 0, tasks[0].accept_choice)
    assert right.status_code == 200 and right.json()["recorded"] is True, right.text
    before = profiles()
    assert before, "the right answer should have written an estimate"

    one = _post(c, headers, path, 1, _wrong(tasks[1])).json()
    assert one["tries_left"] == 1
    two = _post(c, headers, path, 1, _wrong(tasks[1])).json()
    assert two["tries_left"] == 0 and "reveal" in two
    # A retry of the same miss, and a late right answer, write nothing more.
    _post(c, headers, path, 1, _wrong(tasks[1]))
    late = _post(c, headers, path, 1, tasks[1].accept_choice).json()
    assert late["recorded"] is False

    rows = details()
    shown = [d for d in rows if d.get("source") == ANSWER_SHOWN]
    assert len(rows) == 2 and len(shown) == 1
    assert shown[0]["assistance"] is None
    assert profiles() == before, "a shown answer must never move the estimate"

    ledger = c.get("/diagnostic/Ben/activity", headers=headers)
    assert ledger.status_code == 200, ledger.text
    body = ledger.json()
    assert body["total"] == 1 and body["answers_shown"] == 1


def test_http_map_practice_shown_answer_writes_one_row(http):
    c, headers, details, profiles = http
    lesson = c.get("/map-practice/Ben/lesson", headers=headers).json()
    level, skill, seed = map_routes.read_lesson_id("Ben", lesson["lesson_id"])
    task = maps.build_task(level, skill, seed, "your_turn", 0)
    if task.answer_kind == "tap":
        wrong = {"cell": list(next(cell for cell in maps._all_cells(task.scene.cols, task.scene.rows)
                                   if cell not in task.accept_cells))}
    elif task.answer_kind == "scene_choice":
        wrong = {"choice": next(str(i) for i in range(len(task.options)) if str(i) != task.accept_choice)}
    else:
        wrong = {"choice": next(ch for ch in task.choices if ch != task.accept_choice)}
    path = f"/map-practice/Ben/lessons/{lesson['lesson_id']}/answers"
    for _ in range(4):
        r = c.post(path, headers=headers, json={"phase": "your_turn", "index": 0, **wrong})
        assert r.status_code == 200, r.text
    rows = details()
    assert [d.get("source") for d in rows] == [ANSWER_SHOWN]
    assert rows[0]["subject_area"] == "map_skills" and rows[0]["assistance"] is None
    assert profiles() == {}


# ── The public demo writes nothing ────────────────────────────────────────────

@pytest.fixture
def demo_client(demo_db, test_client_with_database_context, monkeypatch):
    import main
    import core.database as database
    from core import middleware
    from services.k2_practice import demo_rounds

    middleware.reset_rate_limiter()
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 1000)
    demo_rounds.clear_state()
    with test_client_with_database_context(main.app, database.engine) as client:
        yield client
    demo_rounds.clear_state()


def test_demo_shown_answers_write_nothing(demo_client, demo_db):
    from core.database import DemoCodeActivityLog, StudentKey
    from services.k2_practice import demo_rounds

    code = demo_client.post("/auth/demo-code", json={"grade": "1", "student_name": "Sam"}).json()["code"]
    login = demo_client.post("/auth/login", json={"role": "demo_code", "credential": code})
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}

    async def counts():
        async with demo_db() as s:
            return tuple([await s.scalar(select(func.count()).select_from(t))
                          for t in (SkillActivityLog, MasteryProfile, StudentConfig, StudentKey,
                                    DemoCodeActivityLog)])

    before = demo_client.portal.call(counts)
    for area in ("phonics", "maps"):
        lesson = demo_client.get(f"/k2-practice/demo/{area}/lesson", headers=headers).json()
        task = demo_rounds._task(demo_rounds._rounds[lesson["lesson_id"]], "your_turn", 0)
        if area == "maps" and task.answer_kind == "tap":
            cells = [(x, y) for x in range(task.scene.cols) for y in range(task.scene.rows)]
            wrong = {"cell": list(next(cl for cl in cells if cl not in task.accept_cells))}
        elif area == "maps" and task.answer_kind == "scene_choice":
            wrong = {"choice": next(str(i) for i in range(len(task.options)) if str(i) != task.accept_choice)}
        else:
            wrong = {"choice": next(ch for ch in task.choices if ch != task.accept_choice)}
        for _ in range(2):
            r = demo_client.post(f"/k2-practice/demo/{area}/lessons/{lesson['lesson_id']}/answers",
                                 headers=headers, json={"phase": "your_turn", "index": 0, **wrong})
            assert r.status_code == 200, r.text
        assert "reveal" in r.json()
    # Number Time in the demo.
    lesson = demo_client.get("/k2-practice/demo/math/lesson", headers=headers).json()
    from services.k2_practice.demo_math import _decode_id
    from core.security import decode_token
    claims, _ = _decode_id(decode_token(headers["Authorization"].split(" ", 1)[1]), lesson["lesson_id"])
    answer = practical_math.build_task(claims["level"], claims["topic"], claims["seed"], "your_turn", 0).accept_choice
    wrong = next(ch for ch in lesson["your_turn"][0]["choices"] if ch != answer)
    for n in range(2):
        r = demo_client.post(f"/k2-practice/demo/math/lessons/{lesson['lesson_id']}/answers", headers=headers,
                             json={"phase": "your_turn", "index": 0, "choice": wrong,
                                   "submission_id": f"submission_shown_{n:02d}"})
        assert r.status_code == 200, r.text
    assert "reveal" in r.json()
    assert demo_client.portal.call(counts) == before


# ── Response mode through a real lesson turn ──────────────────────────────────

def _math_config():
    return SessionConfig(student_name="Max", grade="4", grade_stage="3-5", subjects=[Subject.mathematics])


async def _turn(db, mode, child_message="seven"):
    """One real turn in which the model calls record_skill_evidence. Returns
    the kwargs of every request sent to the model."""
    fake, _state = _multi_round_stream([
        (list(_tool_use_events("t0", "record_skill_evidence",
                               {"probe_id": "probe.oa.add_within_20", "outcome": "correct",
                                "confidence": 0.8})), "end_turn"),
    ])
    sent = []

    def _spy(**kwargs):
        sent.append(kwargs)
        return fake(**kwargs)

    with patch.object(ai_service._client.messages, "stream", side_effect=_spy):
        async for _ in ai_service.stream_tutor_response(
            config=_math_config(), subject=Subject.mathematics, history=[],
            child_message=child_message, db=db, input_mode=mode,
        ):
            pass
    return sent


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["typed", "spoken", "drawn"])
async def test_a_turns_mode_is_stored_on_the_row_it_writes(db, mode):
    await _turn(db, mode)
    (detail,) = await _details(db, "Max")
    assert detail["skill_id"] == "oa.add_within_20" and detail["input_mode"] == mode


@pytest.mark.asyncio
async def test_an_older_client_turn_stores_no_mode(db):
    await _turn(db, None)
    (detail,) = await _details(db, "Max")
    assert "input_mode" not in detail


@pytest.mark.asyncio
async def test_the_model_is_sent_exactly_the_same_request_whatever_the_mode():
    """The behavioural half of 'never reaches a prompt': system, messages and
    tools are identical for every mode, and for none. Run without a database,
    so no turn's own record changes the next turn's mastery note."""
    seen = []
    for mode in (None, "typed", "spoken", "drawn"):
        (kwargs,) = await _turn(None, mode)
        seen.append(_json.dumps({k: kwargs.get(k) for k in ("system", "messages", "tools")},
                                sort_keys=True, default=str))
    assert len(set(seen)) == 1
    for mode in INPUT_MODES:
        # A bare scan too: no mode word was added by this feature anywhere
        # the model reads (each word is checked as the quoted value).
        assert f'"{mode}"' not in seen[0]


@pytest.mark.asyncio
async def test_a_demo_turn_stores_the_mode_on_the_sessions_own_ledger(demo_db):
    from core.demo_code_session import generate_code, get_activities
    code = (await generate_code(grade="4", student_name="Sam"))
    code = code if isinstance(code, str) else code["code"]
    fake, _state = _multi_round_stream([
        (list(_tool_use_events("t0", "record_skill_evidence",
                               {"probe_id": "probe.oa.add_within_20", "outcome": "correct",
                                "confidence": 0.8})), "end_turn"),
    ])
    with patch.object(ai_service._client.messages, "stream", side_effect=fake):
        async for _ in ai_service.stream_tutor_response(
            config=SessionConfig(student_name="Sam", grade="4", grade_stage="3-5"),
            subject=Subject.mathematics, history=[], child_message="seven",
            demo_code=code, input_mode="spoken",
        ):
            pass
    entries = await get_activities(code)
    assert [e.get("input_mode") for e in entries] == ["spoken"]


# ── The router hands the request's mode to the stream ────────────────────────

def _fake_request() -> Request:
    return Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [None, "typed", "spoken", "drawn"])
async def test_the_router_passes_input_mode_through(monkeypatch, mode):
    import routers.tutor as tutor_module

    seen = {}

    async def capturing_stream(*args, **kwargs):
        seen.update(kwargs)
        yield '{"type": "done"}'

    monkeypatch.setattr(tutor_module, "stream_tutor_response", capturing_stream)
    monkeypatch.setattr(tutor_module, "log_event_nowait", lambda *a, **k: None)
    body = {"session_config": _math_config().model_dump(mode="json"),
            "current_subject": "mathematics", "child_message": "seven"}
    if mode:
        body["input_mode"] = mode
    req = TutorRequest.model_validate(body)
    response = await tutor_module.chat(req, _fake_request(), auth={"role": "parent"}, db=None)
    _ = [c async for c in response.body_iterator]
    assert "input_mode" in seen and seen["input_mode"] == mode


# ── The structural half: input_mode only reaches the ledger writers ───────────

#: The only functions in services/ai_service.py allowed to touch input_mode:
#: the stream that receives it and the ledger writers it is handed to.
_ALLOWED = {
    "stream_tutor_response", "_record_work_done", "_record_work_done_demo",
    "_record_skill_evidence", "_record_phonics_evidence", "_record_literacy_evidence",
    "_record_language_evidence", "_record_music_evidence", "_record_science_evidence",
    "_record_nature_study_evidence", "_record_observational_evidence",
}


def _functions_touching(name: str, path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Only this function's own body, not functions nested in it.
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Name) and sub.id == name) or (
                        isinstance(sub, ast.arg) and sub.arg == name) or (
                        isinstance(sub, ast.keyword) and sub.arg == name):
                    found.add(node.name)
                    break
    return found


def test_input_mode_never_reaches_a_prompt_builder():
    """A model told "this child typed" or "this child spoke" has been handed
    something Bede has no business treating a child differently for. Asserted
    on the whole prompt-building service: input_mode may appear only in the
    stream's signature and the ledger writers it is passed to."""
    touched = _functions_touching("input_mode", _API / "services" / "ai_service.py")
    assert touched, "the scan found nothing: it no longer sees the parameter"
    assert touched <= _ALLOWED, f"input_mode reached {sorted(touched - _ALLOWED)}"
    # Nor any other module that builds a prompt.
    for rel in ("services/moderation.py", "services/policy_engine.py",
                "services/adversarial_detection.py", "services/content_screen.py"):
        assert "input_mode" not in (_API / rel).read_text(), rel


def test_the_mode_is_never_in_the_prompt_text_names():
    source = (_API / "services" / "ai_service.py").read_text()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name.endswith("_note") or node.name.startswith("_build_")):
            assert "input_mode" not in ast.get_source_segment(source, node), node.name


# ── The parent export carries both ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_parent_export_holds_shown_answers_and_the_mode(db):
    """The family's copy of their data (services/student_export.py) includes
    the new facts: a shown-answer row and a lesson row's input mode."""
    from services.student_export import export_student

    await record_answer_shown(db, "Ben", "phonics", "cvc_blending", "Blending")
    await record_activity(db, "Ben", "mathematics", "oa.add_within_20", "Add", "correct", input_mode="spoken")
    exported = _json.dumps(await export_student(db, "Ben"), default=str)
    assert f'"source": "{ANSWER_SHOWN}"' in exported
    assert '"input_mode": "spoken"' in exported


# ── The methods page says the same ────────────────────────────────────────────

def test_the_assessment_methods_page_describes_shown_answers_and_the_mode():
    """docs/ASSESSMENT_METHODS.md lists every evidence route for parents and
    reviewers; both practice sections and the work-record introduction must say
    what a shown answer now writes, and the introduction must name the mode."""
    doc = (_API.parent / "docs" / "ASSESSMENT_METHODS.md").read_text()
    for name in ("K-2 practice rounds", "Map Practice (K-2)"):
        body = doc.split(f"## {name}", 1)[1].split("\n## ", 1)[0]
        assert '"answer shown, not assessed"' in body and f"`{ANSWER_SHOWN}`" in body, name
    intro = " ".join(doc.split("\n## ", 1)[0].split())
    assert f"`{ANSWER_SHOWN}`" in intro and "`input_mode`" in intro
    assert "never put in a prompt" in intro
