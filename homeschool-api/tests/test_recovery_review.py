"""Restore (scripts/snapshot/snapshot.sh) where the simpler stand-ins hid a fault.

The settings check here is the real one on real encrypted records, loaded as the
API image loads it: Bede's own configuration, with the environment Compose gives
the API from the bundle's compose file. Only the database connection is a
stand-in. The rest is work a family does while a question is open, and whether
what they are told at the end is true.
"""
import asyncio
import json
import os
import secrets
import shutil
import subprocess
import threading
import time

import pytest
import yaml
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core import encryption, student_keys
from core.database import Base
from scripts import found_settings
from test_found_settings import bundle, fill
from test_lost_settings_recovery import OTHERS, SETTINGS, _as_read, _family, _lose
from test_restore_cut_off_matrix import no_secret_in_the_log, ready_to_start, start_normally
from test_snapshot import (  # noqa: F401 (install is a fixture)
    ROOT, _database, _first_backup, _run, _set_kit, bede_snapshot, dump, install, pretend_to_be, pytestmark, scram,
)

ANOTHER = SETTINGS.replace("original", "another")
KEPT = "bede_kept_20260101000000"

REAL_FIT = '''
import os, runpy, sys
sys.path[:0] = [%r, %r]
import asyncpg
from test_found_settings import bundle, fill
from test_snapshot import scram
from scripts.found_settings import pairs
env_file, given, records = sys.argv[1:]
settings = {}
for line in open(env_file).read().splitlines():
    if "=" in line and not line.startswith("#"):
        name, value = line.split("=", 1)
        settings[name] = value[1:-1] if value[:1] == "'" == value[-1:] else value
kept = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "FAKE_STATE")}
os.environ.clear()
os.environ.update(kept)
os.environ.update({k: fill(v, settings) for k, v in pairs(bundle()["services"]["api"]["environment"]).items()})

class Connection:
    async def close(self):
        pass

async def connect(password, **_):
    if scram(password) != open(os.path.join(kept["FAKE_STATE"], "role")).read():
        raise asyncpg.exceptions.InvalidPasswordError("no")
    return Connection()
asyncpg.connect = connect
sys.argv = ["settings_fit", given, records]
runpy.run_module("scripts.settings_fit", run_name="__main__")
''' % (str(ROOT / "homeschool-api"), str(ROOT / "homeschool-api/tests"))


def _settings():
    """What the installer writes, for a sample family."""
    owner, app, backup = (secrets.token_hex(24) for _ in range(3))
    return {
        "COMPOSE_PROFILES": "local-db", "POSTGRES_PASSWORD": owner, "BEDE_APP_DB_PASSWORD": app, "BEDE_BACKUP_DB_PASSWORD": backup,
        "MASTER_SECRET": secrets.token_hex(32), "SECRET_KEY": secrets.token_hex(32),
        "DATABASE_URL": f"postgresql+asyncpg://bede_app:{app}@db:5432/bede",
        "MIGRATOR_DATABASE_URL": f"postgresql+asyncpg://sage:{owner}@db:5432/bede", "LICENSE_KEY": "sample.license",
        "PARENT_PASSWORD": "$2b$12$abcdefghijklmnopqrstuv", "CHILD_PIN": "730518", "LOCAL_LLM_BASE_URL": "http://host.docker.internal:11434/v1",
        "BACKUPS_RECORDED": "true",
        "WEBAUTHN_RP_ID": "localhost", "WEBAUTHN_ORIGIN": "https://localhost"}


def _text(settings):
    return "".join(found_settings.written(name, value) + "\n" for name, value in settings.items())


def _records_of(*masters):
    async def made():
        found = {}
        for master in masters:
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                await _family(session, master)
                found[master] = await _as_read(session)
            await engine.dispose()
        return found
    kept = encryption._DATA_KEY
    try:
        return asyncio.run(made())
    finally:
        encryption._DATA_KEY = kept
        student_keys.clear_cache()


@pytest.fixture
def real(install):
    """An installed Bede with a real settings file, real records and the real check."""
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    ours, theirs = _settings(), _settings()
    (folder / "compose.yaml").write_text(yaml.safe_dump(bundle()))
    (folder / ".env").write_text(_text(ours))
    for name in ("api_env", "db_env"):
        (state / name).write_text(_text(ours))
    (state / "role").write_text(scram(ours["POSTGRES_PASSWORD"]))
    (state / "databases/bede").write_text(dump(2, 5, "ours", ours["MASTER_SECRET"]))
    (state / "real_fit.py").write_text(REAL_FIT)
    (state / "real_records.json").write_text(json.dumps(_records_of(ours["MASTER_SECRET"], theirs["MASTER_SECRET"])))
    ready_to_start(install)
    return install, ours, theirs


