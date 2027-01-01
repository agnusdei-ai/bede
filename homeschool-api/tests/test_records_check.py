"""Before Bede starts, its own database is asked whether a restore is unfinished
(snapshot.sh check, from start.sh and the sign-in help). And what a restore
leaves on disk: no secret in the open, and nothing kept ever cleared for the
family. The stand-in docker is test_snapshot.py's.
"""
import re
import shutil
import time

import pytest

from test_lost_settings_recovery import OTHERS, SETTINGS, _lose
from test_restore_cut_off_matrix import no_secret_in_the_log, ready_to_start, start_normally
from test_restore_cut_off_same_records import COMPOSE
from test_snapshot import (  # noqa: F401 (install is a fixture)
    ORIGINAL, _database, _first_backup, _run, install, pretend_to_be, pytestmark,
)

FAST = "#!/bin/bash\nexit 0\n"


@pytest.fixture
def mac(install):
    pretend_to_be(install[3], "Darwin")
    ready_to_start(install)
    return install


def _calls(install):
    held = install[1] / "calls"
    said = held.read_text() if held.exists() else ""
    held.write_text("")
    return said


def _no_sleep(install):
    (install[3] / "sleep").write_text(FAST)
    (install[3] / "sleep").chmod(0o755)


# ── It never stops a Bede that is all right ─────────────────────────────────

def test_a_bede_that_is_running_is_asked_once_and_nothing_is_touched(mac):
    _calls(mac)
    began = time.monotonic()
    result = _run(mac, "check", [])
    assert result.returncode == 0 and result.stdout == "" and time.monotonic() - began < 10
    assert not re.search(r" (up|stop|down|start|run) ", _calls(mac))
    assert start_normally(mac, "Install") == (0, "ready")
    assert start_normally(mac, "sign-in help")[0] == 0


def test_a_bede_that_was_shut_down_starts(mac):
    _, state, _, _ = mac
    (state / "running").write_text("")
    assert _run(mac, "check", []).returncode == 0
    assert (state / "running").read_text() == "db", "only the database, and only to ask it"
    (state / "running").write_text("")
    assert start_normally(mac, "Install") == (0, "ready")
    assert "caddy" in (state / "running").read_text()


@pytest.mark.parametrize("kind", ["first install", "online database", "campus", "Linux"])
def test_installs_it_is_not_about_start_without_being_asked(mac, tmp_path, kind):
    folder, state, drive, bin_dir = mac
    (state / "running").write_text("")
    if kind == "first install":
        (state / "volumes").write_text("another_pgdata\n")
    if kind == "online database":
        (folder / ".env").write_text("COMPOSE_PROFILES=\nDATABASE_URL=postgresql+asyncpg://a:b@example.test/bede\nMASTER_SECRET=x\n")
    if kind == "Linux":
        pretend_to_be(bin_dir, "Linux")
    if kind == "campus":
        shutil.copytree(folder, tmp_path / "Bede/Campus/north-1/bede-operator")
        mac = (tmp_path / "Bede/Campus/north-1/bede-operator", state, drive, bin_dir)
    _calls(mac)
    result = _run(mac, "check", [])
    assert result.returncode == 0 and result.stdout == "", result.stdout
    assert not re.search(r" (up|stop|exec) ", _calls(mac))
    assert start_normally(mac, "Install") == (0, "ready")
    assert start_normally(mac, "sign-in help")[0] == 0 or kind == "online database"  # its stand-in server is not here


# ── It stops the others, and always says why ────────────────────────────────

@pytest.mark.parametrize("how", ["Install", "sign-in help"])
@pytest.mark.parametrize("web", ["api caddy db ui", "db", ""])
def test_records_set_aside_keep_bede_closed_and_send_the_parent_to_restore(mac, how, web):
    _, state, _, _ = mac
    held = state / "databases"
    (held / "bede").rename(held / "bede_before_20260101000000")
    (held / "bede").write_text("-- swapped in\n")
    (state / "running").write_text(web)
    code, said = start_normally(mac, how)
    assert code and "A restore did not finish" in said and "Choose Restore from a backup" in said
    assert (state / "running").read_text() == "db", "whatever had started it, the way in is closed again"
    if web:
        assert "A restore did not finish" in _run(mac, "status", []).stdout


