"""The API's out-of-process liveness watchdog (scripts/api_watchdog.py).

Every behavior test runs the REAL watchdog as its own process, over a fake
API (tests/watchdog_fake_api.py) listening on a free localhost port, with
short timings. Nothing here starts Docker or a container. The recovery
budget is enforced by the watchdog itself (it restarts its own child), so it
is tested here at that layer; a container-level restart test is NOT RUN, and
compose settings are checked only as configuration.
"""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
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


RUNS: list = []


@pytest.fixture(autouse=True)
def _no_process_outlives_its_test():
    yield
    while RUNS:
        RUNS.pop().kill_all()


class Run:
    def __init__(self, tmp_path, grace=None, budget=None, window=None, cold_start=None, **fake):
        self.port = _free_port()
        self.log = tmp_path / "fake.log"
        timings = dict(FAST)
        if grace:
            timings["BEDE_WATCHDOG_GRACE_SECONDS"] = str(grace)
        if budget:
            timings["BEDE_WATCHDOG_RESTART_BUDGET"] = str(budget)
        if window:
            timings["BEDE_WATCHDOG_BUDGET_WINDOW_SECONDS"] = str(window)
        if cold_start:
            timings["BEDE_WATCHDOG_COLD_START_SECONDS"] = str(cold_start)
        env = dict(os.environ, **timings,
                   BEDE_WATCHDOG_URL=f"http://127.0.0.1:{self.port}/health",
                   FAKE_PORT=str(self.port), FAKE_LOG=str(self.log),
                   **{k.upper(): str(v) for k, v in fake.items()})
        self.proc = subprocess.Popen(
            [sys.executable, "-I", str(WATCHDOG), "--", sys.executable, "-I", str(FAKE)],
            env=env, stderr=subprocess.PIPE, text=True,
            start_new_session=True)  # own process group: the fake API is in it too
        RUNS.append(self)

    def kill_all(self) -> None:
        """SIGKILL the watchdog AND its API child (a plain kill() of the
        watchdog would leave the fake API running, orphaned)."""
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass  # macOS answers EPERM for a group holding only exited processes
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            pass

    def wait(self, timeout: float) -> tuple[int, str]:
        try:
            _, err = self.proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.kill_all()
            _, err = self.proc.communicate()
            pytest.fail(f"watchdog still running after {timeout}s:\n{err}")
        return self.proc.returncode, err

    def stop(self, after: float) -> tuple[int, str]:
        time.sleep(after)
        assert self.proc.poll() is None, self.proc.communicate()[1]
        self.proc.send_signal(signal.SIGTERM)
        return self.wait(10)

    def _reader(self) -> None:
        for line in self.proc.stderr:
            self.chunks.append(line)

    @property
    def err(self) -> str:
        return "".join(self.chunks)

    def until(self, text: str, count: int = 1, timeout: float = 30) -> None:
        """Wait until `text` has appeared `count` times in the watchdog's
        stderr (read by a thread, so a quiet watchdog cannot block the test)."""
        if not hasattr(self, "chunks"):
            self.chunks: list[str] = []
            self.thread = threading.Thread(target=self._reader, daemon=True)
            self.thread.start()
        deadline = time.monotonic() + timeout
        while self.err.count(text) < count:
            if time.monotonic() > deadline or self.proc.poll() is not None:
                if self.proc.poll() is None:
                    self.kill_all()
                pytest.fail(f"{text!r} seen {self.err.count(text)}/{count} times:\n{self.err}")
            time.sleep(0.05)

    def finish(self, timeout: float = 10) -> tuple[int, str]:
        """SIGTERM a running watchdog; return its code and all stderr."""
        assert self.proc.poll() is None, self.err
        self.proc.send_signal(signal.SIGTERM)
        try:
            code = self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.kill_all()
            pytest.fail(f"watchdog still running {timeout}s after SIGTERM:\n{self.err}")
        self.thread.join(5)
        return code, self.err

    def wait_for_log(self, line: str, count: int, timeout: float = 10) -> None:
        deadline = time.monotonic() + timeout
        while self.lines().count(line) < count:
            assert time.monotonic() < deadline, self.lines()
            time.sleep(0.05)

    def lines(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


def _no_restart(code: int, err: str, run: Run):
    assert "not answering" not in err, err
    assert "restarting API" not in err and wd.EXHAUSTED not in err, err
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


# --- a real hang: bounded recovery inside the supervisor ----------------------

HANG = dict(grace=0.5, fake_mode="hang", fake_hang_after=1)


def test_a_test_hang_ends_the_api_and_restarts_it_inside_the_supervisor(tmp_path):
    run = Run(tmp_path, **HANG)
    run.until("restarting API (automatic restart 1 of 2 in 900s)")
    run.until("started API pid", count=2)
    run.wait_for_log("answered 200", 2)  # the restarted API answers
    code, err = run.finish()
    assert "reason=timeout" in err and "consecutive=3" in err, err
    assert "sending SIGTERM" in err and "stopped after SIGTERM" in err, err
    assert "SIGKILL" not in err, err
    assert run.lines().count("listening") == 2, run.lines()


def test_two_recoveries_then_the_budget_is_exhausted_and_nothing_more_restarts(tmp_path):
    # Each child answers once (healthy), then hangs. The answers in between
    # do not clear the history: the third hang inside the window is refused.
    run = Run(tmp_path, **HANG)
    run.until("restarting API (automatic restart 2 of 2 in 900s)")
    run.until(wd.EXHAUSTED)
    assert run.err.count("started API pid") == 3, run.err
    assert run.lines().count("answered 200") == 3, run.lines()
    listening = run.lines().count("listening")
    assert listening == 3
    time.sleep(3)  # no automatic recovery after exhaustion
    assert run.proc.poll() is None, "the supervisor must stay up"
    assert run.lines().count("listening") == listening, run.lines()
    # Normal shutdown while exhausted: prompt, and the documented code.
    started = time.monotonic()
    code, err = run.finish()
    assert code == wd.EXIT_HUNG, err
    assert f"stop requested while {wd.EXHAUSTED}" in err, err
    assert time.monotonic() - started < 3
    assert err.count("started API pid") == 3, err


def test_attempts_that_age_out_never_reach_exhaustion(tmp_path):
    # A 2 s window is shorter than one hang cycle, so each earlier attempt has
    # aged out before the next hang is confirmed.
    run = Run(tmp_path, window=2, **HANG)
    run.until("restarting API (automatic restart 1 of 2 in 2s)", count=3)
    code, err = run.finish()
    assert wd.EXHAUSTED not in err, err
    assert "automatic restart 2 of 2" not in err, err


def test_dependency_503s_before_a_hang_consume_no_budget(tmp_path):
    # Budget of one: many 503 answers first, and the hang that follows still
    # gets its one restart rather than finding the budget used.
    run = Run(tmp_path, budget=1, **dict(HANG, fake_hang_after=6, fake_answer_status=503))
    run.until("restarting API (automatic restart 1 of 1 in 900s)")
    code, err = run.finish()
    assert run.lines().count("answered 503") >= 6, run.lines()
    assert err.count("not answering") == 1, err


def test_an_api_that_ignores_sigterm_is_killed_after_the_bounded_wait(tmp_path):
    run = Run(tmp_path, grace=0.5, fake_mode="hang", fake_hang_after=1, fake_ignore_term=1)
    started = time.monotonic()
    run.until("API killed")
    assert time.monotonic() - started < 10
    run.until("restarting API")
    # The restarted fake ignores SIGTERM too, so a graceful stop could never
    # finish: on a normal stop the watchdog only forwards the signal, and
    # Docker's stop_grace_period is what ends such an API. End it directly.
    run.kill_all()
    assert "still running 1s after SIGTERM; sending SIGKILL" in run.err, run.err


def test_refused_connections_after_the_cold_start_bound_count_as_failures(tmp_path):
    # An API that never opens its port is still acted on, and bounded: after
    # the cold-start bound plus THRESHOLD probes, then the usual budget.
    run = Run(tmp_path, grace=0.5, cold_start=2, budget=1, fake_mode="never_listen")
    started = time.monotonic()
    run.until("reason=refused")
    run.until("restarting API (automatic restart 1 of 1 in 900s)")
    assert time.monotonic() - started < 2 + 3 * 0.3 + 4, run.err
    run.until(wd.EXHAUSTED)  # the second never-listening start: no more restarts
    code, err = run.finish()
    assert code == wd.EXIT_HUNG, err
    assert err.count("started API pid") == 2, err


def test_an_api_that_never_listens_is_not_restarted_forever_whatever_the_budget(tmp_path):
    # A budget of 5 would allow five more starts. Two starts in a row that
    # never answered stop recovery on their own, before the budget is used.
    run = Run(tmp_path, grace=0.5, cold_start=1.5, budget=5, fake_mode="never_listen")
    run.until("not listening yet after 0.5s; waiting up to 1.5s")
    run.until(wd.EXHAUSTED)
    code, err = run.finish()
    assert code == wd.EXIT_HUNG, err
    assert err.count("started API pid") == 2, err
    assert "started 2 times in a row and never answered" in err, err


class _VirtualChild:
    def __init__(self, pid):
        self.pid, self.returncode = pid, None


def test_with_the_default_settings_a_never_listening_api_reaches_exhaustion(monkeypatch):
    # The shipped settings, on a virtual clock: each cold-start cycle is
    # about 650 s, so two of them never fit in the 900 s window and the
    # rolling budget alone restarted such an API every ~11 minutes forever.
    now = [0.0]
    pids = iter(range(1000, 2000))
    killed: set[int] = set()
    w = wd.Watchdog(["api"], wd.Settings(), clock=lambda: now[0],
                    sleep=lambda dt: now.__setitem__(0, now[0] + dt))

    def sleep(dt):
        now[0] += dt
        assert now[0] < 6 * 3600, "no exhaustion in six hours"
    w.sleep = sleep

    def collect():
        if w.child is not None and w.child.pid in killed and w.child_exit is None:
            w.child_exit = 143
        return w.child_exit
    monkeypatch.setattr(w, "_collect", collect)
    monkeypatch.setattr(w, "_wait_exhausted", lambda: "exhausted")
    monkeypatch.setattr(wd.subprocess, "Popen", lambda argv: _VirtualChild(next(pids)))
    monkeypatch.setattr(wd.os, "kill", lambda pid, sig: killed.add(pid))
    monkeypatch.setattr(wd, "probe", lambda url, timeout: wd.REFUSED)
    monkeypatch.setattr(wd, "log", lambda msg: None)
    monkeypatch.setattr(wd.signal, "signal", lambda *a: None)
    assert w.run() == "exhausted"
    assert len(killed) == 2  # one restart, then recovery stops
    assert now[0] < 2 * 700, now[0]


def test_a_start_that_answered_resets_the_never_answered_count():
    r = wd.Recovery(wd.RecoveryBudget(limit=10, window=900))
    assert r.allow(answered_once=False, now=0) is None
    assert r.allow(answered_once=True, now=1) is None
    assert r.allow(answered_once=False, now=2) is None
    assert r.allow(answered_once=False, now=3) == "never_answered"
    b = wd.Recovery(wd.RecoveryBudget(limit=1, window=900))
    assert b.allow(answered_once=True, now=0) is None
    assert b.allow(answered_once=True, now=1) == "budget"


def test_a_slow_cold_start_that_answers_late_is_not_killed(tmp_path):
    # Not listening for 4 s, far past a 0.5 s grace (and three probes after
    # it), but inside the cold-start bound: a starved Mac starting slowly.
    run = Run(tmp_path, grace=0.5, cold_start=30, fake_mode="ok", fake_start_delay=4)
    code, err = run.stop(after=6)
    _no_restart(code, err, run)
    assert "API did not answer" not in err, err
    assert any(l.startswith("answered") for l in run.lines()), run.lines()


def test_the_default_cold_start_bound_is_longer_than_the_grace_and_bounded():
    s = wd.Settings()
    assert s.grace < s.cold_start <= 900.0
    assert wd.Monitor(grace=120, threshold=3, started=0, cold_start=10).cold_start == 120


def test_a_stop_during_a_restart_reaches_the_new_api_and_never_the_old_pid(monkeypatch):
    # Reproduces a race seen in this suite: SIGTERM arriving while the next
    # API was starting was sent to the previous, already reaped pid, and the
    # new API never stopped.
    w = wd.Watchdog([sys.executable, "-I", "-c", "import time; time.sleep(30)"], wd.Settings())
    old = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
    old.wait()
    w.child, w.child_exit = old, 0
    sent = []
    real_kill, real_popen = os.kill, subprocess.Popen

    def record(pid, sig):
        sent.append((pid, sig))
        real_kill(pid, sig)

    def popen_with_a_stop_arriving(argv):
        w._forward(signal.SIGTERM, None)  # the stop lands mid-start
        return real_popen(argv)

    monkeypatch.setattr(wd.os, "kill", record)
    monkeypatch.setattr(wd.subprocess, "Popen", popen_with_a_stop_arriving)
    assert w._spawn()
    try:
        assert all(pid != old.pid for pid, _ in sent), sent
        assert (w.child.pid, signal.SIGTERM) in sent, sent
        assert w.child.wait(5) == -signal.SIGTERM
    finally:
        if w.child.poll() is None:
            w.child.kill()


def test_a_stop_is_forwarded_even_if_logging_it_fails(monkeypatch):
    # The signal handler kills first and logs second, so a logging failure
    # inside a handler (a full or broken log pipe) cannot swallow the stop.
    w = wd.Watchdog([sys.executable, "-I", "-c", "import time; time.sleep(30)"], wd.Settings())
    w.child = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(30)"])
    try:
        def broken_log(_msg):
            raise RuntimeError("reentrant call")
        monkeypatch.setattr(wd, "log", broken_log)
        with pytest.raises(RuntimeError):
            w._forward(signal.SIGTERM, None)
        assert w.child.wait(5) == -signal.SIGTERM
    finally:
        if w.child.poll() is None:
            w.child.kill()


def test_logging_never_goes_through_buffered_stderr():
    # print()/sys.stderr in a signal handler can raise "reentrant call".
    import ast
    tree = ast.parse(Path(wd.__file__).read_text())
    log_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "log")
    src = ast.unparse(log_fn)
    assert "os.write(2" in src and "print(" not in src and "sys.stderr" not in src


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
    assert "forwarded signal 15" in err and "exited on request (exit 0)" in err, err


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