def _names(install):
    return {d.name for d in (install[1] / "databases").iterdir()}


def _open(install, name, code):
    """What a sealed copy holds, or None when this Kit does not open it."""
    where = install[1].parent / f"opened-{secrets.token_hex(4)}"
    try:
        bede_snapshot.open_snapshot(name, where, code)
    except Exception:
        return None
    return (where / "db.sql").read_text()


# ── 1. Settings found on this computer, with Bede's real configuration ──────

@pytest.mark.parametrize("where", ["containers", ".env.kept-20260101000000", ".env.replaced-20260101-000000", ".env.backup"])
def test_lost_settings_are_found_by_the_check_the_api_image_runs(real, where):
    install, ours, _ = real
    folder, state, _, _ = install
    if where == "containers":
        (folder / ".env").unlink()
    else:
        (folder / ".env").rename(folder / where)
        (state / "containers").write_text("")
        (state / "running").write_text("")
    before = _database(state)
    result = _run(install, "restore", [])
    assert result.returncode == 0 and "Bede found its settings on this computer" in result.stdout, \
        result.stdout + (folder / "snapshot.log").read_text()
    assert _database(state) == before and f"MASTER_SECRET={ours['MASTER_SECRET']}" in (folder / ".env").read_text()
    log = (folder / "snapshot.log").read_text() if (folder / "snapshot.log").exists() else ""
    assert not [name for name, value in ours.items() if len(value) > 20 and value in log + result.stdout]


def test_records_kept_here_are_offered_while_the_settings_are_lost(real):
    install, ours, theirs = real
    folder, state, _, _ = install
    (state / "databases" / KEPT).write_text(dump(3, 8, "kept", theirs["MASTER_SECRET"]))
    (folder / ".env.kept-20260101000000").write_text(_text(theirs))
    (folder / ".env").unlink()
    (state / "containers").write_text("")
    (state / "running").write_text("")
    assert "Do you want to go back to them?" in _run(install, "restore", ["n"]).stdout


@pytest.mark.skipif(not shutil.which("docker"), reason="needs docker compose")
def test_the_environment_used_here_is_the_one_compose_makes(tmp_path):
    settings = _settings() | {"RESEND_FROM_ADDRESS": "a sample # with $ and spaces"}
    (tmp_path / "compose.yaml").write_text(yaml.safe_dump(bundle()))
    (tmp_path / "env").write_text(_text(settings))
    ran = subprocess.run(["docker", "compose", "--env-file", str(tmp_path / "env"), "-f", str(tmp_path / "compose.yaml"),
                          "config", "--format", "json"], capture_output=True, text=True, timeout=60,
                         env={name: os.environ[name] for name in ("PATH", "HOME")})
    if "is not a docker command" in ran.stderr or "unknown flag" in ran.stderr:
        pytest.skip("no docker compose here")
    assert ran.returncode == 0, ran.stderr
    said = json.loads(ran.stdout)["services"]["api"]["environment"]
    ours = {k: fill(v, settings) for k, v in found_settings.pairs(bundle()["services"]["api"]["environment"]).items()}
    assert {k: (v or "").replace("$$", "$") for k, v in said.items()} == ours


# ── 2. Going back to kept records never costs the newer ones ────────────────

@pytest.mark.parametrize("newer_kit", [True, False])
def test_the_newer_records_stay_when_the_family_goes_back(install, newer_kit):
    folder, state, _, _ = install
    old_kit, backup, _ = _lose(install, fits=False, left=ANOTHER)
    kept = _run(install, "restore", [str(backup), old_kit, "y", "y"], FAKE_FAIL=" seal ", FAKE_ALWAYS="1")
    assert kept.returncode == 0 and any(n.startswith("bede_kept_") for n in _names(install)), kept.stdout
    kit = _set_kit(state) if newer_kit else old_kit
    held = state / "databases/bede"
    held.write_text(held.read_text() + "-- weeks of new work\n")
    time.sleep(1.1)  # another second, so another number
    back = _run(install, "restore", ["y", "y"])
    assert back.returncode == 0 and _database(state).endswith(OTHERS), back.stdout
    here = [n for n in _names(install) if "weeks of new work" in (state / "databases" / n).read_text()]
    copies = [p for p in folder.glob("before-restore-*") if "weeks of new work" in (_open(install, p, kit) or "")]
    assert here and here[0].startswith("bede_kept_"), "the newer records are in no database"
    assert copies, "the copy does not open with the Kit the family has"
    assert "it opens with this computer's Recovery Kit" in back.stdout
    assert "the Recovery Kit you just typed" not in back.stdout, "nothing was typed"
    time.sleep(1.1)
    again = _run(install, "restore", ["y", "y"])
    assert again.returncode == 0 and "weeks of new work" in _database(state), again.stdout
    assert (folder / ".env").read_text() == SETTINGS
    no_secret_in_the_log(folder, kit)


