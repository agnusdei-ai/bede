"""Restore when the settings file is gone but the family's records are here.

The real snapshot.sh runs with test_snapshot.py's stand-in docker, so this does
not prove that Postgres or Docker Desktop accept the commands. The check that
decides whether settings and records belong together (scripts/settings_fit.py)
is the real one below, on a real encrypted database (SQLite, not Postgres).
"""
import os
import re
import shutil
import subprocess

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core import backup_state, encryption
from core.config import Settings
from core.database import Base, EncryptionConfig, StudentConfig
from routers import adult_signin
from scripts import settings_fit
from test_snapshot import (  # noqa: F401 (install is a fixture)
    CP, ORIGINAL, ROLE, ROOT, _database, _first_backup, _run, _set_kit, bede_snapshot, dump, install,
)

NEWER = dump(3, 8, "work done after the backup")
SETTINGS = "COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=abc123\nMASTER_SECRET=original\n"


def _lose(install, *, fits=True, left=None, records=NEWER):
    """Back up, do more work, then lose the settings file. Returns what a parent
    has (the Kit and the backup) and the records as they are now."""
    folder, state, _, _ = install
    kit, backup = _first_backup(install)
    held = state / "databases" / "bede"
    held.write_text(held.read_text().splitlines(True)[0] + "-- SETUP\n" + records)
    (state / "belongs").write_text("abc123 original" if fits else "abc123 another")
    (folder / ".env").unlink()
    if left is not None:
        (folder / ".env").write_text(left)
    (state / "calls").write_text("")
    return kit, backup, _database(state)


def _as_found(install, records):
    folder, state, _, _ = install
    assert _database(state) == records
    assert [d.name for d in (state / "databases").iterdir()] == ["bede"]
    assert (state / "role").read_text() == ROLE
    assert not (folder / "snapshot-undo").exists()


def _nothing_replaced(state):
    calls = (state / "calls").read_text()
    assert not re.search(r"CREATE DATABASE|DROP DATABASE|RENAME|ALTER ROLE|role\.sql| down |--volumes|volume rm", calls), calls


# ── The backup's settings belong to the records here ────────────────────────

@pytest.mark.parametrize("left", [None, ""])
def test_the_records_here_are_kept_and_only_the_settings_come_back(install, left):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, left=left)
    result = _run(install, "restore", [str(backup), kit])  # nothing more is asked
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Bede is working again" in result.stdout and "No records were lost" in result.stdout
    assert "Its settings come from the backup made 20" in result.stdout
    assert (folder / ".env").read_text() == SETTINGS, "the backup's own file, with nothing made up"
    assert (folder / ".env").stat().st_mode & 0o777 == 0o600
    _as_found(install, records)
    _nothing_replaced(state)
    assert kit not in (state / "calls").read_text() and "original" not in (folder / "snapshot.log").read_text()
    # The database is started as it is, not made again, until the settings are proven.
    before_proof = (state / "calls").read_text().split("scripts.settings_fit")[0]
    assert "--no-recreate db" in before_proof and "migrate" not in before_proof
    assert _run(install, "backup", []).returncode == 0, "and backing up works again"


def test_a_settings_file_cut_short_is_replaced_and_kept_beside_it(install):
    folder, state, _, _ = install
    (folder / "compose.yaml").write_text("x: ${MASTER_SECRET:?needed}\n")
    kit, backup, records = _lose(install, left="COMPOSE_PROFILES=local-db\nPOSTGRES_PASS")
    assert "missing or damaged" in _run(install, "status", []).stdout
    refused = _run(install, "backup", [])
    assert refused.returncode == 1 and "Choose Restore" in refused.stdout
    result = _run(install, "restore", [str(backup), kit])
    assert result.returncode == 0 and "No records were lost" in result.stdout, result.stdout + result.stderr
    assert next(folder.glob(".env.replaced-*")).read_text() == "COMPOSE_PROFILES=local-db\nPOSTGRES_PASS"
    _as_found(install, records)


