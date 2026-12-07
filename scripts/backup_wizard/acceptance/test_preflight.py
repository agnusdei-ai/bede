"""The sample-copy preflight (check-sample-copy.command + preflight.py).

The configuration checked is the REAL one: this repository's
docker-compose.yml resolved by `docker compose config` (the Compose CLI needs
no Docker daemon for that) in a folder named bede-acceptance. Each way the
copy could reach a real Bede is then put in front of the check, which must
say BLOCKED. The .command itself is run against a stand-in `docker` that
replays those facts, to show what it gathers and that it changes nothing.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))

import preflight  # noqa: E402

SETUP = 1_800_000_000.0           # this copy's .env written (2027-01-15)
REAL = "/Users/owner/bede"


def _resolve(folder: Path) -> dict:
    if shutil.which("docker") is None:
        pytest.skip("the Docker CLI (for `docker compose config`) is not installed")
    for name in ("docker-compose.yml", "Caddyfile"):
        shutil.copy2(REPO / name, folder / name)
    env = {}
    for _ in range(20):                       # every required value, filled with a sample
        (folder / ".env").write_text("COMPOSE_PROFILES=local-db\n" + "".join(f"{k}=sample\n" for k in env))
        out = subprocess.run(["docker", "compose", "config", "--format", "json"], cwd=folder,
                             env={**os.environ, "COMPOSE_PROFILES": "local-db,backup,locuto"},
                             capture_output=True, text=True)
        if out.returncode == 0:
            return json.loads(out.stdout)
        import re
        m = re.search(r"required variable (\w+) is missing", out.stderr)
        assert m and m.group(1) not in env, out.stderr
        name = m.group(1)
        env[name] = "sample"
    raise AssertionError("could not resolve the compose file")


@pytest.fixture(scope="module")
def resolved(tmp_path_factory):
    folder = tmp_path_factory.mktemp("copy") / "bede-acceptance"
    folder.mkdir()
    return str(folder), _resolve(folder)


def _digest(secret: str) -> str:
    return hashlib.sha256(f"MASTER_SECRET={secret}".encode()).hexdigest()


def facts(resolved, **over) -> dict:
    folder, compose = resolved
    f = {
        "folder": folder, "setup_time": SETUP, "compose": copy.deepcopy(compose),
        "containers": [
            {"name": "bede-db-1", "state": "exited", "ports": "", "project": "bede", "working_dir": REAL},
            {"name": "bede-caddy-1", "state": "exited", "ports": "", "project": "bede", "working_dir": REAL},
            {"name": "bede-acceptance-caddy-1", "state": "running", "ports": "0.0.0.0:443->443/tcp",
             "project": "bede-acceptance", "working_dir": folder},
        ],
        "volumes": ["bede_pgdata", "bede_caddy_data", "bede-acceptance_pgdata", "bede-acceptance_caddy_data"],
        "env_digests": {folder: _digest("sample-copy"), REAL: _digest("real-install")},
        "drives": [{"name": "SAMPLE ONLY", "backups": ["20270115-120000"]}],   # made after setup
    }
    f.update(over)
    return f


def test_the_real_configuration_of_a_separate_folder_passes(resolved):
    ok, blocked, passed = preflight.assess(facts(resolved))
    assert ok, blocked
    assert any("bede-acceptance_pgdata" in p for p in passed)
    assert any("bede_pgdata" in p for p in passed)            # the real database, named and untouched


def test_the_resolved_names_come_from_the_folder(resolved):
    _, compose = resolved
    assert compose["name"] == "bede-acceptance"
    assert {v["name"] for v in compose["volumes"].values()} == {"bede-acceptance_pgdata",
                                                                  "bede-acceptance_caddy_data"}
    assert not any(s.get("container_name") for s in compose["services"].values())


def test_another_bede_running_blocks_and_is_not_stopped(resolved):
    f = facts(resolved)
    f["containers"][1].update(state="running", ports="0.0.0.0:443->443/tcp")
    ok, blocked, _ = preflight.assess(f)
    assert not ok and any("Another Bede is running" in b and "never Delete" in b for b in blocked)


def test_a_shared_or_outside_volume_blocks(resolved):
    f = facts(resolved)
    f["compose"]["volumes"]["pgdata"] = {"name": "bede_pgdata", "external": True}
    assert not preflight.assess(f)[0]


def test_a_mount_outside_the_folder_blocks(resolved):
    f = facts(resolved)
    f["compose"]["services"]["db"].setdefault("volumes", []).append(
        {"type": "bind", "source": REAL + "/backups", "target": "/x"})
    ok, blocked, _ = preflight.assess(f)
    assert not ok and any("outside its folder" in b for b in blocked)


def test_a_fixed_container_name_blocks(resolved):
    f = facts(resolved)
    f["compose"]["services"]["db"]["container_name"] = "bede-db"
    assert not preflight.assess(f)[0]


def test_the_same_project_name_in_another_folder_blocks(resolved):
    f = facts(resolved)
    f["containers"].append({"name": "x", "state": "exited", "ports": "", "project": "bede-acceptance",
                            "working_dir": "/Users/owner/elsewhere/bede-acceptance"})
    assert not preflight.assess(f)[0]


def test_settings_copied_from_the_real_bede_block(resolved):
    f = facts(resolved, env_digests={resolved[0]: _digest("same"), REAL: _digest("same")})
    ok, blocked, _ = preflight.assess(f)
    assert not ok and any("match another Bede" in b for b in blocked)


def test_a_drive_with_older_backups_blocks(resolved):
    f = facts(resolved, drives=[{"name": "FAMILY BACKUPS", "backups": ["20260101-090000"]}])
    ok, blocked, _ = preflight.assess(f)
    assert not ok and any("FAMILY BACKUPS" in b for b in blocked)


def test_a_copy_not_yet_set_up_blocks(resolved):
    f = facts(resolved, env_digests={REAL: _digest("real-install")})
    assert not preflight.assess(f)[0]


# ── The .command itself, against a stand-in docker ──────────────────────────

FAKE = r"""#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$1 $2" in
  "info "*) exit 0 ;;
  "compose config") cat "$FAKE_COMPOSE"; exit 0 ;;
  "ps -a")
    if [[ "$*" == *working_dir* ]]; then printf '%s\n' "$FAKE_REAL" "$FAKE_FOLDER"
    else printf '%s\n' "{\"Names\":\"bede-db-1\",\"State\":\"exited\",\"Ports\":\"\",\"Labels\":\"com.docker.compose.project=bede,com.docker.compose.project.working_dir=$FAKE_REAL\"}"; fi
    exit 0 ;;
  "volume ls") printf 'bede_pgdata\nbede-acceptance_pgdata\nbede-acceptance_caddy_data\n'; exit 0 ;;
  "compose run")
    dir=$(echo "$*" | sed -n 's/.* -v \([^:]*\):\/in:ro.*/\1/p')
    exec python3 "$dir/preflight.py" "$dir" ;;
