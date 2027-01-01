"""Faults an independent review found in scripts/snapshot/snapshot.sh: an answer
of "could not tell" that was read as "fine", a settings file Bede refuses, a
backup that would open nothing, and a restore cut off where the settings are
saved first (Linux).
"""
import os
import re
import subprocess
import time

import pytest

from test_lost_settings_recovery import NEWER, SETTINGS, _lose
from test_recovery_review import _text, real  # noqa: F401 (real is a fixture)
from test_restore_cut_off_matrix import ready_to_start, start_normally
from test_restore_cut_off_same_records import COMPOSE
from test_snapshot import (  # noqa: F401 (install is a fixture)
    ROOT, _database, _first_backup, _run, _set_kit, bede_snapshot, install, pretend_to_be, pytestmark, scram,
)

OTHER = SETTINGS.replace("original", "another")


def _always_fails(install, pattern):
    docker = install[3] / "docker"
    text = docker.read_text()
    first = 'if args == ["info"]:'
    assert first in text
    docker.write_text(text.replace(first, f"if re.search({pattern!r}, line):\n    sys.exit(1)\n{first}", 1))


# ── Starting never remakes the containers unless the settings surely fit ────

@pytest.mark.parametrize("why, said", [("cannot tell", "could not check whether"), ("does not fit", "does not belong")])
def test_install_leaves_the_containers_alone_unless_the_settings_surely_fit(install, why, said):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    (folder / "compose.yaml").write_text(COMPOSE)
    ready_to_start(install)
    (state / "api_env").write_text(SETTINGS)
    (state / "db_env").write_text(SETTINGS)
    (folder / ".env").write_text(OTHER)
    if why == "cannot tell":
        _always_fails(install, "settings_fit")
    code, shown = start_normally(install, "Install")
    assert code != 0 and said in shown, shown
    assert (state / "api_env").read_text() == SETTINGS


@pytest.mark.parametrize("name", ["MASTER_SECRET", "SECRET_KEY"])
def test_a_secret_cut_short_is_replaced_by_the_one_the_containers_hold(real, name):
    install, ours, _ = real
    folder, state, _, _ = install
    records = _database(state)
    (folder / ".env").write_text(_text({**ours, name: ours[name][:9]}))
    if name == "MASTER_SECRET":
        code, shown = start_normally(install, "Install")
        assert code != 0 and "missing or damaged" in shown, shown
    result = _run(install, "restore", [])
    assert "Bede is back" in result.stdout or result.returncode == 0, result.stdout + result.stderr
    assert ours[name] in (folder / ".env").read_text()
    assert _database(state) == records


# ── A backup is only called saved when it can open the records ──────────────

def test_no_backup_is_made_with_settings_that_do_not_open_the_records(install):
    folder, state, drive, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    kit = _set_kit(state)
    (folder / ".env").write_text(OTHER)
    result = _run(install, "backup", [kit, str(drive)])
    assert result.returncode != 0 and "no backup was made" in result.stdout, result.stdout
    assert not list(drive.iterdir())
    assert "last_failed=" in (folder / "snapshot-status").read_text()


def test_no_backup_is_called_good_when_the_settings_could_not_be_checked(install):
    _, state, drive, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    kit = _set_kit(state)
    _always_fails(install, "settings_fit")
    result = _run(install, "backup", [kit, str(drive)])
    assert result.returncode != 0 and "The backup did not work" in result.stdout
    assert not list(drive.iterdir())


# ── Nothing is removed before what it holds is saved ────────────────────────

def test_records_are_not_replaced_when_the_containers_settings_cannot_be_saved(install):
    folder, state, _, _ = install
    (folder / "compose.yaml").write_text(COMPOSE)
    kit, backup, records = _lose(install, fits=False)
    (state / "api_env").write_text(OTHER.replace("another", "a third"))
    _always_fails(install, "^inspect")
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode != 0
    assert _database(state) == records and " down " not in (state / "calls").read_text()


def test_the_old_records_stay_when_the_safety_copy_does_not_open(install):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    kit, backup = _first_backup(install)
    held = state / "databases" / "bede"
    held.write_text(held.read_text().splitlines(True)[0] + NEWER)
    newer = _database(state)
    _always_fails(install, "open /work/check.bedesnapshot")
    result = _run(install, "restore", [str(backup), kit, "y", "y"])
    assert "could not be read, so it cannot be saved" in result.stdout, result.stdout
    assert result.returncode == 0, result.stdout + result.stderr
    kept = list((state / "databases").glob("bede_kept_*"))
    assert len(kept) == 1 and "work done after the backup" in kept[0].read_text() and "work done after" in newer
    assert not list(folder.glob("before-restore-*"))


