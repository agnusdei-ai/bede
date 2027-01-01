"""Bede's explicit startup path (docker-ready.sh) and its own engine on a Mac
(bede-engine.sh, engine.lock), the only Docker Bede uses there.

Every case runs the real shell with stand-in `docker`, `colima`, `uname`,
`sysctl` and `curl`, in a throwaway home folder. The real engine is booted by
.github/workflows/mac-engine.yml, not here. CI runs this file through
homeschool-api/tests/test_bede_engine.py.
"""
import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import textwrap
import time
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[1] / "bundle"
HELPER = BUNDLE / "docker-ready.sh"
ENGINE = BUNDLE / "bede-engine.sh"
LOCK = BUNDLE / "engine.lock"
START = BUNDLE / "start.sh"
SWIFT = Path(__file__).resolve().parents[1] / "macos" / "BedeInstallerApp.swift"

# Answers only when the engine DOCKER_HOST names is up. `own` is Bede's; `linux`
# is a Linux computer's; on a Mac, anything else is another Docker (`other`).
DOCKER = """\
    case "${DOCKER_HOST:-}" in */vm/bede/docker.sock) which=own ;; */not-set-up) which=nothing ;; *) which=other ;; esac
    echo "$which $*" >> $S/docker
    [[ -f $S/$which-hangs && "$1" == info ]] && exec /bin/sleep 300
    [[ -f $S/$which-up ]] || exit 1
    case "$1 ${2:-}" in
      "info "*) echo 29.10.1 ;;
      "volume ls") cat $S/$which-volumes 2>/dev/null ;;
      "ps "*) cat $S/$which-running 2>/dev/null ;;
    esac
    exit 0
    """
COLIMA = """\
    echo "$*" >> $S/colima
    # The real one silently uses ~/.colima when its folder is not there yet.
    [[ -d "$COLIMA_HOME" ]] || COLIMA_HOME="$HOME/.colima"
    case "$1" in
      start)
        if [[ -f $S/colima-fails-once ]]; then rm $S/colima-fails-once; exit 1; fi
        [[ -f $S/colima-fails ]] && exit 1
        mkdir -p "$COLIMA_HOME/_lima/colima-bede"; touch $S/own-up ;;
      stop) rm -f $S/own-up ;;
    esac
    exit 0
    """


def _script(body, state):
    return f"#!/bin/bash\nS='{state}'\n" + textwrap.dedent(body)


class World:
    """A Mac with a stand-in download site that serves exactly what a
    stand-in engine.lock pins."""

    def __init__(self, tmp: Path, os_name="Darwin", other=False):
        self.state = tmp / "state"
        self.bin = tmp / "bin"
        self.home = tmp / "home"
        self.site = tmp / "site"
        self.app = tmp / "app"
        for d in (self.state, self.bin, self.home, self.site, self.app):
            d.mkdir()
        for f in (ENGINE, HELPER):
            (self.app / f.name).write_bytes(f.read_bytes())
        self.stub("uname", f"echo {os_name}\n")
        self.stub("sysctl", """\
            case "$2" in hw.optional.arm64) echo 1 ;; hw.ncpu) echo 10 ;; hw.memsize) echo 17179869184 ;; esac
            """)
        self.stub("curl", f"""\
            echo "$*" >> $S/curl-asked
            while [[ $# -gt 0 ]]; do case "$1" in -o) out="$2"; shift ;; https://*) url="$1" ;; esac; shift; done
            echo "$url" >> $S/curl
            [[ -f $S/offline ]] && exit 6
            cp "{self.site}/${{url##*/}}" "$out"
            """)
        if other:
            self.stub("docker", DOCKER)
            (self.state / "other-up").touch()
        self.publish()

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(_script(body, self.state))
        path.chmod(0o755)

    def _tar(self, name, files):
        with tarfile.open(self.site / name, "w:gz") as tar:
            for path, body in files.items():
                data = body.encode()
                info = tarfile.TarInfo(path)
                info.size, info.mode = len(data), 0o755
                tar.addfile(info, io.BytesIO(data))

    def publish(self):
        (self.site / "colima").write_text(_script(COLIMA, self.state))
        (self.site / "compose").write_text("compose")
        (self.site / "image.gz").write_text("image")
        self._tar("lima.tgz", {"./bin/limactl": "lima"})
        self._tar("docker.tgz", {"docker/docker": _script(DOCKER, self.state)})
        rows = [("colima", "colima"), ("lima", "lima.tgz"), ("compose", "compose"),
                ("docker", "docker.tgz"), ("image.raw.gz", "image.gz")]
        (self.app / "engine.lock").write_text("# parts\n" + "".join(
            f"{part} arm64 https://example.test/{file} "
            f"{hashlib.sha256((self.site / file).read_bytes()).hexdigest()}\n" for part, file in rows))

    def bash(self, script, **env):
        full = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), **env}
        return subprocess.run(["/bin/bash", "-c", script], cwd=self.app, env=full,
                              capture_output=True, text=True, timeout=60)

    def ensure(self, **env):
        out = self.bash('set -euo pipefail; progress() { echo "PROGRESS|$*"; }; source ./docker-ready.sh; rc=0; '
                        'bede_ensure_docker || rc=$?; echo "rc=$rc"; echo "problem=$BEDE_DOCKER_PROBLEM"; '
                        'echo "host=${DOCKER_HOST:-}"', **env)
        got = dict(re.findall(r"^(rc|problem|host)=(.*)$", out.stdout, re.M))
        assert "rc" in got, out.stdout + out.stderr
        return int(got["rc"]), got["problem"], got["host"], out.stdout

    def log(self, name):
        path = self.state / name
        return path.read_text().splitlines() if path.exists() else []

    @property
    def engine(self):
        return self.home / ".bede-engine"


