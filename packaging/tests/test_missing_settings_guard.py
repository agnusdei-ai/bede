"""start.sh never opens the setup wizard over records it cannot open.

The settings file (.env) holds the secret that opens the children's records.
With it gone and the database volume still here, a new setup would make new
secrets. The real script runs with a stand-in docker; no engine is touched.
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "packaging" / "bundle"

DOCKER = """#!/bin/bash
echo "$*" >> "$S/calls"
case "$*" in
  "info --format"*) echo arm64;;
  "volume ls"*) [[ ! -f "$S/no-answer" ]] || exit 1; cat "$S/volumes";;
  run*) touch "$S/wizard"; exit 130;;
  compose*" up -d"*) exit 1;;  # far enough: nothing after it is tested here
esac
exit 0
"""


def _start(tmp_path, volumes="", env_file=None, no_answer=False, context="homeschool", campus="", lock=None,
           compose="services: {}", system="Darwin", undo=None, check=None):
    folder, state, bin_dir = tmp_path / "bede-operator", tmp_path / "state", tmp_path / "bin"
    for made in (folder, state, bin_dir):
        made.mkdir()
    shutil.copy(BUNDLE / "start.sh", folder)
    for name, text in {"ARCH": "arm64", "WIZARD_IMAGE": "wizard", "IMAGE_DIGESTS": "", "images.tar": "x",
                       "compose.yaml": compose, "Caddyfile": ""}.items():
        (folder / name).write_text(text)
    if env_file is not None:
        (folder / ".env").write_text(env_file)
    if check is not None:
        (folder / "snapshot.sh").write_text(f'echo "$*" >> "$S/calls"\n{check}\n')
    if undo is not None:
        (folder / "snapshot-undo").write_text(undo)
    if lock:
        (folder / "snapshot-lock").mkdir()
        (folder / "snapshot-lock" / "pid").write_text(f"{lock}\n")
    (state / "volumes").write_text(volumes)
    if no_answer:
        (state / "no-answer").touch()
    for name, body in {"docker": DOCKER, "curl": "#!/bin/bash\nexit 0\n", "open": "#!/bin/bash\nexit 0\n",
                       "xdg-open": "#!/bin/bash\nexit 0\n",
                       "uname": f'#!/bin/bash\n[[ "$*" != -s ]] || {{ echo {system}; exit 0; }}\nexec /usr/bin/uname "$@"\n'}.items():
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    result = subprocess.run(["/bin/bash", "./start.sh"], cwd=folder, capture_output=True, text=True, timeout=60,
                            env={"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(tmp_path), "S": str(state),
                                 "BEDE_INSTALL_CONTEXT": context, "BEDE_CAMPUS_ID": campus})
    return result, (state / "wizard").exists(), (state / "calls").read_text()


@pytest.mark.parametrize("env_file", [None, ""])
@pytest.mark.parametrize("context, campus, volume", [
    ("homeschool", "", "bede_homeschool_local_pgdata"),
    ("campus", "north-1", "bede_campus_north_1_pgdata"),
])
def test_records_without_their_settings_never_open_the_wizard(tmp_path, env_file, context, campus, volume):
    result, wizard, calls = _start(tmp_path, f"other\n{volume}\n", env_file, context=context, campus=campus)
    assert not wizard and result.returncode == 3
    said = next(l for l in result.stdout.splitlines() if "|failed|" in l)
    assert "settings file is missing" in said and "records were not changed" in said
    assert "bede@agnusdei.ai" in said and "Do not delete" in said
    assert not re.search(r"^(load|pull|run|compose .*up)", calls, re.M)


@pytest.mark.parametrize("context, campus, system, restore", [
    ("homeschool", "", "Darwin", True), ("homeschool", "", "Linux", False), ("campus", "north-1", "Darwin", False)])
def test_restore_is_only_named_where_it_can_put_this_right(tmp_path, context, campus, system, restore):
    volume = "bede_campus_north_1_pgdata" if campus else "bede_homeschool_local_pgdata"
    result, _, _ = _start(tmp_path, volume + "\n", context=context, campus=campus, system=system)
    said = next(l for l in result.stdout.splitlines() if "|failed|" in l)
    assert ("Choose Restore from a backup" in said) is restore


REQUIRED = "x: [\"${MASTER_SECRET:?needed}\", \"${DATABASE_URL:?needed}\"]\n"


@pytest.mark.parametrize("env_file, stops", [
    ("MASTER_SECRET=a\nDATABASE_URL=b\n", False), ("MASTER_SECRET=a\nDATABA", True),
    ("MASTER_SECRET=\nDATABASE_URL=b\n", True), ("\0" * 40, True)])
def test_a_settings_file_cut_short_stops_the_same_way(tmp_path, env_file, stops):
    result, wizard, calls = _start(tmp_path, "bede_homeschool_local_pgdata\n", env_file, compose=REQUIRED)
    assert not wizard and (result.returncode == 3) is stops and ("up -d" in calls) is not stops
    assert ("settings file is damaged" in result.stdout) is stops


@pytest.mark.parametrize("context, campus, system", [("campus", "north-1", "Darwin"), ("homeschool", "", "Linux")])
def test_only_a_familys_mac_checks_for_a_cut_short_file_or_an_unfinished_restore(tmp_path, context, campus, system):
    result, _, calls = _start(tmp_path, env_file="MASTER_SECRET=a\n", compose=REQUIRED, undo="", context=context,
                              campus=campus, system=system)
    assert result.returncode != 3 and "up -d" in calls


@pytest.mark.parametrize("undo", ["", "id=1\nstage=started\nend\n"])
def test_an_unfinished_restore_is_settled_before_bede_starts(tmp_path, undo):
    result, wizard, calls = _start(tmp_path, "bede_homeschool_local_pgdata\n", "A=1\n", undo=undo)
    assert not wizard and result.returncode and "A restore did not finish" in result.stdout
    assert "Choose Restore from a backup" in result.stdout and "up -d" not in calls


# The check itself is tested with the real script in homeschool-api/tests/test_records_check.py.
@pytest.mark.parametrize("check, said", [
    ("echo 'A restore did not finish. Choose Restore.'; exit 1", "A restore did not finish. Choose Restore."),
    ("exit 1", "could not check its records, so it did not start"), ("kill -9 $$", "could not check its records")])
def test_the_records_are_asked_before_bede_starts_and_a_refusal_is_always_said(tmp_path, check, said):
    result, _, calls = _start(tmp_path, env_file="A=1\n", check=check)
    shown = next(l for l in result.stdout.splitlines() if "|failed|" in l)
    assert result.returncode and said in shown and "up -d" not in calls and "check " in calls


@pytest.mark.parametrize("context, campus, system, asked", [
    ("homeschool", "", "Darwin", True), ("homeschool", "", "Linux", False), ("campus", "north-1", "Darwin", False)])
def test_records_that_are_all_right_let_bede_start(tmp_path, context, campus, system, asked):
    _, _, calls = _start(tmp_path, env_file="A=1\n", check="exit 0", context=context, campus=campus, system=system)
    assert "up -d" in calls and ("check " in calls) is asked


@pytest.mark.parametrize("env_file", ["A=1", "A=1\nBACKUPS_RECORDED=true\n"])
def test_bede_is_told_once_that_backups_are_recorded_here(tmp_path, env_file):
    _start(tmp_path, env_file=env_file)
    lines = (tmp_path / "bede-operator" / ".env").read_text().split("\n")
    assert lines.count("BACKUPS_RECORDED=true") == 1 and "A=1" in lines


@pytest.mark.parametrize("volumes", ["", "bede_homeschool_local_caddy_data_old\nbede_campus_x_pgdata\nmy_bede_homeschool_local_pgdata\n"])
@pytest.mark.parametrize("env_file", [None, ""])
def test_a_first_install_or_one_abandoned_in_the_wizard_opens_the_wizard(tmp_path, volumes, env_file):
    # The volume is made by the first `compose up`, which only follows a saved
    # .env, so a setup abandoned in the wizard leaves none.
    result, wizard, _ = _start(tmp_path, volumes, env_file)
    assert wizard and result.returncode == 130


def test_a_docker_that_cannot_answer_is_not_guessed_about(tmp_path):
    result, wizard, _ = _start(tmp_path, no_answer=True)
    assert not wizard and result.returncode == 1
    assert "|failed|Docker could not say" in result.stdout


def test_an_install_with_its_settings_is_not_asked(tmp_path):
    _, wizard, calls = _start(tmp_path, "bede_homeschool_local_pgdata\n", "A=1\n")
    assert not wizard and "volume ls" not in calls and "up -d" in calls


def test_setup_waits_for_a_running_backup_or_restore(tmp_path):
    script = tmp_path / ("a long folder name " * 6) / "snapshot.sh"
    script.parent.mkdir()
    script.write_text("read -r _\n")
    backup = subprocess.Popen(["bash", str(script)], stdin=subprocess.PIPE)
    try:
        result, wizard, calls = _start(tmp_path, env_file="A=1\n", lock=backup.pid)
    finally:
        backup.communicate(b"\n")
    assert result.returncode == 1 and "backup or restore is running" in result.stdout
    assert "up -d" not in calls and not wizard


def test_a_lock_left_by_a_run_that_ended_does_not_block(tmp_path):
    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()
    _, _, calls = _start(tmp_path, env_file="A=1\n", lock=ended.pid)
    assert "up -d" in calls


def test_a_leftover_lock_whose_number_another_program_has_now_does_not_block(tmp_path):
    _, _, calls = _start(tmp_path, env_file="A=1\n", lock=os.getpid())
    assert "up -d" in calls


def test_the_guard_names_the_volume_compose_makes():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert re.search(r"^  pgdata: +#", compose, re.M) and not re.search(r"^name:", compose, re.M)


# The apps, read as text: neither Swift nor PowerShell runs here.
def test_the_windows_starter_has_the_same_guard_before_the_wizard():
    ps1 = (BUNDLE / "Install-Bede.ps1").read_text()
    assert ps1.index("volume ls -q") < ps1.index("Opening the Bede browser wizard")
    assert "$env:COMPOSE_PROJECT_NAME + '_pgdata'" in ps1


def test_the_mac_app_refuses_another_version_in_plain_words():
    swift = (ROOT / "packaging/macos/BedeInstallerApp.swift").read_text()
    begin = swift.split("func begin() {", 1)[1].split("let task = Process()", 1)[0]
    refusal = begin.split("if otherVersion && (setUp || settingsLost) {", 1)[1].split("return", 1)[0]
    for words in ("different version", "cannot update", "Nothing was changed", "records are safe",
                  "If your Bede is running", "\\(Self.address)", "the installer you set it up with", "Do not delete the Bede folder"):
        assert words in refusal
    assert "pilot build" not in swift
    assert "guard !snapshotting else" in begin.split("stopped = false", 1)[0]
    button = swift.split('Button("Install Bede")', 1)[1].split("}\n    }", 1)[0]
    assert "installer.snapshotting" in button


def test_the_mac_app_replaces_a_setup_that_was_never_finished_and_keeps_its_files():
    swift = (ROOT / "packaging/macos/BedeInstallerApp.swift").read_text()
    begin = swift.split("func begin() {", 1)[1].split("let task = Process()", 1)[0]
    replace = begin.split("if otherVersion || !installed {", 1)[1]
    assert replace.index("copyItem(at: sealed, to: staging)") < replace.index("moveItem(at: payload, to: aside)") \
        < replace.index("moveItem(at: staging, to: payload)")
    assert "removeItem(at: payload)" not in begin


def test_the_mac_app_offers_backup_and_sign_in_only_once_bede_is_set_up():
    swift = (ROOT / "packaging/macos/BedeInstallerApp.swift").read_text()
    for start in ("func refreshBackupStatus() {", "func snapshot(_ action: String) {", "func helpSignIn("):
        assert "setUp && validContext" in swift.split(start, 1)[1].split("else {", 1)[0]
    # Restore is also how a lost settings file comes back, so it does not need one.
    restore = swift.split('Button("Restore from a backup…")', 1)[0].rsplit("if installer.", 1)[1]
    assert restore.startswith("canRestore")
    assert "setUp || (context == .homeschool && installed)" in swift
    assert "if installer.setUp" in swift.split("var toolButtons", 1)[1].split('Button("Back up Bede")', 1)[0]
    assert "if installer.setUp" in swift.split("var mainButtons", 1)[1].split('Button("Help me sign in")', 1)[0]
