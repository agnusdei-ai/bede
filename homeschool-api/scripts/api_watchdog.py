#!/usr/bin/env python3
"""Out-of-process liveness watchdog for the API (the image's start command).

Why a separate process: Docker's HEALTHCHECK only marks a container
unhealthy; it never restarts one that is still running. And a check inside
the API cannot see the API's own event loop hang, because it runs on that
loop. This program starts uvicorn as its child, asks the child's /health on
localhost from outside, and if the child stops answering at all it ends the
child and starts it again itself, inside the same container.

What counts as alive: ANY HTTP response. /health answers 503 when the
database is unreachable (main.py bounds that check at 3 s) and 200 whatever
the model's state, so a stopped Ollama or database never triggers a restart
here. Only "no answer within the time limit", a refused connection after the
startup grace period, or a broken connection counts, and only when it
happens THRESHOLD times in a row.

A slow cold start is not a hang. Before the API has answered once, a REFUSED
connection means nothing is listening yet: uvicorn runs the app's startup
(database, encryption, voice model warm-up) before it opens its port, and on
a starved Mac that can take longer than GRACE. Refusals before the first
answer therefore count only once COLD_START has passed (600 s by default),
so a start that is merely slow is never ended and never spends the restart
budget. Anything else before the first answer (a timeout or a broken
connection: something is listening and not replying) counts after GRACE, as
before. The rule stays bounded: after COLD_START, the next THRESHOLD refused
probes end a start that never listened (about COLD_START + (THRESHOLD-1) x
INTERVAL, 630 s by default). Such a start gets one more try, and if the
restarted API also ends without ever answering, recovery stops there
(`recovery_budget_exhausted`, below). That is a rule of its own, not the
rolling budget: two 650 s cold-start cycles do not fit in one 15 minute
window, so the budget alone would let an API that never listens be
restarted about every eleven minutes forever. Once the API has answered,
neither grace applies.

Recovery budget: at most RESTART_BUDGET automatic restarts in any rolling
BUDGET_WINDOW (2 in 15 minutes), and never a restart after two starts in a
row that each ended without answering once. An answer does NOT clear the
history; attempts only age out with time. On the next confirmed hang inside
the window (or the second never-answering start) the child is ended,
`recovery_budget_exhausted` is logged, and this supervisor stays up with no
API and no further attempts: the container stays running (its HEALTHCHECK
reports it unhealthy) until someone restarts Bede deliberately.

What the budget does NOT cover: it is held in memory, so a container or
supervisor restart starts it again. It bounds hang recovery done by this
watchdog, not every possible crash loop. An API that exits on its own still
ends this process with the API's code, and Docker's existing
`restart: unless-stopped` (backoff, no ceiling) decides what happens next,
exactly as before this watchdog existed.

Standard library only; logs reason codes and numbers, never request or
response content. Settings (environment, seconds unless noted):
  BEDE_WATCHDOG_URL                  default http://127.0.0.1:8000/health
  BEDE_WATCHDOG_GRACE_SECONDS        120  startup grace before failures count
  BEDE_WATCHDOG_COLD_START_SECONDS   600  before the first answer, how long a
                                          refused connection (not listening
                                          yet) is a slow start, not a failure;
                                          never less than GRACE
  BEDE_WATCHDOG_INTERVAL_SECONDS     15
  BEDE_WATCHDOG_TIMEOUT_SECONDS      10   per request (above /health's 3 s DB bound)
  BEDE_WATCHDOG_THRESHOLD            3    consecutive failures (count)
  BEDE_WATCHDOG_TERM_GRACE_SECONDS   20   after SIGTERM, before SIGKILL
  BEDE_WATCHDOG_RESTART_BUDGET       2    automatic restarts (count) ...
  BEDE_WATCHDOG_BUDGET_WINDOW_SECONDS 900 ... in this rolling window
docker-compose.yml's api `stop_grace_period` must stay above TERM_GRACE, so a
`docker compose stop` that arrives mid-recovery lets this finish its own stop.
"""
from __future__ import annotations

