"""launch.sh's part in getting records back, run for real against a stand-in
`docker` that records every call (no Docker daemon is needed or touched).

Checks the launcher (1) opens the tool in recovery mode when Bede's database
cannot start, instead of stopping; (2) stops only Bede's app on exit code 10
and runs the migrator and starts only the app on 11, starting the tool again
each time with BEDE_RECOVERY_RESUME=1; (3) stops the app before the tool
starts when an earlier attempt was left unfinished.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$*" in
  info) exit 0 ;;
  "compose ps -q --status running db") [[ "$FAKE_DB" == up ]] && echo dbid; exit 0 ;;
  "compose ps -q db") echo dbid; exit 0 ;;
  "compose up -d db") exit 0 ;;
  "compose run --rm -T migrate") exit 0 ;;
  "compose exec -T db"*) echo 123456789; exit 0 ;;
  "compose stop api"|"compose up -d api") exit 0 ;;
  build*|"image rm"*|"network connect"*) exit 0 ;;
  inspect*) echo bede_default; exit 0 ;;
  create*) exit 0 ;;
  "start -a"*)
    code=$(head -n1 "$FAKE_CODES"); sed -i '1d' "$FAKE_CODES"; exit "${code:-0}" ;;
esac
exit 0
"""


@pytest.fixture
def bede(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("bash is not installed")
    root = tmp_path / "bede"
    (root / "scripts" / "backup_wizard").mkdir(parents=True)
    for name in ("launch.sh", "detect-destinations.sh"):
        shutil.copy2(HERE / name, root / "scripts" / "backup_wizard" / name)
    (root / "scripts" / "db_runtime_role_env.sh").write_text("exit 0\n")
    (root / ".env").write_text("COMPOSE_PROFILES=local-db\n")
    (root / "backups").mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE_DOCKER)
    for quiet in ("sleep", "xdg-open", "open"):
        (bin_dir / quiet).write_text("#!/bin/sh\nexit 0\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    return root, bin_dir, tmp_path


def launch(bede, codes, *, db="up", args=()):
    root, bin_dir, tmp = bede
    log, code_file = tmp / "docker.log", tmp / "codes"
    log.write_text("")
    code_file.write_text("".join(f"{c}\n" for c in codes))
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp), "FAKE_LOG": str(log),
           "FAKE_CODES": str(code_file), "FAKE_DB": db}
    out = subprocess.run(["bash", str(root / "scripts" / "backup_wizard" / "launch.sh"), *args],
                         cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return out, log.read_text().splitlines()


def _runs(calls):
    """The env each start of the tool was created with, in order."""
    return [c for c in calls if c.startswith("docker create")]


def test_stop_and_start_steps_restart_the_tool_and_touch_only_the_app(bede):
    out, calls = launch(bede, [10, 11, 0])
    runs = _runs(calls)
    assert len(runs) == 3, calls
    assert "BEDE_RECOVERY_RESUME=0" in runs[0]
    assert all("BEDE_RECOVERY_RESUME=1" in r for r in runs[1:])
    after_first = calls[calls.index(next(c for c in calls if c.startswith("docker start -a"))) + 1:]
    assert after_first[0] == "docker compose stop api"
    # Between the second and third start: migrator, then the app, nothing else.
    i = [n for n, c in enumerate(calls) if c.startswith("docker start -a")]
    between = calls[i[1] + 1:i[2]]
    assert "docker compose run --rm -T migrate" in between and "docker compose up -d api" in between
    assert not [c for c in calls if c.startswith(("docker compose down", "docker volume", "docker compose rm"))]
    assert not [c for c in calls if c == "docker compose stop" or c.startswith("docker compose stop db")]
    assert out.returncode == 0


def test_when_the_database_cannot_start_the_tool_opens_for_recovery_instead_of_stopping(bede):
    out, calls = launch(bede, [0], db="down")
    assert "docker compose up -d db" in calls                     # tried once, the database only
    runs = _runs(calls)
    assert len(runs) == 1 and "BEDE_MODE=recover" in runs[0] and "BEDE_RECOVER_REASON=no_database" in runs[0]
    assert "docker compose run --rm -T migrate" not in calls      # nothing else of Bede's is touched
    assert "Bede's database is not running" not in out.stdout     # the old dead end is gone


def test_an_unfinished_attempt_stops_the_app_before_the_tool_starts(bede):
    root = bede[0]
    (root / "backups" / ".recovery.json").write_text('{"state": "swapping"}')
    out, calls = launch(bede, [11, 0])
    first_start = next(n for n, c in enumerate(calls) if c.startswith("docker create"))
    assert "docker compose stop api" in calls[:first_start]
    assert "BEDE_RECOVERY_RESUME=1" in _runs(calls)[0] and "BEDE_MODE=recover" in _runs(calls)[0]


def test_recover_flag_opens_straight_into_recovery(bede):
    _, calls = launch(bede, [0], args=("--recover",))
    assert "BEDE_MODE=recover" in _runs(calls)[0]