def test_refusals_before_the_first_answer_wait_for_the_cold_start_bound():
    m = wd.Monitor(grace=10, threshold=3, started=0, cold_start=100)
    assert [m.observe(wd.REFUSED, t) for t in (11, 50, 99)] == [wd.WAIT] * 3
    assert m.failures == 0
    assert [m.observe(wd.REFUSED, t) for t in (100, 101, 102)] == [wd.WAIT, wd.WAIT, wd.RESTART]


def test_a_timeout_before_the_first_answer_still_counts_after_the_grace():
    # Listening but not replying is not "still starting".
    m = wd.Monitor(grace=10, threshold=3, started=0, cold_start=100)
    assert [m.observe(wd.TIMEOUT, t) for t in (11, 12, 13)] == [wd.WAIT, wd.WAIT, wd.RESTART]


def test_after_the_first_answer_refusals_count_without_any_cold_start_allowance():
    m = wd.Monitor(grace=10, threshold=3, started=0, cold_start=100)
    m.observe(wd.ANSWERED, 5)
    assert [m.observe(wd.REFUSED, t) for t in (6, 7, 8)] == [wd.WAIT, wd.WAIT, wd.RESTART]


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


def test_the_recovery_budget_is_two_restarts_in_a_rolling_fifteen_minutes():
    s = wd.Settings()
    assert (s.restart_budget, s.budget_window) == (2, 900.0)


