"""The one Recovery Kit: what getting back in does to it, and that the server
and the backup tool derive the same key from it."""
import importlib.util
import json
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import Request

from core import recovery_kit
from core.config import settings
from core.database import Base
from routers import adult_signin
from scripts import kit_state

_PIN = "482915"

_spec = importlib.util.spec_from_file_location(
    "bede_snapshot", Path(__file__).resolve().parents[2] / "scripts" / "snapshot" / "bede_snapshot.py")
snapshot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(snapshot)


@pytest_asyncio.fixture
async def db(monkeypatch):
    async def _quiet(*args, **kwargs):
        return None
    monkeypatch.setattr(adult_signin, "log_event", _quiet)
    monkeypatch.setattr(adult_signin.parent_lockout, "record_success", _quiet)
    monkeypatch.setattr(adult_signin, "_require_unlocked", _quiet)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "headers": [], "client": ("127.0.0.1", 1)})


async def _enrol(db):
    return await adult_signin._finish_enrolment(db, _request(), _PIN, "passkey")


async def _recover(db, kit):
    body = adult_signin.RecoveryBody(pin=_PIN, recovery_kit=kit)
    return await adult_signin.recover(body, _request(), db)


def test_the_server_and_the_backup_tool_derive_the_same_key():
    kit = recovery_kit.new_kit()
    assert recovery_kit.public_hex(kit) == snapshot.public_hex(kit)
    assert recovery_kit.normalize(f"  {kit.lower().replace('-', ' ')} ") == kit
    assert recovery_kit.normalize("aaaa-bbbb-cccc-dddd-eeee-9f3a") is None


@pytest.mark.asyncio
async def test_first_set_up_issues_a_kit_and_stores_no_copy_of_it(db):
    made = await _enrol(db)
    stored = await adult_signin._read(db, adult_signin._KIT)
    assert len(made["recovery_kit"]) == 39 and made["replaced"] is False
    assert made["recovery_kit"] not in json.dumps(stored)
    assert stored["public"] == recovery_kit.public_hex(made["recovery_kit"])
    assert made["kit_id"] == recovery_kit.kit_id(stored["public"])


@pytest.mark.asyncio
async def test_getting_back_in_another_way_keeps_the_kit(db, monkeypatch):
    first = await _enrol(db)
    await adult_signin.issue_enrolment_link(db, replace_kit=False)
    again = await _enrol(db)
    assert again["recovery_kit"] is None and again["kit_id"] == first["kit_id"]
    assert await adult_signin._kit_matches(db, first["recovery_kit"])


@pytest.mark.asyncio
async def test_using_the_kit_replaces_it_once_set_up_is_finished(db):
    first = (await _enrol(db))["recovery_kit"]
    await _recover(db, first.lower())
    assert await adult_signin._kit_matches(db, first), "an abandoned recovery loses nothing"
    second = await _enrol(db)
    assert second["replaced"] and second["recovery_kit"] != first
    assert not await adult_signin._kit_matches(db, first)


@pytest.mark.asyncio
async def test_a_link_made_on_the_computer_issues_a_new_kit(db):
    await _enrol(db)
    await adult_signin.issue_enrolment_link(db)
    assert (await _enrol(db))["replaced"]


@pytest.mark.asyncio
async def test_an_older_shorter_kit_still_works_and_is_replaced_at_the_next_set_up(db):
    old = "aaaa-bbbb-0188-dddd-eeee-9f3a"
    await adult_signin._write(db, adult_signin._PIN, adult_signin._hashed(_PIN))
    await adult_signin._write(db, adult_signin._KIT, adult_signin._hashed(old))
    assert "enrolment_url" in await _recover(db, old.upper())
    await adult_signin.issue_enrolment_link(db, replace_kit=False)
    assert (await _enrol(db))["recovery_kit"]


