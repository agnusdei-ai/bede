"""One-click full snapshot and restore (scripts/snapshot/).

The script and the encryption are the real ones. Docker is a stand-in that
keeps the "database" and certificate folder as files, so what a restore puts
back can be read afterwards. It does not prove Postgres accepts the commands.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "snapshot"))
import bede_snapshot  # noqa: E402

FAKE_DOCKER = r'''#!__PYTHON__
import os, shutil, subprocess, sys
from pathlib import Path
state = Path(os.environ["FAKE_STATE"])
args = sys.argv[1:]
with open(state / "calls", "a") as log:
    log.write(" ".join(args) + "\n")
if args == ["info"]:
    sys.exit(0)
if "--entrypoint" in args:
    work = next(a for a in args if a.endswith(":/work")).rsplit(":", 1)[0]
    tail = [a.replace("/work", work, 1) if a.startswith("/work") else a for a in args[args.index("api") + 1:]]
    sys.exit(subprocess.call([sys.executable] + tail))
if "cp" in args:
    source, target = args[-2], args[-1]
    if source == "db:/tmp/bede-snapshot.sql":
        shutil.copy(state / "database", target)
    elif target == "db:/tmp/bede-snapshot.sql":
        shutil.copy(source, state / "incoming")
    elif source == "caddy:/data/.":
        shutil.copytree(state / "caddy", target, dirs_exist_ok=True)
    elif target == "caddy:/data":
        shutil.rmtree(state / "caddy")
        shutil.copytree(source, state / "caddy")
    sys.exit(0)
if "-f" in args and "/tmp/bede-snapshot.sql" in args and "psql" in args:
    if os.environ.get("FAKE_RESTORE_FAILS"):
        sys.exit(1)
    shutil.copy(state / "incoming", state / "database")
sys.exit(0)
'''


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
    (state / "database").write_text("narrations: original\n")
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
           "BEDE_NO_DIALOGS": "1", "FAKE_STATE": str(state), **extra}
    return subprocess.run(["bash", str(ROOT / "scripts/snapshot/snapshot.sh"), action, str(folder)],
                          env=env, input="".join(a + "\n" for a in answers), capture_output=True,
                          text=True, timeout=120)


def _first_backup(install):
    """The code is shown once and then checked, so a fixed one is put in place."""
    folder, _, drive, _ = install
    code = bede_snapshot.new_code()
    (folder / "snapshot-key.pub").write_text(bede_snapshot.public_hex(code) + "\n")
    result = _run(install, "backup", [str(drive)])
    assert result.returncode == 0, result.stdout + result.stderr
    return code, next(drive.glob("*.bedesnapshot"))


pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def test_a_backup_is_encrypted_and_leaves_no_plain_copy(install):
    folder, _, _, _ = install
    _, snapshot = _first_backup(install)
    content = snapshot.read_bytes()
    assert content.startswith(b"BEDESNAP1\n")
    for secret in (b"narrations", b"MASTER_SECRET", b"authority"):
        assert secret not in content
    assert not (folder / "snapshot-work").exists()


def test_the_next_backup_asks_nothing(install):
    _first_backup(install)
    assert _run(install, "backup", []).returncode == 0


def test_restore_brings_back_records_keys_and_certificate(install):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    (state / "database").write_text("ransomed\n")
    (state / "caddy" / "pki" / "root.crt").write_text("changed")
    (folder / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=zzz\nMASTER_SECRET=lost\n")
    result = _run(install, "restore", [str(snapshot), code.lower(), "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert (state / "database").read_text() == "narrations: original\n"
    assert (state / "caddy" / "pki" / "root.crt").read_text() == "original authority"
    assert "MASTER_SECRET=original" in (folder / ".env").read_text()
    # What was there before the restore is itself kept, under the same code.
    safety = next(folder.glob("before-restore-*.bedesnapshot"))
    opened = state / "opened"
    bede_snapshot.open_snapshot(safety, opened, code)
    assert (opened / "db.sql").read_text() == "ransomed\n"
    assert code not in (state / "calls").read_text()


@pytest.mark.parametrize("problem", ["wrong code", "changed file", "said no"])
def test_nothing_changes_unless_the_backup_opens_and_is_confirmed(install, problem):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    (state / "database").write_text("current\n")
    before = (folder / ".env").read_text()
    if problem == "wrong code":
        code = bede_snapshot.new_code()
    if problem == "changed file":
        data = bytearray(snapshot.read_bytes())
        data[len(data) // 2] ^= 1
        snapshot.write_bytes(bytes(data))
    _run(install, "restore", [str(snapshot), code, "n" if problem == "said no" else "y"])
    assert (state / "database").read_text() == "current\n"
    assert (folder / ".env").read_text() == before
    assert "DROP DATABASE" not in (state / "calls").read_text()


def test_a_failed_restore_says_where_the_previous_data_is(install):
    code, snapshot = _first_backup(install)
    result = _run(install, "restore", [str(snapshot), code, "y"], FAKE_RESTORE_FAILS="1")
    assert result.returncode == 1 and "before-restore-" in result.stdout


def test_the_code_is_not_saved_until_it_is_typed_back(install):
    folder, _, drive, _ = install
    result = _run(install, "backup", ["XXXX", str(drive)])
    assert result.returncode == 1
    assert not (folder / "snapshot-key.pub").exists() and not list(drive.iterdir())


def test_an_online_database_is_left_to_its_provider(install):
    folder = install[0]
    (folder / ".env").write_text("DATABASE_URL=postgresql://example/db\n")
    result = _run(install, "backup", [])
    assert result.returncode == 1 and "online provider" in result.stdout