@pytest.fixture
def mac(tmp_path):
    return World(tmp_path)


def test_a_new_bede_downloads_and_starts_its_own_engine(mac):
    rc, problem, host, out = mac.ensure()
    assert (rc, problem) == (0, ""), out
    assert host == f"unix://{mac.engine}/vm/bede/docker.sock"
    assert (mac.app / ".bede-engine").exists()
    assert "about 500 MB, free and open source" in out
    start = mac.log("colima")[0]
    # Bede's folder is the only part of the Mac the engine can see.
    assert re.findall(r"--mount (.*?):w", start) == [f"{mac.home}/Library/Application Support/Bede"]
    for flag in ("--activate=false", "--ssh-config=false", "--memory 6",
                 "--vm-type vz", "--runtime docker"):
        assert flag in start
    assert not (mac.engine / "downloads").exists() and not (mac.engine / "starting").exists()
    assert (mac.engine / "vm/_lima/colima-bede").is_dir() and not (mac.home / ".colima").exists()
    # The second time nothing is downloaded or started again.
    fetched = len(mac.log("curl"))
    assert mac.ensure()[0] == 0
    assert len(mac.log("curl")) == fetched == 5 and len(mac.log("colima")) == 1


def test_it_starts_again_when_the_owner_signs_in(mac):
    assert mac.ensure()[0] == 0
    import plistlib
    plist = plistlib.loads((mac.home / "Library/LaunchAgents/ai.agnusdei.bede.engine.plist").read_bytes())
    assert plist["RunAtLoad"] and plist["AbandonProcessGroup"]
    # A copy outside the Bede folder, so it survives a new version of Bede.
    assert plist["ProgramArguments"] == ["/bin/bash", f"{mac.engine}/bede-engine.sh", "start"]
    (mac.state / "own-up").unlink()
    out = mac.bash(" ".join(f"'{a}'" for a in plist["ProgramArguments"]))
    assert out.returncode == 0, out.stderr
    assert (mac.state / "own-up").exists()
    assert "--disk-image" not in mac.log("colima")[-1]


def test_a_changed_download_is_refused_and_never_run(mac):
    (mac.site / "colima").write_text(_script("touch $S/tampered-ran\n", mac.state))
    rc, problem, _, _ = mac.ensure()
    assert rc == 2 and "couldn't download" in problem
    assert not (mac.state / "tampered-ran").exists() and not (mac.engine / "tools").exists()


def test_no_internet_says_what_to_do(mac):
    (mac.state / "offline").touch()
    rc, problem, _, _ = mac.ensure()
    assert rc == 2 and "Check your internet connection" in problem


