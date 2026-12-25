"""
Regression tests for core/demo_code_session.py — the self-service, one-time
6-digit code alternative to the shared DEMO_PIN trial. Postgres-backed (see
core.database.DemoCodeSession) rather than an in-memory dict, so every test
here runs against the isolated per-test SQLite engine the `demo_db` fixture
(tests/conftest.py) swaps in for core.database.AsyncSessionLocal.
"""
import asyncio

import pytest

import core.demo_code_session as demo_code_session

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("demo_db")]


async def test_generate_code_is_six_digits():
    code = await demo_code_session.generate_code()
    assert code is not None
    assert len(code) == 6
    assert code.isdigit()


async def test_generate_code_never_collides_with_outstanding_code():
    from core.database import AsyncSessionLocal, DemoCodeSession

    async with AsyncSessionLocal() as db:
        db.add(DemoCodeSession(code="123456"))
        await db.commit()

    # Force the RNG to only ever produce the colliding value first, so this
    # would loop forever (or return a duplicate) if the collision check were broken.
    import unittest.mock as mock
    with mock.patch("core.demo_code_session.secrets.randbelow", side_effect=[123456, 654321]):
        code = await demo_code_session.generate_code()
    assert code == "654321"


async def test_a_code_taken_by_a_concurrent_visitor_is_redrawn_not_a_500():
    """Two visitors minting at the same moment can both find a code unused
    and both insert it; the loser's commit violates the primary key. That
    must redraw, never raise to the visitor."""
    from core.database import AsyncSessionLocal, DemoCodeSession

    async with AsyncSessionLocal() as db:
        db.add(DemoCodeSession(code="111111"))
        await db.commit()

    real = demo_code_session._code_in_use
    calls = {"n": 0}

    async def stale_first_check(db, code):
        # The other visitor's insert had not committed when this one looked.
        calls["n"] += 1
        return False if calls["n"] == 1 else await real(db, code)

    import unittest.mock as mock
    with mock.patch("core.demo_code_session.secrets.randbelow", side_effect=[111111, 222222]), \
            mock.patch("core.demo_code_session._code_in_use", side_effect=stale_first_check):
        code = await demo_code_session.generate_code(current_unit="our own unit")
    assert code == "222222"
    async with AsyncSessionLocal() as db:
        from core.database import DemoCodeUnitNote
        assert (await db.get(DemoCodeUnitNote, "222222")) is not None


async def test_generate_code_respects_max_active_codes():
    demo_code_session._MAX_ACTIVE_CODES = 1
    try:
        first = await demo_code_session.generate_code()
        assert first is not None
        second = await demo_code_session.generate_code()
        assert second is None
    finally:
        demo_code_session._MAX_ACTIVE_CODES = 500


async def test_redeem_code_allows_first_then_blocks_second():
    code = await demo_code_session.generate_code()
    assert await demo_code_session.redeem_code(code) is True
    assert await demo_code_session.redeem_code(code) is False


async def test_redeem_code_rejects_unknown_code():
    assert await demo_code_session.redeem_code("000000") is False


async def test_concurrent_redeem_of_the_same_code_has_exactly_one_winner():
    """The atomicity claim redeem_code's own docstring makes — a single
    conditional UPDATE...WHERE, not SELECT-then-UPDATE, specifically so two
    requests racing the same code can't both win. Verified for real against
    live Postgres in this session's Fable-backed review (10 trials each at
    2/5/10/25/50 concurrency, exactly 1 winner every time); this asyncio.gather
    version is a lighter, always-on regression guard — SQLite serializes
    writes globally so it can't reproduce Postgres's MVCC behavior exactly,
    but it still interleaves at each `await db.execute(...)` boundary, so a
    regression back to SELECT-then-UPDATE (which opens a real race window at
    exactly that boundary) would still be caught here."""
    code = await demo_code_session.generate_code()
    results = await asyncio.gather(*[demo_code_session.redeem_code(code) for _ in range(20)])
    assert results.count(True) == 1
    assert results.count(False) == 19


async def test_concurrent_claim_email_send_of_the_same_code_has_exactly_one_winner():
    code = await demo_code_session.generate_code()
    results = await asyncio.gather(*[demo_code_session.claim_email_send(code) for _ in range(20)])
    assert results.count(True) == 1
    assert results.count(False) == 19


async def test_code_exists_true_until_end_session():
    code = await demo_code_session.generate_code()
    assert await demo_code_session.code_exists(code) is True
    await demo_code_session.end_session(code)
    assert await demo_code_session.code_exists(code) is False


async def test_end_session_on_unknown_code_is_a_no_op():
    await demo_code_session.end_session("999999")  # must not raise


async def test_record_message_has_no_cap():
    # record_message() itself is pure counting — enforcement lives in
    # has_message_quota() below, which callers must check first (see
    # routers/tutor.py's chat()/routers/sandbox.py's demo_chat()). 200 is
    # comfortably under _MAX_MESSAGES_PER_CODE (400) so this still exercises
    # record_message with no quota interaction at all.
    code = await demo_code_session.generate_code()
    for _ in range(200):
        assert await demo_code_session.record_message(code) is True


async def test_record_message_rejects_unknown_code():
    assert await demo_code_session.record_message("000000") is False


# ── has_message_quota / _MAX_MESSAGES_PER_CODE (OWASP LLM10) ────────────────

async def test_has_message_quota_true_under_cap():
    code = await demo_code_session.generate_code()
    for _ in range(10):
        await demo_code_session.record_message(code)
    assert await demo_code_session.has_message_quota(code) is True