# ── 3. Work saved while the question is open ────────────────────────────────

def _while_asked(install, answers, question, meanwhile, then, **extra):
    """Run a restore, and do something while one of its questions is open."""
    folder, state, _, bin_dir = install
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8", "BEDE_NO_DIALOGS": "1",
           "FAKE_STATE": str(state), "FAKE_API": str(ROOT / "homeschool-api"), "BEDE_SNAPSHOT_API_TRIES": "1", **extra}
    (state / "failed-once").unlink(missing_ok=True)
    ran = subprocess.Popen(["bash", str(ROOT / "scripts/snapshot/snapshot.sh"), "restore", str(folder)], env=env,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    guard = threading.Timer(90, ran.kill)
    guard.start()
    try:
        ran.stdin.write("".join(a + "\n" for a in answers).encode())
        ran.stdin.flush()
        said = b""
        while question not in said:
            more = ran.stdout.read1(4096)
            assert more, said.decode()
            said += more
        meanwhile()
        rest, _ = ran.communicate("".join(a + "\n" for a in then).encode())
    finally:
        guard.cancel()
    return ran.returncode, (said + rest).decode()


def _lesson(state):
    held = state / "databases/bede"
    held.write_text(held.read_text() + "-- a lesson while the question was open\n")


@pytest.mark.parametrize("system", ["Darwin", "Linux"])
def test_a_lesson_saved_while_the_question_is_open_is_not_lost(install, system):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, system)
    kit, backup = _first_backup(install)
    code, said = _while_asked(install, [str(backup), kit], b"Continue?", lambda: _lesson(state), ["y"])
    assert code == 0 and "a lesson" not in _database(state), said
    copy, = folder.glob("before-restore-*")
    assert "a lesson while the question was open" in _open(install, copy, kit), "it is in no database and in no copy"
    assert (state / "running").read_text() == "api caddy db ui"


def test_a_new_kit_made_while_the_question_is_open_is_kept(install):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    kit, backup = _first_backup(install)
    made = []
    code, said = _while_asked(install, [str(backup), kit], b"Continue?", lambda: made.append(_set_kit(state)), ["y"])
    assert code == 0 and bede_snapshot.public_hex(made[0]) in _database(state), "the old Kit came back"
    assert (folder / "snapshot-key.pub").read_text().strip() == bede_snapshot.public_hex(made[0])


@pytest.mark.parametrize("system", ["Darwin", "Linux"])
@pytest.mark.parametrize("ends", ["canceled", "canceled when the copy could not be made", "a failure"])
def test_bede_is_open_again_when_the_restore_goes_no_further(install, system, ends):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, system)
    kit, backup = _first_backup(install)
    answers, extra = {"canceled": (["n"], {}), "a failure": (["y"], {"FAKE_FAIL": "CREATE DATABASE"})}.get(
        ends, (["y", "n"], {"FAKE_FAIL": " seal "}))
    code, said = _while_asked(install, [str(backup), kit], b"Continue?", lambda: _lesson(state), answers, **extra)
    assert "Nothing was changed" in said and code == (1 if ends == "a failure" else 0)
    assert "a lesson while the question was open" in _database(state) and _names(install) == {"bede"}
    assert (state / "running").read_text() == "api caddy db ui", "Bede stayed closed"


# ── 4. A restore that the next run finishes ─────────────────────────────────

def _one_step_from_done(install):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    kit, backup = _first_backup(install)
    (state / "caddy/pki/root.crt").write_text("this computer's own")
    assert _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT="RENAME TO bede_old").returncode == -9
    return kit


def test_a_restore_finished_by_the_next_run_says_what_the_first_one_would_have(install):
    folder, state, _, _ = install
    _one_step_from_done(install)
    result = _run(install, "restore", [])
    assert result.returncode == 0 and "has now finished it" in result.stdout, result.stdout
    copy, = folder.glob("before-restore-*")
    assert str(copy) in result.stdout, "where the copy is"
    assert "restored=" in (folder / "snapshot-status").read_text()
    if (state / "caddy/pki/root.crt").read_text() == "this computer's own":
        assert "certificate your tablets trust was not put back" in result.stdout