import http.client
import os
import signal
import socket
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urlsplit

ANSWERED, REFUSED, TIMEOUT, BROKEN = "answered", "refused", "timeout", "broken"
OK, WAIT, RESTART = "ok", "wait", "restart"
EXIT_HUNG = 70          # stopped while the recovery budget was exhausted
EXHAUSTED = "recovery_budget_exhausted"
EXIT_USAGE = 64
TICK = 0.2


def log(msg: str) -> None:
    # os.write, not print: this also runs inside signal handlers, and a
    # buffered stderr write interrupted by a signal raises "reentrant call"
    # if the handler prints too.
    data = f"bede-watchdog: {msg}\n".encode("utf-8", "replace")
    try:
        while data:
            data = data[os.write(2, data):]
    except OSError:
        pass


def _number(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, default))
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class Settings:
    url: str = "http://127.0.0.1:8000/health"
    grace: float = 120.0
    cold_start: float = 600.0
    interval: float = 15.0
    timeout: float = 10.0
    threshold: int = 3
    term_grace: float = 20.0
    restart_budget: int = 2
    budget_window: float = 900.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            url=os.environ.get("BEDE_WATCHDOG_URL", cls.url),
            grace=_number("BEDE_WATCHDOG_GRACE_SECONDS", cls.grace),
            cold_start=_number("BEDE_WATCHDOG_COLD_START_SECONDS", cls.cold_start),
            interval=_number("BEDE_WATCHDOG_INTERVAL_SECONDS", cls.interval),
            timeout=_number("BEDE_WATCHDOG_TIMEOUT_SECONDS", cls.timeout),
            threshold=max(1, int(_number("BEDE_WATCHDOG_THRESHOLD", cls.threshold))),
            term_grace=_number("BEDE_WATCHDOG_TERM_GRACE_SECONDS", cls.term_grace),
            restart_budget=max(1, int(_number("BEDE_WATCHDOG_RESTART_BUDGET", cls.restart_budget))),
            budget_window=_number("BEDE_WATCHDOG_BUDGET_WINDOW_SECONDS", cls.budget_window),
        )


def probe(url: str, timeout: float) -> str:
    """One GET. Any HTTP status is ANSWERED; the body is never read."""
    parts = urlsplit(url)
    conn = http.client.HTTPConnection(parts.hostname or "127.0.0.1", parts.port or 80, timeout=timeout)
    try:
        conn.request("GET", parts.path or "/", headers={"User-Agent": "bede-watchdog"})
        conn.getresponse()
        return ANSWERED
    except ConnectionRefusedError:
        return REFUSED
    except (socket.timeout, TimeoutError):
        return TIMEOUT
    except (OSError, http.client.HTTPException):
        return BROKEN
    finally:
        conn.close()


class Monitor:
    """Decides from probe results. Failures before the first answer are
    ignored until the grace period has passed, and refused connections before
    the first answer (nothing listening yet) until cold_start has passed: a
    slow start is not a hang. cold_start is never shorter than grace."""

    def __init__(self, grace: float, threshold: int, started: float, cold_start: float | None = None):
        self.grace, self.threshold, self.started = grace, threshold, started
        self.cold_start = max(grace, cold_start if cold_start is not None else grace)
        self.answered_once = False
        self.failures = 0
        self.last = ""

    def observe(self, result: str, now: float) -> str:
        if result == ANSWERED:
            self.answered_once = True
            self.failures = 0
            return OK
        self.last = result
        if not self.answered_once:
            starting_for = now - self.started
            if starting_for < self.grace:
                return WAIT
            if result == REFUSED and starting_for < self.cold_start:
                # Not listening yet: still starting. It also breaks any run of
                # timeouts, so only consecutive failures ever count.
                self.failures = 0
                return WAIT
        self.failures += 1
        return RESTART if self.failures >= self.threshold else WAIT


