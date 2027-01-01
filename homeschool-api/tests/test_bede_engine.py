"""Bede runs on its own engine and no other, and never in front of older records.

The real PowerShell and shell scripts run here with stand-in programs, no
container engine and no network. PowerShell parts need `pwsh` (CI sets
BEDE_REQUIRE_PWSH). The real engines are booted by build-windows-installer.yml
and mac-engine.yml.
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
WINDOWS = ROOT / "packaging" / "windows"
ENGINE = WINDOWS / "BedeEngine.ps1"
CONTROL = WINDOWS / "BedeControl.ps1"

# The window's own functions, taken from the real file, without its window.
WINDOW = r"""
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition 'namespace System.Windows.Forms { public static class Application { public static void DoEvents() {} } }'
. '__ENGINE__'
$tree = [Management.Automation.Language.Parser]::ParseFile('__CONTROL__', [ref]$null, [ref]$null)
foreach ($name in 'ConvertTo-BedeArgument', 'Invoke-Hidden', 'Invoke-BedeDocker', 'Invoke-BedeCompose', 'Get-HomeDevices', 'Start-Engine') {
    $found = $tree.Find({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name }, $true)
    . ([scriptblock]::Create($found.Extent.Text))
}
$T = @{ startEngine = 'starting'; engine_older_bede = 'older Bede'; engine_failed = 'failed' }
$script:said = ''
$script:Failed = $false
$script:logged = @()
function Set-Status([string]$Text) { $script:said = $Text }
function Write-BedeLog([string]$Text) { $script:logged += $Text }
function Start-Sleep { }
function Start-Process { param($FilePath, $ArgumentList, $WindowStyle, [switch]$PassThru)
    Add-Content (Join-Path $env:STATE 'calls') ('opened ' + (Split-Path -Leaf $FilePath))
}
"""

WSL = """#!/bin/bash
echo "wsl $*" >> "$STATE/calls"
[ -f "$STATE/wsl-hangs" ] && exec sleep 60
[ "$1" = -l ] && echo bede-engine
exit 0
"""
# Another Docker on the computer. Bede must never ask it anything.
DOCKER = """#!/bin/bash
echo "docker $*" >> "$STATE/calls"
"""


@pytest.fixture
def pwsh(tmp_path):
    program = shutil.which("pwsh")
    if not program:
        if os.environ.get("BEDE_REQUIRE_PWSH"):
            pytest.fail("pwsh is required here")
        pytest.skip("pwsh is not installed")
    state, tools, local, programs = (tmp_path / n for n in ("state", "bin", "Local", "Program Files"))
    for folder in (state, tools, local / "BedeEngine", programs):
        folder.mkdir(parents=True)

    def put(name, text):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)

    put("wsl.exe", WSL)

    def run(script, window=False, timeout=60):
        head = WINDOW.replace("__CONTROL__", str(CONTROL)) if window else ". '__ENGINE__'\n"
        file = tmp_path / "run.ps1"
        file.write_text(head.replace("__ENGINE__", str(ENGINE)) + script, encoding="utf-8-sig")
        env = {**os.environ, "STATE": str(state), "LOCALAPPDATA": str(local), "ProgramFiles": str(programs),
               "PATH": f"{tools}{os.pathsep}/usr/bin{os.pathsep}/bin"}
        done = subprocess.run([program, "-NoProfile", "-File", str(file)], capture_output=True, text=True, env=env, timeout=timeout)
        assert done.returncode == 0, done.stdout + done.stderr
        return json.loads(done.stdout.strip().splitlines()[-1])

    run.state, run.local, run.programs, run.put = state, local, programs, put
    run.engine = local / "BedeEngine"
    run.calls = lambda: (state / "calls").read_text().splitlines() if (state / "calls").exists() else []
    return run


# ── Which engine a Bede uses ───────────────────────────────────────────────
OPEN = """
$install = @{ Folder = (Join-Path $env:LOCALAPPDATA 'Bede/app'); Kind = 'source'; Compose = @('compose'); Project = '' }
function Start-BedeEngineAlone { param($InstallFolder, $HomeDevices)
    if (Test-OlderBede $InstallFolder) { return 'older_bede' }
    Add-Content (Join-Path $env:STATE 'calls') 'engine started'; 'ready' }