async def test_has_message_quota_false_once_cap_is_reached():
    demo_code_session._MAX_MESSAGES_PER_CODE = 3
    try:
        code = await demo_code_session.generate_code()
        for _ in range(3):
            assert await demo_code_session.has_message_quota(code) is True
            assert await demo_code_session.record_message(code) is True
        assert await demo_code_session.has_message_quota(code) is False
        # A caller that (incorrectly) called record_message anyway must
        # still work — has_message_quota is what gates, not record_message.
        assert await demo_code_session.record_message(code) is True
        assert await demo_code_session.has_message_quota(code) is False
    finally:
        demo_code_session._MAX_MESSAGES_PER_CODE = 400


async def test_has_message_quota_false_for_unknown_code():
    assert await demo_code_session.has_message_quota("000000") is False


async def test_has_message_quota_false_for_evicted_code():
    from datetime import datetime, timedelta, timezone
    from core.database import AsyncSessionLocal, DemoCodeSession

    async with AsyncSessionLocal() as db:
        db.add(DemoCodeSession(
            code="222222",
            created_at=datetime.now(timezone.utc) - timedelta(seconds=demo_code_session._CODE_TTL_SECONDS + 60),
        ))
        await db.commit()

    assert await demo_code_session.has_message_quota("222222") is False


async def test_claim_email_send_allows_first_then_blocks_second():
    code = await demo_code_session.generate_code()
    assert await demo_code_session.claim_email_send(code) is True
    assert await demo_code_session.claim_email_send(code) is False


async def test_claim_email_send_rejects_unknown_code():
    assert await demo_code_session.claim_email_send("000000") is False


async def test_get_personalization_round_trips_name_and_grade():
    code = await demo_code_session.generate_code(student_name="Ellie", grade="5")
    assert await demo_code_session.get_personalization(code) == ("Ellie", "5")


async def test_get_personalization_defaults_to_none_when_not_provided():
    code = await demo_code_session.generate_code()
    assert await demo_code_session.get_personalization(code) == (None, None)


async def test_get_personalization_unknown_code_returns_none_none():
    assert await demo_code_session.get_personalization("000000") == (None, None)


# ── current_unit (DemoCodeUnitNote) — Continuing Mastery's "outside" note ────

async def test_get_current_unit_round_trips():
    code = await demo_code_session.generate_code(current_unit="Reading Farmer Boy together")
    assert await demo_code_session.get_current_unit(code) == "Reading Farmer Boy together"


async def test_get_current_unit_none_when_not_provided():
    code = await demo_code_session.generate_code()
    assert await demo_code_session.get_current_unit(code) is None


async def test_get_current_unit_unknown_code_returns_none():
    assert await demo_code_session.get_current_unit("000000") is None


async def test_end_session_deletes_the_unit_note_too():
    code = await demo_code_session.generate_code(current_unit="Our own Ancient Egypt unit")
    await demo_code_session.end_session(code)
    assert await demo_code_session.get_current_unit(code) is None


async def test_generate_code_cleans_up_stale_unit_notes():
    from datetime import datetime, timedelta, timezone
    from core.database import AsyncSessionLocal, DemoCodeUnitNote

    async with AsyncSessionLocal() as db:
        db.add(DemoCodeUnitNote(
            code="111111", note="stale",
            created_at=datetime.now(timezone.utc) - timedelta(seconds=demo_code_session._CODE_TTL_SECONDS + 60),
        ))
        await db.commit()

    await demo_code_session.generate_code()

    assert await demo_code_session.get_current_unit("111111") is None


async def _seed_every_demo_table(code, age_hours):
    from datetime import datetime, timedelta, timezone
    from core.database import (
        AsyncSessionLocal, DemoCodeActivityLog, DemoCodeFaithNote,
        DemoCodeParentConfig, DemoCodeSession, DemoCodeUnitNote,
    )

    tables = (DemoCodeSession, DemoCodeUnitNote, DemoCodeFaithNote, DemoCodeActivityLog, DemoCodeParentConfig)
    when = datetime.now(timezone.utc) - timedelta(hours=age_hours)
    async with AsyncSessionLocal() as db:
        for table in tables:
            required = {
                c.name: (b"x" if c.type.python_type is bytes else "x")
                for c in table.__table__.columns
                if not c.nullable and c.default is None and c.server_default is None and c.name != "code"
            }
            db.add(table(**{**required, "code": code, "created_at": when}))
        await db.commit()
    return tables


async def _codes_left(tables):
    from sqlalchemy import select
    from core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        return {t.__tablename__: sorted((await db.execute(select(t.code))).scalars()) for t in tables}


async def test_the_periodic_purge_deletes_expired_sessions_with_no_new_visitor():
    """Driven through the function main.py's background task calls."""
    from services.interaction_signals import purge_old_signals

    tables = await _seed_every_demo_table("111111", 7)
    await _seed_every_demo_table("222222", 1)
    assert await purge_old_signals() == len(tables)
    assert await _codes_left(tables) == {t.__tablename__: ["222222"] for t in tables}


async def test_once_the_demo_has_closed_the_purge_leaves_no_session(monkeypatch):
    from core import public_demo_beta
    from services.interaction_signals import purge_old_signals

    tables = await _seed_every_demo_table("333333", 1)
    monkeypatch.setattr(public_demo_beta, "PUBLIC_DEMO_CLOSES_AT", public_demo_beta.utc_now())
    await purge_old_signals()
    assert await _codes_left(tables) == {t.__tablename__: [] for t in tables}
