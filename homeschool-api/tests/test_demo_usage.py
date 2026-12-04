"""Public-demo usage counts (services/demo_usage.py).

Real SQLite through the shared `demo_db` fixture, and the real routes for the
three counted events. Each guard was verified by breaking it.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.requests import Request

import core.database as database
from core.config import settings
from services import demo_usage

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("demo_db")]

REPO = Path(__file__).resolve().parents[2]
DAY1 = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
DAY2 = DAY1 + timedelta(days=1)
IP_A, IP_B = "203.0.113.7", "198.51.100.23"
UA_1, UA_2 = "Mozilla/5.0 (iPad)", "Mozilla/5.0 (Windows)"


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "demo_usage_metrics_enabled", True)


async def _rows(model):
    async with database.AsyncSessionLocal() as db:
        return list((await db.execute(select(model))).scalars())


def _request(ip=IP_A, ua=UA_1) -> Request:
    return Request({"type": "http", "client": (ip, 5555), "headers": [(b"user-agent", ua.encode())]})


async def _drain():
    from core import audit
    while audit._background_tasks:
        await asyncio.gather(*list(audit._background_tasks))


# ── what is stored ───────────────────────────────────────────────────────────
async def test_nothing_is_counted_when_switched_off():
    assert settings.demo_usage_metrics_enabled is False          # the default
    assert await demo_usage.record("turn", IP_A, UA_1, now=DAY1) is False
    assert await _rows(database.DemoUsageEvent) == []


async def test_no_address_or_browser_is_stored(enabled):
    assert await demo_usage.record("code_minted", IP_A, UA_1, now=DAY1)
    (event,) = await _rows(database.DemoUsageEvent)
    stored = " ".join(str(getattr(event, c.name)) for c in database.DemoUsageEvent.__table__.columns)
    assert IP_A not in stored and "iPad" not in stored
    assert re.fullmatch(r"[0-9a-f]{64}", event.ip_token) and event.ip_token != event.visitor_token
    columns = {c.name for c in database.DemoUsageEvent.__table__.columns}
    assert columns == {"id", "day", "kind", "ip_token", "visitor_token", "detail"}


async def test_unknown_kinds_are_not_counted(enabled):
    assert await demo_usage.record("page_view", IP_A, UA_1, now=DAY1) is False


async def test_the_same_address_matches_within_a_day_but_not_across_days(enabled):
    for now in (DAY1, DAY1 + timedelta(hours=2), DAY2):
        await demo_usage.record("turn", IP_A, UA_1, now=now)
    events = await _rows(database.DemoUsageEvent)
    day1 = {e.ip_token for e in events if e.day == "2026-12-07"}
    day2 = {e.ip_token for e in events if e.day == "2026-12-08"}
    assert len(day1) == 1 and len(day2) == 1 and day1 != day2


async def test_the_salt_is_random_not_derived_from_the_secret(enabled):
    await demo_usage.record("turn", IP_A, UA_1, now=DAY1)
    first = (await _rows(database.DemoUsageEvent))[0].ip_token
    async with database.AsyncSessionLocal() as db:            # same day, same secret, a fresh salt
        await db.execute(database.DemoUsageEvent.__table__.delete())
        await db.execute(database.DemoUsageSalt.__table__.delete())
        await db.commit()
    await demo_usage.record("turn", IP_A, UA_1, now=DAY1)
    assert (await _rows(database.DemoUsageEvent))[0].ip_token != first


async def test_two_requests_creating_the_days_salt_at_once_share_one(enabled):
    await demo_usage.record("turn", IP_A, UA_1, now=DAY1)
    existing = (await _rows(database.DemoUsageSalt))[0].salt
    async with database.AsyncSessionLocal() as db:
        real_get, calls = db.get, []

        async def miss_once(model, key, **kw):
            calls.append(key)
            return None if len(calls) == 1 else await real_get(model, key, **kw)

        db.get = miss_once
        assert await demo_usage._salt_for(db, "2026-12-07") == existing
    assert len(await _rows(database.DemoUsageSalt)) == 1


async def test_a_failure_never_reaches_the_demo(enabled, monkeypatch):
    def broken():
        raise RuntimeError("database down")
    monkeypatch.setattr(database, "AsyncSessionLocal", broken)
    assert await demo_usage.record("turn", IP_A, UA_1, now=DAY1) is False


# ── counting ─────────────────────────────────────────────────────────────────
async def _a_day_of_use(now=DAY1):
    await demo_usage.record("code_minted", IP_A, UA_1, now=now)
    await demo_usage.record("session_started", IP_A, UA_1, now=now)
    await demo_usage.record("turn", IP_A, UA_1, now=now)
    await demo_usage.record("turn", IP_A, UA_1, now=now)
    await demo_usage.record("code_minted", IP_A, UA_2, now=now)     # a second browser behind the same router
    await demo_usage.record("code_minted", IP_B, UA_1, now=now)


async def test_a_day_is_counted_by_address_and_by_visitor(enabled):
    await _a_day_of_use()
    (day,) = (await demo_usage.report(1, now=DAY1))["days"]
    assert day == {"day": "2026-12-07", "codes_minted": 3, "sessions_started": 1, "turns": 2,
                   "unique_ips": 2, "unique_visitors": 3, "active_visitors": 1, "final": False, "features": {}}


async def test_a_finished_day_is_rolled_up_and_its_tokens_and_salt_deleted(enabled):
    await _a_day_of_use()
    early = await demo_usage.rollup_and_purge(now=DAY2.replace(hour=0, minute=5))    # inside the grace period
    assert early == {"days_rolled_up": 0, "salts_deleted": 1, "weeks_emailed": 0}    # the salt goes as soon as its day is over
    assert len(await _rows(database.DemoUsageEvent)) == 6
    done = await demo_usage.rollup_and_purge(now=DAY2.replace(hour=1))
    assert done == {"days_rolled_up": 1, "salts_deleted": 0, "weeks_emailed": 0}
    assert await _rows(database.DemoUsageEvent) == [] and await _rows(database.DemoUsageSalt) == []
    days = (await demo_usage.report(2, now=DAY2.replace(hour=1)))["days"]
    assert days[0] == {"day": "2026-12-07", "codes_minted": 3, "sessions_started": 1, "turns": 2,
                       "unique_ips": 2, "unique_visitors": 3, "active_visitors": 1, "final": True, "features": {}}


async def test_an_old_salt_is_deleted_even_on_a_day_with_no_events(enabled):
    await demo_usage.record("turn", IP_A, UA_1, now=DAY1)
    async with database.AsyncSessionLocal() as db:
        await db.execute(database.DemoUsageEvent.__table__.delete())
        await db.commit()
    assert (await demo_usage.rollup_and_purge(now=DAY2))["salts_deleted"] == 1


async def test_the_report_never_claims_uniques_across_days(enabled):
    await _a_day_of_use(DAY1)
    await _a_day_of_use(DAY2)
    out = await demo_usage.report(7, now=DAY2)
    assert out["totals"]["codes_minted"] == 6
    assert out["totals"]["sum_of_daily_unique_ips"] == 4
    assert not {"unique_ips", "unique_visitors", "active_visitors"} & out["totals"].keys()
    assert "per day only" in out["note"] and "not a person" in out["note"]
    assert len(out["days"]) == 7


# ── the counted events come from the real routes ─────────────────────────────
async def test_minting_a_demo_code_is_counted(enabled, monkeypatch):
    from routers.auth import create_demo_code
    monkeypatch.setattr(settings, "demo_pin", "740318", raising=False)
    await create_demo_code(None, _request())
    await _drain()
    assert [e.kind for e in await _rows(database.DemoUsageEvent)] == ["code_minted"]


def test_fastapi_hands_the_request_to_the_demo_code_route():
    """The route counts only when it receives the request; a direct test call
    passes none. Check FastAPI really injects it on the served route."""
    from test_app_composition import _assembled_routes
    (route,) = [r for r in _assembled_routes() if getattr(r, "path", "") == "/auth/demo-code"
                and "POST" in getattr(r, "methods", set())]
    assert route.dependant.request_param_name == "request"


async def test_redeeming_a_code_counts_a_session_and_a_bad_code_does_not(enabled, monkeypatch):
    import core.demo_code_session as dcs
    from fastapi import HTTPException
    from models.schemas import LoginRequest
    from routers.auth import login
    monkeypatch.setattr(settings, "demo_pin", "740318", raising=False)
    code = await dcs.generate_code()
    async with database.AsyncSessionLocal() as db:
        await login(LoginRequest(role="demo_code", credential=code), _request(), db)
        with pytest.raises(HTTPException):
            await login(LoginRequest(role="demo_code", credential=code), _request(), db)
    await _drain()
    assert [e.kind for e in await _rows(database.DemoUsageEvent)] == ["session_started"]


async def test_a_chat_turn_is_counted_and_an_over_quota_turn_is_not(enabled, monkeypatch):
    import core.demo_code_session as dcs
    from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest
    from routers.tutor import chat

    async def stream(*a, **k):
        yield '{"type": "done"}'
    monkeypatch.setattr("routers.tutor.stream_tutor_response", stream)
    monkeypatch.setattr(dcs, "_MAX_MESSAGES_PER_CODE", 1)
    code = await dcs.generate_code()
    req = TutorRequest(session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
                       current_subject=Subject.science, conversation_history=[], child_message="Why is the sky blue?")
    for _ in range(2):
        response = await chat(req, _request(), auth={"role": "demo_code", "code": code}, db=None)
        [c async for c in response.body_iterator]
    await _drain()
    events = await _rows(database.DemoUsageEvent)
    assert [(e.kind, e.detail) for e in events] == [("turn", None), ("feature", "subject:science")]


async def test_a_sandbox_demo_turn_is_counted(enabled, monkeypatch):
    import core.demo_code_session as dcs
    from models.schemas import SandboxDemoChatRequest
    from routers.sandbox import demo_chat

    async def stream(*a, **k):
        yield '{"type": "done"}'
    monkeypatch.setattr("routers.sandbox.stream_sandbox_response", stream)
    code = await dcs.generate_code()
    response = await demo_chat(SandboxDemoChatRequest(message="Hello", conversation_history=[]), _request(),
                               auth={"role": "demo_code", "code": code})
    [c async for c in response.body_iterator]
    await _drain()
    assert [e.kind for e in await _rows(database.DemoUsageEvent)] == ["turn"]


# ── who can read it, where it is on, and that it is disclosed ────────────────
def test_the_report_needs_an_elevated_parent():
    """Pinned over real HTTP in test_privileged_elevation.py's GUARDED list and
    in test_app_composition.py's guard table; this checks the route exists."""
    from test_app_composition import _assembled_routes
    (route,) = [r for r in _assembled_routes() if getattr(r, "path", "") == "/admin/demo-usage"]
    assert "require_elevated_parent" in {getattr(d.call, "__name__", "") for d in route.dependant.dependencies}