$ok = Start-Engine $install
if ($ok) { Invoke-BedeCompose $install @('exec', '-v', ($install.Folder + '/work:/work')) | Out-Null }
@{ ok = $ok; said = $script:said; failed = $script:Failed; logged = $script:logged } | ConvertTo-Json -Compress
"""


def _install(pwsh, env=None, mark=False):
    folder = pwsh.local / "Bede" / "app"
    folder.mkdir(parents=True)
    if env is not None:
        (folder / ".env").write_text(env)
    if mark:
        (folder / ".bede-engine").touch()
    return folder


# What a finished setup or a backup leaves in Bede's folder.
LEFT = [".env", ".env.before-20260101000000", ".env.replaced-20260101000000", ".env.kept-20260101000000", "bede-root-ca.crt",
        "snapshot-status", "snapshot-key.pub", "snapshot-undo", "snapshot-interrupted", "snapshot-opened", "snapshot-folder"]


@pytest.mark.parametrize("left", LEFT)
def test_an_older_bede_is_left_alone_and_no_other_docker_is_asked(pwsh, left):
    folder = _install(pwsh)
    (folder / left).write_text("A=1\n")
    pwsh.put("docker.exe", DOCKER)
    got = pwsh(OPEN, window=True)
    assert (got["ok"], got["failed"], got["said"]) == (False, True, "older Bede")
    # No empty engine, and no mark that would hide the records from the next try.
    assert pwsh.calls() == [] and not any(p for p in pwsh.engine.iterdir())
    assert [p.name for p in folder.iterdir()] == [left]


@pytest.mark.parametrize("env,mark,others", [
    ("A=1\n", True, ["bede-root-ca.crt", "snapshot-status"]),
    (None, False, []),
    ("", False, ["RELEASE", "compose.yaml", ".env.example", "local-ai.json", "snapshot.sh"]),  # set up again after a canceled first try
])
def test_every_other_bede_uses_its_own_engine(pwsh, env, mark, others):
    folder = _install(pwsh, env, mark)
    for name in others:
        (folder / name).write_text("x")
    pwsh.put("docker.exe", DOCKER)
    assert pwsh(OPEN, window=True)["ok"] is True
    assert pwsh.calls() == [
        "engine started",
        "wsl -d bede-engine --exec /usr/local/sbin/bede-engine docker /bede/app compose exec -v /bede/app/work:/work"]


def test_the_mac_knows_an_older_bede_by_the_same_files(tmp_path):
    """Two lists of one fact: BedeEngine.ps1's and bede-engine.sh's."""
    (tmp_path / "uname").write_text("#!/bin/sh\necho Darwin\n")
    (tmp_path / "uname").chmod(0o755)
    ask = f"source '{ROOT}/packaging/bundle/bede-engine.sh'; bede_older_bede \"$1\""
    def older(*files):
        folder = tmp_path / "bede"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for name in files:
            (folder / name).write_text("x")
        return subprocess.run(["bash", "-c", ask, "x", str(folder)], env={**os.environ, "PATH": f"{tmp_path}:/usr/bin:/bin"}).returncode == 0
    assert all(older(name) for name in LEFT)
    assert not any(older(name, ".bede-engine") for name in LEFT)
    assert not older() and not older("RELEASE", "compose.yaml", ".env.example", "local-ai.json", "snapshot.sh")
    en, es = re.findall(r'^BEDE_OLDER_E[NS]="(.*)"$', (ROOT / "packaging/bundle/bede-engine.sh").read_text(), re.M)
    window = CONTROL.read_text(encoding="utf-8-sig")
    assert [window.count(f"'{text}'") for text in (en, es)] == [2, 2]


def test_a_new_bede_is_never_set_up_beside_an_older_one(pwsh, tmp_path):
    """The source installer and the release use different folders; the older one's records would be hidden."""
    (tmp_path / "uname").write_text("#!/bin/sh\necho Darwin\n")
    (tmp_path / "uname").chmod(0o755)
    def asked(mark):
        for app in (tmp_path / "home/Bede/app", pwsh.local / "Bede/app"):
            app.mkdir(parents=True, exist_ok=True)
            (app / ".env").write_text("A=1\n")
            if mark:
                (app / ".bede-engine").touch()
        mac = subprocess.run(["bash", "-c", f"source '{ROOT}/packaging/bundle/bede-engine.sh'; bede_older_bede '{tmp_path}/new'"],
                             env={**os.environ, "HOME": str(tmp_path / "home"), "PATH": f"{tmp_path}:/usr/bin:/bin"}).returncode == 0
        return mac, pwsh("Test-OlderBede (Join-Path $env:LOCALAPPDATA 'Bede/Homeschool/local/bede-operator') | ConvertTo-Json")
    assert asked(mark=False) == (True, True)
    assert asked(mark=True) == (False, False)