@pytest.mark.parametrize("how", ["Install", "sign-in help"])
@pytest.mark.parametrize("fails", ["pg_isready", "SELECT datname", "up -d --no-build --pull never.* db$"])
def test_a_database_that_cannot_be_asked_is_said_and_not_guessed_about(mac, how, fails, monkeypatch):
    _, state, _, bin_dir = mac
    (state / "running").write_text("")
    _no_sleep(mac)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    docker = (bin_dir / "docker").read_text()
    (bin_dir / "docker").write_text(docker.replace('os.environ.get("FAKE_FAIL")', repr(fails)).replace('os.environ["FAKE_FAIL"]', repr(fails))
                                    .replace('os.environ.get("FAKE_ALWAYS")', "True"))
    began = time.monotonic()
    code, said = start_normally(mac, how)
    assert code and "could not ask its records" in said and "Restart this computer" in said, said
    assert "caddy" not in (state / "running").read_text() and time.monotonic() - began < 60
    assert _calls(mac).count("pg_isready") <= 30, "a minute at most, and not three"
    if fails != "pg_isready":  # the status only asks a database that is running
        assert "could not ask its records" in _run(mac, "status", []).stdout


def test_a_database_that_never_answers_is_given_up_on(mac):
    _, state, _, bin_dir = mac
    docker = (bin_dir / "docker").read_text()
    (bin_dir / "docker").write_text(docker.replace('if args == ["info"]:', 'if args[0] == "exec":\n    import time\n    time.sleep(100)\nif args == ["info"]:', 1))
    began = time.monotonic()
    result = _run(mac, "check", [])
    assert result.returncode == 1 and "could not ask its records" in result.stdout and time.monotonic() - began < 45


@pytest.mark.parametrize("how", ["Install", "sign-in help"])
@pytest.mark.parametrize("kind", ["campus", "Linux"])
def test_a_restore_cut_off_before_it_opened_bede_stops_a_school_and_linux_too(mac, tmp_path, kind, how):
    if kind == "campus":  # a school's Bede on a Mac
        folder, state, drive, bin_dir = mac
        shutil.move(folder, tmp_path / "Bede/Campus/north-1/bede-operator")
        mac = (tmp_path / "Bede/Campus/north-1/bede-operator", state, drive, bin_dir)
    else:
        pretend_to_be(mac[3], "Linux")
    folder, state, _, _ = mac
    kit, backup = _first_backup(mac)
    records = _database(state)
    _run(mac, "restore", [str(backup), kit, "y"], FAKE_CUT="signin_gate after-restore")
    assert [d for d in (state / "databases").glob("bede_before_*")]
    code, said = start_normally(mac, how)
    assert code and "A restore did not finish. Do not delete anything. Choose Restore" in said, said
    assert "caddy" not in (state / "running").read_text().split()
    assert "put your records back" in _run(mac, "restore", []).stdout
    assert _database(state) == records and start_normally(mac, how)[0] == 0


@pytest.mark.parametrize("cut", ["", "exec -T api python"])
def test_a_restore_that_was_opened_does_not_stop_linux(mac, cut):
    pretend_to_be(mac[3], "Linux")
    kit, backup = _first_backup(mac)
    _run(mac, "restore", [str(backup), kit, "y"], **({"FAKE_CUT": cut} if cut else {}))
    assert (mac[0] / "snapshot-interrupted").exists() is bool(cut)
    assert _run(mac, "check", []).returncode == 0


def test_a_backup_or_restore_in_progress_is_waited_for_by_the_sign_in_help(mac):
    import subprocess
    folder, state, _, _ = mac
    script = state / "snapshot.sh"
    script.write_text("read -r _\n")
    other = subprocess.Popen(["bash", str(script)], stdin=subprocess.PIPE)
    (folder / "snapshot-lock").mkdir()
    (folder / "snapshot-lock" / "pid").write_text(str(other.pid))
    try:
        code, said = start_normally(mac, "sign-in help")
    finally:
        other.communicate(b"\n")
    assert code and "is running. Wait for it" in said


@pytest.mark.parametrize("left", [None, "COMPOSE_PROFILES=local-db\nPOSTGRES_PASS"])
def test_lost_settings_are_said_by_the_sign_in_help_too(mac, left):
    folder, state, _, _ = mac
    (folder / "compose.yaml").write_text("x: ${MASTER_SECRET:?needed}\n")
    (folder / ".env").unlink()
    if left:
        (folder / ".env").write_text(left)
    code, said = start_normally(mac, "sign-in help")
    assert code and "settings file is missing or damaged" in said and "Choose Restore" in said


