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


def _run(tmp_path, world, extra_env=None):
    state, bin_dir, app_dir = world
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path),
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
    rc, problem, opened, polls, _ = _run(tmp_path, _world(tmp_path, docker=False, app=False))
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
    assert 'bede_ensure_docker || fail "$BEDE_DOCKER_PROBLEM"' in start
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