def test_an_older_source_install_is_noticed_before_its_files_are_updated():
    unix = (ROOT / "packaging/unix/install.sh").read_text()
    main = unix[unix.index("# ── 1. Docker"):]
    assert main.index("An older version of Bede was set up") < main.index("\nsync_bede_app")
    window = CONTROL.read_text(encoding="utf-8-sig")
    setup = window[window.index("function Invoke-SourceSetup"):]
    assert setup.index("Test-OlderBede") < setup.index("Invoke-ChildScript $prepare")


def test_windows_seals_a_backup_as_the_owner_of_the_files_docker_copied():
    """Docker copies as root there, and the web server's certificates are for their owner only."""
    window = CONTROL.read_text(encoding="utf-8-sig")
    with_files = re.findall(r"@\('run'[^\n]*(?:\n[^\n]*)?\$Work \+ ':/work'", window)
    assert len(with_files) == window.count("$Work + ':/work'") == 2
    assert all("'--user', '0:0'" in call for call in with_files)


def test_two_windows_opened_at_once_put_the_engine_in_place_once(pwsh, tmp_path):
    """The second used to import it again, and take the refusal for a Windows part that is missing."""
    pwsh.put("wsl.exe", """#!/bin/bash
echo "wsl $1 $5" >> "$STATE/calls"
case "$1" in
  -l) [ ! -f "$STATE/engine" ] || echo bede-engine ;;
  --import) [ ! -f "$STATE/engine" ] || exit 1; sleep 2; touch "$STATE/engine" ;;
esac
exit 0
""")
    pwsh.put("ssh-keygen", "")
    (pwsh.engine / "key").touch()
    (pwsh.engine / "key.pub").write_text("ssh-ed25519 AAAA")
    from concurrent.futures import ThreadPoolExecutor
    source = ENGINE.read_text(encoding="utf-8-sig")
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine/BedeEngine.ps1").write_text(source, encoding="utf-8-sig")
    (tmp_path / "engine/bede-engine.tar.gz").write_bytes(b"engine")
    import hashlib
    (tmp_path / "engine/bede-engine.sha256").write_text(hashlib.sha256(b"engine").hexdigest())
    script = tmp_path / "start.ps1"
    script.write_text(f"""
. '{tmp_path}/engine/BedeEngine.ps1'
function Start-Elevated {{ throw 'asked for approval' }}
function Set-HomeDevices {{ }}
function Set-ItemProperty {{ }}
function New-Item {{ param($ItemType, [switch]$Force, $Path) foreach ($p in $Path) {{ if ($p -notlike 'HK*') {{ Microsoft.PowerShell.Management\\New-Item -ItemType $ItemType -Force -Path $p }} }} }}
function Start-Process {{ }}
Start-BedeEngine (Join-Path $env:LOCALAPPDATA 'Bede/app') ''
""", encoding="utf-8-sig")
    env = {**os.environ, "STATE": str(pwsh.state), "LOCALAPPDATA": str(pwsh.local), "PATH": f"{tmp_path}/bin{os.pathsep}/usr/bin{os.pathsep}/bin"}
    start = lambda _: subprocess.run([shutil.which("pwsh"), "-NoProfile", "-File", str(script)], capture_output=True, text=True, env=env, timeout=90)
    with ThreadPoolExecutor(2) as both:
        done = list(both.map(start, range(2)))
    assert [d.stdout.split()[-1] for d in done] == ["ready", "ready"], [d.stdout + d.stderr for d in done]
    assert len([c for c in pwsh.calls() if c.startswith("wsl --import")]) == 1