# ── Settings that the containers still know ─────────────────────────────────

def _containers_know(install, settings=SETTINGS, **lose):
    folder, state, _, _ = install
    (folder / "compose.yaml").write_text(COMPOSE)
    kit, backup, records = _lose(install, **lose)
    (state / "api_env").write_text(settings)
    return kit, backup, records


def test_with_no_backup_and_no_kit_bede_comes_back_by_itself(install):
    folder, state, _, _ = install
    _, _, records = _containers_know(install, SETTINGS + "LICENSE_KEY=sample license\n")
    result = _run(install, "restore", [])  # nothing is asked
    assert result.returncode == 0 and "Bede found its settings on this computer" in result.stdout, result.stdout
    assert "Bede is working again" in result.stdout and "No records were lost" in result.stdout
    assert "the settings Bede last started with" in result.stdout and "may be missing" not in result.stdout
    assert "Now make a new backup" in result.stdout
    assert _database(state) == records and "LICENSE_KEY=sample license" in (folder / ".env").read_text()
    assert (folder / ".env").stat().st_mode & 0o777 == 0o600
    assert "sample license" not in (state / "calls").read_text() + result.stdout
    assert _run(install, "backup", []).returncode == 0


def test_a_setting_that_differs_from_what_is_left_of_the_file_is_not_called_back(install):
    _containers_know(install, SETTINGS + "LICENSE_KEY=older\n", left="LICENSE_KEY=newer\nCOMPOSE_PROFILES=local-db\nPOSTGRES_PASS")
    result = _run(install, "restore", [])
    assert result.returncode == 0 and "Some settings may be missing or older" in result.stdout, result.stdout
    for named in ("license", "sign-in", "email", "backup reminders", "voice", "AI"):
        assert named in result.stdout.split("may be missing or older")[1]
    assert "newer" not in result.stdout and "last started with" not in result.stdout


@pytest.mark.parametrize("why", ["another family's", "a restore on trial", "another version", "Compose reads it differently", "it does not start"])
def test_settings_that_are_not_proven_are_not_used_and_a_backup_is_asked_for(install, why):
    folder, state, _, bin_dir = install
    kit, backup, records = _containers_know(install, SETTINGS.replace("original", "another") if why.startswith("another f") else SETTINGS)
    extra = {}
    if why == "a restore on trial":
        (state / "containers").write_text("api db")
        (state / "running").write_text("api db")
    if why == "another version":
        docker = (bin_dir / "docker").read_text()
        (bin_dir / "docker").write_text(docker.replace('{"Image": s["image"]', '{"Image": s["image"] + "0"'))
    if why.startswith("Compose"):
        docker = (bin_dir / "docker").read_text()
        (bin_dir / "docker").write_text(docker.replace('if "config" in args:', 'if "config" in args:\n    print(\'{"services": {}}\'); sys.exit(0)'))
    if why == "it does not start":
        extra = {"FAKE_FAIL": "exec -T api python"}
    result = _run(install, "restore", [str(backup), kit], **extra)
    assert "found its settings" not in result.stdout
    assert result.returncode == 0 and "Its settings come from the backup" in result.stdout, result.stdout
    assert _database(state) == records and set(SETTINGS.split()) == set((folder / ".env").read_text().split())


# ── What is kept, and what is never left lying about ────────────────────────

@pytest.mark.parametrize("ends", ["success", "failure", "cancel", "closed"])
@pytest.mark.parametrize("fits", [True, False])
def test_no_working_file_outlives_a_restore_and_the_log_holds_no_secret(install, ends, fits):
    folder, state, _, _ = install
    kit, backup, _ = _containers_know(install, SETTINGS.replace("original", "a third"), fits=fits)
    extra = {"failure": {"FAKE_FAIL": "exec -T api python"}, "closed": {"FAKE_CUT": "exec -T api python", "FAKE_SIGNAL": "SIGTERM"}}.get(ends, {})
    _run(install, "restore", [] if ends == "cancel" else [str(backup), kit, "y"], **extra)
    assert not (folder / "snapshot-work").exists() and not (folder / "snapshot-lock").exists()
    no_secret_in_the_log(folder, kit)


@pytest.mark.parametrize("step", ["settings_fit", "single-transaction", "run --rm -T migrate", r"up -d --no-build --pull never api$",
                                  "CREATE DATABASE", "rolpassword", " config --format", "found_settings"])
