"""packaging/bundle/docker-ready.sh: Bede's explicit startup path makes sure
the selected Docker engine is usable, opening the existing Docker Desktop app
if needed, with a bounded wait.

Every case runs the real shell function with stand-in `docker`, `open`,
`uname` and `sleep` commands on PATH, so no application is ever launched and
no real Docker is asked. The stand-in `open` records what it was asked to
open; the stand-in engine "comes up" after a set number of polls.
"""
import os
import subprocess
import textwrap
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[1] / "bundle"
HELPER = BUNDLE / "docker-ready.sh"
START = BUNDLE / "start.sh"
SWIFT = Path(__file__).resolve().parents[1] / "macos" / "BedeInstallerApp.swift"


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/bin/bash\n" + textwrap.dedent(body))
    path.chmod(0o755)


def _world(tmp_path, *, docker=True, app=True, up=False, up_after_polls=None,
           open_fails=False, context="desktop-linux", os_name="Darwin"):
    state = tmp_path / "state"
    bin_dir = tmp_path / "bin"
    state.mkdir()
    bin_dir.mkdir()
    if up:
        (state / "up").touch()
    (state / "context").write_text(context)
    if docker:
        _stub(bin_dir, "docker", f"""\
            S={state}
            if [[ "$1" == info ]]; then
              [[ -f $S/up ]] || {{ echo "Cannot connect to the Docker daemon" >&2; exit 1; }}
              echo 29.10.1; exit 0
            fi
            if [[ "$1 $2" == "context show" ]]; then cat $S/context; exit 0; fi
            echo "unexpected docker $*" >> $S/unexpected; exit 1
            """)
    _stub(bin_dir, "open", f"""\
            echo "$*" >> {state}/opened
            {"exit 1" if open_fails else "exit 0"}
            """)
    _stub(bin_dir, "uname", f"echo {os_name}\n")
    _stub(bin_dir, "sleep", f"""\
            n=$(( $(cat {state}/polls 2>/dev/null || echo 0) + 1 )); echo $n > {state}/polls
            {f'[[ $n -ge {up_after_polls} ]] && touch {state}/up' if up_after_polls else ':'}
            exit 0
            """)
    app_dir = tmp_path / "Docker.app"
    if app:
        app_dir.mkdir()
    return state, bin_dir, app_dir


# The only outside commands the helper and the stand-ins use. PATH holds the
# stand-ins and these, never /usr/bin itself, so a real `docker` installed on
# the machine running the tests can never answer (or be missing) for a case.
TOOLS = ("mktemp", "rm", "cat", "touch", "chmod")


def _toolbox(tmp_path) -> Path:
    box = tmp_path / "tools"
    if not box.exists():
        box.mkdir()
        for name in TOOLS:
            real = next(Path(d) / name for d in ("/usr/bin", "/bin") if (Path(d) / name).exists())
            (box / name).symlink_to(real)
    return box