def test_a_reinstall_stops_at_an_older_bede_before_anything_is_changed():
    script = (ROOT / "packaging" / "bundle" / "Install-Bede.ps1").read_text()
    asked = script.index("if (Test-OlderBede $runtimeDir) { Stop-Install 'older_bede'")
    assert asked < script.index("Invoke-EngineDocker info") < script.index("New-Item -ItemType Directory -Force -Path $runtimeDir")


def test_the_installer_uses_bedes_own_engine(pwsh):
    at = pwsh.local / "Bede"
    at.mkdir()
    pwsh.put("docker.exe", DOCKER)
    pwsh(f"Set-Location '{at}'\nInvoke-EngineDocker volume ls -q | Out-Null\n'1'")
    assert pwsh.calls() == ["wsl -d bede-engine --exec /usr/local/sbin/bede-engine docker /bede volume ls -q"]


# Owner's standing order, 2027-01-01 (docs/DECISIONS.md entry 75). The decision
# and the dated records of what was really tested may name it; nothing else.
NAME = "docker " + "desktop"
MAY_NAME_IT = {"docs/DECISIONS.md", "CLAUDE.md", "docs/release/RELEASE_RECORD_1.0.md",
               "docs/release/evidence/1.0/adaptive-reasoning/README.md"}
WAYS_BACK = re.compile(NAME.replace(" ", r"[\s_.-]*") + r"|desktop\.docker\.com|Docker\.dmg|open\s+-a\s+[\"']?Docker\b|docker\.exe\b"
                       r"|docs\.docker\.com/(?:get-docker|desktop)|\bDocker\.app\b|cask\s+docker\b", re.I)
# Named here so a change to one of these alone still runs this file (scripts/qa/selector.py).
GUIDES = {"docs/PARENT_SETUP.md", "docs/PRODUCTION_SETUP.md", "docs/UNIX_INSTALLER.md", "docs/WINDOWS_INSTALLER.md", "README.md"}


def test_it_is_never_an_option_again():
    """No file downloads, opens, calls, needs or names it."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0")
    assert GUIDES < set(listed)
    found = {}
    for name in filter(None, listed):
        path = ROOT / name
        if name in MAY_NAME_IT or path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:4096]:
            continue
        hits = [m.group(0) for m in WAYS_BACK.finditer(data.decode("utf-8", "replace"))]
        if name in {"homeschool-api/tests/test_bede_engine.py", "packaging/tests/test_windows_first_install.py"}:
            hits = [h for h in hits if "docker.exe" not in h.lower()]  # the stand-in that must never be called
        if hits:
            found[name] = hits
    assert not found, found
    for planted in ("Docker " + "Desktop", "Docker" + "Desktop.exe", "Docker" + ".dmg", "https://desktop" + ".docker.com/win", "open -a " + "Docker", "& docker" + ".exe info",
                    "https://docs.docker.com/get" + "-docker/", "https://docs.docker.com/desk" + "top/", "/Applications/Docker" + ".app/Contents",
                    "brew install --cask " + "docker"):
        assert WAYS_BACK.search(planted), planted
    for plain in ("Docker Engine", "docker compose up", "open docker-compose.yml", "https://docs.docker.com/engine/install/"):
        assert not WAYS_BACK.search(plain), plain


# ── A stuck WSL ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("window,call", [
    (False, "Invoke-Wsl @('--version') 1"),
    (True, "Invoke-Hidden -Program 'wsl.exe' -Arguments @('--version') -Seconds 1"),
])
def test_wsl_that_never_answers_is_not_waited_for(pwsh, window, call):
    (pwsh.state / "wsl-hangs").touch()
    got = pwsh("$t = [Diagnostics.Stopwatch]::StartNew()\n$r = " + call +
               "\n@{ code = $r.Code; took = $t.Elapsed.TotalSeconds } | ConvertTo-Json -Compress", window=window)
    assert got["code"] == 124 and got["took"] < 10


def test_a_stuck_wsl_is_reported_and_never_reinstalled(pwsh):
    got = pwsh("""