esac
exit 0
"""


def test_the_command_gathers_facts_and_changes_nothing(resolved, tmp_path):
    folder = Path(resolved[0])
    (folder / "scripts" / "backup_wizard" / "acceptance").mkdir(parents=True, exist_ok=True)
    for name in ("check-sample-copy.command", "preflight.py"):
        shutil.copy2(HERE / name, folder / "scripts" / "backup_wizard" / "acceptance" / name)
    (folder / ".env").write_text("MASTER_SECRET=sample-copy\n")
    real = tmp_path / "real-bede"
    real.mkdir()
    (real / ".env").write_text("MASTER_SECRET=real-install\n")
    compose_file = tmp_path / "compose.json"
    compose_file.write_text(json.dumps(resolved[1]))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE)
    (bin_dir / "docker").chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    out = subprocess.run(["bash", str(folder / "scripts/backup_wizard/acceptance/check-sample-copy.command")],
                         env={"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_LOG": str(log),
                              "FAKE_COMPOSE": str(compose_file), "FAKE_REAL": str(real),
                              "FAKE_FOLDER": str(folder), "HOME": str(tmp_path)},
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert "PASS" in out.stdout, out.stdout + out.stderr
    assert (folder / "acceptance-preflight.txt").read_text().startswith("PASS")
    calls = log.read_text().splitlines()
    changing = ("stop", "rm", "down", "kill", "volume rm", "up", "restart", "pause")
    assert not [c for c in calls if any(c.startswith(f"docker {w}") or f"compose {w}" in c for w in changing)], calls
    assert "real-install" not in out.stdout and "sample-copy" not in out.stdout