def test_an_engine_left_half_stopped_by_a_power_cut_is_tried_once_more(mac):
    (mac.state / "colima-fails-once").touch()
    assert mac.ensure()[0] == 0
    assert [l.split()[0] for l in mac.log("colima")] == ["start", "stop", "start"]
    # Never by deleting: that is where the records are.
    assert not any(l.startswith("delete") for l in mac.log("colima"))


def test_an_engine_that_will_not_start_is_reported(mac):
    (mac.state / "colima-fails").touch()
    rc, problem, _, _ = mac.ensure()
    assert rc == 3 and "Restart this Mac" in problem
    assert not (mac.engine / "starting").exists()


def test_a_lock_left_by_a_power_cut_does_not_block_the_next_start(mac):
    assert mac.ensure()[0] == 0
    (mac.state / "own-up").unlink()
    (mac.engine / "starting").mkdir()
    (mac.engine / "starting/pid").write_text("999999")
    assert mac.ensure()[0] == 0


def _update(mac):
    """A newer Bede pins another Colima; the Mac is then restarted."""
    (mac.site / "colima").write_text(_script(COLIMA, mac.state) + "# newer\n")
    lines = (mac.app / "engine.lock").read_text().splitlines()
    sha = hashlib.sha256((mac.site / "colima").read_bytes()).hexdigest()
    lines[1] = " ".join(lines[1].split()[:3] + [sha])
    (mac.app / "engine.lock").write_text("\n".join(lines) + "\n")
    (mac.state / "own-up").unlink()
    (mac.state / "curl").unlink()


def test_an_update_without_the_internet_still_starts_the_engine_already_here(mac):
    assert mac.ensure()[0] == 0
    before = (mac.engine / "tools/installed").read_text()
    _update(mac)
    (mac.state / "offline").touch()
    rc, problem, _, _ = mac.ensure()
    assert (rc, problem) == (0, "") and (mac.state / "own-up").exists()
    assert (mac.engine / "tools/installed").read_text() == before
    # With the network back, the next start takes the update, and not the disk
    # image, which only ever makes a new virtual machine.
    (mac.state / "offline").unlink()
    (mac.state / "own-up").unlink()
    (mac.state / "curl").unlink()
    assert mac.ensure()[0] == 0
    assert "# newer" in (mac.engine / "tools/bin/colima").read_text()
    assert not any("image" in url for url in mac.log("curl"))


def test_a_download_that_stops_moving_is_given_up_and_tried_again(mac):
    assert mac.ensure()[0] == 0
    asked = mac.log("curl-asked")
    assert asked and all("--speed-time 60" in a and "--speed-limit" in a and "--retry 3" in a for a in asked)


def test_an_engine_that_accepts_the_question_and_never_answers_is_restarted(mac):
    assert mac.ensure()[0] == 0
    (mac.state / "own-hangs").touch()
    # A full stop clears it, as a virtual machine that is stopped does.
    colima = mac.engine / "tools/bin/colima"
    colima.write_text(colima.read_text().replace("stop) rm -f $S/own-up", "stop) rm -f $S/own-up $S/own-hangs"))
    out = mac.bash("source ./bede-engine.sh; bede_engine_start; echo rc=$?", BEDE_DOCKER_INFO_SECONDS="1")
    assert "rc=0" in out.stdout, out.stderr
    assert [l.split()[0] for l in mac.log("colima")][-3:] == ["start", "stop", "start"]
    (mac.state / "own-hangs").touch()
    began = time.monotonic()
    assert mac.bash("bash ./bede-engine.sh status", BEDE_DOCKER_INFO_SECONDS="1").returncode != 0
    assert time.monotonic() - began < 10
    assert not (mac.engine / "starting").exists()