def test_a_whole_settings_file_from_somewhere_else_is_noticed(install):
    folder, _, _, _ = install
    kit, backup, records = _lose(install, left=SETTINGS.replace("original", "not-these"))
    result = _run(install, "restore", [str(backup), kit])
    assert result.returncode == 0 and "No records were lost" in result.stdout, result.stdout + result.stderr
    assert (folder / ".env").read_text() == SETTINGS and next(folder.glob(".env.replaced-*"))
    _as_found(install, records)


def test_an_earlier_unfinished_restore_is_said_and_nothing_is_promised(install):
    folder, _, _, _ = install
    kit, backup, _ = _lose(install)
    (folder / "snapshot-interrupted").write_text("/somewhere/before-restore.bedesnapshot\n")
    result = _run(install, "restore", [str(backup), kit])
    assert result.returncode == 0 and "Bede is working again" in result.stdout
    assert "No records were lost" not in result.stdout and "before-restore" in result.stdout
    assert (folder / "snapshot-interrupted").exists()


STEPS_WHEN_IT_FITS = [r"^volume ls", r" open /work", r"summary /work/restore", r"--no-recreate db",
                      r"settings_fit", r"up -d --no-build --pull never$", r"exec -T api python"]


@pytest.mark.parametrize("how", ["SIGKILL", "SIGTERM"])
@pytest.mark.parametrize("step", STEPS_WHEN_IT_FITS)
def test_cut_off_at_any_step_it_can_be_tried_again(install, step, how):
    folder, state, _, _ = install
    kit, backup, records = _lose(install)
    _run(install, "restore", [str(backup), kit], FAKE_CUT=step, FAKE_SIGNAL=how)
    assert re.search(step, (state / "calls").read_text(), re.M)
    assert not (folder / ".env").exists()
    _as_found(install, records)
    result = _run(install, "restore", [str(backup), kit])
    assert result.returncode == 0 and "No records were lost" in result.stdout, result.stdout + result.stderr
    _as_found(install, records)


@pytest.mark.parametrize("step, said", [
    ("exec -T api python", "Your records were not changed"), (r"--pull never$", "Your records were not changed"),
    ("settings_fit", "could not check your records"), ("pg_isready", None),
])
def test_a_failure_changes_nothing_and_leaves_bede_stopped(install, step, said):
    folder, state, _, _ = install
    kit, backup, records = _lose(install)
    result = _run(install, "restore", [str(backup), kit], FAKE_FAIL=step)
    if said:
        assert result.returncode == 1 and said in result.stdout, result.stdout
        assert not (folder / ".env").exists() and " stop" in (state / "calls").read_text()
    _as_found(install, records)
    _nothing_replaced(state)


def test_a_check_that_cannot_tell_is_never_read_as_does_not_fit(install):
    _, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    result = _run(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="settings_fit")
    assert result.returncode == 1 and "could not check your records" in result.stdout
    assert "REPLACES" not in result.stdout
    _as_found(install, records)


# ── They do not belong: replacing is offered, never assumed ─────────────────

def test_a_backup_that_does_not_fit_changes_nothing_until_the_parent_chooses(install):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    result = _run(install, "restore", [str(backup), kit, "n"])
    assert "do not open the records on this computer" in result.stdout
    assert "newer backup" in result.stdout and "REPLACES the records" in result.stdout
    assert re.search(r"work done after 20\d\d-\d\d-\d\d \d\d:\d\d would be lost", result.stdout)
    assert "In the backup: 2 children, 7 records" in result.stdout
    assert "On this computer now: 3 children, 11 records" in result.stdout
    assert not (folder / ".env").exists() and not list(folder.glob("before-restore-*"))
    _as_found(install, records)
    _nothing_replaced(state)