@pytest.mark.asyncio
async def test_an_emailed_link_keeps_the_kit(db, monkeypatch):
    first = await _enrol(db)
    sent = []
    async def _send(to, subject, html):
        sent.append(html)
    monkeypatch.setattr(adult_signin, "email_configured", lambda: True)
    monkeypatch.setattr(adult_signin, "send_email", _send)
    monkeypatch.setattr(adult_signin, "log_event_nowait", lambda *a, **k: None)
    monkeypatch.setattr(adult_signin, "_last_email", -10_000.0)
    monkeypatch.setattr(settings, "parent_email", "parent@example.test")
    await adult_signin.recover_by_email(_request(), db)
    assert sent
    assert (await _enrol(db))["recovery_kit"] is None
    assert first["recovery_kit"]


@pytest.mark.asyncio
async def test_the_backup_action_reads_carries_and_restores_the_kit_record(db):
    assert await kit_state.run(db, "public") == ""
    await adult_signin._write(db, adult_signin._KIT, adult_signin._hashed("aaaa-bbbb"))
    assert await kit_state.run(db, "public") == "old"
    made = await _enrol(db)
    public = recovery_kit.public_hex(made["recovery_kit"])
    assert await kit_state.run(db, "public") == f"{public} {made['kit_id']}"
    kept = await kit_state.run(db, "export")
    assert made["recovery_kit"] not in kept
    await adult_signin._write(db, adult_signin._KIT, adult_signin._hashed("an older one"))
    await kit_state.run(db, "import", kept)
    assert await adult_signin._kit_matches(db, made["recovery_kit"])
    with pytest.raises(ValueError):
        await kit_state.run(db, "import", '{"hash": ""}')


# ── Losing the Kit record must not reopen the password or look like a fresh install ──

@pytest.mark.asyncio
async def test_a_record_piped_in_by_windows_powershell_is_read(db):
    # Windows PowerShell 5.1 starts what it pipes with a byte-order mark.
    record = '{"hash": "sample-hash", "salt": "sample-salt", "public": "sample"}'
    await kit_state.run(db, "import", "\ufeff" + record + "\r\n")
    assert json.loads(await kit_state.run(db, "export")) == json.loads(record)


@pytest.mark.asyncio
async def test_set_up_then_losing_the_kit_record_does_not_reopen_the_password(db):
    await _enrol(db)
    assert await adult_signin.password_closed(db)
    await adult_signin._write(db, adult_signin._KIT, None)
    assert await adult_signin.password_closed(db)
    assert await kit_state.run(db, "set_up") == "yes"
    assert await kit_state.run(db, "public") == ""


@pytest.mark.asyncio
async def test_the_marker_alone_closes_the_password(db):
    assert not await adult_signin.password_closed(db)
    await kit_state.run(db, "mark_set_up")
    assert await adult_signin.password_closed(db)
    assert await kit_state.run(db, "set_up") == "yes"


@pytest.mark.asyncio
async def test_a_damaged_kit_record_is_reported_as_set_up_with_an_unreadable_kit(db):
    from core.database import EncryptionConfig
    await _enrol(db)
    row = await db.get(EncryptionConfig, adult_signin._KIT)
    row.value = b"{not json"
    await db.commit()
    assert await kit_state.run(db, "set_up") == "yes"
    with pytest.raises(ValueError):
        await kit_state.run(db, "export")


@pytest.mark.asyncio
async def test_an_install_set_up_before_the_marker_existed_is_still_closed(db):
    # Older installs wrote the PIN and the Kit but no marker.
    await adult_signin._write(db, adult_signin._PIN, adult_signin._hashed(_PIN))
    await adult_signin._write(db, adult_signin._KIT, adult_signin._hashed("an older one"))
    assert await adult_signin.password_closed(db)
    assert await kit_state.run(db, "set_up") == "yes"


@pytest.mark.asyncio
async def test_an_install_with_no_sign_in_set_up_is_not_marked_set_up(db):
    assert await kit_state.run(db, "set_up") == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("damaged", [{}, [], {"public": "ab"}, "text"])
async def test_a_record_that_is_present_but_not_a_kit_is_never_read_as_no_kit(db, damaged):
    from core.database import EncryptionConfig
    db.add(EncryptionConfig(key=adult_signin._KIT, value=json.dumps(damaged).encode()))
    await db.commit()
    for command in ("public", "export"):
        with pytest.raises(ValueError):
            await kit_state.run(db, command)
