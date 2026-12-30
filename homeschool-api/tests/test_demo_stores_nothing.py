"""The public demo stores nothing: its database lives in memory, and it writes
no audit or usage record. A product install is unchanged."""
import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import core.database
import core.encryption
from core.api_usage import record_usage
from core.audit import AuditEvent, log_event
from core.config import DEPLOYMENT_PUBLIC_DEMO, settings

API = Path(__file__).resolve().parents[1]


def _counts(monkeypatch, demo: bool) -> tuple[int, int]:
    monkeypatch.setattr(settings, "bede_deployment", DEPLOYMENT_PUBLIC_DEMO if demo else "")
    assert settings.is_public_demo is demo
    monkeypatch.setattr(core.encryption, "_DATA_KEY", os.urandom(32))

    async def run():
        engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with engine.begin() as conn:
            await conn.run_sync(core.database.Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(core.database, "AsyncSessionLocal", maker)
        await log_event(AuditEvent.TUTOR_CHAT, ip="203.0.113.7", role="demo_code", student_name="Sample")
        await log_event(AuditEvent.SAFEGUARDING, ip="203.0.113.7", role="demo_code", student_name="Sample")
        await record_usage("Sample", "sample-model", 1, 1)
        async with maker() as db:
            found = tuple([
                await db.scalar(select(func.count()).select_from(model))
                for model in (core.database.AuditLog, core.database.ApiUsageEvent)
            ])
        await engine.dispose()
        return found

    return asyncio.run(run())


def test_the_demo_writes_no_audit_or_usage_record(monkeypatch):
    assert _counts(monkeypatch, demo=True) == (0, 0)


def test_a_product_install_still_records_both(monkeypatch):
    assert _counts(monkeypatch, demo=False) == (2, 1)


def _engine_url(tmp_path, **env) -> str:
    """The engine the real module builds at import, in a fresh process."""
    done = subprocess.run(
        [sys.executable, "-c", "import core.database as d; print(d.engine.url)"],
        cwd=API, capture_output=True, text=True, timeout=120,
        env={**os.environ, **env},
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout.strip()


@pytest.mark.skipif(not os.path.isdir("/dev/shm"), reason="needs a memory filesystem")
def test_the_demo_ignores_the_database_server_and_stays_in_memory(tmp_path):
    url = _engine_url(tmp_path, BEDE_DEPLOYMENT=DEPLOYMENT_PUBLIC_DEMO,
                      DATABASE_URL="postgresql://demo:x@db.example.invalid/demo")
    assert url.startswith("sqlite+aiosqlite:////dev/shm/bede-demo-")


def test_the_demo_does_not_start_without_a_memory_filesystem(monkeypatch, tmp_path):
    monkeypatch.setattr(core.database, "DEMO_MEMORY_DIR", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError):
        core.database.demo_database_url()


def test_the_demo_web_server_keeps_no_access_log():
    start = (API.parent / "deploy" / "demo" / "start.sh").read_text(encoding="utf-8")
    assert "--no-access-log" in start.split("exec uvicorn", 1)[1]


def test_the_demo_image_installs_the_memory_database_driver_at_the_audited_pin():
    root = API.parent
    demo = (root / "deploy" / "demo" / "requirements.lock.txt").read_text(encoding="utf-8")
    audited = (API / "requirements-dev.lock.txt").read_text(encoding="utf-8")
    pin = next(x for x in demo.splitlines() if x.startswith("aiosqlite=="))
    assert pin in audited.splitlines()
    dockerfile = (root / "deploy" / "demo" / "Dockerfile").read_text(encoding="utf-8")
    assert "--require-hashes -r /opt/demo/requirements.lock.txt" in dockerfile
