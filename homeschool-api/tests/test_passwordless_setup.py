"""Setup asks for no parent password, so the adult has to be led to the
one-time link instead: by the server's answers, the emailed link and the
double-click helper on the Bede computer."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.config import settings
from core.database import Base
from routers import adult_signin

ROOT = Path(__file__).resolve().parents[2]


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine)() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_password_sign_in_is_closed_before_anyone_enrols(db, monkeypatch):
    monkeypatch.setattr(settings, "bede_passwordless_setup", True)
    status = await adult_signin.status_(db)
    assert (status["enrolled"], status["password"]) == (False, False)


@pytest.mark.asyncio
async def test_an_install_that_chose_a_password_keeps_it(db, monkeypatch):
    monkeypatch.setattr(settings, "bede_passwordless_setup", False)
    status = await adult_signin.status_(db)
    assert (status["enrolled"], status["password"]) == (False, True)


@pytest.mark.asyncio
async def test_the_emailed_link_goes_to_the_parent_and_needs_the_pin(db, monkeypatch):
    sent = []

    async def fake_send(to, subject, body):
        sent.append((to, body))

    monkeypatch.setattr(adult_signin, "send_email", fake_send)
    monkeypatch.setattr(adult_signin, "email_configured", lambda: True)
    monkeypatch.setattr(adult_signin, "log_event_nowait", lambda *a, **k: None)
    monkeypatch.setattr(adult_signin, "audit_from_request", lambda _r: {})
    monkeypatch.setattr(adult_signin, "_last_email", -10_000.0)
    monkeypatch.setattr(settings, "parent_email", "parent@example.test")
    await adult_signin._write(db, adult_signin._PIN, adult_signin._hashed("482915"))

    await adult_signin.recover_by_email(None, db)

    [(to, body)] = sent
    assert to == "parent@example.test"
    assert "/adult-enroll#ticket=" in body and "&pin=current" in body


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize("args,answer,opened", [
    (["--first-time"], "", True),
    ([], "yes\n", True),
    ([], "sí\n", True),
    ([], "no\n", False),
])
def test_the_helper_opens_the_link_only_when_asked_to(tmp_path, args, answer, opened):
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "opened"
    stubs = {
        "docker": 'if [ "$1" = info ]; then exit 0; fi; echo "https://localhost/adult-enroll#ticket=abc"',
        "open": f'echo "$1" > "{log}"',
    }
    for name, script in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{script}\n")
        (bin_dir / name).chmod(0o755)

    subprocess.run(["bash", str(tmp_path / "scripts" / "sign_in_help.sh"), *args], input=answer,
                   text=True, check=True, capture_output=True,
                   env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                        "BEDE_NO_DIALOGS": "1", "LANG": "en_US.UTF-8"})

    assert log.exists() is opened
    if opened:
        assert log.read_text().strip() == "https://localhost/adult-enroll#ticket=abc"


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize("pressed_yes", [True, False])
def test_a_double_click_asks_in_a_dialog(tmp_path, pressed_yes):
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    opened, asked = tmp_path / "opened", tmp_path / "asked"
    stubs = {
        "docker": 'if [ "$1" = info ]; then exit 0; fi; echo "https://localhost/adult-enroll#ticket=abc"',
        "open": f'echo "$1" > "{opened}"',
        "osascript": f'echo "$@" >> "{asked}"; exit {0 if pressed_yes else 1}',
    }
    for name, script in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{script}\n")
        (bin_dir / name).chmod(0o755)

    subprocess.run(["bash", str(tmp_path / "scripts" / "sign_in_help.sh")], stdin=subprocess.DEVNULL,
                   check=True, capture_output=True,
                   env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "LANG": "es_MX.UTF-8"})

    assert "¿Es usted?" in asked.read_text()
    assert opened.exists() is pressed_yes