# ── The tablets' certificate ────────────────────────────────────────────────

def test_a_certificate_that_was_not_put_back_is_said(install):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Darwin")
    kit, backup = _first_backup(install)
    (state / "caddy/pki/root.crt").write_text("a new computer's authority")
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT=r"cp \S*caddy/\. caddy:/data$")
    assert (state / "caddy/pki/root.crt").read_text() == "a new computer's authority"
    assert "trust Bede again on each tablet" in _run(install, "status", []).stdout
    assert "trust Bede again on each tablet" in _run(install, "restore", []).stdout
    assert "trust Bede again on each tablet" not in _run(install, "status", []).stdout


# ── A leftover lock ─────────────────────────────────────────────────────────

def test_only_one_of_many_runs_takes_over_a_leftover_lock(install):
    folder, state, drive, bin_dir = install
    lock = folder / "snapshot-lock"
    lock.mkdir()
    (lock / "pid").write_text("999999\n")
    env = {"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8",
           "BEDE_NO_DIALOGS": "1", "FAKE_STATE": str(state), "FAKE_API": str(ROOT / "homeschool-api")}
    pretend_to_be(bin_dir, "Darwin")
    _set_kit(state)
    runs = [subprocess.Popen(["/bin/bash", str(ROOT / "scripts/snapshot/snapshot.sh"), "backup", str(folder)], env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(6)]
    # Those that hold the lock wait here for the Kit; the others say so and stop.
    # A slow computer is given a minute, so a slow run is never taken for a second holder.
    deadline = time.monotonic() + 60
    while sum(run.poll() is None for run in runs) > 1 and time.monotonic() < deadline:
        time.sleep(0.2)
    waiting = [run for run in runs if run.poll() is None]
    for run in waiting:
        run.communicate("\n\n", timeout=60)
    assert len(waiting) <= 1
    assert not lock.exists() and not list(folder.glob("snapshot-lock.*"))


def test_no_run_can_take_a_lock_another_has_just_made(tmp_path):
    """snapshot.sh's own lock code, with slow file commands and staggered starts. The
    code before this one let two runs in at once in about one round in five."""
    text = (ROOT / "scripts/snapshot/snapshot.sh").read_text()
    running = text[text.index("running() {"):]
    lock = text[text.index("# One at a time: two runs"):text.index("was_running=yes\n")]
    slow = tmp_path / "slow"
    slow.mkdir()
    for name in ("mv", "rm", "mkdir"):
        (slow / name).write_text(f'#!/bin/bash\n/bin/sleep 0.0$((RANDOM%9))\n/bin/{name} "$@"; r=$?\n/bin/sleep 0.0$((RANDOM%9))\nexit $r\n')
        (slow / name).chmod(0o755)
    script = tmp_path / "snapshot.sh"
    script.write_text('lock="$PWD/snapshot-lock" t_busy=busy t_space=space; info() { :; }\n'
                      + running[:running.index("\n}\n") + 3] + lock
                      + '/bin/mkdir inside 2>/dev/null && echo in >> ran || echo "two at once" >> ran\n'
                      '/bin/sleep 0.05; /bin/rmdir inside; rm -rf "$lock"\n')
    env = {"PATH": f"{slow}{os.pathsep}/usr/bin:/bin"}
    for turn in range(20):
        folder = tmp_path / str(turn)
        (folder / "snapshot-lock").mkdir(parents=True)
        (folder / "snapshot-lock/pid").write_text("999999\n")
        subprocess.run(["/bin/bash", "-c", f"for k in 1 2 3 4 5 6 7 8; do (/bin/sleep 0.$((RANDOM%4))$((RANDOM%9)); exec bash '{script}') & done; wait"],
                       cwd=folder, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=True)
        ran = (folder / "ran").read_text()
        assert "in\n" in ran and "two at once" not in ran
        assert not list(folder.glob("snapshot-lock*"))


# ── Linux: the settings are saved before the databases are swapped ──────────

@pytest.mark.parametrize("cut", [" down ", "RENAME TO bede_before", "RENAME TO bede$", r"psql.* -f /var/lib/postgresql/data/bede-role.sql"])
def test_a_cut_off_restore_on_linux_is_put_right_by_the_next_one(install, cut):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Linux")
    kit, backup = _first_backup(install)
    settings = OTHER.replace("abc123", "newpw")
    (folder / ".env").write_text(settings)
    (state / "role").write_text(scram("newpw"))
    held = state / "databases" / "bede"
    held.write_text(held.read_text().replace("SECRET original", "SECRET another") + "-- new work\n")
    records = _database(state)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT=cut)
    (state / "calls").write_text("")

    result = _run(install, "restore", [])  # and then nothing is chosen
    assert "could not read this computer's Recovery Kit" not in result.stdout, result.stdout
    assert (folder / ".env").read_text() == settings
    assert (state / "role").read_text() == scram("newpw")
    assert _database(state) == records
    if cut != " down ":
        assert "put your records back" in result.stdout
    again = _run(install, "restore", [str(backup), kit, "y"])
    assert again.returncode == 0, again.stdout + again.stderr
    assert re.search("SECRET original", (state / "databases" / "bede").read_text())
    assert not (folder / "snapshot-interrupted").exists()


