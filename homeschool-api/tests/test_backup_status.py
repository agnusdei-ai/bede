"""GET /admin/backup-status: what the parent page's Backups card reads.

The backup setup wizard (scripts/backup_wizard/) writes one row; this route
must never claim more than that row proves. "configured" needs both a
separate destination and the full restore check; anything less is reported
as "this_computer_only" or "incomplete", and no row at all is "incomplete"
(setup never run). Called directly, like tests/test_admin_usage_router.py,
plus one real route check that it is parent-only.
"""
from datetime import datetime, timezone

import pytest
import pytest_asyncio

from core.database import BackupSetupStatus
from routers import admin
from routers.admin import backup_status

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("demo_db")]


@pytest_asyncio.fixture
async def db(demo_db):
    async with demo_db() as session:
        yield session


async def _row(db, **kw):
    values = dict(key="install", state="configured", setup_type="home",
                  destination_kind="removable", last_check="restore_check_passed",
                  last_backup_at=datetime(2026, 12, 6, tzinfo=timezone.utc))
    values.update(kw)
    db.add(BackupSetupStatus(**values))
    await db.commit()


async def test_no_row_means_setup_was_never_run(db):
    status = await backup_status(_={"role": "parent"}, db=db)
    assert status["state"] == "incomplete" and status["last_backup_at"] is None


async def test_a_checked_backup_on_a_separate_drive_is_configured(db):
    await _row(db)
    status = await backup_status(_={"role": "parent"}, db=db)
    assert status["state"] == "configured"
    assert status["last_backup_at"].startswith("2026-12-06")


@pytest.mark.parametrize("check", [None, "decrypt_check_passed", "not_checked"])
async def test_configured_without_the_restore_check_is_reported_incomplete(db, check):
    await _row(db, last_check=check)
    assert (await backup_status(_={"role": "parent"}, db=db))["state"] == "incomplete"


async def test_a_later_failed_attempt_is_reported_apart_and_changes_nothing_else(db):
    await _row(db, last_attempt_at=datetime(2026, 12, 7, tzinfo=timezone.utc), last_attempt_result="failed")
    status = await backup_status(_={"role": "parent"}, db=db)
    assert status["state"] == "configured" and status["last_backup_at"].startswith("2026-12-06")
    assert status["failed_attempt_at"].startswith("2026-12-07")


@pytest.mark.parametrize("result,when", [("passed", 7), ("failed", 5)])
async def test_no_failed_attempt_line_unless_it_failed_after_the_checked_backup(db, result, when):
    await _row(db, last_attempt_at=datetime(2026, 12, when, tzinfo=timezone.utc), last_attempt_result=result)
    assert (await backup_status(_={"role": "parent"}, db=db))["failed_attempt_at"] is None


async def test_this_computer_only_is_its_own_state(db):
    await _row(db, state="this_computer_only", destination_kind="this_computer")
    assert (await backup_status(_={"role": "parent"}, db=db))["state"] == "this_computer_only"


async def test_an_unknown_state_is_never_passed_through(db):
    await _row(db, state="all_good")
    assert (await backup_status(_={"role": "parent"}, db=db))["state"] == "incomplete"


def test_the_route_is_parent_only():
    route = next(r for r in admin.router.routes if getattr(r, "path", "") == "/admin/backup-status")
    deps = [d.call for d in route.dependant.dependencies]
    from core.deps import require_parent
    assert require_parent in deps