$script:asked = @()
function Invoke-Wsl([string[]]$Arguments, [int]$Seconds = 0) { $script:asked += $Seconds; @{ Code = 124; Output = @('no answer') } }
function Start-Elevated { throw 'asked for approval' }
@{ said = (Start-BedeEngine (Join-Path $env:LOCALAPPDATA 'Bede/app') ''); asked = $script:asked } | ConvertTo-Json -Compress
""")
    assert got["said"] == "failed" and got["asked"] and all(got["asked"])


def test_a_restart_is_not_asked_for_again_and_again(pwsh):
    got = pwsh("""
$script:boot = (Get-Date).AddHours(-1)
function Get-CimInstance($Class) { @{ LastBootUpTime = $script:boot } }
$first = Get-RestartAnswer; $same = Get-RestartAnswer
$script:boot = (Get-Date).AddMinutes(5)
$after = Get-RestartAnswer
function Start-Elevated { $script:code }
$codes = foreach ($script:code in 0, 3010, 1, $null) { Enable-Wsl }
@{ said = @($first, $same, $after); codes = @($codes) } | ConvertTo-Json -Compress
""")
    assert got["said"] == ["restart", "restart", "failed"]
    assert got["codes"] == ["restart", "restart", "failed", "declined"]


def test_the_firewall_is_asked_about_once_for_each_choice(pwsh):
    got = pwsh("""
$script:asked = 0
function Get-NetFirewallRule { }
function Get-Command { @{ Source = 'ssh.exe' } }
function Start-Elevated { $script:asked++; $null }
$counts = foreach ($address in 'auto', 'auto', '192.168.1.5', '192.168.1.5') { Set-HomeDevices $address; $script:asked }
Reset-HomeDevicesQuestion; Set-HomeDevices '192.168.1.5'
@{ counts = @($counts) + $script:asked } | ConvertTo-Json -Compress
""")
    assert got["counts"] == [1, 1, 2, 2, 3]


# ── The keeper ──────────────────────────────────────────────────────────────
# A tunnel that stays up for <turns> looks of ten seconds each; what happens
# around it is said per look.
KEEPER = """
$script:turn = 0; $script:closed = 0; $script:starts = 0; $script:have = @('192.168.1.5'); $script:state = 0
function Get-NetIPConfiguration { $script:have | ForEach-Object { [pscustomobject]@{ IPv4DefaultGateway = 'x'; IPv4Address = @(@{ IPAddress = $_ }) } } }
function Get-NetIPAddress { param($IPAddress) if ($script:have -contains $IPAddress) { 'yes' } }
function Get-NetTCPConnection { if ($script:state -ne 4) { 'yes' } }
function Invoke-Wsl([string[]]$Arguments, [int]$Seconds = 0) { @{ Code = $(if ($script:state -eq 3) { 3 } else { 0 }); Output = @() } }
function Invoke-EngineStart { $script:starts++; @{ Code = 0; Output = @() } }
function Stop-Tunnel { $script:closed++ }
function New-Tunnel([int]$Turns, [scriptblock]$Each) {
    $script:turn = 0; $script:closed = 0; $script:starts = 0; $script:turns = $Turns; $script:each = $Each
    $t = [pscustomobject]@{}
    $t | Add-Member ScriptMethod WaitForExit { param($ms) $script:turn++; & $script:each; return $script:turn -gt $script:turns }
    return $t
}
function Report { ('' + $script:turn + ' ' + $script:closed + ' ' + $script:starts) }
Set-Content (Join-Path $BedeEngineHome 'home-devices') 'auto ' -NoNewline
"""


def test_a_passing_network_change_never_cuts_a_lesson(pwsh):
    got = pwsh(KEEPER + """
$out = @()
# One look with no network, then it is back.
Watch-Tunnel (New-Tunnel 12 { $script:have = if ($script:turn -eq 3) { @() } else { @('192.168.1.5') } }) 'auto' '192.168.1.5'; $out += Report
# A VPN listed first, for good: the home address is still there.
Watch-Tunnel (New-Tunnel 12 { $script:have = @('10.8.0.2', '192.168.1.5') }) 'auto' '192.168.1.5'; $out += Report
# The settings file read at the moment it is being written.
$file = Join-Path $BedeEngineHome 'home-devices'
Watch-Tunnel (New-Tunnel 6 { if ($script:turn -eq 2) { Set-Content $file '' -NoNewline } else { Set-Content $file 'auto ' -NoNewline } }) 'auto' '192.168.1.5'; $out += Report
@{ out = $out } | ConvertTo-Json -Compress
""")
    assert got["out"] == ["13 0 0", "13 0 0", "7 0 0"]


def test_a_new_address_or_choice_does_make_a_new_tunnel(pwsh):
    got = pwsh(KEEPER + """