def test_a_restore_finished_by_the_next_run_does_not_say_bede_is_ready_when_it_is_not(install):
    _one_step_from_done(install)
    result = _run(install, "restore", [], FAKE_FAIL="exec -T api python", FAKE_ALWAYS="1")
    assert "you can use Bede" not in result.stdout, result.stdout
    assert "did not start" in result.stdout and "Install Bede" in result.stdout


# ── 5. Kept records whose settings are not here ─────────────────────────────

def test_records_kept_without_their_settings_are_not_said_to_be_asked_about(install):
    folder, state, _, _ = install
    kit, backup, _ = _lose(install, fits=False, left=SETTINGS.replace("original", "a third"))
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0 and "take up 9 MB" in result.stdout, result.stdout
    assert "go back to them" not in _run(install, "restore", []).stdout, "the next Restore does ask"
    assert "Bede asks you first" not in result.stdout and "a backup whose settings open them" in result.stdout


# ── 6. The last step did not finish ─────────────────────────────────────────

def test_a_bede_nobody_can_open_yet_is_not_called_restored(install):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    kit, backup = _first_backup(install)
    result = _run(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="RENAME TO bede_old", FAKE_ALWAYS="1")
    assert result.returncode == 1 and "caddy" not in (state / "running").read_text()
    assert "is answering" not in result.stdout and "not open yet" in result.stdout, result.stdout


# ── 7. Settings that were written and not yet put in place ──────────────────

def test_whole_settings_waiting_beside_a_missing_file_are_tried(install):
    folder, state, _, _ = install
    _lose(install)
    (folder / ".env.new").write_text(SETTINGS)
    (state / "containers").write_text("")
    before = _database(state)
    result = _run(install, "restore", [])
    assert "Bede found its settings on this computer" in result.stdout, result.stdout
    assert (folder / ".env").read_text() == SETTINGS and _database(state) == before


def test_they_are_still_there_after_other_settings_did_not_start(install):
    folder, state, _, _ = install
    kit, backup, _ = _lose(install)
    (folder / ".env.new").write_text(SETTINGS + "LICENSE_KEY=waiting\n")
    (folder / ".env.kept-20260101000000").write_text(SETTINGS)
    _run(install, "restore", [], FAKE_FAIL="exec -T api python", FAKE_ALWAYS="1")
    assert any("LICENSE_KEY=waiting" in p.read_text() for p in folder.glob(".env*")), "deleted without being used"


# ── 8. Install with a whole settings file of other records ──────────────────

@pytest.mark.parametrize("web", ["api caddy db ui", ""])
@pytest.mark.parametrize("action", ["Install", "sign-in help", "backup"])
def test_other_settings_never_replace_the_ones_the_containers_hold(real, action, web):
    install, ours, theirs = real
    folder, state, _, _ = install
    (folder / ".env").write_text(_text(theirs))
    (state / "running").write_text(web)
    if action == "backup":
        _run(install, "backup", [])
    else:
        code, said = start_normally(install, action)
        assert code and "does not belong to the records" in said and "Choose Restore" in said, said
    for name in ("api_env", "db_env"):
        assert (state / name).read_text() == _text(ours), "the good settings are gone"
    result = _run(install, "restore", [])
    assert "Bede found its settings on this computer" in result.stdout, result.stdout
    assert f"MASTER_SECRET={ours['MASTER_SECRET']}" in (folder / ".env").read_text()


# ── 9. The database password file ───────────────────────────────────────────

def test_the_password_file_never_stays_in_the_database_container(install):
    folder, state, _, _ = install
    kit, backup, _ = _lose(install, password="changed since")
    _run(install, "restore", [str(backup), kit], FAKE_FAIL=r"psql.* -f /var/lib/postgresql/data/bede-role.sql", FAKE_ALWAYS="1")
    assert "-f /var/lib/postgresql/data/bede-role.sql" in (state / "calls").read_text()
    assert not (state / "role.sql").exists()


# ── 10. Two runs that begin together ────────────────────────────────────────

def test_a_run_that_has_not_written_its_number_yet_is_waited_for(install):
    folder, state, _, _ = install
    script = state / "snapshot.sh"
    script.write_text("read -r _\n")
    other = subprocess.Popen(["bash", str(script)], stdin=subprocess.PIPE)
    (folder / "snapshot-lock").mkdir()
    late = threading.Timer(0.4, lambda: (folder / "snapshot-lock/pid").write_text(str(other.pid)))
    late.start()
    try:
        result = _run(install, "backup", [])
        late.join()
    finally:
        other.communicate(b"\n")
    assert result.returncode == 1 and "is running. Wait for it" in result.stdout, result.stdout