@pytest.mark.parametrize("name", ["setup-gui.command", "piped"])
def test_a_start_waits_for_another_whatever_that_one_is_called(mac, name):
    """Two starts at once must never both drive the one virtual machine."""
    assert mac.ensure()[0] == 0
    (mac.state / "own-up").unlink()
    colima = mac.engine / "tools/bin/colima"
    colima.write_text(colima.read_text().replace("  start)\n", "  start)\n    echo in >> $S/order; /bin/sleep 3; echo out >> $S/order\n"))
    script = 'source ./bede-engine.sh; bede_engine_start\n'
    env = {"PATH": f"{mac.bin}:/usr/bin:/bin", "HOME": str(mac.home)}
    if name == "piped":
        first = subprocess.Popen(["/bin/bash"], cwd=mac.app, env=env, stdin=subprocess.PIPE, text=True)
        first.stdin.write(script)
        first.stdin.close()
    else:
        (mac.app / name).write_text(script)
        first = subprocess.Popen(["/bin/bash", name], cwd=mac.app, env=env)
    while not (mac.state / "order").exists():
        time.sleep(0.05)
    (mac.app / "other.sh").write_text(script)
    assert mac.bash("bash other.sh").returncode == 0
    assert first.wait(20) == 0
    assert mac.log("order") == ["in", "out"]


def test_a_number_given_out_again_after_a_restart_does_not_hold_the_lock(mac):
    assert mac.ensure()[0] == 0
    (mac.state / "own-up").unlink()
    (mac.engine / "starting").mkdir()
    # This very test's process, but begun at another time.
    (mac.engine / "starting/pid").write_text(f"{os.getpid()}|Mon Jan  1 00:00:00 2024")
    began = time.monotonic()
    assert mac.ensure()[0] == 0 and time.monotonic() - began < 10
    assert not list(mac.engine.glob("starting*"))


@pytest.mark.parametrize("left", [".env", ".env.before-20260101000000", "bede-root-ca.crt", "snapshot-undo"])
def test_an_older_bede_is_never_given_an_empty_new_engine(tmp_path, left):
    mac = World(tmp_path, other=True)
    (mac.app / left).write_text("MASTER_SECRET=x")
    rc, problem, host, _ = mac.ensure()
    assert rc == 6 and "older version" in problem and "Nothing was changed" in problem and "bede@agnusdei.ai" in problem
    assert host == "" and not mac.engine.exists() and not (mac.app / ".bede-engine").exists()
    assert mac.log("docker") == []  # the other Docker on this Mac was not asked


def test_another_docker_on_the_mac_is_never_asked(tmp_path):
    mac = World(tmp_path, other=True)
    mac.stub("open", 'echo "$*" >> $S/opened\n')
    rc, _, host, _ = mac.ensure()
    assert rc == 0 and str(mac.engine) in host and mac.log("opened") == []
    assert not [line for line in mac.log("docker") if line.startswith("other")]


def test_a_copy_without_the_engine_reaches_no_docker_at_all(tmp_path):
    """Every script that sources bede-engine.sh gets its docker from bede_engine_env."""
    mac = World(tmp_path, other=True)
    out = mac.bash("source ./bede-engine.sh; bede_engine_env \"$PWD\" || echo no; docker volume ls || echo refused",
                   DOCKER_CONTEXT="other", DOCKER_HOST="unix:///var/run/docker.sock")
    assert out.stdout.split() == ["no", "refused"] and mac.log("docker") == ["nothing volume ls"]


LAUNCHD = r"""
echo "$*" >> $S/launchctl
case "$1" in
  bootstrap)
    [[ -f $S/refuse ]] && exit 0
    a="$(grep -A1 SockNodeName "$3")"; p="$(grep -A1 SockServiceName "$3")"
    a="${a#*<string>}"; p="${p#*<string>}"
    echo "0/0/128        ${a%%<*}.${p%%<*}" >> $S/listening ;;
  bootout)
    p="${2##*classroom}"
    { grep -v "\.$p\$" $S/listening || true; } > $S/l2 2>/dev/null; mv $S/l2 $S/listening ;;
esac
"""


def _classroom(mac, script, address="192.168.1.50"):
    mac.stub("launchctl", LAUNCHD)
    mac.stub("netstat", "cat $S/listening 2>/dev/null; true\n")
    mac.stub("ifconfig", f'echo "  inet {address} netmask 0xffffff00"\n')
    return mac.bash(f'set -e; source ./bede-engine.sh; bede_engine_env "$PWD"; {script}')


