"""Going back to the records that an earlier restore kept on this computer, cut off
at any stage. See test_restore_cut_off_matrix.py, whose checks these use.
"""
import re

import pytest

from test_lost_settings_recovery import OTHERS, SETTINGS, _lose
from test_restore_cut_off_matrix import (
    KEEPS, UNDO, cut, never_opens_on_the_wrong_records, no_secret_in_the_log, ready_to_start, run_all,
    secrets_are_private, start_normally,
)
from test_restore_cut_off_ways_back import ANOTHER, ORDINARY
from test_snapshot import ORIGINAL, _run, make_install, pytestmark  # noqa: F401

GO_BACK = ["settings_fit", "pg_dump -U sage -d bede_kept", *("RENAME TO bede_kept" if at == "RENAME TO bede_old" else at for at in ORDINARY[2:]), "DROP DATABASE IF EXISTS bede_kept"]


def _go_back(tmp_path, by, undo, at):
    """Records an earlier restore kept: found by their own settings, or by a backup's."""
    install = make_install(tmp_path / "case")
    folder, state, _, _ = install
    kit, backup, _ = _lose(install, fits=False, left=ANOTHER if by == "their own settings" else SETTINGS)
    ready_to_start(install)
    held = state / "databases"
    if by == "their own settings":
        assert _run(install, "restore", [str(backup), kit, "y", "y"], FAKE_FAIL=" seal ").returncode == 0
        answers, settings, wanted, current, theirs = ["y", "y", "y"], SETTINGS, OTHERS, ORIGINAL, ANOTHER
    else:
        # The kept ones have no settings file here, and the backup's opens them.
        (held / "bede").rename(held / "bede_kept_20260101000000")
        kept = held / "bede_kept_20260101000000"
        kept.write_text(kept.read_text().replace("SECRET another", "SECRET original"))
        (held / "bede").write_text(kept.read_text().splitlines(True)[0] + OTHERS)  # the same Kit
        (folder / ".env").write_text(ANOTHER)
        answers = [str(backup), kit, "y", "y", "y"]
        settings, wanted, current, theirs = ANOTHER, kept.read_text(), OTHERS, SETTINGS
    before = (held / "bede").read_text()
    assert _run(install, "restore", answers, **cut(at)).returncode == -9, "never got to this stage"
    secrets_are_private(install, kit)
    all_text = [d.read_text() for d in held.iterdir()]
    assert any(wanted in t for t in all_text), "the kept records are gone"
    assert any(current in t for t in all_text) or next(folder.glob("before-restore-*"), None)
    record = folder / "snapshot-undo"
    if undo != "intact":
        if not record.exists():
            return "same as intact"
        record.write_text("") if undo == "empty" else record.unlink()
    aside = [d for d in held.iterdir() if d.name.startswith("bede_before_")]
    never_opens_on_the_wrong_records(install, lambda text: text == before or not aside and wanted in text)

    second = _run(install, "restore", ["n", "n"])
    assert second.returncode == 0, second.stdout + second.stderr
    now = (held / "bede").read_text()
    if now == before:
        assert (folder / ".env").read_text() == settings
        assert any(wanted in d.read_text() for d in held.iterdir() if d.name.startswith("bede_kept_"))
        # Put back without a whole undo record, the swapped-in ones are kept as well, and asked about in turn.
        third = _run(install, "restore", answers)
        assert third.returncode == 0, third.stdout + third.stderr
        now = (held / "bede").read_text()
    assert wanted in now and (folder / ".env").read_text() == theirs
    assert not [d.name for d in held.iterdir() if re.match(KEEPS, d.name)]
    code, said = start_normally(install, "Install")
    assert code == 0 and said == "ready", said
    assert _run(install, "backup", []).returncode == 0
    assert not (state / "open-on-the-wrong-records").exists()
    no_secret_in_the_log(folder, kit)
    return "checked"


@pytest.mark.parametrize("by", ["their own settings", "a backup's settings"])
def test_going_back_to_kept_records_cut_off_at_any_stage(tmp_path, by):
    cuts = [at for at in GO_BACK if at != "restart caddy" or by != "their own settings"]  # a backup has the certificates
    assert run_all(tmp_path, [(by, undo, at) for undo in UNDO for at in cuts], _go_back)
