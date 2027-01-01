"""A restore cut off on Windows, then tried again (packaging/windows/BedeControl.ps1).

The functions are the window's own, run by PowerShell 7 with the stand-in docker
of test_snapshot.py, which keeps the databases as files. The Windows dialogs are
stand-ins that take their answers from a file. So this does not prove Windows
PowerShell 5.1, Windows' own file replacement, or that Postgres accepts the
commands; build-windows-installer.yml runs the window's self-test there.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_restore_cut_off_matrix import run_all
from test_snapshot import ROOT, _database, _first_backup, make_install, scram

# BEDE_WINDOWS_SCRIPTS=<folder> tests another copy of the window, as in test_windows_first_install.py.
CONTROL = Path(os.environ.get("BEDE_WINDOWS_SCRIPTS") or ROOT / "packaging/windows", "BedeControl.ps1")
ENGINE = ROOT / "packaging/windows/BedeEngine.ps1"
NEW_WORK = "-- newer work\n"
DIALOGS = """
using System; using System.IO; using System.Linq;
namespace System.Windows.Forms {
  public enum DialogResult { None, OK, Cancel, Yes = 6, No }
  public static class Application { public static void DoEvents() {} }
  public static class Answers {
    public static string Next() {
      string f = Environment.GetEnvironmentVariable("BEDE_ANSWERS");
      string[] all = File.Exists(f) ? File.ReadAllLines(f) : new string[0];
      if (all.Length == 0) return "";
      File.WriteAllLines(f, all.Skip(1)); return all[0];
    }
  }
  public static class MessageBox { public static DialogResult Show(string t, string c) { Console.WriteLine("SAID " + t); return DialogResult.OK; } }
  public class OpenFileDialog {
    public string Title, Filter, FileName = "";
    public DialogResult ShowDialog() { FileName = Answers.Next(); return FileName == "" ? DialogResult.Cancel : DialogResult.OK; }
  }
}
"""
# Bede's own engine: runs the stand-in docker in the folder Windows calls by
# another name.
WSL = r"""#!/bin/bash
[ "$1 $2 $3 $4 $5" = "-d bede-engine --exec /usr/local/sbin/bede-engine docker" ] || { echo "wrong engine: $*" >&2; exit 9; }
shift 5
args=()
for one in "$@"; do args+=("$(sed -E "s#/bede(/|:|,|\$)#$BEDE_SHARED\1#g" <<< "$one")"); done
cd "${args[0]}" && exec docker "${args[@]:1}"
"""
HARNESS = r"""
$status = [pscustomobject]@{ Text = '' }
$T = $BedeText.en
$LogDir = $env:BEDE_LOGS
$LogPath = Join-Path $LogDir 'bede-window.log'
$script:Failed = $false
function Set-Status([string]$Text) { [Console]::Out.WriteLine('STATUS ' + $Text) }
function Ask-YesNo([string]$Question) { return [System.Windows.Forms.Answers]::Next() -eq 'y' }
function Read-Answer([string]$Question) { return [System.Windows.Forms.Answers]::Next() }
function Start-Engine { return $true }
$BedeEngineShared = $env:BEDE_SHARED  # the one folder the engine sees, as /bede
function Start-Process([string]$FilePath) { [Console]::Out.WriteLine('OPENED ' + $FilePath) }
$install = Get-BedeInstall -Folder $Folder
switch ($What) {
    'restore' { Invoke-Snapshot -Install $install -Restore }
    'backup'  { Invoke-Snapshot -Install $install }
    'open'    { if (Start-Bede $install) { [Console]::Out.WriteLine('BEDE IS OPEN') } }
    'help'    { Open-SignInHelp -Install $install }
}
if ($script:Failed) { exit 1 }
"""


def _real():
    return CONTROL.read_text(encoding="utf-8-sig")


@pytest.fixture(scope="module")
def pwsh():
    found = shutil.which("pwsh")
    if not found:
        if os.environ.get("BEDE_REQUIRE_PWSH"):
            pytest.fail("pwsh is required here")
        pytest.skip("pwsh is not installed")
    return found


@pytest.fixture(scope="module")
def window(pwsh, tmp_path_factory):
    """The real functions in a script of their own, with nothing drawn on a screen."""
    folder = tmp_path_factory.mktemp("window")
    real = _real()
    logic, rest = real.split("#region bede-logic", 1)[1].split("#endregion bede-logic", 1)
    functions = re.findall(r"^function [^\n]*\}\n|^function .*?^\}\n", rest, re.M | re.S)
    assert len(functions) == len(re.findall(r"^function ", rest, re.M)) > 40
    text = "".join(functions).replace(r"'\.'", "'/.'").replace("AddMinutes(", "AddSeconds(").replace("Start-Sleep -Seconds 2", "Start-Sleep -Milliseconds 100")
    (folder / "forms.cs").write_text(DIALOGS)
    subprocess.run([pwsh, "-NoProfile", "-Command", f"Add-Type -Path '{folder}/forms.cs' -OutputAssembly '{folder}/forms.dll'"],
                   check=True, timeout=120, env={**os.environ, "POWERSHELL_TELEMETRY_OPTOUT": "1"})
    script = folder / "window.ps1"
    script.write_text("param([string]$What, [string]$Folder)\n$ErrorActionPreference = 'Stop'\n"
                      f"Add-Type -Path '{folder}/forms.dll'\n. '{ENGINE}'\n" + logic + text + HARNESS, encoding="utf-8-sig")
    shutil.copy(ROOT / "scripts/snapshot/bede_snapshot.py", folder)

    def press(install, what, answers=(), **extra):
        base, state, _, bin_dir = install
        (state / "failed-once").unlink(missing_ok=True)
        given = state / "answers"
        given.write_text("".join(a + "\n" for a in answers))
        (bin_dir / "curl.exe").write_text("#!/bin/bash\nexit 0\n")
        (bin_dir / "curl.exe").chmod(0o755)
        (bin_dir / "wsl.exe").write_text(WSL)
        (bin_dir / "wsl.exe").chmod(0o755)
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.path.dirname(pwsh)}{os.pathsep}/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8",
               "FAKE_STATE": str(state), "FAKE_API": str(ROOT / "homeschool-api"), "BEDE_ANSWERS": str(given),
               "BEDE_LOGS": str(state / "logs"), "BEDE_SHARED": str(base), "LOCALAPPDATA": str(state), "POWERSHELL_TELEMETRY_OPTOUT": "1", **extra}
        ran = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", str(script), "-What", what, "-Folder", str(base)],
                             env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180, start_new_session=True)
        log = state / "logs/bede-window.log"
        ran.log = log.read_text() if log.exists() else ""
        return ran
    return press


def _case(tmp_path):
    """A backup of other settings, and newer work on this computer since."""
    install = make_install(tmp_path)
    folder, state, _, _ = install
    kit, backup = _first_backup(install)
    # A Bede that is running gives a sign-in link, whatever records it is on.
    docker, first = install[3] / "docker", 'if args == ["info"]:'
    docker.write_text(docker.read_text().replace(first, """if "scripts.adult_enrol_link" in args and "api" in (state / "running").read_text().split():
    print("https://localhost/adult-enroll#ticket=sample")
    sys.exit(0)
""" + first, 1))
    held = state / "databases/bede"
    (folder / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=newpw\nMASTER_SECRET=another\n")
    (state / "role").write_text(scram("newpw"))
    held.write_text(held.read_text().replace("SECRET original", "SECRET another") + NEW_WORK)
    return install, kit, backup


def _in_use(install):
    folder, state, _, _ = install
    return _database(state), (folder / ".env").read_text(), (state / "role").read_text()


def _databases(install):
    return {d.name for d in (install[1] / "databases").iterdir()}


def _nothing_left(install):
    folder = install[0]
    left = [p.name for p in folder.iterdir() if re.match(r"snapshot-(interrupted|opened|work)|\.env\.(before|new|old)|.*\.new$", p.name)]
    assert not left, left


def test_a_restore_that_works_and_one_that_fails(window, tmp_path):
    for name in ("works", "fails"):
        (tmp_path / name).mkdir()
    install, kit, backup = _case(tmp_path / "works")
    before = _in_use(install)
    done = window(install, "restore", [str(backup), kit, "y"])
    assert done.returncode == 0 and "SAID Bede has been restored" in done.stdout, done.stdout + done.stderr + done.log
    assert NEW_WORK not in _database(install[1]) and "MASTER_SECRET=original" in (install[0] / ".env").read_text()
    _nothing_left(install)
    assert _databases(install) == {"bede"}
    # The copy that was kept brings the newer work back.
    [safety] = install[0].glob("before-restore-*")
    assert window(install, "restore", [str(safety), kit, "y"]).returncode == 0
    assert _in_use(install)[1:] == before[1:] and NEW_WORK in _database(install[1])

    install, kit, backup = _case(tmp_path / "fails")
    before = _in_use(install)
    done = window(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="signin_gate after-restore")
    assert done.returncode == 1 and "put back the way it was before" in done.stdout, done.stdout + done.log
    assert _in_use(install) == before and _databases(install) == {"bede"}
    _nothing_left(install)


def test_work_saved_while_the_question_was_open_is_in_the_copy_that_is_kept(window, tmp_path):
    install, kit, backup = _case(tmp_path)
    folder, state, _, bin_dir = install
    docker, first = bin_dir / "docker", 'if args == ["info"]:'
    docker.write_text(docker.read_text().replace(first, """if " stop caddy ui api" in line:
    with (databases / "bede").open("a") as held:
        held.write("-- saved while the question was open\\n")
""" + first, 1))
    # It fails before the swap: Bede is open again, with nothing changed.
    failed = window(install, "restore", [str(backup), kit, "y"], FAKE_FAIL="single-transaction")
    assert failed.returncode == 1 and "Nothing was changed" in failed.stdout, failed.stdout + failed.log
    assert "caddy" in (state / "running").read_text() and _databases(install) == {"bede"}
    _nothing_left(install)
    (state / "databases/bede").write_text(_database(state).replace("-- saved while the question was open\n", ""))
    for made in folder.glob("before-restore-*"):
        made.unlink()
    assert window(install, "restore", [str(backup), kit, "y"]).returncode == 0
    [safety] = folder.glob("before-restore-*")
    assert window(install, "restore", [str(safety), kit, "y"]).returncode == 0
    assert "-- saved while the question was open" in _database(state)


# Each command the power can go just before, up to where Bede is opened.
BEFORE_OPENING = [" down ", "RENAME TO bede_before", "RENAME TO bede$", r"psql.* -f /var/lib/postgresql/data/bede-role.sql", "kit_state import",
                  "signin_gate after-restore"]
# And while it was being put back after a failure.
PUTTING_BACK = [r"RENAME TO bede_incoming_\d+$", r"ALTER DATABASE bede_before_\d+ RENAME TO bede$", "DROP DATABASE IF EXISTS bede_incoming"]


def test_cut_off_before_bede_was_opened_the_newer_work_comes_back(window, tmp_path):
    def check(where, cut, fail):
        install, kit, backup = _case(where / "case")
        folder, state, _, _ = install
        before = _in_use(install)
        extra = {"FAKE_FAIL": fail} if fail else {}
        first = window(install, "restore", [str(backup), kit, "y"], FAKE_CUT=cut, **extra)
        assert first.returncode == -9, "never got to this stage: " + first.stdout + first.log
        assert before[0] in [d.read_text() for d in (state / "databases").iterdir()], "the family's records are gone"
        assert (folder / "snapshot-interrupted").exists()
        # Neither way in opens Bede on it, whatever Docker started by itself.
        for way in ("open", "help"):
            (state / "running").write_text("api caddy db ui")
            tried = window(install, way, ["y"])
            assert tried.returncode == 1 and "Choose Restore from a backup" in tried.stdout, tried.stdout + tried.log
            assert "OPEN" not in tried.stdout and (state / "running").read_text() == "db"
        pressed = window(install, "backup")
        assert pressed.returncode == 1 and "did not finish" in pressed.stdout
        second = window(install, "restore")  # canceled when it asks for the backup
        assert second.returncode == 0 and "put your records back" in second.stdout, second.stdout + second.log
        assert _in_use(install) == before, second.stdout
        assert not [n for n in _databases(install) if n.startswith(("bede_before", "bede_incoming"))]
        _nothing_left(install)
        assert "BEDE IS OPEN" in window(install, "open").stdout
        assert "OPENED https://localhost/adult-enroll" in window(install, "help", ["y"]).stdout
        assert "caddy" in (state / "running").read_text()
        third = window(install, "restore", [str(backup), kit, "y"])
        assert third.returncode == 0 and "Bede has been restored" in third.stdout, third.stdout + third.log
        return "checked"
    cases = [(cut, "") for cut in BEFORE_OPENING] + [(cut, "signin_gate after-restore") for cut in PUTTING_BACK]
    assert run_all(tmp_path, cases, check) == cases


def test_cut_off_while_it_is_put_back_it_is_put_back_the_next_time(window, tmp_path):
    def check(where, cut):
        install, kit, backup = _case(where / "case")
        before = _in_use(install)
        assert window(install, "restore", [str(backup), kit, "y"], FAKE_CUT="signin_gate after-restore").returncode == -9
        assert window(install, "restore", FAKE_CUT=cut).returncode == -9, "never got to this stage"
        done = window(install, "restore")
        assert done.returncode == 0 and "put your records back" in done.stdout, done.stdout + done.log
        assert _in_use(install) == before
        _nothing_left(install)
        return "checked"
    cases = [(c,) for c in (" down ", "RENAME TO bede_kept", "RENAME TO bede$", r"psql.* -f /var/lib/postgresql/data/bede-role.sql", "settings_fit", r"up -d --no-build --pull never$")]
    assert run_all(tmp_path, cases, check) == cases


def test_work_done_after_bede_was_opened_is_never_set_aside(window, tmp_path):
    install, kit, backup = _case(tmp_path)
    folder, state, _, _ = install
    assert window(install, "restore", [str(backup), kit, "y"], FAKE_CUT="exec -T api python").returncode == -9
    held = state / "databases/bede"
    held.write_text(held.read_text() + "-- three weeks of lessons\n")
    assert "BEDE IS OPEN" in window(install, "open").stdout, "it was opened once already"
    # Bede is slow to answer, so it is not finished; another restore is chosen, and fails.
    docker = install[3] / "docker"
    good = docker.read_text()
    first = 'if args == ["info"]:'
    docker.write_text(good.replace(first, """if "scripts.signin_gate" in args:
    (state / "tried").write_text("")
    sys.exit(1)
if "exec -T api python" in line and not (state / "tried").exists():
    sys.exit(1)
""" + first, 1))
    opened = (folder / "snapshot-opened").read_text()
    failed = window(install, "restore", [str(backup), kit, "y"])
    assert failed.returncode == 1 and "put back the way it was before" in failed.stdout, failed.stdout + failed.log
    assert "three weeks" in _database(state) and (folder / "snapshot-opened").read_text() == opened
    docker.write_text(good)
    done = window(install, "restore")
    assert "has now finished it" in done.stdout and "before-restore-" in done.stdout, done.stdout + done.log
    assert "three weeks" in _database(state) and _databases(install) == {"bede"}
    _nothing_left(install)


@pytest.mark.parametrize("has_copy", [True, False])
def test_finishing_a_second_restore_drops_only_what_its_own_copy_holds(window, tmp_path, has_copy):
    """The note of the first restore names the first one's copy, which has none of the work done since."""
    tmp_path = tmp_path / "Jos\u00e9 P\u00e9rez"  # the copy's name is written down, accents and all
    tmp_path.mkdir()
    install, kit, backup = _case(tmp_path)
    folder, state, _, bin_dir = install
    assert window(install, "restore", [str(backup), kit, "y"], FAKE_CUT="exec -T api python").returncode == -9
    [first_copy] = folder.glob("before-restore-*")
    held = state / "databases/bede"
    held.write_text(held.read_text() + "-- three weeks of lessons\n")
    records = _database(state)
    # Finishing the first fails until its time runs out. Another is chosen, opens Bede, and is cut off too.
    docker, first = bin_dir / "docker", 'if args == ["info"]:'
    good = docker.read_text()
    docker.write_text(good.replace(first, """if "scripts.signin_gate" in args:
    (state / "second").write_text("")
if "exec -T api python" in line:
    if (state / "second").exists():
        os.killpg(0, 9)
    sys.exit(1)
""" + first, 1))
    cut = window(install, "restore", [str(backup), kit, "y", "y"], **({} if has_copy else {"FAKE_FAIL": " seal "}))
    assert cut.returncode == -9 and "three weeks" not in _database(state), cut.stdout + cut.log
    docker.write_text(good)
    done = window(install, "restore")
    assert "has now finished it" in done.stdout and str(first_copy) in done.stdout, done.stdout + done.log
    kept = [d.read_text() for d in (state / "databases").iterdir()]
    copies = [c for c in folder.glob("before-restore-*") if c != first_copy]
    if has_copy:
        [own] = copies
        assert str(own) in done.stdout and records not in kept
        assert window(install, "restore", [str(own), kit, "y"]).returncode == 0
        assert "three weeks" in _database(state)
    else:
        assert not copies and records in kept, "the only copy of the newer work is gone"
        assert [s for s in folder.glob(".env.before-*") if s.stat().st_size], "nothing here opens it"


@pytest.mark.parametrize("left", [".env.old", ".env.new", ""])
def test_settings_lost_while_they_were_replaced_are_put_back(window, tmp_path, left):
    """Windows can fail a replacement with no file under the name at all."""
    install, kit, backup = _case(tmp_path)
    folder = install[0]
    before = _in_use(install)
    assert window(install, "restore", [str(backup), kit, "y"], FAKE_CUT="RENAME TO bede_before").returncode == -9
    if left:
        (folder / ".env").rename(folder / left)
    else:
        (folder / ".env").unlink()
    tried = window(install, "open")
    assert tried.returncode == 1 and "BEDE IS OPEN" not in tried.stdout
    done = window(install, "restore")
    assert done.returncode == 0 and "put your records back" in done.stdout, done.stdout + done.log
    assert _in_use(install) == before
    _nothing_left(install)


def test_settings_an_older_bede_left_stay_while_the_records_they_open_do(window, tmp_path):
    install, kit, backup = _case(tmp_path)
    folder, state, _, _ = install
    (folder / ".env.before-old").write_text("MASTER_SECRET=older\n")
    older = state / "databases/bede_before_20250101000000"
    older.write_text("-- older records\n")
    assert window(install, "restore", [str(backup), kit, "y"]).returncode == 0
    assert older.exists() and (folder / ".env.before-old").read_text() == "MASTER_SECRET=older\n"
    older.unlink()
    assert window(install, "restore", [str(backup), kit, "y"]).returncode == 0
    assert not (folder / ".env.before-old").exists()


def test_a_replacement_that_fails_leaves_the_settings_in_place(pwsh, tmp_path):
    """What Windows does on its error 1177: the old file is already under its other name."""
    logic = _real().split("#region bede-logic", 1)[1].split("#endregion bede-logic", 1)[0]
    real = "[System.IO.File]::Replace($new, $Path, $old, $true)"
    assert logic.count(real) == 1
    logic = logic.replace(real, "[System.IO.File]::Move($Path, $old); throw 'error 1177'")
    (tmp_path / ".env").write_text("A=1\n")
    (tmp_path / "run.ps1").write_text(logic + f"\ntry {{ Set-FileAtomically '{tmp_path}/.env' ([byte[]](66)) }} catch {{ \"$_\" }}\n", encoding="utf-8-sig")
    ran = subprocess.run([pwsh, "-NoProfile", "-File", str(tmp_path / "run.ps1")], capture_output=True, text=True, check=True, timeout=60,
                         env={**os.environ, "POWERSHELL_TELEMETRY_OPTOUT": "1"})
    assert "error 1177" in ran.stdout and (tmp_path / ".env").read_text() == "A=1\n"
    assert sorted(f.name for f in tmp_path.iterdir()) == [".env", "run.ps1"]


@pytest.mark.parametrize("settings", ["kept in the work folder", "gone"])
def test_what_an_older_bede_left_without_a_database_is_put_back(window, tmp_path, settings):
    """The older window wrote no number, and its copy of the settings was only in snapshot-work."""
    install, _, _ = _case(tmp_path)
    folder, state, _, _ = install
    before = _in_use(install)
    (folder / "snapshot-interrupted").write_text("\ufeffC:\\somewhere\\before-restore.bedesnapshot\n")
    (state / "databases/bede").rename(state / "databases/bede_before_20260101000000")
    (folder / "snapshot-work").mkdir()
    if settings != "gone":
        (folder / "snapshot-work/env.before").write_text(before[1])
        assert window(install, "backup").returncode == 1  # which clears the work folder
    (folder / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=abc123\nMASTER_SECRET=original\n")
    done = window(install, "restore")
    if settings == "gone":
        # The records are in place again, but nothing here opens them: it stops, and nothing is lost.
        assert done.returncode == 1 and "write to bede@agnusdei.ai" in done.stdout, done.stdout
        assert _database(state) == before[0]
        assert window(install, "open").returncode == 1
        return
    assert done.returncode == 0 and "put your records back" in done.stdout, done.stdout + done.log
    assert _in_use(install) == before
    _nothing_left(install)


STEPS = [  # interrupted, begun, opened, databases, an older Bede's settings, what comes first
    (False, "", "", ["bede"], False, "none"),
    (False, "2", "", ["bede"], False, "none"),
    (True, "2", "2", ["bede", "bede_before_2"], False, "finish"),
    (True, "2", "2", [], False, "finish"),
    (True, "2", "1", ["bede", "bede_before_2"], False, "swap 2"),
    (True, "2", "", ["bede_before_2", "bede_incoming_2"], False, "swap 2"),
    (True, "2", "", ["bede", "bede_incoming_2"], False, "settings"),
    (True, "2", "", ["bede", "bede_before_1"], False, "settings"),
    (True, "2", "", ["bede_before_1"], False, "stuck"),
    (True, "2", "", ["postgres"], False, "stuck"),
    (True, "", "", ["bede"], False, "choose"),
    (True, "", "", ["bede"], True, "settings"),
    (True, "", "", ["bede", "bede_before_1"], True, "choose"),
    (True, "", "", ["bede_before_1"], False, "swap 1"),
    (True, "", "", ["bede_before_1", "bede_before_2"], True, "stuck"),
    (True, "", "", ["bede_kept_1"], True, "stuck"),
]


def test_what_the_next_restore_does_first(pwsh, tmp_path):
    def number(text):
        return re.sub(r"\d$", lambda m: f"2026010100000{m[0]}", text)
    script = _real().split("#region bede-logic", 1)[1].split("#endregion bede-logic", 1)[0]
    for at, (interrupted, begun, opened, names, old, _) in enumerate(STEPS):
        folder = tmp_path / str(at)
        folder.mkdir()
        if interrupted:
            (folder / "snapshot-interrupted").write_text("x")
        if begun:
            (folder / (".env.before-" + number(begun))).write_text("A=1")
            (folder / (".env.before-" + number("9"))).write_text("")  # cut short, so it says nothing
        if opened:
            (folder / "snapshot-opened").write_text(number(opened))
        given = ",".join(f"'{number(n)}'" for n in names)
        script += f"\n$s = Get-CutOffStep (Get-RestoreNotes '{folder}') @({given}) ${str(old).lower()}\n$s.Step + ' ' + $s.Id"
    (tmp_path / "run.ps1").write_text(script + "\n", encoding="utf-8-sig")
    ran = subprocess.run([pwsh, "-NoProfile", "-File", str(tmp_path / "run.ps1")], capture_output=True, text=True, check=True, timeout=60,
                         env={**os.environ, "POWERSHELL_TELEMETRY_OPTOUT": "1"})
    said = [line for line in ran.stdout.splitlines() if line]
    assert len(said) == len(STEPS)
    for line, step in zip(said, STEPS):
        assert (line if " " in step[-1] else line.split(" ")[0]) == number(step[-1]), step


def test_the_two_restores_ask_the_records_and_say_the_same_things():
    bash, window = (ROOT / "scripts/snapshot/snapshot.sh").read_text(), _real()
    sql = bash.split('RECORDS_SQL="', 1)[1].split('"\n', 1)[0]
    assert window.split('$RecordsSql = @"\n', 1)[1].split('\n"@', 1)[0] == sql
    for theirs, ours in {"t_undone": "undone", "t_undone_kept": "undoneKept", "t_finished": "finished",
                         "t_kept_then": "keptThen", "t_earlier": "earlier"}.items():
        assert re.findall(rf"^ +{theirs}=\"(.*)\"$", bash, re.M)[::-1] == re.findall(rf"^ {{8}}{ours} += '(.*)'$", window, re.M), ours


def test_setting_up_again_does_not_open_bede_on_a_restore_that_was_cut_off():
    """Text only: Install-Bede.ps1 runs whole only on Windows (packaging/tests/test_windows_first_install.py)."""
    script = (ROOT / "packaging/bundle/Install-Bede.ps1").read_text()
    guard = script.index("Stop-Install 'unfinished_restore'")
    assert script.index("Set-Location -LiteralPath $runtimeDir") < guard < script.index("Invoke-BedeDocker 'download'") < script.index("'up','-d'")
    setup = _real().split("function Invoke-SourceSetup", 1)[1]
    assert setup.index("Test-RestoreNeeded $install") < setup.index("@('up', '-d', '--build')")