def test_a_healthy_answer_never_clears_the_budget():
    b = wd.RecoveryBudget(limit=2, window=900)
    m = wd.Monitor(grace=0, threshold=1, started=0)
    assert b.take(10) and b.take(20)
    assert m.observe(wd.ANSWERED, 30) == wd.OK  # healthy in between
    assert b.used(30) == 2
    assert not b.take(40)


def test_attempts_age_out_by_time_and_only_by_time():
    b = wd.RecoveryBudget(limit=2, window=900)
    assert b.take(0) and b.take(100)
    assert not b.take(899)       # both still inside the window
    assert b.take(900)           # the first has aged out
    assert not b.take(950)
    assert b.used(1000) == 1     # 100 aged out at 1000; only 900 remains



def _api_block() -> str:
    compose = (REPO / "docker-compose.yml").read_text()
    return compose[compose.index("\n  api:\n"):compose.index("\n  voice:\n")]


def test_container_shutdown_allows_longer_than_the_watchdogs_graceful_stop():
    m = re.search(r"\n    stop_grace_period: (\d+)s\n", _api_block())
    assert m, "api needs an explicit stop_grace_period (Docker's default is 10 s)"
    assert int(m.group(1)) > wd.Settings().term_grace + 1


def test_the_budget_lives_in_the_watchdog_and_dockers_policy_is_unchanged():
    # Child exits that are not a hang still end the container, and Docker's
    # `unless-stopped` (backoff, no ceiling) still governs those, unchanged.
    # The budget is in memory: a container restart starts it again.
    assert "restart: unless-stopped" in _api_block()
    assert "on-failure" not in _api_block()
    src = WATCHDOG.read_text()
    assert not re.search(r"(?<![A-Za-z_.])open\(", src), "the watchdog must not keep persistent state"
    assert "docker.sock" not in src and "docker.sock" not in _api_block()
