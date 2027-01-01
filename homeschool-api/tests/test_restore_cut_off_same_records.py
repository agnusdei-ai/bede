"""A restore cut off at any stage, where the family's records only lost their
settings file and stay as they are: test_restore_cut_off_matrix.py's cases for
the settings of a backup, with and without another database password, and for
the settings Bede's own containers were made with, with no backup at all.
"""
import re

import pytest

from test_lost_settings_recovery import NEWER, SETTINGS, _lose
from test_restore_cut_off_matrix import (
    ENVS, KEEPS, UNDO, cut, never_opens_on_the_wrong_records, no_secret_in_the_log, ready_to_start, every_undo,
    secrets_are_private, start_normally,
)
from test_snapshot import ORIGINAL, ROLE, _run, make_install, pytestmark, scram  # noqa: F401

FITS = ["settings_fit", r"up -d --no-build --pull never$", "exec -T api python", 1, 2]
PASSWORD = ["rolpassword", 1, 2, r"psql.* -f /var/lib/postgresql/data/bede-role.sql", r"up -d --no-build --pull never$", "exec -T api python", 3, 4, 5, 6, 7]
FOUND = ["^inspect", "found_settings build", " config --format", "found_settings same"]
# What a family has: the settings are asked of the containers, which were made
# from this compose file.
COMPOSE = """services:
  api:
    image: example/api:1
    environment: ["MASTER_SECRET=${MASTER_SECRET:?needed}", "LICENSE_KEY=${LICENSE_KEY:-}"]
  caddy:
    image: example/caddy:1
  db:
    image: example/db:1
    profiles: [local-db]
    environment: ["POSTGRES_PASSWORD=${POSTGRES_PASSWORD:?needed}"]
"""


def _cases():
    for env in ENVS:
        if env == "the backup's":
            continue  # nothing is lost: an ordinary restore, in test_restore_cut_off_ways_back.py
        yield from (("password", env, at) for at in PASSWORD)
        yield from (("fits", env, at) for at in FITS)
        if env != "others'":  # a whole file is not asked of the containers
            yield from (("found, password", env, at) for at in PASSWORD)
            yield from (("found", env, at) for at in FOUND + FITS)


def _undos(case):
    """Where only the settings are put back, nothing is changed that would need one."""
    return ("intact",) if case[0] in ("fits", "found") else UNDO


def _check(tmp_path, way, env, at):
    install = make_install(tmp_path / "case")
    folder, state, _, _ = install
    found = way.startswith("found")
    (folder / "compose.yaml").write_text(COMPOSE if found else "x: ${MASTER_SECRET:?needed}\n")
    password = "changed since" if way.endswith("password") else "abc123"
    kit, backup, records = _lose(install, left=ENVS[env], password=password)
    ready_to_start(install)
    held = state / "databases"
    if found:
        (state / "api_env").write_text(SETTINGS)
    answers = [] if found else [str(backup), kit]  # with the containers, there is no backup and nothing to type

    first = _run(install, "restore", answers, **cut(at))
    assert first.returncode == -9, "never got to this stage"
    assert (held / "bede").read_text() == records and {d.name for d in held.iterdir()} == {"bede"}
    secrets_are_private(install, kit)

    def after(install, undo):
        folder, state, _, _ = install
        held, record = state / "databases", folder / "snapshot-undo"
        never_opens_on_the_wrong_records(install, lambda text: text == records)
        status = _run(install, "status", []).stdout
        assert "records are" not in status and "No records were lost" not in status

        second = _run(install, "restore", [])  # with a backup, canceled when it asks for one
        assert second.returncode == 0, second.stdout + second.stderr
        assert not (folder / "snapshot-work").exists() and not (folder / "snapshot-lock").exists()
        assert (held / "bede").read_text() == records and not record.exists()
        if undo == "intact" and not found:
            finished = way == "password" and (folder / ".env").exists() and (folder / ".env").read_text() == SETTINGS
            assert (state / "role").read_text() == (ROLE if finished else scram(password))

        if not found or not (folder / ".env").exists():
            third = _run(install, "restore", [str(backup), kit, "y"])
            assert third.returncode == 0, third.stdout + third.stderr
            if "No records were lost" not in third.stdout:
                assert "Restoring REPLACES" in third.stdout and ORIGINAL in (held / "bede").read_text(), third.stdout
            else:
                assert NEWER in (held / "bede").read_text(), "said nothing was lost, and it was"
        lines = (folder / ".env").read_text().splitlines()
        assert set(SETTINGS.splitlines()) <= set(lines) and (folder / ".env").stat().st_mode & 0o077 == 0
        assert (state / "role").read_text() == ROLE
        assert not record.exists() and not (folder / ".env.new").exists()
        assert not [d.name for d in held.iterdir() if re.match(KEEPS, d.name)]
        assert (state / "running").read_text().split() == ["api", "caddy", "db", "ui"] or found
        code, said = start_normally(install, "Install")
        assert code == 0 and said == "ready", said
        assert _run(install, "backup", []).returncode == 0
        assert not (state / "open-on-the-wrong-records").exists()
        no_secret_in_the_log(folder, kit)
    return install, after


def test_every_stage_that_leaves_the_records_alone(tmp_path):
    checked = every_undo(tmp_path, list(_cases()), _check, _undos)
    assert {undo for undo, way, *_ in checked if way == "password"} == set(UNDO)
    assert {way for _, way, *_ in checked} == {"password", "fits", "found", "found, password"}


@pytest.mark.parametrize("address", ["192.168.1.20", ""])
def test_the_familys_other_devices_keep_their_address_on_a_mac(tmp_path, address):
    """There the containers are published on this computer only; the engine holds the address."""
    install = make_install(tmp_path / "case")
    folder, state, _, _ = install
    (folder / "compose.yaml").write_text(COMPOSE)
    (folder / "compose.lan.yaml").write_text("services:\n  caddy: {}\n")
    _lose(install)
    (state / "api_env").write_text(SETTINGS)
    (state / ".bede-engine").mkdir(exist_ok=True)
    (state / ".bede-engine" / "classroom").write_text(address + "\n")
    done = _run(install, "restore", [])
    assert done.returncode == 0, done.stdout + done.stderr
    lines = (folder / ".env").read_text().splitlines()
    assert [line for line in lines if line.startswith("BEDE_LAN_")] == (
        ["BEDE_LAN_ENABLED=true", f"BEDE_LAN_BIND_IP={address}"] if address else [])