$out = @()
Watch-Tunnel (New-Tunnel 12 { $script:have = @('192.168.7.9') }) 'auto' '192.168.1.5'; $out += Report
Watch-Tunnel (New-Tunnel 12 { if ($script:turn -eq 2) { Set-Content (Join-Path $BedeEngineHome 'home-devices') ' ' -NoNewline } }) 'auto' '192.168.1.5'; $out += Report
# A classroom address this computer does not have yet is not asked for, and is once it is there.
$script:have = @('192.168.7.9'); $before = Get-HomeAddress '192.168.1.5'; $script:have += '192.168.1.5'
@{ out = $out; before = $before; after = (Get-HomeAddress '192.168.1.5') } | ConvertTo-Json -Compress
""")
    assert got["out"] == ["6 1 0", "2 1 0"]
    assert (got["before"], got["after"]) == ("", "192.168.1.5")


def test_the_keeper_brings_docker_back_without_closing_the_tunnel(pwsh):
    got = pwsh(KEEPER + """
$script:state = 3
Watch-Tunnel (New-Tunnel 13 { }) 'auto' '192.168.1.5'
@{ out = (Report) } | ConvertTo-Json -Compress
""")
    assert got["out"] == "14 0 1"  # asked at a minute and at two, started once


def test_a_door_that_did_not_open_is_tried_three_times_then_left(pwsh):
    got = pwsh(KEEPER + """
$script:state = 4
$out = foreach ($try in 1..5) { Watch-Tunnel (New-Tunnel 6 { }) 'auto' '192.168.1.5'; Report }
@{ out = @($out) } | ConvertTo-Json -Compress
""")
    assert got["out"] == ["6 1 0"] * 3 + ["7 0 0"] * 2


def test_a_keeper_that_keeps_failing_slows_down_and_opens_no_tunnel(pwsh):
    got = pwsh("""