def test_linux_never_drops_records_while_it_puts_things_right(install):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Linux")
    kit, backup = _first_backup(install)
    (folder / ".env").write_text(OTHER.replace("abc123", "newpw"))
    (state / "role").write_text(scram("newpw"))
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT=r"psql.* -f /var/lib/postgresql/data/bede-role.sql")
    before = sorted(d.read_text() for d in (state / "databases").iterdir())
    _run(install, "restore", [])
    assert sorted(d.read_text() for d in (state / "databases").iterdir()) == before


@pytest.mark.parametrize("system", ["Darwin", "Linux"])
def test_a_restore_clears_old_sign_ins_before_bede_is_opened(install, system):
    _, state, _, bin_dir = install
    pretend_to_be(bin_dir, system)
    kit, backup = _first_backup(install)
    (state / "calls").write_text("")
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    calls = (state / "calls").read_text()
    swapped = calls.index("RENAME TO bede\n")
    cleared = calls.index("scripts.signin_gate after-restore")
    assert swapped < cleared < calls.index("exec -T api python", swapped)


SIGNED_IN = "COPY public.open_sessions (sid) FROM stdin;\nabc\n\\.\n"


@pytest.mark.parametrize("system", ["Darwin", "Linux"])
def test_a_sign_in_that_a_restore_ends_is_not_a_missing_record(install, system):
    _, state, _, bin_dir = install
    pretend_to_be(bin_dir, system)
    held = state / "databases" / "bede"
    held.write_text(held.read_text().replace("--\n-- PostgreSQL", SIGNED_IN + "--\n-- PostgreSQL", 1))
    kit, backup = _first_backup(install)
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0 and "Counted again" in result.stdout, result.stdout
    assert "numbers differ" not in result.stdout and "abc\n" not in held.read_text()


# ── Linux: the notes say how far a restore got, not whether the Kit can be read ──

NEW_WORK = "-- newer work\n"
BEFORE_OPENING = [" down ", "RENAME TO bede_before", "RENAME TO bede$", r"psql.* -f /var/lib/postgresql/data/bede-role.sql",
                  "signin_gate after-restore"]


def _on_linux(install, same_computer):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Linux")
    kit, backup = _first_backup(install)
    held = state / "databases" / "bede"
    if not same_computer:
        (folder / ".env").write_text(OTHER.replace("abc123", "newpw"))
        (state / "role").write_text(scram("newpw"))
        held.write_text(held.read_text().replace("SECRET original", "SECRET another"))
    held.write_text(held.read_text() + NEW_WORK)
    return kit, backup


@pytest.mark.parametrize("same_computer", [True, False])
@pytest.mark.parametrize("cut", BEFORE_OPENING)
def test_cut_off_before_bede_was_opened_the_newer_work_comes_back(install, cut, same_computer):
    folder, state, _, _ = install
    kit, backup = _on_linux(install, same_computer)
    settings, role, records = (folder / ".env").read_text(), (state / "role").read_text(), _database(state)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT=cut)
    result = _run(install, "restore", [])
    assert "put your records back" in result.stdout, result.stdout
    assert _database(state) == records and (folder / ".env").read_text() == settings
    assert (state / "role").read_text() == role
    assert not (folder / "snapshot-interrupted").exists() and not list(folder.glob(".env.before-*"))