def test_replacing_keeps_a_complete_copy_first_and_brings_the_backup_back(install, tmp_path):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Bede has been restored" in result.stdout and "do not delete it" in result.stdout
    assert ORIGINAL in _database(state) and "-- SETUP" in _database(state), "sign-in stays set up"
    assert (folder / ".env").read_text() == SETTINGS and (state / "role").read_text() == "abc123"
    assert [d.name for d in (state / "databases").iterdir()] == ["bede"]
    assert not (folder / "snapshot-undo").exists() and not (folder / "snapshot-interrupted").exists()
    calls = (state / "calls").read_text()
    assert calls.index(" seal ") < calls.index("CREATE DATABASE") < calls.index(" down ")
    copy = next(folder.glob("before-restore-*.bedesnapshot"))
    bede_snapshot.open_snapshot(copy, tmp_path / "opened", kit)
    assert (tmp_path / "opened" / "db.sql").read_text() == records
    said = _run(install, "restore", [str(copy), kit, "y"])
    assert said.returncode == 1 and "cannot be restored by itself" in said.stdout


def test_the_kept_copy_holds_what_the_containers_still_knew(install, tmp_path):
    folder, state, _, _ = install
    (state / "running").touch()
    kit, backup, _ = _lose(install, fits=False)
    assert _run(install, "restore", [str(backup), kit, "y"]).returncode == 0
    bede_snapshot.open_snapshot(next(folder.glob("before-restore-*")), tmp_path / "opened", kit)
    assert "still knew" in (tmp_path / "opened" / "container-settings").read_text()


@pytest.mark.parametrize("step", ["pg_dump", " seal "])
def test_without_a_complete_copy_it_stops(install, step):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    result = _run(install, "restore", [str(backup), kit, "y", "y"], FAKE_FAIL=step)
    assert result.returncode == 1 and "copy of what is here now could not be made" in result.stdout, result.stdout
    assert not (folder / ".env").exists()
    _as_found(install, records)
    _nothing_replaced(state)


STEPS_WHEN_REPLACING = ["pg_dump", " seal ", "rolpassword", "CREATE DATABASE", "single-transaction", " down ",
                        "RENAME TO bede_before", "RENAME TO bede$", r"psql.* -f /tmp/role.sql", "run --rm -T migrate",
                        "kit_state import", r"up -d --no-build --pull never$", "exec -T api python"]


@pytest.mark.parametrize("step", STEPS_WHEN_REPLACING)
def test_a_replacement_cut_off_at_any_step_is_put_right_by_the_next_try(install, step):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT=step)
    assert re.search(step, (state / "calls").read_text(), re.M) and not (folder / ".env").exists()
    if (folder / "snapshot-undo").exists():
        assert (folder / "snapshot-undo").stat().st_mode & 0o077 == 0
        assert "did not finish" in _run(install, "status", []).stdout
        assert _run(install, "backup", []).returncode == 1
    _run(install, "restore", [])  # canceled at once: the records are back all the same
    _as_found(install, records)
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0 and ORIGINAL in _database(state), result.stdout + result.stderr


@pytest.mark.parametrize("how", ["fails", "SIGTERM"])
@pytest.mark.parametrize("step", STEPS_WHEN_REPLACING[4:])
def test_a_replacement_that_fails_or_is_closed_puts_the_records_back(install, step, how):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    extra = {"FAKE_FAIL": step} if how == "fails" else {"FAKE_CUT": step, "FAKE_SIGNAL": how}
    result = _run(install, "restore", [str(backup), kit, "y"], **extra)
    if how == "fails" and step != " down ":
        assert result.returncode == 1 and "the way they were before" in result.stdout, result.stdout
    if how == "SIGTERM" and (folder / "snapshot-undo").exists():
        _run(install, "restore", [])
    assert not (folder / ".env").exists()
    _as_found(install, records)


MV = """#!/bin/bash
for last; do :; done
if [[ "$last" == .env && ! -e "$FAKE_STATE/cut" ]]; then touch "$FAKE_STATE/cut"; %s; fi
exec /bin/mv "$@"
"""