$script:waits = @(); $script:tunnels = 0
function Invoke-EngineStart { @{ Code = 1; Output = @() } }
function Start-Process { $script:tunnels++; throw 'no ssh' }
function Start-Sleep { param($Seconds) $script:waits += $Seconds; if ($script:waits.Count -ge 7) { New-Item -ItemType File (Join-Path $BedeEngineHome 'stop') | Out-Null } }
Invoke-Keeper
$first = $script:waits; $none = $script:tunnels
Remove-Item (Join-Path $BedeEngineHome 'stop'); $script:waits = @()
function Invoke-EngineStart { @{ Code = 0; Output = @() } }
function Get-NetIPConfiguration { }
Invoke-Keeper
@{ waits = $first; tunnels = $none; tried = $script:tunnels; again = $script:waits } | ConvertTo-Json -Compress
""")
    assert got["waits"] == got["again"] == [3, 6, 12, 24, 30, 30, 30]
    assert (got["tunnels"], got["tried"]) == (0, 7)


def test_the_engine_log_does_not_grow_without_end(pwsh):
    (pwsh.engine / "engine.log").write_bytes(b"x" * (1024 * 1024 + 1))
    pwsh("Write-EngineLog 'one'; Write-EngineLog 'two'; '1'")
    assert len((pwsh.engine / "engine.log").read_text(encoding="utf-8-sig").splitlines()) == 2
    assert (pwsh.engine / "engine.log.1").stat().st_size == 1024 * 1024 + 1


# ── Inside the engine (packaging/windows/engine/bede-engine) ───────────────
@pytest.fixture
def linux(tmp_path):
    """The real script in a throwaway root, with a dockerd that takes a while."""
    script = (WINDOWS / "engine" / "bede-engine").read_text()
    for path in ("/etc/bede-ssh", "/var/log/", "/var/run/", " /run/docker/", "/run/bede-"):
        script = script.replace(path, path.replace("/", f"{tmp_path}/", 1))
    script = script.replace("/bede ", f"{tmp_path}/bede ").replace("+ 120)", "+ 6)")
    for folder in ("var/log", "var/run", "run", "bin", "bede"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "engine").write_text(script)
    for name, body in {
        "mountpoint": "exit 0", "ssh-keygen": "exit 0",
        "docker": f"[ -f {tmp_path}/answers ]",
        "pidof": f"[ -f {tmp_path}/alive ]",
        # Its records are locked for as long as it lives, as the real one's are.
        "dockerd": f"echo up >> {tmp_path}/launched; touch {tmp_path}/alive; sleep 2; touch {tmp_path}/answers; exec sleep 60",
        "setsid": f'"$@" & echo $! >> {tmp_path}/pids; wait',
    }.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}/bin:/usr/bin:/bin"}

    def start():
        return subprocess.Popen(["sh", str(tmp_path / "engine"), "start", "C:\\Bede", "key"], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    start.root = tmp_path
    start.launched = lambda: len((tmp_path / "launched").read_text().split()) if (tmp_path / "launched").exists() else 0
    yield start
    for pid in (tmp_path / "pids").read_text().split() if (tmp_path / "pids").exists() else []:
        subprocess.run(["kill", pid], capture_output=True)


def test_two_starts_at_once_run_one_dockerd(linux):
    both = [linux(), linux()]
    assert [p.wait(30) for p in both] == [0, 0]
    assert linux.launched() == 1
    # The lock ends with the command, not with the daemon it left running.
    began = time.monotonic()
    assert linux().wait(30) == 0 and time.monotonic() - began < 5


def test_a_dockerd_that_is_slow_to_answer_is_never_joined_by_another(linux):
    (linux.root / "alive").touch()
    (linux.root / "var/run/docker.pid").write_text("41")
    assert linux().wait(30) == 3
    assert linux.launched() == 0 and (linux.root / "var/run/docker.pid").read_text() == "41"


def test_a_dockerd_that_died_is_started_and_its_log_kept_small(linux):
    (linux.root / "var/run/docker.pid").write_text("41")
    (linux.root / "var/log/bede-engine.log").write_bytes(b"x" * 5_000_001)
    assert linux().wait(30) == 0
    assert linux.launched() == 1 and not (linux.root / "var/run/docker.pid").exists()
    assert (linux.root / "var/log/bede-engine.log").stat().st_size < 1_100_000


# ── The Mac ─────────────────────────────────────────────────────────────────
def test_the_macs_engine_scripts():
    """packaging/tests/test_docker_ready.py, which no other workflow runs."""
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_docker_ready.py"],
                          cwd=ROOT / "packaging" / "tests", capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-4000:]


# ── Which engine the backup script asks on a Mac ────────────────────────────
@pytest.mark.parametrize("action", ["status", "check", "backup"])
@pytest.mark.parametrize("own", [True, False])
def test_every_question_about_the_records_goes_to_the_engine_that_holds_them(tmp_path, action, own):
    """"status" and "check" ask docker too: on the wrong engine a cut-off restore would look fine."""
    from test_snapshot import _first_backup, _run, make_install, pretend_to_be
    install = make_install(tmp_path)
    folder, state, _, bin_dir = install
    _first_backup(install)
    pretend_to_be(bin_dir, "Darwin")
    if not own:
        (folder / ".bede-engine").unlink()
    # Neither folder has bede-engine.sh: an older Bede never had one.
    (bin_dir / "docker").rename(bin_dir / "docker-real")
    (bin_dir / "docker").write_text(f"""#!/bin/bash
echo "${{DOCKER_HOST:-other}} $1" >> "{state}/asked"
exec "{bin_dir}/docker-real" "$@"
""")
    (bin_dir / "docker").chmod(0o755)
    _run(install, action, [])
    asked = (state / "asked").read_text().splitlines() if (state / "asked").exists() else []
    if own:
        assert asked and not [a for a in asked if not a.startswith(f"unix://{state}/.bede-engine/vm/bede/docker.sock ")], asked
    else:
        assert asked == []  # an older Bede is left alone
