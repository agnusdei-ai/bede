"""A restore cut off at any stage where Bede's settings are good to begin with:
an ordinary restore, and one the parent accepted without a safety copy.
See test_restore_cut_off_matrix.py, whose checks these use.
"""
import re

import pytest

from test_lost_settings_recovery import OTHERS, SETTINGS, _lose
from test_restore_cut_off_matrix import (
    KEEPS, SWAP, UNDO, cut, never_opens_on_the_wrong_records, no_secret_in_the_log, ready_to_start, every_undo,
    secrets_are_private, start_normally,
)
from test_snapshot import ORIGINAL, _run, make_install, pytestmark  # noqa: F401

ANOTHER = SETTINGS.replace("original", "another")
LAST = [r"up -d --no-build --pull never$", "restart caddy"]
ORDINARY = ["pg_dump", " seal ", "rolpassword", 1, 2, "CREATE DATABASE", *SWAP, 3, 4, 5, 6, "RENAME TO bede_old", 7, 8,
            "DROP DATABASE IF EXISTS bede_old", *LAST]
NO_COPY = ["rolpassword", 1, 2, "CREATE DATABASE", *SWAP, 3, 4, 5, 6, 7, "RENAME TO bede_kept", 8, *LAST]


def _ordinary(tmp_path, at, again):
    """A restore with good settings, of a backup from another computer."""
    install = make_install(tmp_path / "case")
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False, left=ANOTHER)
    ready_to_start(install)
    held = state / "databases"
    no_copy = again == "without a safety copy"
    extra = {"FAKE_FAIL": " seal ", "FAKE_ALWAYS": "1"} if no_copy else {}
    assert _run(install, "restore", [str(backup), kit, "y", "y"], **extra, **cut(at)).returncode == -9, "never got to this stage"
    secrets_are_private(install, kit)
    safety = next(folder.glob("before-restore-*.bedesnapshot"), None)
    assert safety or records in [d.read_text() for d in held.iterdir()], "the family's own records are gone"
    settings = [p.read_text() for p in (folder / ".env", *folder.glob(".env.kept-*")) if p.exists()]
    assert safety or ANOTHER in settings, "the settings that open them are gone"

    def after(install, undo):
        folder, state, _, _ = install
        held = state / "databases"
        aside = [d for d in held.iterdir() if d.name.startswith("bede_before_")]
        never_opens_on_the_wrong_records(install, lambda text: text == records or not aside and ORIGINAL in text)

        second = _run(install, "restore", [])
        assert second.returncode == 0, second.stdout + second.stderr
        names = {d.name for d in held.iterdir()}
        assert not [n for n in names if re.match(KEEPS, n)], names
        now, settings = (held / "bede").read_text(), (folder / ".env").read_text()
        # The records in use and the settings always belong together.
        assert (now == records and settings == ANOTHER) or (ORIGINAL in now and settings == SETTINGS), second.stdout
        assert (state / "running").read_text().split() == ["api", "caddy", "db", "ui"], second.stdout

        if again == "the copy kept before" and safety:
            kept = [n for n in names if n.startswith("bede_kept_")]
            third = _run(install, "restore", [str(safety), kit, *(["n"] * bool(kept) if settings == SETTINGS else []), "y"])
            assert third.returncode == 0 and OTHERS in (held / "bede").read_text(), third.stdout + third.stderr
            assert (folder / ".env").read_text() == ANOTHER
        elif no_copy and settings == SETTINGS:
            third = _run(install, "restore", ["y", "y"])  # no backup needed: go back to what was kept here
            assert third.returncode == 0 and "the records that were here before" in third.stdout, third.stdout + third.stderr
            assert (held / "bede").read_text().endswith(OTHERS) and (folder / ".env").read_text() == ANOTHER
        code, said = start_normally(install, "Install")
        assert code == 0 and said == "ready", said
        assert _run(install, "backup", []).returncode == 0
        assert not (state / "open-on-the-wrong-records").exists()
        no_secret_in_the_log(folder, kit)
    return install, after


@pytest.mark.parametrize("again", ["the same backup", "the copy kept before", "without a safety copy"])
def test_an_ordinary_restore_cut_off_at_any_stage_has_a_way_forward(tmp_path, again):
    cuts = NO_COPY if again == "without a safety copy" else ORDINARY
    assert {undo for undo, *_ in every_undo(tmp_path, [(at, again) for at in cuts], _ordinary)} == set(UNDO)