def _run(tmp_path, world, extra_env=None):
    state, bin_dir, app_dir = world
    env = {"PATH": f"{bin_dir}:{_toolbox(tmp_path)}", "HOME": str(tmp_path),
           "BEDE_DOCKER_APP": str(app_dir), "BEDE_DOCKER_WAIT_SECONDS": "12",
           "BEDE_DOCKER_POLL_SECONDS": "3", **(extra_env or {})}
    script = f'progress() {{ echo "PROGRESS|$*"; }}; source "{HELPER}"; ' \
             'bede_ensure_docker; rc=$?; echo "rc=$rc"; echo "problem=$BEDE_DOCKER_PROBLEM"'
    out = subprocess.run(["/bin/bash", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    rc = int(next(l for l in out.stdout.splitlines() if l.startswith("rc="))[3:])
    problem = next(l for l in out.stdout.splitlines() if l.startswith("problem="))[8:]
    opened = (state / "opened").read_text().splitlines() if (state / "opened").exists() else []
    polls = int((state / "polls").read_text()) if (state / "polls").exists() else 0
    assert not (state / "unexpected").exists(), (state / "unexpected").read_text()
    return rc, problem, opened, polls, out.stdout


def test_an_engine_that_already_answers_is_used_and_nothing_is_opened(tmp_path):
    rc, problem, opened, polls, _ = _run(tmp_path, _world(tmp_path, up=True))
    assert (rc, problem, opened, polls) == (0, "", [], 0)


def test_docker_desktop_is_opened_in_the_background_and_startup_succeeds(tmp_path):
    world = _world(tmp_path, up_after_polls=2)
    rc, problem, opened, polls, out = _run(tmp_path, world)
    assert rc == 0 and problem == ""
    assert opened == [f"-g -a {world[2]}"], opened
    assert polls == 2
    assert "PROGRESS|Checking this Mac working Opening Docker Desktop" in out


def test_startup_that_never_finishes_times_out_with_a_next_step(tmp_path):
    rc, problem, opened, polls, _ = _run(tmp_path, _world(tmp_path))
    assert rc == 4
    assert len(opened) == 1
    assert polls == 4  # 12 s wait / 3 s poll: bounded
    assert "did not finish starting within 12 seconds" in problem
    assert "Open Docker Desktop" in problem


def test_docker_absent_says_to_install_docker_desktop_and_opens_nothing(tmp_path):
    world = _world(tmp_path, docker=False, app=False)
    path = f"{world[1]}:{_toolbox(tmp_path)}"
    seen = subprocess.run(["/bin/bash", "-c", "command -v docker"], env={"PATH": path},
                          capture_output=True, text=True)
    assert seen.returncode != 0, f"the case must not see a real docker: {seen.stdout}"
    rc, problem, opened, polls, _ = _run(tmp_path, world)
    assert rc == 2 and opened == [] and polls == 0
    assert "Docker Desktop is not installed" in problem


def test_docker_desktop_that_cannot_be_opened_is_reported(tmp_path):
    rc, problem, opened, _, _ = _run(tmp_path, _world(tmp_path, open_fails=True))
    assert rc == 3 and len(opened) == 1
    assert "could not be opened" in problem


def test_the_app_installed_without_its_command_yet_is_opened_and_waited_for(tmp_path):
    # Docker Desktop puts its `docker` command in place on first start.
    world = _world(tmp_path, docker=False)
    state, bin_dir, _ = world
    _stub(bin_dir, "sleep", f"""\
        n=$(( $(cat {state}/polls 2>/dev/null || echo 0) + 1 )); echo $n > {state}/polls
        if [[ $n -ge 2 ]]; then touch {state}/up; printf '#!/bin/bash\\n[[ "$1" == info ]] && echo 29.10.1\\n' > {bin_dir}/docker; chmod +x {bin_dir}/docker; fi
        """)
    rc, problem, opened, polls, _ = _run(tmp_path, world)
    assert rc == 0 and len(opened) == 1 and polls == 2, problem


@pytest.mark.parametrize("context", ["colima", "orbstack"])
def test_another_selected_engine_is_never_replaced_by_docker_desktop(tmp_path, context):
    rc, problem, opened, _, _ = _run(tmp_path, _world(tmp_path, context=context))
    assert rc == 5 and opened == []
    assert f"'{context}' engine" in problem


def test_docker_host_set_by_the_user_is_respected(tmp_path):
    rc, _, opened, _, _ = _run(tmp_path, _world(tmp_path), {"DOCKER_HOST": "tcp://127.0.0.1:2375"})
    assert rc == 5 and opened == []


def test_off_a_mac_nothing_is_opened(tmp_path):
    rc, problem, opened, _, _ = _run(tmp_path, _world(tmp_path, os_name="Linux"))
    assert rc == 5 and opened == []
    assert "not running" in problem


def test_the_helper_never_touches_docker_settings_context_or_containers():
    src = HELPER.read_text()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    for forbidden in ("context use", "docker context create", "settings-store", "settings.json",
                      "launchctl", "LoginItems", "osascript", "docker rm", "docker stop",
                      "docker run", "docker compose", "sudo", "defaults write"):
        assert forbidden not in code, forbidden
    # The only docker subcommands it runs are read-only.
    assert "docker info --format" in code and "docker context show" in code


def test_only_the_explicit_startup_path_sources_the_helper():
    start = START.read_text()
    assert "source ./docker-ready.sh" in start
    assert ('bede_ensure_docker || { progress "Checking this Mac" failed "$BEDE_DOCKER_PROBLEM"; '
            'fail "$BEDE_DOCKER_PROBLEM"; }') in start
    assert start.index("bede_ensure_docker") < start.index("|| fail \"Docker Compose is unavailable\"")
    builder = (BUNDLE.parent / "build_operator_bundle.py").read_text()
    assert '"docker-ready.sh", out / "docker-ready.sh"' in builder
    for other in BUNDLE.iterdir():
        if other.name not in {"start.sh", "docker-ready.sh"} and other.is_file():
            assert "docker-ready.sh" not in other.read_text(errors="ignore"), other.name
    # The Mac app's status check only asks `docker info`; it never opens Docker.
    inspect = SWIFT.read_text().split("static func inspect()", 1)[1].split("\n}\n", 1)[0]
    assert '"open"' not in inspect and "NSWorkspace" not in inspect
    assert "fileExists(atPath: dockerDesktopApp)" in inspect


def test_the_mac_app_lets_install_reach_start_sh_when_docker_desktop_is_installed():
    swift = SWIFT.read_text()
    assert "var engineCanStart: Bool { dockerReady || dockerInstalled }" in swift
    assert "architecture == .containerized ? check.engineCanStart : nativeRuntimeReady" in swift


def test_start_sh_and_the_helper_are_valid_bash():
    for path in (START, HELPER):
        subprocess.run(["/bin/bash", "-n", str(path)], check=True)


def test_an_engine_that_never_answers_docker_info_does_not_hang_setup(tmp_path):
    # A half-started Docker Desktop can accept the connection and never reply.
    world = _world(tmp_path, up=False)
    state, bin_dir, _ = world
    _stub(bin_dir, "docker", f"""\
        if [[ "$1" == info ]]; then echo $$ >> {state}/info_pids; exec /bin/sleep 300; fi
        if [[ "$1 $2" == "context show" ]]; then echo desktop-linux; exit 0; fi
        echo "unexpected docker $*" >> {state}/unexpected; exit 1
        """)
    import time
    started = time.monotonic()
    rc, problem, opened, polls, _ = _run(tmp_path, world, {"BEDE_DOCKER_INFO_SECONDS": "1"})
    took = time.monotonic() - started
    assert rc == 4 and "did not finish starting" in problem
    assert polls == 4 and took < 20, took
    # Every hung `docker info` was stopped, none left running.
    for pid in (state / "info_pids").read_text().split():
        assert subprocess.run(["/bin/kill", "-0", pid], capture_output=True).returncode != 0, pid


def test_a_hanging_docker_info_cannot_stretch_the_promised_wait(tmp_path):
    # Real seconds count, not just polls: 12 s promised, each answer hangs.
    world = _world(tmp_path, up=False)
    state, bin_dir, _ = world
    _stub(bin_dir, "docker", f"""\
        if [[ "$1" == info ]]; then exec /bin/sleep 300; fi
        if [[ "$1 $2" == "context show" ]]; then echo desktop-linux; exit 0; fi
        echo "unexpected docker $*" >> {state}/unexpected; exit 1
        """)
    import time
    started = time.monotonic()
    rc, problem, _, _, _ = _run(tmp_path, world, {"BEDE_DOCKER_INFO_SECONDS": "3",
                                                  "BEDE_DOCKER_WAIT_SECONDS": "6",
                                                  "BEDE_DOCKER_POLL_SECONDS": "1"})
    took = time.monotonic() - started
    # First answer up to 3 s (+1 s grace), then the 6 s wait by the clock.
    # Counting polls only, it would be six more 3 s answers (over 30 s).
    assert rc == 4 and took < 16, took


def test_the_promised_wait_is_kept_when_a_pause_runs_past_the_deadline(tmp_path):
    # A pause can end with no time left (here a 5 s poll against a 4 s wait).
    # The old loop then passed a negative cap, which the answer ignored, and a
    # hung `docker info` got its full 15 s (+1 s) after the deadline.
    world = _world(tmp_path, up=False)
    state, bin_dir, _ = world
    _stub(bin_dir, "sleep", f"""\
        n=$(( $(cat {state}/polls 2>/dev/null || echo 0) + 1 )); echo $n > {state}/polls
        exec /bin/sleep "$1"
        """)
    _stub(bin_dir, "docker", f"""\
        if [[ "$1" == info ]]; then
          # The check before Docker Desktop is opened fails at once; every
          # later answer hangs, as a half-started engine's can.
          [[ -f {state}/asked ]] || {{ touch {state}/asked; exit 1; }}
          exec /bin/sleep 300
        fi
        if [[ "$1 $2" == "context show" ]]; then echo desktop-linux; exit 0; fi
        echo "unexpected docker $*" >> {state}/unexpected; exit 1
        """)
    import time
    started = time.monotonic()
    rc, problem, _, _, _ = _run(tmp_path, world, {"BEDE_DOCKER_INFO_SECONDS": "15",
                                                  "BEDE_DOCKER_WAIT_SECONDS": "4",
                                                  "BEDE_DOCKER_POLL_SECONDS": "5"})
    took = time.monotonic() - started
    assert rc == 4 and "did not finish starting within 4 seconds" in problem
    # The stated bound: the promised wait plus about 3 s (the last answer,
    # after the last pause, has 1 s and its stop gets 1 s more).
    assert took < 4 + 3.5, took


def _timed_world(tmp_path, ready_after):
    # Real pauses; Docker Desktop "comes up" ready_after seconds after it is
    # opened, wherever the helper is in its loop at that moment.
    world = _world(tmp_path, up=False)
    state, bin_dir, _ = world
    _stub(bin_dir, "sleep", f"""\
        n=$(( $(cat {state}/polls 2>/dev/null || echo 0) + 1 )); echo $n > {state}/polls
        exec /bin/sleep "$1"
        """)
    _stub(bin_dir, "open", f"""\
        echo "$*" >> {state}/opened
        ( /bin/sleep {ready_after}; touch {state}/up ) >/dev/null 2>&1 &
        exit 0
        """)
    return world


def test_docker_that_comes_up_during_the_last_pause_is_seen(tmp_path):
    # 6 s wait, 3 s polls, Docker ready 4.5 s after opening: inside the last
    # pause, which ends with no time left. The wait must still ask once more.
    import time
    started = time.monotonic()
    rc, problem, opened, _, _ = _run(tmp_path, _timed_world(tmp_path, 4.5),
                                     {"BEDE_DOCKER_WAIT_SECONDS": "6",
                                      "BEDE_DOCKER_POLL_SECONDS": "3"})
    took = time.monotonic() - started
    assert rc == 0 and problem == "" and len(opened) == 1, problem
    assert took < 6 + 3.5, took


def test_a_poll_longer_than_the_wait_still_asks_once(tmp_path):
    # 3 s wait, 10 s poll: the one pause is cut to 3 s and uses all of it.
    # Docker answers at once after opening, so the one question must be asked.
    rc, problem, opened, polls, _ = _run(tmp_path, _timed_world(tmp_path, 0),
                                         {"BEDE_DOCKER_WAIT_SECONDS": "3",
                                          "BEDE_DOCKER_POLL_SECONDS": "10"})
    assert (rc, problem, len(opened), polls) == (0, "", 1, 1), problem


@pytest.mark.parametrize("name", ["BEDE_DOCKER_WAIT_SECONDS", "BEDE_DOCKER_POLL_SECONDS",
                                  "BEDE_DOCKER_INFO_SECONDS"])
def test_a_setting_with_a_leading_zero_is_read_as_a_number(tmp_path, name):
    # "08" passed the number check and then broke bash arithmetic (bad octal),
    # aborting start.sh before it could report anything.
    rc, problem, _, _, out = _run(tmp_path, _world(tmp_path, up_after_polls=1), {name: "08"})
    assert rc == 0 and problem == "", out


def test_no_pause_or_answer_is_given_more_time_than_is_left():
    src = HELPER.read_text()
    loop = src.split("local waited=0", 1)[1].split("BEDE_DOCKER_PROBLEM=", 1)[0]
    assert 'sleep $(( poll < left ? poll : left ))' in loop
    assert loop.count("(( left > 0 )) || break") == 1
    assert 'bede_docker_usable "$left"' in loop
    # After the last pause Docker is still asked once, with the shortest cap.
    assert "bede_docker_usable 1 && return 0" in loop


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