def test_classroom_access_opens_one_address_and_closes_again(mac):
    assert mac.ensure()[0] == 0
    calls = len(mac.log("colima"))
    out = _classroom(mac, "bede_engine_classroom 192.168.1.50; bede_engine_classroom 192.168.1.50")
    assert out.returncode == 0, out.stderr
    assert [line.split()[-1] for line in mac.log("listening")] == ["192.168.1.50.80", "192.168.1.50.443"]
    assert len(mac.log("colima")) == calls, "opening classroom access must not restart a lesson's engine"
    assert (mac.engine / "classroom").read_text() == "192.168.1.50\n"
    assert _classroom(mac, "bede_engine_classroom off").returncode == 0
    assert mac.log("listening") == [] and not (mac.engine / "classroom").exists()
    assert not list(mac.engine.glob("classroom*.plist"))


@pytest.mark.parametrize("address", ["0.0.0.0", "", "off.example", "192.168.1.50</string>"])
def test_classroom_access_never_opens_every_address(mac, address):
    assert mac.ensure()[0] == 0
    assert _classroom(mac, f"bede_engine_classroom '{address}'", address or "x").returncode != 0
    assert mac.log("listening") == []


def test_classroom_access_macos_refused_is_reported_not_remembered(mac):
    assert mac.ensure()[0] == 0
    (mac.state / "refuse").touch()
    assert _classroom(mac, "bede_engine_classroom 192.168.1.50").returncode != 0
    assert not (mac.engine / "classroom").exists()


def test_the_sign_in_item_reopens_classroom_access(mac):
    assert mac.ensure()[0] == 0
    (mac.engine / "classroom").write_text("192.168.1.50\n")
    assert _classroom(mac, 'bash "$BEDE_ENGINE_HOME/bede-engine.sh" start').returncode == 0
    assert len(mac.log("listening")) == 2


def test_classroom_access_turned_off_while_the_mac_waits_for_its_network_stays_off(mac):
    assert mac.ensure()[0] == 0
    (mac.engine / "classroom").write_text("192.168.1.50\n")
    # The address comes back only after access was turned off.
    mac.stub("ifconfig", '[[ -f $S/network ]] && echo "  inet 192.168.1.50 netmask 0xffffff00"; true\n')
    mac.stub("launchctl", LAUNCHD)
    mac.stub("netstat", "cat $S/listening 2>/dev/null; true\n")
    out = mac.bash('source ./bede-engine.sh; bede_engine_env "$PWD"; bash "$BEDE_ENGINE_HOME/bede-engine.sh" start & waiting=$!; '
                   f'source ./bede-engine.sh; bede_engine_env "$PWD"; /bin/sleep 3; bede_engine_classroom off; touch {mac.state}/network; wait $waiting')
    assert out.returncode == 0, out.stderr
    assert mac.log("listening") == [] and not list(mac.engine.glob("classroom*"))


def test_turning_classroom_access_off_closes_it_even_when_nothing_was_remembered(mac):
    assert mac.ensure()[0] == 0
    assert _classroom(mac, 'bede_engine_classroom 192.168.1.50; rm "$BEDE_ENGINE_HOME/classroom"').returncode == 0
    assert len(mac.log("listening")) == 2
    assert _classroom(mac, "bede_engine_classroom off").returncode == 0
    assert mac.log("listening") == []


def test_inside_the_engine_bede_is_only_ever_published_on_loopback(mac):
    assert mac.ensure()[0] == 0
    assert _classroom(mac, 'echo "$BEDE_LAN_BIND_IP"').stdout == "127.0.0.1\n"
    start = (BUNDLE / "start.sh").read_text()
    assert 'bede_engine_classroom "$lan_ip"' in start and "bede_engine_classroom off" in start


def test_the_engine_is_not_removed_while_any_bede_has_records_in_it(mac):
    assert mac.ensure()[0] == 0
    remove = 'source ./bede-engine.sh; bede_engine_remove'
    (mac.state / "own-volumes").write_text("bede_campus_b_pgdata\n")
    assert mac.bash(remove).returncode == 4
    assert mac.engine.exists() and not any(l.startswith("delete") for l in mac.log("colima"))
    (mac.state / "own-volumes").unlink()
    assert mac.bash(remove).returncode == 0
    assert not mac.engine.exists()
    assert not (mac.home / "Library/LaunchAgents/ai.agnusdei.bede.engine.plist").exists()


