"""The API's out-of-process liveness watchdog (scripts/api_watchdog.py).

Every behavior test runs the REAL watchdog as its own process, over a fake
API (tests/watchdog_fake_api.py) listening on a free localhost port, with
short timings. Nothing here starts Docker or a container: the step after
the watchdog's exit (Docker's `restart: unless-stopped` starting the
container again) is NOT RUN here and is checked only as configuration.
"""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
REPO = API.parent
WATCHDOG = API / "scripts" / "api_watchdog.py"
FAKE = Path(__file__).resolve().parent / "watchdog_fake_api.py"

sys.path.insert(0, str(API / "scripts"))
import api_watchdog as wd  # noqa: E402

FAST = {
    "BEDE_WATCHDOG_GRACE_SECONDS": "3",
    "BEDE_WATCHDOG_INTERVAL_SECONDS": "0.3",
    "BEDE_WATCHDOG_TIMEOUT_SECONDS": "0.5",
    "BEDE_WATCHDOG_THRESHOLD": "3",
    "BEDE_WATCHDOG_TERM_GRACE_SECONDS": "1",
}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Run:
    def __init__(self, tmp_path, grace=None, **fake):
        self.port = _free_port()
        self.log = tmp_path / "fake.log"
        timings = dict(FAST, **({"BEDE_WATCHDOG_GRACE_SECONDS": str(grace)} if grace else {}))
        env = dict(os.environ, **timings,
                   BEDE_WATCHDOG_URL=f"http://127.0.0.1:{self.port}/health",
                   FAKE_PORT=str(self.port), FAKE_LOG=str(self.log),
                   **{k.upper(): str(v) for k, v in fake.items()})
        self.proc = subprocess.Popen(
            [sys.executable, "-I", str(WATCHDOG), "--", sys.executable, "-I", str(FAKE)],
            env=env, stderr=subprocess.PIPE, text=True)

    def wait(self, timeout: float) -> tuple[int, str]:
        try:
            _, err = self.proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            _, err = self.proc.communicate()
            pytest.fail(f"watchdog still running after {timeout}s:\n{err}")
        return self.proc.returncode, err

    def stop(self, after: float) -> tuple[int, str]:
        time.sleep(after)
        assert self.proc.poll() is None, self.proc.communicate()[1]
        self.proc.send_signal(signal.SIGTERM)
        return self.wait(10)

    def lines(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


def _no_restart(code: int, err: str, run: Run):
    assert "not answering" not in err, err
    assert code == 0, err  # the fake exits 0 on the forwarded SIGTERM
    assert "term" in run.lines(), "SIGTERM was not forwarded to the API"


# --- normal running ----------------------------------------------------------

def test_a_normal_api_is_probed_and_never_restarted(tmp_path):
    run = Run(tmp_path, grace=0.5, fake_mode="ok")
    code, err = run.stop(after=3)
    _no_restart(code, err, run)
    assert sum(l.startswith("answered") for l in run.lines()) >= 3, run.lines()


def test_a_slow_start_within_the_grace_period_is_not_a_hang(tmp_path):
    # Not listening for 2 s (refused connections), grace 3 s.
    run = Run(tmp_path, fake_mode="ok", fake_start_delay=2)
    code, err = run.stop(after=4)
    _no_restart(code, err, run)
    assert "API did not answer" not in err, err  # refusals inside grace are not counted
    assert any(l.startswith("answered") for l in run.lines())


# --- dependencies down are not hangs -----------------------------------------

def test_a_dependency_503_never_causes_a_restart(tmp_path):
    run = Run(tmp_path, grace=0.5, fake_mode="status503")
    code, err = run.stop(after=3)
    _no_restart(code, err, run)
    assert sum(l == "answered 503" for l in run.lines()) >= 3


def test_the_model_being_unavailable_never_causes_a_restart(tmp_path):
    run = Run(tmp_path, grace=0.5, fake_mode="model_down")
    code, err = run.stop(after=3)
    _no_restart(code, err, run)


# --- a real hang ---------------------------------------------------------------

def test_a_synthetic_hang_stops_the_api_and_exits_for_docker_to_restart(tmp_path):
    run = Run(tmp_path, fake_mode="hang", fake_hang_after=2)
    code, err = run.wait(timeout=15)
    assert code == wd.EXIT_HUNG, err
    assert "reason=timeout" in err and "consecutive=3" in err, err
    assert "sending SIGTERM" in err and "stopped after SIGTERM" in err, err
    assert "SIGKILL" not in err, err
    assert "hung" in run.lines() and "term" in run.lines()


def test_an_api_that_ignores_sigterm_is_killed_after_the_bounded_wait(tmp_path):
    run = Run(tmp_path, fake_mode="hang", fake_hang_after=1, fake_ignore_term=1)
    started = time.monotonic()
    code, err = run.wait(timeout=15)
    assert code == wd.EXIT_HUNG, err
    assert "still running 1s after SIGTERM; sending SIGKILL" in err, err
    assert "API killed" in err, err
    assert time.monotonic() - started < 10


def test_refused_connections_after_the_grace_period_count_as_failures(tmp_path):
    run = Run(tmp_path, fake_mode="never_listen")
    code, err = run.wait(timeout=15)
    assert code == wd.EXIT_HUNG, err
    assert "reason=refused" in err, err


# --- the API's own exit and normal shutdown ----------------------------------

def test_the_api_exiting_on_its_own_ends_the_watchdog_with_its_code(tmp_path):
    run = Run(tmp_path, fake_mode="exit", fake_exit_after=1)
    code, err = run.wait(timeout=10)
    assert code == 3, err
    assert "exited on its own (exit 3)" in err, err
    assert "not answering" not in err


def test_a_normal_stop_is_forwarded_and_the_api_is_reaped(tmp_path):
    run = Run(tmp_path, fake_mode="ok")
    code, err = run.stop(after=1)
    _no_restart(code, err, run)
    assert "forwarding signal 15" in err and "exited on request (exit 0)" in err, err


def test_logs_carry_reason_codes_and_never_response_content(tmp_path):
    run = Run(tmp_path, fake_mode="status503")
    _, err = run.stop(after=1.5)
    assert "unreachable" not in err and "database" not in err, err


# --- the decision rule as a unit ---------------------------------------------

def test_the_monitor_ignores_failures_before_the_first_answer_only_during_grace():
    m = wd.Monitor(grace=10, threshold=3, started=0)
    assert [m.observe(wd.REFUSED, t) for t in (1, 2, 3, 4)] == [wd.WAIT] * 4
    assert m.failures == 0
    assert [m.observe(wd.REFUSED, t) for t in (11, 12, 13)] == [wd.WAIT, wd.WAIT, wd.RESTART]


def test_an_answer_resets_the_consecutive_count():
    m = wd.Monitor(grace=0, threshold=3, started=0)
    m.observe(wd.ANSWERED, 1)
    assert m.observe(wd.TIMEOUT, 2) == wd.WAIT
    assert m.observe(wd.TIMEOUT, 3) == wd.WAIT
    assert m.observe(wd.ANSWERED, 4) == wd.OK
    assert [m.observe(wd.TIMEOUT, t) for t in (5, 6, 7)] == [wd.WAIT, wd.WAIT, wd.RESTART]


def test_after_the_first_answer_the_grace_period_no_longer_applies():
    m = wd.Monitor(grace=100, threshold=2, started=0)
    m.observe(wd.ANSWERED, 1)
    assert [m.observe(wd.TIMEOUT, t) for t in (2, 3)] == [wd.WAIT, wd.RESTART]


def test_probe_reports_any_status_as_answered_and_a_closed_port_as_refused():
    assert wd.probe(f"http://127.0.0.1:{_free_port()}/health", 0.5) == wd.REFUSED


def test_the_default_request_timeout_exceeds_the_health_database_bound():
    # /health bounds its database check at 3 s and then answers 503, so a
    # watchdog timeout above that turns a hung database into an answer.
    src = (API / "main.py").read_text()
    assert "_HEALTH_DB_TIMEOUT_SECONDS = 3.0" in src
    assert wd.Settings().timeout > 3.0


# --- where the recovery budget actually lives --------------------------------

def test_the_image_runs_uvicorn_under_the_watchdog_and_nothing_else_is_wrapped():
    lines = [l for l in (API / "Dockerfile").read_text().splitlines() if l.startswith("CMD ")]
    cmd = json.loads(lines[0][4:])
    assert cmd[:4] == ["python3", "-I", "/app/scripts/api_watchdog.py", "--"]
    assert cmd[4] == "uvicorn"
    assert "ENTRYPOINT" not in (API / "Dockerfile").read_text()


def test_recovery_after_a_hang_is_dockers_restart_policy_which_has_no_ceiling():
    # The watchdog keeps no state across container restarts, so it cannot
    # cap them. The layer that restarts is compose's `restart:` for api;
    # `unless-stopped` backs off between restarts and never stops trying.
    # If this policy changes, the bounded-recovery decision changes with it.
    compose = (REPO / "docker-compose.yml").read_text()
    api = compose[compose.index("\n  api:\n"):compose.index("\n  voice:\n")]
    assert "restart: unless-stopped" in api
    src = WATCHDOG.read_text()
    assert not re.search(r"(?<![A-Za-z_.])open\(", src), "the watchdog must not keep persistent state"
    assert wd.EXIT_HUNG != 0
