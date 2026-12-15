"""One-click full snapshot and restore (scripts/snapshot/).

The script and the encryption are the real ones. Docker is a stand-in that
keeps the "database" and certificate folder as files, so what a restore puts
back can be read afterwards. It does not prove Postgres accepts the commands.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "snapshot"))
import bede_snapshot  # noqa: E402

FAKE_DOCKER = r'''#!__PYTHON__
import os, re, shutil, subprocess, sys
from pathlib import Path
state = Path(os.environ["FAKE_STATE"])
databases = state / "databases"
args = sys.argv[1:]
line = " ".join(args)
with open(state / "calls", "a") as log:
    log.write(line + "\n")
if args == ["info"]:
    sys.exit(0)
if os.environ.get("FAKE_FAIL") and re.search(os.environ["FAKE_FAIL"], line):
    once = state / "failed-once"
    if not once.exists():
        once.write_text("")
        sys.exit(1)
if "scripts.kit_state" in args:
    import json
    held = databases / "bede"
    lines = held.read_text().splitlines(True) if held.exists() else []
    record = next((l[7:].strip() for l in lines if l.startswith("-- KIT ")), "")
    if args[-1] == "export" and record:
        print(record)
    elif args[-1] == "public" and record:
        made = json.loads(record)
        print(made["public"] + " " + made["public"][:6].upper() if "public" in made else "old")
    elif args[-1] == "import":
        given = sys.stdin.read().strip()
        rest = [l for l in lines if not l.startswith("-- KIT ")]
        held.write_text("-- KIT " + given + chr(10) + "".join(rest))
    sys.exit(0)
if "--entrypoint" in args:
    work = next(a for a in args if a.endswith(":/work")).rsplit(":", 1)[0]
    tail = [a.replace("/work", work, 1) if a.startswith("/work") else a for a in args[args.index("api") + 1:]]
    sys.exit(subprocess.call([sys.executable] + tail))
if "pg_dump" in args:
    if not (databases / "bede").exists():
        sys.exit(1)
    shutil.copy(databases / "bede", state / "dumped")
elif "cp" in args:
    source, target = args[-2], args[-1]
    if source == "db:/tmp/bede-snapshot.sql":
        shutil.copy(state / "dumped", target)
    elif target == "db:/tmp/bede-snapshot.sql":
        shutil.copy(source, state / "incoming")
    elif source == "caddy:/data/.":
        shutil.copytree(state / "caddy", target, dirs_exist_ok=True)
    elif target == "caddy:/data":
        shutil.rmtree(state / "caddy")
        shutil.copytree(source, state / "caddy")
elif "psql" in args and "-c" in args or "-tAc" in args:
    sql = args[-1]
    if m := re.match(r"CREATE DATABASE (\w+)", sql):
        (databases / m[1]).write_text("")
    elif m := re.match(r"ALTER DATABASE (\w+) RENAME TO (\w+)", sql):
        if (databases / m[2]).exists() or not (databases / m[1]).exists():
            sys.exit(1)
        (databases / m[1]).rename(databases / m[2])
    elif m := re.match(r"DROP DATABASE IF EXISTS (\w+)", sql):
        (databases / m[1]).unlink(missing_ok=True)
    elif m := re.search(r"datname='(\w+)'", sql):
        if (databases / m[1]).exists():
            print(1)
elif "/tmp/bede-snapshot.sql" in args and "psql" in args:
    shutil.copy(state / "incoming", databases / args[args.index("-d") + 1])
sys.exit(0)
'''


def dump(children, narrations, note):
    text = "-- " + note + "\n"
    for table, count in (("student_configs", children), ("narration_assessments", narrations), ("audit_log", 9)):
        text += f"COPY public.{table} (id) FROM stdin;\n" + "".join(f"{i}\n" for i in range(count)) + "\\.\n"
    return text


ORIGINAL = dump(2, 5, "original")


@pytest.fixture
def install(tmp_path):
    folder = tmp_path / "Bede" / "Homeschool" / "local" / "bede-operator"
    folder.mkdir(parents=True)
    (folder / "compose.yaml").write_text("services: {}\n")
    (folder / "RELEASE").write_text("a" * 40)
    (folder / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=abc123\nMASTER_SECRET=original\n")
    state = tmp_path / "state"
    (state / "caddy" / "pki").mkdir(parents=True)
    (state / "caddy" / "pki" / "root.crt").write_text("original authority")
    (state / "databases").mkdir()
    (state / "databases" / "bede").write_text(ORIGINAL)
    drive = tmp_path / "USB drive"
    drive.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE_DOCKER.replace("__PYTHON__", sys.executable))
    (bin_dir / "docker").chmod(0o755)
    return folder, state, drive, bin_dir


def _run(install, action, answers, **extra):
    folder, state, _, bin_dir = install
    env = {"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8",
           "BEDE_NO_DIALOGS": "1", "FAKE_STATE": str(state), "BEDE_SNAPSHOT_API_TRIES": "1", **extra}
    (state / "failed-once").unlink(missing_ok=True)
    return subprocess.run(["bash", str(ROOT / "scripts/snapshot/snapshot.sh"), action, str(folder)],
                          env=env, input="".join(a + "\n" for a in answers), capture_output=True,
                          text=True, timeout=120)


def _database(state):
    return (state / "databases" / "bede").read_text()


def _confirmed_key(folder):
    code = bede_snapshot.new_code()
    (folder / "snapshot-key.pub").write_text(bede_snapshot.public_hex(code) + "\n")
    (folder / "snapshot-status").write_text(f"code_confirmed={int(time.time())} 2026-01-01\n")
    return code


def _first_backup(install):
    folder, _, drive, _ = install
    code = _confirmed_key(folder)
    result = _run(install, "backup", [str(drive)])
    assert result.returncode == 0, result.stdout + result.stderr
    return code, next(drive.glob("*.bedesnapshot"))


def _damage(install):
    folder, state, _, _ = install
    (state / "databases" / "bede").write_text(dump(1, 0, "ransomed"))
    (state / "caddy" / "pki" / "root.crt").write_text("changed")
    (folder / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=zzz\nMASTER_SECRET=lost\n")


pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def test_a_backup_is_encrypted_and_leaves_no_plain_copy(install):
    folder, _, _, _ = install
    _, snapshot = _first_backup(install)
    content = snapshot.read_bytes()
    assert content.startswith(b"BEDESNAP1\n")
    for secret in (b"original", b"MASTER_SECRET", b"authority"):
        assert secret not in content
    assert not (folder / "snapshot-work").exists() and not (folder / "snapshot-lock").exists()


def test_the_next_backup_asks_nothing(install):
    _first_backup(install)
    assert _run(install, "backup", []).returncode == 0


def test_status_says_what_happened_without_claiming_a_restore_test(install):
    folder = install[0]
    assert "Never backed up" in _run(install, "status", []).stdout
    _, snapshot = _first_backup(install)
    said = _run(install, "status", []).stdout
    assert "Last successful backup" in said and "restore not tested" in said and "Restore code confirmed" in said
    snapshot.unlink()
    assert "not connected" in _run(install, "status", []).stdout
    assert "did not work" not in said


def test_a_failed_backup_is_shown_and_leaves_no_half_file(install):
    folder, _, drive, _ = install
    _first_backup(install)
    result = _run(install, "backup", [], FAKE_FAIL="pg_dump")
    assert result.returncode == 1 and "did not work" in result.stdout
    assert len(list(drive.glob("*.bedesnapshot"))) == 1
    assert "last try did not work" in _run(install, "status", []).stdout


def test_two_runs_at_once_are_refused(install):
    folder = install[0]
    (folder / "snapshot-lock").mkdir()
    (folder / "snapshot-lock" / "pid").write_text(str(os.getpid()))
    result = _run(install, "backup", [])
    assert result.returncode == 1 and "is running" in result.stdout
    assert (folder / "snapshot-lock").exists()


def test_the_key_is_kept_only_after_the_whole_code_is_typed_back(install):
    folder, _, drive, _ = install
    result = _run(install, "backup", ["XXXX", "YYYY", "ZZZZ", str(drive)])
    assert result.returncode == 1 and "Nothing was saved" in result.stdout
    assert not (folder / "snapshot-key.pub").exists() and not list(drive.iterdir())


def test_typing_the_shown_code_confirms_it(install):
    """The dialog shows a random code, so the answer is read from its output."""
    folder, state, drive, bin_dir = install
    env = {"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8",
           "BEDE_NO_DIALOGS": "1", "FAKE_STATE": str(state)}
    process = subprocess.Popen(["bash", str(ROOT / "scripts/snapshot/snapshot.sh"), "backup", str(folder)],
                               env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    code = ""
    for said in process.stdout:
        if re.fullmatch(r"(?:[A-Z2-7]{4}-){7}[A-Z2-7]{4}\n", said):
            code = said.strip()
            break
    process.communicate(f"{code}\n{drive}\n", timeout=120)
    assert process.returncode == 0 and code
    assert (folder / "snapshot-key.pub").read_text().strip() == bede_snapshot.public_hex(code)
    assert "code_confirmed=" in (folder / "snapshot-status").read_text()


def test_an_old_confirmation_is_asked_again(install):
    folder = install[0]
    code, _ = _first_backup(install)
    (folder / "snapshot-status").write_text("code_confirmed=1 2020-01-01\n")
    assert _run(install, "backup", [code]).returncode == 0
    assert "code_confirmed=1 " not in (folder / "snapshot-status").read_text()


def test_restore_shows_a_summary_and_brings_everything_back(install):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    _damage(install)
    result = _run(install, "restore", [str(snapshot), code.lower(), "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "In the backup: 2 children, 7 records" in result.stdout
    assert "On this computer now: 1 children, 1 records" in result.stdout
    assert "Counted again after restoring: 2 children, 7 records" in result.stdout
    assert _database(state) == ORIGINAL
    assert (state / "caddy" / "pki" / "root.crt").read_text() == "original authority"
    assert "MASTER_SECRET=original" in (folder / ".env").read_text()
    assert [p.name for p in (state / "databases").iterdir()] == ["bede"]
    assert code not in (state / "calls").read_text()
    assert not (folder / "snapshot-interrupted").exists()


def test_the_safety_backup_brings_back_what_was_replaced(install):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    _damage(install)
    assert _run(install, "restore", [str(snapshot), code, "y"]).returncode == 0
    safety = next(folder.glob("before-restore-*.bedesnapshot"))
    assert _run(install, "restore", [str(safety), code, "y"]).returncode == 0
    assert "ransomed" in _database(state) and "MASTER_SECRET=lost" in (folder / ".env").read_text()


def _key(folder):
    return (folder / "snapshot-key.pub").read_text()


def test_restoring_an_older_backup_keeps_this_computers_own_code(install):
    folder, _, drive, _ = install
    old_code, old_backup = _first_backup(install)
    own_code = _confirmed_key(folder)
    own_key = _key(folder)
    result = _run(install, "restore", [str(old_backup), old_code, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "still use its own code" in result.stdout and _key(folder) == own_key
    old_backup.unlink()
    assert _run(install, "backup", []).returncode == 0
    new_backup = next(drive.glob("*.bedesnapshot"))
    # The new backup opens with this computer's code and not the older one.
    _damage(install)
    assert "does not open" in _run(install, "restore", [str(new_backup), old_code, "y"]).stdout
    assert _run(install, "restore", [str(new_backup), own_code, "y"]).returncode == 0
    # And what was replaced opens with the code that was typed at that restore.
    safety = sorted(folder.glob("before-restore-*.bedesnapshot"))[0]
    assert _run(install, "restore", [str(safety), old_code, "y"]).returncode == 0


def test_a_fresh_installation_takes_the_typed_code_and_says_so(install):
    folder = install[0]
    code, snapshot = _first_backup(install)
    (folder / "snapshot-key.pub").unlink()
    (folder / "snapshot-status").unlink()
    result = _run(install, "restore", [str(snapshot), code, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "will use the code you just typed" in result.stdout
    assert _key(folder).strip() == bede_snapshot.public_hex(code)
    assert "code_confirmed=" in (folder / "snapshot-status").read_text()


@pytest.mark.parametrize("fails", [r"exec -T api python", "single-transaction"])
def test_a_failed_restore_does_not_change_the_backup_code(install, fails):
    folder = install[0]
    old_code, old_backup = _first_backup(install)
    _confirmed_key(folder)
    before = _key(folder), (folder / "snapshot-status").read_text()
    assert _run(install, "restore", [str(old_backup), old_code, "y"], FAKE_FAIL=fails).returncode == 1
    after = _key(folder), (folder / "snapshot-status").read_text()
    assert after[0] == before[0] and "restored=" not in after[1]


@pytest.mark.parametrize("problem", ["wrong code", "changed file", "said no"])
def test_nothing_changes_unless_the_backup_opens_and_is_confirmed(install, problem):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    (state / "databases" / "bede").write_text(dump(1, 1, "current"))
    before = (folder / ".env").read_text()
    if problem == "wrong code":
        code = bede_snapshot.new_code()
    if problem == "changed file":
        data = bytearray(snapshot.read_bytes())
        data[len(data) // 2] ^= 1
        snapshot.write_bytes(bytes(data))
    _run(install, "restore", [str(snapshot), code, "n" if problem == "said no" else "y"])
    assert "current" in _database(state) and (folder / ".env").read_text() == before
    calls = (state / "calls").read_text()
    assert "CREATE DATABASE" not in calls and " down " not in calls


@pytest.mark.parametrize("step, message", [
    ("single-transaction", "Nothing was changed"),
    ("RENAME TO bede_before", "put back"),
    (r"RENAME TO bede$", "put back"),
    ("run --rm -T migrate.*", "Bede has been restored"),  # the first, best-effort one
    (r"exec -T api python", "put back"),
    ("restart caddy", "put back"),
])
def test_a_restore_that_fails_leaves_the_current_data_in_place(install, step, message):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    _damage(install)
    before = (folder / ".env").read_text()
    result = _run(install, "restore", [str(snapshot), code, "y"], FAKE_FAIL=step)
    assert message in result.stdout, result.stdout
    if message != "Bede has been restored":
        assert result.returncode == 1
        assert "ransomed" in _database(state) and (folder / ".env").read_text() == before
        assert (state / "caddy" / "pki" / "root.crt").read_text() == "changed"
        assert not (folder / "snapshot-interrupted").exists()


def test_an_unfinished_restore_blocks_backup_and_is_shown(install):
    folder = install[0]
    _first_backup(install)
    (folder / "snapshot-interrupted").write_text("/somewhere/before-restore.bedesnapshot\n")
    assert _run(install, "backup", []).returncode == 1
    assert "did not finish" in _run(install, "status", []).stdout


def test_an_online_database_is_left_to_its_provider(install):
    folder = install[0]
    (folder / ".env").write_text("DATABASE_URL=postgresql://example/db\n")
    result = _run(install, "backup", [])
    assert result.returncode == 1 and "online provider" in result.stdout


# -- One Recovery Kit --------------------------------------------------------

def _set_kit(state, kit=None):
    """Give this computer a Recovery Kit, as sign-in set-up does."""
    kit = kit or bede_snapshot.new_code()
    held = state / "databases" / "bede"
    rest = [l for l in held.read_text().splitlines(True) if not l.startswith("-- KIT ")]
    record = json.dumps({"hash": "h", "salt": "s", "public": bede_snapshot.public_hex(kit)})
    held.write_text("-- KIT " + record + "\n" + "".join(rest))
    return kit


def test_a_backup_opens_with_the_recovery_kit_and_no_other_secret_is_made(install):
    folder, state, drive, _ = install
    kit = _set_kit(state)
    result = _run(install, "backup", [kit, str(drive)])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESTORE CODE" not in result.stdout
    assert _key(folder).strip() == bede_snapshot.public_hex(kit)
    made = next(drive.glob("*.bedesnapshot"))
    assert "-kit-" + bede_snapshot.public_hex(kit)[:6].upper() in made.name
    assert "Recovery Kit confirmed" in _run(install, "status", []).stdout
    assert _run(install, "backup", []).returncode == 0, "nothing is asked the next time"


def test_a_fresh_computer_restores_with_the_file_and_the_kit_alone(install):
    folder, state, drive, _ = install
    kit = _set_kit(state)
    assert _run(install, "backup", [kit, str(drive)]).returncode == 0
    made = next(drive.glob("*.bedesnapshot"))
    for leftover in ("snapshot-key.pub", "snapshot-status", "snapshot-folder"):
        (folder / leftover).unlink()
    (state / "databases" / "bede").write_text(dump(0, 0, "new computer"))
    result = _run(install, "restore", [str(made), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "open with the Recovery Kit you just typed" in result.stdout
    assert _key(folder).strip() == bede_snapshot.public_hex(kit)


def test_restoring_an_older_backup_does_not_bring_back_the_older_kit(install):
    folder, state, drive, _ = install
    old_kit = _set_kit(state)
    assert _run(install, "backup", [old_kit, str(drive)]).returncode == 0
    old_backup = next(drive.glob("*.bedesnapshot"))
    new_kit = _set_kit(state)
    result = _run(install, "restore", [str(old_backup), old_kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "keeps its own Recovery Kit" in result.stdout
    public = bede_snapshot.public_hex(new_kit)
    assert public in _database(state) and _key(folder).strip() == public
    safety = next(folder.glob("before-restore-*.bedesnapshot"))
    assert "does not open" not in _run(install, "restore", [str(safety), old_kit, "n"]).stdout


def test_a_restore_that_cannot_keep_the_kit_changes_nothing(install):
    folder, state, drive, _ = install
    old_kit = _set_kit(state)
    assert _run(install, "backup", [old_kit, str(drive)]).returncode == 0
    old_backup = next(drive.glob("*.bedesnapshot"))
    new_kit = _set_kit(state)
    before = _database(state)
    result = _run(install, "restore", [str(old_backup), old_kit, "y"], FAKE_FAIL="kit_state import")
    assert result.returncode == 1 and "put back" in result.stdout
    assert _database(state) == before and bede_snapshot.public_hex(new_kit) in before


def test_an_older_short_kit_keeps_the_restore_code_and_says_why(install):
    folder, state, drive, _ = install
    held = state / "databases" / "bede"
    held.write_text('-- KIT {"hash": "h", "salt": "s"}\n' + held.read_text())
    code = _confirmed_key(folder)
    result = _run(install, "backup", [str(drive)])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "older one that cannot open backups" in result.stdout
    (folder / "snapshot-key.pub").unlink()
    result = _run(install, "backup", [])
    assert result.returncode == 1 and "Recovery Kit first" in result.stdout and code


def test_a_missing_drive_is_named_and_nothing_is_written_elsewhere(install):
    folder, state, drive, _ = install
    kit = _set_kit(state)
    result = _run(install, "backup", [kit, str(drive)])
    assert f"Backup saved to {drive.name}." in result.stdout
    assert f"Saved to: {drive.name}" in _run(install, "status", []).stdout
    away = drive.with_name("unplugged")
    drive.rename(away)
    result = _run(install, "backup", ["n"])
    assert result.returncode == 1 and f"Connect {drive.name}, then try again." in result.stdout
    assert len(list(away.glob("*.bedesnapshot"))) == 1
    other = drive.with_name("Other disk")
    other.mkdir()
    result = _run(install, "backup", ["y", str(other)])
    assert result.returncode == 0 and "Backup saved to Other disk." in result.stdout