class RecoveryBudget:
    """At most `limit` attempts in any rolling `window` seconds. Attempts
    age out by time only; nothing else clears them. The window is half-open:
    an attempt exactly `window` seconds old no longer counts, so attempts at
    0 s and 100 s allow another at 900 s."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.attempts: deque[float] = deque()

    def _age_out(self, now: float) -> None:
        while self.attempts and now - self.attempts[0] >= self.window:
            self.attempts.popleft()

    def take(self, now: float) -> bool:
        """Record one attempt if the window allows it."""
        self._age_out(now)
        if len(self.attempts) >= self.limit:
            return False
        self.attempts.append(now)
        return True

    def used(self, now: float) -> int:
        self._age_out(now)
        return len(self.attempts)


class Recovery:
    """Whether a stopped API is started again. Two limits: the rolling
    budget, and no further start after NEVER_ANSWERED_LIMIT starts in a row
    that each ended without answering once (an API that never opens its
    port: its cold-start cycles are too long for the rolling window to ever
    fill). Any start that answered resets that count."""

    NEVER_ANSWERED_LIMIT = 2

    def __init__(self, budget: RecoveryBudget):
        self.budget = budget
        self.never_answered = 0

    def allow(self, answered_once: bool, now: float) -> str | None:
        """None to restart (one budget attempt taken), else why not."""
        self.never_answered = 0 if answered_once else self.never_answered + 1
        if self.never_answered >= self.NEVER_ANSWERED_LIMIT:
            return "never_answered"
        if not self.budget.take(now):
            return "budget"
        return None


def exit_code_of(status: int) -> int:
    """A wait status as a shell exit code (128 + signal for a signalled child)."""
    if os.WIFSIGNALED(status):
        return 128 + os.WTERMSIG(status)
    return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 1


class Watchdog:
    def __init__(self, argv: list[str], settings: Settings, clock=time.monotonic, sleep=time.sleep):
        self.argv, self.s, self.clock, self.sleep = argv, settings, clock, sleep
        self.child: subprocess.Popen | None = None
        self.child_exit: int | None = None
        self.stopping = False
        self.signalled = False

    def _forward(self, signum, _frame) -> None:
        self.stopping = True
        if self.child is not None and self.child_exit is None:
            pid = self.child.pid
            self.signalled = True
            try:
                os.kill(pid, signum)  # first: nothing below may stop the stop
            except ProcessLookupError:
                pass
            log(f"forwarded signal {signum} to API pid {pid}")

    def _collect(self) -> int | None:
        """Reap every exited child without blocking: the API child (its code
        is recorded) and, as PID 1 in a container, any re-parented orphan."""
        while True:
            try:
                pid, status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                break
            if pid == 0:
                break
            if self.child is not None and pid == self.child.pid:
                self.child_exit = exit_code_of(status)
                self.child.returncode = self.child_exit  # keep Popen from waiting again
        return self.child_exit

    def _wait_for_child(self, seconds: float) -> bool:
        deadline = self.clock() + seconds
        while self.clock() < deadline:
            if self._collect() is not None:
                return True
            self.sleep(TICK)
        return self._collect() is not None

    def _stop_hung_child(self, reason: str, failures: int) -> None:
        """SIGTERM the owned child, wait term_grace, SIGKILL if needed, reap."""
        pid = self.child.pid
        log(f"API pid {pid} not answering (reason={reason}, consecutive={failures}); sending SIGTERM")
        os.kill(pid, signal.SIGTERM)
        if self._wait_for_child(self.s.term_grace):
            log(f"API stopped after SIGTERM (exit {self.child_exit})")
        else:
            log(f"API still running {self.s.term_grace:g}s after SIGTERM; sending SIGKILL")
            os.kill(pid, signal.SIGKILL)
            while self._collect() is None:
                self.sleep(TICK)
            log("API killed")

    def _spawn(self) -> bool:
        # Forget the previous (already reaped) child BEFORE starting the next,
        # so a stop signal arriving meanwhile is never sent to its stale pid.
        self.child = None
        self.child_exit = None
        self.signalled = False
        try:
            child = subprocess.Popen(self.argv)
        except OSError as exc:
            log(f"could not start the API ({type(exc).__name__})")
            return False
        self.child = child
        log(f"started API pid {child.pid}; grace {self.s.grace:g}s (not listening yet: "
            f"{max(self.s.grace, self.s.cold_start):g}s), every {self.s.interval:g}s, "
            f"timeout {self.s.timeout:g}s, stop after {self.s.threshold} consecutive failures")
        if self.stopping and not self.signalled:
            # A stop arrived while it was starting: pass it on now.
            log(f"stop arrived during start; forwarding signal {signal.SIGTERM.value} to API pid {child.pid}")
            self.signalled = True
            os.kill(child.pid, signal.SIGTERM)
        return True

    def _wait_exhausted(self) -> int:
        """No API and no further attempts; stay up until asked to stop."""
        while not self.stopping:
            self._collect()  # orphans only; there is no API child
            self.sleep(TICK)
        log(f"stop requested while {EXHAUSTED}; exiting {EXIT_HUNG}")
        return EXIT_HUNG

    def run(self) -> int:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, self._forward)
        budget = RecoveryBudget(self.s.restart_budget, self.s.budget_window)
        recovery = Recovery(budget)
        if not self._spawn():
            return 127
        while True:
            monitor = Monitor(self.s.grace, self.s.threshold, self.clock(), self.s.cold_start)
            next_probe = self.clock() + min(self.s.interval, self.s.grace)
            hung = False
            said_not_listening = False
            while not hung:
                code = self._collect()
                if code is not None:
                    how = "on request" if self.stopping else "on its own"
                    log(f"API exited {how} (exit {code})")
                    return code
                if not self.stopping and self.clock() >= next_probe:
                    result = probe(self.s.url, self.s.timeout)
                    action = monitor.observe(result, self.clock())
                    if action == RESTART and not self.stopping and self._collect() is None:
                        self._stop_hung_child(monitor.last, monitor.failures)
                        hung = True
                        continue
                    if action == WAIT and monitor.failures:
                        log(f"API did not answer (reason={result}, consecutive={monitor.failures}/{self.s.threshold})")
                    elif (result == REFUSED and not monitor.answered_once and not said_not_listening
                          and self.clock() - monitor.started >= monitor.grace):
                        said_not_listening = True
                        log(f"API not listening yet after {monitor.grace:g}s; waiting up to "
                            f"{monitor.cold_start:g}s for it to start")
                    next_probe = self.clock() + self.s.interval
                self.sleep(TICK)
            if self.stopping:
                log(f"stop requested during recovery; API exit {self.child_exit}")
                return self.child_exit
            window = f"{self.s.budget_window:g}s"
            refused = recovery.allow(monitor.answered_once, self.clock())
            if refused is not None:
                why = (f"the API was started {Recovery.NEVER_ANSWERED_LIMIT} times in a row and "
                       "never answered" if refused == "never_answered" else
                       f"{self.s.restart_budget} automatic restarts already used in the last {window}")
                log(f"{EXHAUSTED}: {why}; not restarting the API. Restart Bede to recover "
                    "(choose Install again in Bede Setup, or restart Docker).")
                self.child = None
                return self._wait_exhausted()
            log(f"restarting API (automatic restart {budget.used(self.clock())} of "
                f"{self.s.restart_budget} in {window})")
            if not self._spawn():
                return 127


def main(argv: list[str]) -> int:
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    if not argv:
        log("usage: api_watchdog.py -- <command> [args...]")
        return EXIT_USAGE
    return Watchdog(argv, Settings.from_env()).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