def test_asking_whether_it_runs_never_starts_it(mac):
    assert mac.ensure()[0] == 0
    (mac.state / "own-up").unlink()
    calls = len(mac.log("colima"))
    assert mac.bash("bash ./bede-engine.sh status").returncode != 0
    assert len(mac.log("colima")) == calls


def test_an_engine_that_never_answers_does_not_hang_setup(tmp_path):
    mac = World(tmp_path, other=True)
    (mac.app / ".env").write_text("x")
    (mac.state / "other-hangs").touch()
    started = time.monotonic()
    assert mac.ensure(BEDE_DOCKER_INFO_SECONDS="1")[0] == 6
    assert time.monotonic() - started < 10


@pytest.mark.parametrize("up,rc", [(True, 0), (False, 5)])
def test_linux_uses_the_docker_engine_already_there(tmp_path, up, rc):
    linux = World(tmp_path, os_name="Linux", other=True)
    if not up:
        (linux.state / "other-up").unlink()
    got, problem, host, _ = linux.ensure()
    assert got == rc and host == "" and not linux.engine.exists()
    assert up or "not running" in problem


def test_every_part_is_pinned_for_both_kinds_of_mac():
    rows = [l.split() for l in LOCK.read_text().splitlines() if l and not l.startswith("#")]
    assert {(n, a) for n, a, _, _ in rows} == {
        (n, a) for n in ("colima", "lima", "compose", "docker", "image.raw.gz") for a in ("arm64", "amd64")}
    for name, _, url, sha in rows:
        assert re.fullmatch(r"[0-9a-f]{64}", sha) and set(sha) != {"0"}, name
        assert url.startswith(("https://github.com/", "https://download.docker.com/")) and "latest" not in url
        # Lima unpacks a disk image only when its name ends in .gz.
        assert name != "image.raw.gz" or url.endswith(".gz")


def test_the_makefile_reaches_no_other_docker_on_a_mac(tmp_path):
    if not shutil.which("make"):
        pytest.skip("make is not installed")
    (tmp_path / "uname").write_text("#!/bin/sh\necho Darwin\n")
    (tmp_path / "uname").chmod(0o755)
    text = (BUNDLE.parents[1] / "Makefile").read_text()
    (tmp_path / "Makefile").write_text(text.split(".PHONY", 1)[0] + "\nshow:\n\t@echo $(DOCKER_HOST)\n")
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": "/h"}
    show = lambda: subprocess.run(["make", "-s", "show"], cwd=tmp_path, env=env, capture_output=True, text=True).stdout.strip()
    assert show() == "unix:///h/.bede-engine/not-set-up"
    (tmp_path / ".bede-engine").touch()
    assert show() == "unix:///h/.bede-engine/vm/bede/docker.sock"


def test_start_sh_reports_the_problem_and_the_bundle_carries_the_engine():
    start = START.read_text()
    assert ('bede_ensure_docker || { progress "Checking this Mac" failed "$BEDE_DOCKER_PROBLEM"; '
            'fail "$BEDE_DOCKER_PROBLEM"; }') in start
    builder = (BUNDLE.parent / "build_operator_bundle.py").read_text()
    for name in ("docker-ready.sh", "bede-engine.sh", "engine.lock"):
        assert f'"{name}", out / "{name}"' in builder
    inspect = SWIFT.read_text().split("static func inspect()", 1)[1].split("\n}\n", 1)[0]
    assert '"open"' not in inspect and "NSWorkspace" not in inspect and " start" not in inspect.split("arguments")[1][:200]


def test_the_scripts_are_valid_bash():
    for path in (START, HELPER, ENGINE):
        subprocess.run(["/bin/bash", "-n", str(path)], check=True)


