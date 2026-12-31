"""Bede's own engine keeps working, and an older Bede stays on Docker Desktop.

The real PowerShell and shell scripts run here with stand-in programs, no
container engine and no network. PowerShell parts need `pwsh` (CI sets
BEDE_REQUIRE_PWSH). The real engines are booted by build-windows-installer.yml
and mac-engine.yml.
"""
import json
import os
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
foreach ($name in 'ConvertTo-BedeArgument', 'Find-DockerDesktop', 'Test-BedeVolume', 'Invoke-Hidden', 'Invoke-BedeDocker',
    'Invoke-BedeCompose', 'Get-HomeDevices', 'Find-DockerCommand', 'Test-DockerDesktop', 'Start-DockerDesktop',
    'Test-RecordsInDockerDesktop', 'Start-Engine') {
    $found = $tree.Find({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name }, $true)
    . ([scriptblock]::Create($found.Extent.Text))
}
$T = @{ startEngine = 'starting'; engine_other_engine = 'on Docker Desktop'; result_lost_settings = 'settings lost'; engine_failed = 'failed' }
$script:said = ''
$script:Failed = $false
$script:logged = @()
function Set-Status([string]$Text) { $script:said = $Text }
function Write-BedeLog([string]$Text) { $script:logged += $Text }
function Start-Sleep { }
function Start-Process { param($FilePath, $ArgumentList, $WindowStyle, [switch]$PassThru)
    Add-Content (Join-Path $env:STATE 'calls') ('opened ' + (Split-Path -Leaf $FilePath))
    if ($FilePath -like '*Docker Desktop.exe') { New-Item -ItemType File -Force (Join-Path $env:STATE 'desktop-up') | Out-Null } }
"""

WSL = """#!/bin/bash
echo "wsl $*" >> "$STATE/calls"
[ -f "$STATE/wsl-hangs" ] && exec sleep 60
[ "$1" = -l ] && echo bede-engine
exit 0
"""
DOCKER = """#!/bin/bash
echo "docker [$PWD] $*" >> "$STATE/calls"
[ -f "$STATE/desktop-up" ] || exit 1
[ "$1" = volume ] && cat "$STATE/volumes" 2>/dev/null
exit 0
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
function Start-BedeEngine { param($InstallFolder, $HomeDevices) Add-Content (Join-Path $env:STATE 'calls') 'engine started'; 'ready' }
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


@pytest.mark.parametrize("running", [True, False])
def test_a_bede_set_up_on_docker_desktop_keeps_working_on_it(pwsh, running):
    folder = _install(pwsh, "A=1\n")
    pwsh.put("docker.exe", DOCKER)
    (pwsh.programs / "Docker" / "Docker").mkdir(parents=True)
    (pwsh.programs / "Docker" / "Docker" / "Docker Desktop.exe").touch()
    if running:
        (pwsh.state / "desktop-up").touch()
    got = pwsh(OPEN, window=True)
    assert got["ok"] is True and got["failed"] is False
    calls = pwsh.calls()
    # The real Windows folder, in place and in arguments: Docker Desktop sees it.
    assert calls[-1] == f"docker [{folder}] compose exec -v {folder}/work:/work"
    assert ("opened Docker Desktop.exe" in calls) is not running
    # Bede's own engine is never started in front of its records.
    assert not [c for c in calls if c.startswith(("wsl", "engine"))]
    assert not (folder / ".bede-engine").exists() and not any(pwsh.engine.iterdir())


def test_docker_desktop_gone_says_where_the_records_are(pwsh):
    _install(pwsh, "A=1\n")
    got = pwsh(OPEN, window=True)
    assert (got["ok"], got["failed"], got["said"]) == (False, True, "on Docker Desktop")
    assert pwsh.calls() == []


@pytest.mark.parametrize("env,mark", [("A=1\n", True), (None, False), ("", False)])
def test_every_other_bede_uses_its_own_engine(pwsh, env, mark):
    folder = _install(pwsh, env, mark)
    pwsh.put("docker.exe", DOCKER)
    (pwsh.state / "desktop-up").touch()
    (pwsh.state / "volumes").write_text("app_pgdata\nsomeone_elses_pgdata\n")  # another program's "app"
    assert pwsh(OPEN, window=True)["ok"] is True
    calls = pwsh.calls()
    assert "engine started" in calls
    assert calls[-1] == "wsl -d bede-engine --exec /usr/local/sbin/bede-engine docker /bede/app compose exec -v /bede/app/work:/work"
    assert not [c for c in calls if c.startswith("docker") and "volume ls" not in c]
    assert folder.exists()


def test_records_left_in_docker_desktop_without_their_settings_stop_setup(pwsh):
    _install(pwsh)
    pwsh.put("docker.exe", DOCKER)
    (pwsh.state / "volumes").write_text("app_caddy_data\napp_pgdata\n")
    (pwsh.state / "desktop-up").touch()
    got = pwsh(OPEN, window=True)
    assert (got["ok"], got["failed"], got["said"]) == (False, True, "settings lost")
    assert "engine started" not in pwsh.calls()
    # Not answering: it is not opened, and that it could not be asked is kept.
    (pwsh.state / "desktop-up").unlink()
    got = pwsh(OPEN, window=True)
    assert got["ok"] is True and "could not be checked" in " ".join(got["logged"])
    assert not [c for c in pwsh.calls() if c.startswith("opened")]


def test_a_reinstall_on_docker_desktop_runs_docker_there():
    script = (ROOT / "packaging" / "bundle" / "Install-Bede.ps1").read_text()
    decided = script.index("$script:BedeOnDockerDesktop = Test-OnDockerDesktop $runtimeDir")
    assert decided < script.index("$dockerArch = (@(Invoke-EngineDocker info")
    assert "if (-not $script:BedeOnDockerDesktop) { Set-HomeDevices $ip }" in script


@pytest.mark.parametrize("desktop,last", [("$true", "docker [{at}] volume ls -q"),
                                          ("$false", "wsl -d bede-engine --exec /usr/local/sbin/bede-engine docker /bede volume ls -q")])
def test_the_installer_and_the_window_choose_the_same_engine(pwsh, desktop, last):
    at = pwsh.local / "Bede"
    at.mkdir()
    pwsh.put("docker.exe", DOCKER)
    pwsh(f"Set-Location '{at}'\n$script:BedeOnDockerDesktop = {desktop}\nInvoke-EngineDocker volume ls -q | Out-Null\n'1'")
    assert pwsh.calls() == [last.format(at=at)]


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