@pytest.mark.parametrize("fits", [True, False])
@pytest.mark.parametrize("cut", ["kill -9 0", '/bin/mv "$@"; kill -9 0'])
def test_cut_off_around_the_last_step_is_either_done_or_not_done(install, fits, cut):
    folder, state, _, bin_dir = install
    kit, backup, records = _lose(install, fits=fits)
    (bin_dir / "mv").write_text(MV % cut)
    (bin_dir / "mv").chmod(0o755)
    _run(install, "restore", [str(backup), kit, "y"])
    done = (folder / ".env").exists()
    assert done == cut.startswith("/bin/mv")
    if not done:
        _run(install, "restore", [])
        _as_found(install, records)
    else:
        assert (folder / ".env").read_text() == SETTINGS
        assert "did not finish" not in _run(install, "status", []).stdout
        (state / "belongs").write_text("abc123 original")
        kept = _database(state)
        assert _run(install, "backup", []).returncode == 0
        _run(install, "restore", [])
        assert _database(state) == kept and not (folder / "snapshot-undo").exists()


# ── The ordinary refusals, with no settings file ────────────────────────────

@pytest.mark.parametrize("problem", ["wrong Kit", "damaged backup", "full disk", "canceled at the file", "canceled at the Kit"])
def test_nothing_changes_unless_the_backup_opens(install, problem):
    folder, state, _, bin_dir = install
    kit, backup, records = _lose(install)
    answers, said = [str(backup), kit, "y"], "Nothing was changed"
    if problem == "wrong Kit":
        answers[1], said = bede_snapshot.new_code(), "does not open this backup"
    if problem == "damaged backup":
        data = bytearray(backup.read_bytes())
        data[len(data) // 2] ^= 1
        backup.write_bytes(bytes(data))
        said = "file is damaged"
    if problem == "full disk":
        (bin_dir / "cp").write_text(CP % ("*.bedesnapshot", "echo no space left >&2; exit 1"))
        (bin_dir / "cp").chmod(0o755)
        said = "not enough free space"
    if problem.startswith("canceled"):
        answers = answers[:1] if problem.endswith("Kit") else []
    result = _run(install, "restore", answers)
    assert said in result.stdout, result.stdout + result.stderr
    assert not (folder / ".env").exists()
    _as_found(install, records)
    _nothing_replaced(state)


def test_a_full_disk_when_the_settings_are_saved_leaves_none_half_written(install):
    folder, _, _, bin_dir = install
    kit, backup, records = _lose(install)
    (bin_dir / "cp").write_text(CP % ("*/restore/env", 'head -c 9 "$from" > "$last"; exit 1'))
    (bin_dir / "cp").chmod(0o755)
    result = _run(install, "restore", [str(backup), kit])
    assert result.returncode == 1 and "not enough free space" in result.stdout, result.stdout
    assert not (folder / ".env").exists() and not (folder / ".env.new").exists()
    _as_found(install, records)


def test_a_full_disk_in_an_ordinary_restore_never_cuts_the_settings_short(install):
    folder, state, _, bin_dir = install
    kit, backup = _first_backup(install)
    before = (folder / ".env").read_text(), _database(state)
    (bin_dir / "cp").write_text(CP % ("*/restore/env", 'head -c 9 "$from" > "$last"; exit 1'))
    (bin_dir / "cp").chmod(0o755)
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 1 and "put back the way it was" in result.stdout, result.stdout
    assert ((folder / ".env").read_text(), _database(state)) == before


def test_another_run_in_progress_is_waited_for(install):
    folder, state, _, _ = install
    kit, backup, records = _lose(install)
    (folder / "snapshot-lock").mkdir()
    script = state / "snapshot.sh"
    script.write_text("read -r _\n")
    other = subprocess.Popen(["bash", str(script)], stdin=subprocess.PIPE)
    (folder / "snapshot-lock" / "pid").write_text(str(other.pid))
    try:
        result = _run(install, "restore", [str(backup), kit, "y"])
        assert _run(install, "status", []).stdout.count("missing or damaged") == 0
    finally:
        other.communicate(b"\n")
    assert result.returncode == 1 and "is running" in result.stdout
    _as_found(install, records)


def test_a_computer_with_no_records_is_told_to_install_first(install):
    folder, state, _, _ = install
    kit, backup, _ = _lose(install)
    (state / "volumes").write_text("other_pgdata\nmy_bede_homeschool_local_pgdata\n")
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 1 and "Choose Install Bede" in result.stdout
    assert not (folder / ".env").exists() and " up " not in (state / "calls").read_text()


def test_a_campus_install_is_left_to_its_own_support(install, tmp_path):
    folder, state, drive, bin_dir = install
    campus = tmp_path / "Bede" / "Campus" / "north-1" / "bede-operator"
    shutil.copytree(folder, campus)
    (campus / ".env").unlink()
    result = _run((campus, state, drive, bin_dir), "restore", [])
    assert result.returncode == 1 and "not set up" in result.stdout


def test_a_damaged_kit_record_stops_the_replacement(install):
    _, state, _, _ = install
    kit, backup, _ = _lose(install, fits=False)
    held = state / "databases" / "bede"
    held.write_text(re.sub(r"^-- KIT .*", '-- KIT {"public": "ab"}', held.read_text()))
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 1 and "could not read this computer's Recovery Kit" in result.stdout


def test_replacing_with_an_older_backup_keeps_this_computers_kit(install):
    folder, state, _, _ = install
    old_kit, backup, _ = _lose(install, fits=False)
    new_kit = _set_kit(state)
    result = _run(install, "restore", [str(backup), old_kit, "y"])
    assert result.returncode == 0 and "keeps its own Recovery Kit" in result.stdout, result.stdout + result.stderr
    assert bede_snapshot.public_hex(new_kit) in _database(state)


@pytest.mark.parametrize("fits, said", [(True, "No se perdió ningún registro"), (False, "REEMPLAZA los registros")])
def test_it_is_said_in_spanish(install, fits, said):
    kit, backup, _ = _lose(install, fits=fits)
    result = _run(install, "restore", [str(backup), kit, "n"], LANG="es_MX.UTF-8")
    assert said in result.stdout, result.stdout + result.stderr
    assert "falta o está dañado" in _run(install, "status", [], LANG="es_MX.UTF-8").stdout or fits


def test_both_languages_have_the_same_messages():
    text = (ROOT / "scripts/snapshot/snapshot.sh").read_text()
    es, en = text.split("  es*)", 1)[1].split("  *)\n", 1)
    en = en.split("esac", 1)[0]
    names = [re.findall(r"^    (t_\w+)=", part, re.M) for part in (es, en)]
    assert sorted(names[0]) == sorted(names[1]) and len(set(names[0])) == len(names[0])
    assert "—" not in es + en


def test_the_script_names_the_same_stored_values_and_age_as_the_server():
    text = (ROOT / "scripts/snapshot/snapshot.sh").read_text()
    for name in (adult_signin._KIT, adult_signin._CLOSED, adult_signin._PIN):
        assert f"'{name}'" in text
    assert f"days={Settings.model_fields['backup_reminder_days'].default} " in text


# ── What a backup tells the server, and what the Mac app shows ──────────────

def test_only_a_finished_backup_is_noted_with_the_kit_that_was_typed(install):
    _, state, _, _ = install
    kit, _ = _first_backup(install)
    at, kit_id = (state / "backed_up").read_text().split()
    assert at.isdigit() and kit_id == bede_snapshot.public_hex(kit)[:6].upper()
    (state / "backed_up").unlink()
    assert _run(install, "backup", [], FAKE_FAIL="pg_dump").returncode == 1
    assert _run(install, "backup", [], FAKE_FAIL=" seal ").returncode == 1
    assert not (state / "backed_up").exists()


def test_a_canceled_backup_is_not_noted_and_a_wrong_kit_is_not_confirmed(install):
    _, state, drive, _ = install
    kit = _set_kit(state)
    assert "Nothing was changed" in _run(install, "backup", [kit]).stdout  # no folder chosen
    assert not (state / "backed_up").exists()
    (install[0] / "snapshot-status").unlink()
    assert _run(install, "backup", [bede_snapshot.new_code(), str(drive)]).returncode == 0
    assert len((state / "backed_up").read_text().split()) == 1


def test_a_backup_that_cannot_be_noted_is_still_a_good_backup(install):
    _, state, drive, _ = install
    kit = _set_kit(state)
    result = _run(install, "backup", [kit, str(drive)], FAKE_FAIL="backed_up")
    assert result.returncode == 0 and "Backup saved" in result.stdout


@pytest.mark.parametrize("days, setting, old", [(13, "", False), (16, "", True), (5, "BACKUP_REMINDER_DAYS=3\n", True)])
def test_the_status_says_what_an_old_backup_puts_at_risk(install, days, setting, old):
    import datetime
    folder = install[0]
    with (folder / ".env").open("a") as env:
        env.write(setting)
    day = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    (folder / "snapshot-status").write_text(f"last_ok={day} 09:00\n")
    said = _run(install, "status", []).stdout
    assert ("work done since then would be lost" in said) is old
    assert "Recovery Kit not confirmed yet" in said


# ── The proof itself ────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    kept = encryption._DATA_KEY
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    encryption._DATA_KEY = kept
    settings_fit.student_keys.clear_cache()
    await engine.dispose()


async def _family(db, secret="the right secret", names=("Ada", "Ben")):
    settings_fit.student_keys.clear_cache()
    await encryption.initialize_encryption(secret, db)
    for name in names:
        key = await settings_fit.student_keys.get_or_create(db, name)
        aad = encryption.student_aad("student_configs", "config_enc", name)
        db.add(StudentConfig(student_name=name, config_enc=encryption.encrypt(b"{}", aad, key)))
    await db.commit()
    settings_fit.student_keys.clear_cache()


@pytest.mark.asyncio
async def test_only_the_secret_the_records_were_made_with_fits(db):
    assert await settings_fit.verdict(db, "anything") == "empty"
    await _family(db)
    assert await settings_fit.verdict(db, "the right secret") == "fits"
    settings_fit.student_keys.clear_cache()
    assert await settings_fit.verdict(db, "another secret") == "other"
    assert not db.dirty and not db.new


@pytest.mark.asyncio
async def test_one_damaged_record_does_not_cost_the_others_but_none_opening_is_not_a_fit(db):
    await _family(db)
    (await db.get(StudentConfig, "Ada")).config_enc = b"SAGE\x02" + b"\0" * 60
    await db.commit()
    assert await settings_fit.verdict(db, "the right secret") == "fits"
    settings_fit.student_keys.clear_cache()
    (await db.get(StudentConfig, "Ben")).config_enc = b"SAGE\x02" + b"\0" * 60
    await db.commit()
    with pytest.raises(RuntimeError):
        await settings_fit.verdict(db, "the right secret")


@pytest.mark.asyncio
async def test_records_whose_key_is_gone_are_never_called_empty(db):
    await _family(db)
    await db.delete(await db.get(EncryptionConfig, "data_key"))
    await db.commit()
    with pytest.raises(RuntimeError):
        await settings_fit.verdict(db, "the right secret")


def test_only_a_refused_password_counts_as_other():
    import asyncpg
    refused = asyncpg.exceptions.InvalidPasswordError("no")
    wrapped = RuntimeError("wrapped")
    wrapped.__cause__ = refused
    assert settings_fit.password_refused(refused) and settings_fit.password_refused(wrapped)
    for other in (OSError("unreachable"), asyncpg.exceptions.InvalidCatalogNameError("no bede"), TimeoutError()):
        assert not settings_fit.password_refused(other)
    assert settings_fit.value("A=1\nB=2\nA=3=4\n", "A") == "3=4" and settings_fit.value("", "A") == ""


def test_what_could_not_be_checked_is_an_error_and_shows_no_settings(tmp_path):
    env = tmp_path / "env"
    env.write_text("POSTGRES_PASSWORD=hunter2hunter2\nMASTER_SECRET=topsecret\n")
    import sys
    ran = subprocess.run([sys.executable, "-m", "scripts.settings_fit", str(env)], cwd=ROOT / "homeschool-api",
                         env={**os.environ, "DATABASE_URL": "postgresql+asyncpg://a:b@localhost/none"},
                         capture_output=True, text=True, timeout=120)
    assert ran.returncode != 0 and ran.stdout == "" and "could not tell" in ran.stderr
    assert "hunter2" not in ran.stderr and "topsecret" not in ran.stderr


# ── What Parent Setup is told ───────────────────────────────────────────────

NOW = 1_800_000_000
DAY = 86400
KIT = b'{"hash": "h", "salt": "s", "public": "' + b"ab" * 32 + b'"}'
KIT_ID = backup_state.recovery_kit.kit_id("ab" * 32)


def _noted(at, kit=""):
    return backup_state.json.dumps({"at": at, "confirmed_kit": kit}).encode()


@pytest.mark.parametrize("backup, kit, expected", [
    (None, None, ("unknown", "none")),
    (None, KIT, ("unknown", "unconfirmed")),
    (_noted(NOW - 14 * DAY), KIT, ("recent", "unconfirmed")),
    (_noted(NOW - 14 * DAY - 1, KIT_ID), KIT, ("old", "confirmed")),
    (_noted(NOW, "ABCDEF"), KIT, ("recent", "unconfirmed")),       # a Kit since replaced
    (_noted(NOW, KIT_ID), b'{"hash": "h", "salt": "s"}', ("recent", "none")),  # too short to seal a backup
    (_noted(NOW + 9 * DAY), KIT, ("unknown", "unconfirmed")),      # a clock that was wrong
    (b"{not json", b"{not json", ("unknown", "unknown")),
    (b'{"at": true}', KIT, ("unknown", "unconfirmed")),
    (b"[1]", KIT, ("unknown", "unconfirmed")),
])
def test_the_notice_states(backup, kit, expected):
    said = backup_state.describe(backup, kit, 14, NOW)
    assert (said["backup"], said["kit"]) == expected
    assert (said["last_backup"] is None) == (expected[0] == "unknown")


@pytest.mark.asyncio
async def test_the_backup_action_notes_a_backup_the_server_can_read(db):
    from scripts import kit_state
    await kit_state.run(db, "backed_up", f"{NOW} {KIT_ID}")
    await kit_state.run(db, "backed_up", f"{NOW + 5} {KIT_ID}")
    row = await db.get(EncryptionConfig, backup_state.KEY)
    assert backup_state.describe(row.value, KIT, 14, NOW + 5)["backup"] == "recent"
    for wrong in ("", "0", "soon"):
        with pytest.raises(ValueError):
            await kit_state.run(db, "backed_up", wrong)


@pytest.mark.parametrize("role", ["child", "demo_code"])
def test_a_child_is_refused_what_a_parent_is_told(monkeypatch, role):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.database import get_db
    from core.middleware import compute_fingerprint
    from core.security import create_access_token
    from routers import backup_status

    app = FastAPI()
    app.include_router(backup_status.router)
    app.dependency_overrides[get_db] = lambda: None
    token = create_access_token({"sub": role, "role": role}, fingerprint=compute_fingerprint("testclient", "t"))
    answer = TestClient(app).get("/backup-status", headers={"Authorization": f"Bearer {token}", "User-Agent": "t"})
    assert answer.status_code == 403 and "backup" not in answer.json(), answer.text


def test_the_route_is_for_adults_and_only_for_a_database_on_this_computer(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.database import get_db
    from core.deps import require_parent
    from routers import backup_status

    class NoRecords:
        async def get(self, *_):
            return None

    app = FastAPI()
    app.include_router(backup_status.router)
    app.dependency_overrides[get_db] = lambda: NoRecords()
    client = TestClient(app)
    assert client.get("/backup-status").status_code in (401, 403)
    app.dependency_overrides[require_parent] = lambda: {"role": "parent"}
    monkeypatch.setattr(backup_status.settings, "database_url", "postgresql+asyncpg://a:b@db:5432/bede")
    assert client.get("/backup-status").json() == {
        "applies": True, "backup": "unknown", "last_backup": None, "kit": "none"}
    monkeypatch.setattr(backup_status.settings, "database_url", "postgresql+asyncpg://a:b@example.test/bede")
    assert client.get("/backup-status").json() == {"applies": False}