def test_the_mac_app_shows_the_reported_next_step_instead_of_the_generic_one():
    swift = SWIFT.read_text()
    # The last line in the pipe is read, in order, before the outcome is chosen.
    # The setup run's handler: the one that reads the script's progress pipe.
    term = swift.split('task.arguments = ["./start.sh"]', 1)[1].split("task.terminationHandler", 1)[1].split("do {", 1)[0]
    assert "output.finish(stdout.fileHandleForReading, then: deliver)" in term
    assert term.index("output.finish(") < term.index("DispatchQueue.main.async") < term.index("self.stageFailure ??")
    assert "Task { @MainActor" not in term and "DispatchQueue.main.async" in term
    assert 'if stage != .model && fields[2] == "failed" { stageFailure = String(fields[3]) }' in swift
    assert 'self.message = self.stageFailure ?? "Setup stopped before Bede was ready.' in swift
    assert "stageFailure = nil" in swift.split("guard !running && !checkingMac", 1)[1].split("current = .requirements", 1)[0]


def test_the_mac_app_never_waits_for_the_scripts_helpers_to_close_its_output():
    # readDataToEndOfFile() returns only once EVERY holder of the pipe's write
    # end has closed it, so a helper start.sh left running (the browser
    # opener) would hold the app on "running" after the script had ended.
    swift = SWIFT.read_text()
    setup = swift.split('task.arguments = ["./start.sh"]', 1)[1].split("    private func consumeOutput", 1)[0]
    assert "readDataToEndOfFile" not in setup and ".readToEnd()" not in setup
    reader = swift.split("final class SetupOutput", 1)[1].split("\n}\n", 1)[0]
    assert "readDataToEndOfFile" not in reader and ".readToEnd()" not in reader
    # The final read is non-blocking: what is buffered, then EAGAIN.
    assert "fcntl(fd, F_SETFL, flags | O_NONBLOCK)" in reader
    assert "else { return Data() }" in reader  # never read a descriptor left blocking
    # One serial path: the handler's reads and the final read share a queue,
    # the handler stops reading once finished, and each hands its lines to
    # main from inside that queue, so the outcome is queued after them.
    assert reader.count("queue.sync {") == 2
    assert "guard !finished else { return }" in reader
    # finish clears the handler before taking the queue, never inside it:
    # FileHandle may hold its own lock while the handler waits on the queue.
    finish = reader.split("func finish(", 1)[1]
    assert finish.index("handle.readabilityHandler = nil") < finish.index("queue.sync {")
    assert finish.index("queue.sync {") < finish.index("finished = true")
    # No read that can block is ever made while holding the queue.
    assert "availableData" not in reader
    assert reader.count("Self.readBuffered(handle.fileDescriptor)") == 2
    assert "output.readAvailable(handle, then: deliver)" in setup
    assert "stdout.fileHandleForReading.readabilityHandler = nil" not in setup


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/bin/bash\n" + textwrap.dedent(body))
    path.chmod(0o755)


def _restart_function():
    start = START.read_text()
    body = start.split("bede_restart_unhealthy_api() {", 1)[1].split("\n}\n", 1)[0]
    assert start.index('up -d --no-build --pull never') < start.index("bede_restart_unhealthy_api ||")
    return "bede_restart_unhealthy_api() {" + body + "\n}\n"


@pytest.mark.parametrize("health,restarted", [("unhealthy", True), ("healthy", False),
                                              ("starting", False), ("", False)])
def test_choosing_install_again_restarts_only_an_unhealthy_api(tmp_path, health, restarted):
    bin_dir = tmp_path / "bin"; bin_dir.mkdir()
    calls = tmp_path / "calls"
    _stub(bin_dir, "docker", f"""\
        echo "$*" >> {calls}
        if [[ "$1" == compose && "$*" == *" ps -q api"* ]]; then echo abc123; exit 0; fi
        if [[ "$1" == inspect ]]; then echo "{health}"; exit 0; fi
        exit 0
        """)
    script = ('progress() { echo "PROGRESS|$*"; }; compose_files=(-f docker-compose.yml); '
              + _restart_function() + "bede_restart_unhealthy_api; echo rc=$?")
    out = subprocess.run(["/bin/bash", "-c", script], env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
                         capture_output=True, text=True, timeout=10)
    assert "rc=0" in out.stdout
    log = calls.read_text()
    assert ("restart api" in log) is restarted, log
    assert "rm" not in log.split() and " down" not in log and "stop" not in log