@pytest.mark.parametrize("cut", BEFORE_OPENING)
def test_back_up_pressed_after_a_cut_off_restore_changes_nothing(install, cut):
    """The settings file from before is the only thing that opens the older
    records until the restore is put right, so Back up must leave it alone."""
    folder, state, _, _ = install
    kit, backup = _on_linux(install, False)
    settings, records = (folder / ".env").read_text(), _database(state)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT=cut)

    def kept():
        databases = {p.name: p.read_text() for p in (state / "databases").iterdir()}
        files = {p.name: p.read_text() for p in folder.glob(".env*")}
        return databases, files, sorted(p.name for p in backup.parent.glob("*.bedesnapshot"))

    before = kept()
    assert [text for name, text in before[1].items() if name.startswith(".env.before-")] == [settings]
    for _ in range(2):
        pressed = _run(install, "backup", [])
        assert pressed.returncode == 1 and "did not finish" in pressed.stdout, pressed.stdout
        assert kept() == before
    assert "put your records back" in _run(install, "restore", []).stdout
    assert _database(state) == records and (folder / ".env").read_text() == settings


def test_an_older_code_does_not_lock_a_cut_off_restore(install, tmp_path):
    from test_snapshot import _legacy_backup
    _, state, _, bin_dir = install
    pretend_to_be(bin_dir, "Linux")
    code, old = _legacy_backup(install, tmp_path)
    _first_backup(install)
    held = state / "databases" / "bede"
    held.write_text(held.read_text() + NEW_WORK)
    records = _database(state)
    _run(install, "restore", [str(old), code, "y"], FAKE_CUT="kit_state import")
    assert "put your records back" in _run(install, "restore", []).stdout
    assert _database(state) == records
    again = _run(install, "restore", [str(old), code, "y"])
    assert again.returncode == 0, again.stdout + again.stderr


@pytest.mark.parametrize("fails", ["", "kit_state set_up"])
def test_work_done_after_bede_was_opened_is_never_set_aside(install, fails):
    folder, state, _, _ = install
    kit, backup = _on_linux(install, False)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT="exec -T api python")
    held = state / "databases" / "bede"
    held.write_text(held.read_text() + "-- three weeks of lessons\n")
    result = _run(install, "restore", [], **({"FAKE_FAIL": fails} if fails else {}))
    assert "three weeks" in _database(state)
    assert "has now finished it" in result.stdout and "before-restore-" in result.stdout, result.stdout
    assert not (folder / "snapshot-interrupted").exists()


def test_a_restore_that_never_opened_names_the_first_copy_when_another_one_works(install):
    folder, state, _, _ = install
    kit, backup = _on_linux(install, True)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT="exec -T api python")
    [first] = folder.glob("before-restore-*")
    os.utime(first, (1, 1))
    result = _run(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="exec -T api python")
    assert first.exists() and str(first) in result.stdout, result.stdout


def test_a_failure_while_putting_back_is_not_taken_for_a_finished_restore(install):
    folder, state, _, _ = install
    kit, backup = _on_linux(install, False)
    settings, records = (folder / ".env").read_text(), _database(state)
    # Bede was opened and never answered; the power goes while the old records return.
    _always_fails(install, "exec -T api python")
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT=r"RENAME TO bede_incoming_\d+$")
    assert not (folder / "snapshot-opened").exists()
    result = _run(install, "restore", [])
    assert "put your records back" in result.stdout, result.stdout
    assert _database(state) == records and (folder / ".env").read_text() == settings


def _numbered_by_order(bin_dir):
    (bin_dir / "date").write_text("""#!/bin/bash
# Two restores in one second would share a number; a family's never do.
if [[ "$*" == +%Y%m%d%H%M%S ]]; then n=$(($(cat "$FAKE_STATE/n" 2>/dev/null || echo 0) + 1)); echo $n > "$FAKE_STATE/n"; printf '20260101%06d\\n' $n
else exec /bin/date "$@"; fi
""")
    (bin_dir / "date").chmod(0o755)


@pytest.mark.parametrize("cut", ["", r"RENAME TO bede$"])
def test_a_second_restore_that_fails_keeps_the_note_that_the_first_was_opened(install, cut):
    folder, state, _, bin_dir = install
    _numbered_by_order(bin_dir)
    kit, backup = _on_linux(install, False)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT="exec -T api python")
    held = state / "databases" / "bede"
    held.write_text(held.read_text() + "-- three weeks of lessons\n")
    settings, opened = (folder / ".env").read_text(), (folder / "snapshot-opened").read_text()
    # Bede is slow to answer, so the first is not finished; the next one fails
    # too, and what was here is put back and answers.
    first = 'if args == ["info"]:'
    docker = (bin_dir / "docker").read_text()
    (bin_dir / "docker").write_text(docker.replace(first, """if "exec -T api python" in line:
    asked = int((state / "asked").read_text()) + 1 if (state / "asked").exists() else 1
    (state / "asked").write_text(str(asked))
    if asked <= 2:
        sys.exit(1)
""" + first, 1))
    _run(install, "restore", [str(backup), kit, "y"], **({"FAKE_CUT": cut} if cut else {}))
    if not cut:
        assert (folder / "snapshot-opened").read_text() == opened and (folder / "snapshot-interrupted").exists()
        assert "three weeks" in _database(state) and (folder / ".env").read_text() == settings
    result = _run(install, "restore", [])
    assert "three weeks" in _database(state), result.stdout
    assert ("has now finished it" if not cut else "put your records back") in result.stdout, result.stdout
    assert not (folder / "snapshot-interrupted").exists()