def test_only_the_public_demo_turns_it_on():
    render = (REPO / "render.yaml").read_text()
    assert re.search(r"key: DEMO_USAGE_METRICS_ENABLED\n\s+value: \"true\"", render)
    for f in ("docker-compose.yml", ".env.example", "homeschool-api/.env.example"):
        assert "DEMO_USAGE_METRICS_ENABLED" not in (REPO / f).read_text(), f


@pytest.mark.parametrize("notice", ["demo/public/privacy.html", "demo/public/privacy.es.html", "site/privacy/index.html"])
def test_the_public_notices_disclose_it(notice):
    text = (REPO / notice).read_text()
    assert "demo-usage-counts" in text, f"{notice} does not describe the demo usage counts"


def test_the_periodic_purge_runs_the_rollup():
    """Counts that are never rolled up keep their tokens forever."""
    import ast
    tree = ast.parse((REPO / "homeschool-api" / "main.py").read_text())
    (purge,) = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_periodic_data_purge"]
    called = {n.func.id for n in ast.walk(purge) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "rollup_and_purge" in called



# ── features used ────────────────────────────────────────────────────────────
async def test_a_feature_name_must_come_from_the_closed_list(enabled):
    for detail in ("Emma's book report", "subject:astrology", None):
        assert await demo_usage.record("feature", IP_A, UA_1, now=DAY1, detail=detail) is False
    assert await demo_usage.record("turn", IP_A, UA_1, now=DAY1, detail="sound_time") is False
    assert await _rows(database.DemoUsageEvent) == []


async def test_features_are_counted_per_day_by_use_and_by_visitor(enabled):
    for ua in (UA_1, UA_1, UA_2):
        await demo_usage.record("feature", IP_A, ua, now=DAY1, detail="sound_time")
    await demo_usage.record("feature", IP_B, UA_1, now=DAY1, detail="grade:2")
    live = (await demo_usage.report(1, now=DAY1))["days"][0]["features"]
    assert live == {"sound_time": {"events": 3, "visitors": 2}, "grade:2": {"events": 1, "visitors": 1}}
    await demo_usage.rollup_and_purge(now=DAY2.replace(hour=1))
    out = await demo_usage.report(2, now=DAY2.replace(hour=1))
    assert out["days"][0]["features"] == live and await _rows(database.DemoUsageEvent) == []
    assert out["features"]["sound_time"] == {"events": 3, "sum_of_daily_visitors": 2}


def test_every_tool_is_counted_on_a_real_route():
    from test_app_composition import _assembled_routes
    wired = set()
    for route in _assembled_routes():
        for d in route.dependant.dependencies:
            if getattr(d.call, "__name__", "") == "count_demo_feature" and d.call.__closure__:
                wired |= {c.cell_contents for c in d.call.__closure__ if isinstance(c.cell_contents, str)}
    assert wired == set(demo_usage.TOOLS)


async def test_only_a_demo_visitor_is_counted(enabled):
    count = demo_usage.count_demo_feature("voice")
    await count(_request(), auth={"role": "parent"})
    await count(_request(), auth={"role": "demo_code", "code": "123456"})
    await _drain()
    assert [e.detail for e in await _rows(database.DemoUsageEvent)] == ["voice"]


# ── three copies: the database, the host's logs, the weekly email ─────────────
SUNDAY = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
AFTER_SUNDAY = SUNDAY + timedelta(days=1)


async def test_rolling_up_a_sunday_emails_the_week_and_logs_each_day(enabled, monkeypatch, caplog):
    from services import email_service
    sent = []

    async def fake_send(to, subject, html_body, **_):
        sent.append((to, subject, html_body))
        return True
    monkeypatch.setattr(settings, "feedback_email", "usage@example.org")
    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_email", fake_send)
    await _a_day_of_use(DAY1)                 # Monday of the same week
    await _a_day_of_use(SUNDAY)
    caplog.set_level("INFO", logger="services.demo_usage")
    out = await demo_usage.rollup_and_purge(now=AFTER_SUNDAY.replace(hour=1))
    assert out["days_rolled_up"] == 2 and out["weeks_emailed"] == 1
    (to, subject, html), = sent
    assert to == "usage@example.org" and "2026-12-13" in subject
    assert "<td>2026-12-07</td><td>3</td>" in html and "<td>2026-12-13</td><td>3</td>" in html
    day_lines = [r.message for r in caplog.records if r.message.startswith("demo usage day=")]
    assert len(day_lines) == 2 and "codes_minted=3" in day_lines[0]
    assert IP_A not in html + "".join(day_lines) and UA_1 not in html + "".join(day_lines)


async def test_losing_email_loses_nothing(enabled, monkeypatch):
    """No email configured, or a send that fails: the rollup still finishes,
    and the counts are still in the database and its export."""
    from services import email_service

    async def failing_send(*a, **k):
        raise RuntimeError("vendor gone")
    monkeypatch.setattr(settings, "feedback_email", "usage@example.org")
    monkeypatch.setattr(email_service, "email_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_email", failing_send)
    await _a_day_of_use(SUNDAY)
    out = await demo_usage.rollup_and_purge(now=AFTER_SUNDAY.replace(hour=1))
    assert out == {"days_rolled_up": 1, "salts_deleted": 1, "weeks_emailed": 0}
    csv = await demo_usage.export_csv()
    assert csv.startswith("day,metric,value\n") and "2026-12-13,codes_minted,3\n" in csv
    assert IP_A not in csv and UA_1 not in csv


def test_the_csv_export_is_on_the_guarded_route():
    import inspect
    from routers import admin
    assert "export_csv" in inspect.getsource(admin.view_demo_usage)