def test_what_compose_and_postgres_quote_back_is_taken_out_of_the_log(install, step):
    folder, _, _, _ = install
    kit, backup, _ = _containers_know(install, SETTINGS.replace("original", "a third"), fits=False)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_FAIL=step)
    assert "[hidden]" in (folder / "snapshot.log").read_text(), "the stand-in printed the settings file"
    no_secret_in_the_log(folder, kit)


def test_a_short_secret_inside_a_longer_one_does_not_leave_the_rest_in_the_log(install):
    folder, _, _, _ = install
    kit, backup, _ = _containers_know(install, fits=False)
    (folder / ".env.replaced-1").write_text("CHILD_PIN=2468\nSECRET_KEY=qqzz2468wwxx\n")
    docker = install[3] / "docker"
    docker.write_text(docker.read_text().replace('" + repr(', 'qqzz2468wwxx " + repr(', 1))
    _run(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="settings_fit")
    said = (folder / "snapshot.log").read_text()
    assert "character in [hidden]" in said and "qqzz" not in said and "wwxx" not in said and "2468" not in said


@pytest.mark.parametrize("next_step", ["check", "backup", "restore"])
def test_what_a_power_cut_left_is_cleared_by_whatever_is_done_next(install, next_step):
    folder, state, _, _ = install
    kit, backup, _ = _containers_know(install)
    assert _run(install, "restore", [], FAKE_CUT="found_settings same").returncode == -9
    left = {p.name for p in (folder / "snapshot-work").iterdir()}
    assert {"found.env", "containers.json", "config.json"} <= left
    for one in (folder / "snapshot-work").iterdir():
        assert one.stat().st_mode & 0o077 == 0, one
    (folder / ".env").write_text(SETTINGS)
    _run(install, next_step, [])
    assert not (folder / "snapshot-work").exists()


def test_what_is_kept_outlives_every_later_restore_backup_and_install(install):
    folder, state, _, _ = install
    another = SETTINGS.replace("original", "another")
    kit, backup, records = _lose(install, fits=False, left=another)
    ready_to_start(install)
    first = _run(install, "restore", [str(backup), kit, "y", "y"], FAKE_FAIL=" seal ")
    assert first.returncode == 0 and "take up 9 MB" in first.stdout and "Bede asks you first" in first.stdout, first.stdout
    kept, = (state / "databases").glob("bede_kept_*")
    settings, = folder.glob(".env.kept-*")
    for step in ("backup", "Install", "restore", "backup", "Install"):
        if step == "Install":
            assert start_normally(install, step)[0] == 0
        else:
            _run(install, step, ["n", str(backup), kit, "y"] if step == "restore" else [])
        assert kept.read_text() == records and settings.read_text() == another
        assert settings.stat().st_mode & 0o777 == 0o600
    # Brought back, they are the records in use again and are not kept twice.
    result = _run(install, "restore", ["y", "y", "y"])
    assert result.returncode == 0 and _database(state).endswith(OTHERS), result.stdout
    assert (folder / ".env").read_text() == another and not kept.exists() and not settings.exists()


def test_an_older_backups_settings_bring_kept_records_back(install):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    assert _run(install, "restore", [str(backup), kit, "y"]).returncode == 0
    kept, = (state / "databases").glob("bede_kept_*")
    assert not list(folder.glob(".env.kept-*")), "their settings are lost: nothing here opens them"
    kept.write_text(kept.read_text().replace("SECRET another", "SECRET original"))  # now this backup's do
    result = _run(install, "restore", [str(backup), kit, "y", "y"])
    assert "Kept here: 3 children, 11 records" in result.stdout and "In the backup: 2 children, 7 records" in result.stdout
    assert result.returncode == 0 and "work done after the backup" in _database(state), result.stdout


def test_pressing_restore_again_always_goes_on_after_a_failed_replacement(install):
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    failed = _run(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="run --rm -T migrate")
    assert failed.returncode == 1 and "Your records are the way they were before" in failed.stdout
    assert "Bede stays closed until its settings are back. Choose Restore" in failed.stdout
    assert "If this backup fails twice, pick another one, or write to" in failed.stdout
    again = _run(install, "restore", [str(backup), kit, "y"])
    assert again.returncode == 0 and ORIGINAL in _database(state)