@pytest.mark.parametrize("has_copy", [True, False])
def test_finishing_a_second_restore_drops_only_what_its_own_copy_holds(install, has_copy):
    """The note of the first restore names the first one's copy, which has none of the work done since."""
    folder, state, _, bin_dir = install
    _numbered_by_order(bin_dir)
    kit, backup = _on_linux(install, False)
    _run(install, "restore", [str(backup), kit, "y"], FAKE_CUT="exec -T api python")
    [first_copy] = folder.glob("before-restore-*")
    held = state / "databases" / "bede"
    held.write_text(held.read_text() + "-- three weeks of lessons\n")
    records = _database(state)
    # Finishing the first fails once. Another is chosen, opens Bede, and is cut off too.
    docker, first = bin_dir / "docker", 'if args == ["info"]:'
    good = docker.read_text()
    docker.write_text(good.replace(first, """if "exec -T api python" in line:
    asked = (state / "asked").exists()
    (state / "asked").write_text("")
    if asked:
        os.killpg(0, 9)
    sys.exit(1)
""" + first, 1))
    cut = _run(install, "restore", [str(backup), kit, "y", "y"], **({} if has_copy else {"FAKE_FAIL": " seal "}))
    assert cut.returncode == -9 and "three weeks" not in _database(state), cut.stdout
    docker.write_text(good)
    done = _run(install, "restore", [])
    assert "has now finished it" in done.stdout, done.stdout
    kept = [d.read_text() for d in (state / "databases").iterdir()]
    copies = [c for c in folder.glob("before-restore-*") if c != first_copy]
    assert str(first_copy) in done.stdout
    if has_copy:
        [own] = copies
        assert str(own) in done.stdout and records not in kept
        assert _run(install, "restore", [str(own), kit, "y"]).returncode == 0
        assert "three weeks" in _database(state)
    else:
        assert not copies and records in kept, "the only copy of the newer work is gone"
        assert [s for s in folder.glob(".env.before-*") if s.stat().st_size], "nothing here opens it"


def test_cut_off_while_tidying_after_a_failure_an_older_restore_is_not_undone(install):
    folder, state, _, bin_dir = install
    kit, backup = _on_linux(install, False)
    # An older restore that had no copy, so what it set aside is still here.
    (folder / ".env.before-20250101000000").write_text(SETTINGS)
    (state / "databases" / "bede_before_20250101000000").write_text("-- older records\n")
    settings, records = (folder / ".env").read_text(), _database(state)
    (bin_dir / "rm").write_text("""#!/bin/bash
# The power goes just before the second of the two notes is removed.
if [[ -e "$FAKE_STATE/put-back" && "$*" =~ snapshot-interrupted|\\.env\\.before-[0-9]{14}$ ]]; then
  [[ ! -e "$FAKE_STATE/one-gone" ]] || kill -9 0
  touch "$FAKE_STATE/one-gone"
fi
exec /bin/rm "$@"
""")
    (bin_dir / "rm").chmod(0o755)
    docker, first = bin_dir / "docker", 'if args == ["info"]:'
    docker.write_text(docker.read_text().replace(first, """if "DROP DATABASE IF EXISTS bede_incoming" in line:
    (state / "put-back").write_text("")
""" + first, 1))
    cut = _run(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="kit_state import")
    assert cut.returncode == -9 and (state / "one-gone").exists(), cut.stdout + cut.stderr
    (bin_dir / "rm").unlink()
    _run(install, "restore", [])
    assert _database(state) == records and (folder / ".env").read_text() == settings


def test_linux_does_not_open_bede_on_a_restore_that_was_cut_off():
    source = (ROOT / "packaging/linux/bede-installer").read_text()
    guard = source.index('fail "$t_unfinished"')
    assert source.index('exec bash "$source_dir/snapshot.sh"') < guard < source.index("up -d --no-build")
    assert guard < source.index("  help_link\n  exit 0")
