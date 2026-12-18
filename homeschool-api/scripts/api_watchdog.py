#!/usr/bin/env python3
"""Out-of-process liveness watchdog for the API (the image's start command).

Why a separate process: Docker's HEALTHCHECK only marks a container
unhealthy; it never restarts one that is still running. And a check inside
the API cannot see the API's own event loop hang, because it runs on that
loop. This program starts uvicorn as its child, asks the child's /health on
localhost from outside, and if the child stops answering at all it ends the
child and exits non-zero, so the container exits and Docker's existing
`restart: unless-stopped` starts it again.

What counts as alive: ANY HTTP response. /health answers 503 when the
database is unreachable (main.py bounds that check at 3 s) and 200 whatever
the model's state, so a stopped Ollama or database never triggers a restart
here. Only "no answer within the time limit", a refused connection after the
startup grace period, or a broken connection counts, and only when it
happens THRESHOLD times in a row.

What this does NOT do: limit how many times Docker restarts the container.
Every counter here starts again with the container. Docker's restart policy
(`unless-stopped`) backs off between restarts but has no ceiling.

Standard library only; logs reason codes and numbers, never request or
response content. Settings (environment, seconds unless noted):
  BEDE_WATCHDOG_URL                  default http://127.0.0.1:8000/health
  BEDE_WATCHDOG_GRACE_SECONDS        120  startup grace before failures count
  BEDE_WATCHDOG_INTERVAL_SECONDS     15
  BEDE_WATCHDOG_TIMEOUT_SECONDS      10   per request (above /health's 3 s DB bound)
  BEDE_WATCHDOG_THRESHOLD            3    consecutive failures (count)
  BEDE_WATCHDOG_TERM_GRACE_SECONDS   20   after SIGTERM, before SIGKILL
"""
from __future__ import annotations

import http.client
import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

ANSWERED, REFUSED, TIMEOUT, BROKEN = "answered", "refused", "timeout", "broken"
OK, WAIT, RESTART = "ok", "wait", "restart"
EXIT_HUNG = 70
EXIT_USAGE = 64
TICK = 0.2


def log(msg: str) -> None:
    print(f"bede-watchdog: {msg}", file=sys.stderr, flush=True)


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
    interval: float = 15.0
    timeout: float = 10.0
    threshold: int = 3
    term_grace: float = 20.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            url=os.environ.get("BEDE_WATCHDOG_URL", cls.url),
            grace=_number("BEDE_WATCHDOG_GRACE_SECONDS", cls.grace),
            interval=_number("BEDE_WATCHDOG_INTERVAL_SECONDS", cls.interval),
            timeout=_number("BEDE_WATCHDOG_TIMEOUT_SECONDS", cls.timeout),
            threshold=max(1, int(_number("BEDE_WATCHDOG_THRESHOLD", cls.threshold))),
            term_grace=_number("BEDE_WATCHDOG_TERM_GRACE_SECONDS", cls.term_grace),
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
    ignored until the grace period has passed (a slow start is not a hang)."""

    def __init__(self, grace: float, threshold: int, started: float):
        self.grace, self.threshold, self.started = grace, threshold, started
        self.answered_once = False
        self.failures = 0
        self.last = ""

    def observe(self, result: str, now: float) -> str:
        if result == ANSWERED:
            self.answered_once = True
            self.failures = 0
            return OK
        self.last = result
        if not self.answered_once and now - self.started < self.grace:
            return WAIT
        self.failures += 1
        return RESTART if self.failures >= self.threshold else WAIT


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

    def _forward(self, signum, _frame) -> None:
        self.stopping = True
        if self.child is not None and self.child_exit is None:
            log(f"forwarding signal {signum} to API pid {self.child.pid}")
            try:
                os.kill(self.child.pid, signum)
            except ProcessLookupError:
                pass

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

    def _stop_hung_child(self, reason: str, failures: int) -> int:
        pid = self.child.pid
        log(f"API pid {pid} not answering (reason={reason}, consecutive={failures}); sending SIGTERM")
        os.kill(pid, signal.SIGTERM)
        if self._wait_for_child(self.s.term_grace):
            log(f"API stopped after SIGTERM (exit {self.child_exit}); exiting {EXIT_HUNG} so Docker restarts the container")
        else:
            log(f"API still running {self.s.term_grace:g}s after SIGTERM; sending SIGKILL")
            os.kill(pid, signal.SIGKILL)
            while self._collect() is None:
                self.sleep(TICK)
            log(f"API killed; exiting {EXIT_HUNG} so Docker restarts the container")
        return EXIT_HUNG

    def run(self) -> int:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, self._forward)
        try:
            self.child = subprocess.Popen(self.argv)
        except OSError as exc:
            log(f"could not start the API ({type(exc).__name__})")
            return 127
        log(f"started API pid {self.child.pid}; grace {self.s.grace:g}s, every {self.s.interval:g}s, "
            f"timeout {self.s.timeout:g}s, stop after {self.s.threshold} consecutive failures")
        monitor = Monitor(self.s.grace, self.s.threshold, self.clock())
        next_probe = self.clock() + min(self.s.interval, self.s.grace)
        while True:
            code = self._collect()
            if code is not None:
                how = "on request" if self.stopping else "on its own"
                log(f"API exited {how} (exit {code})")
                return code
            if not self.stopping and self.clock() >= next_probe:
                result = probe(self.s.url, self.s.timeout)
                action = monitor.observe(result, self.clock())
                if action == RESTART and not self.stopping and self._collect() is None:
                    return self._stop_hung_child(monitor.last, monitor.failures)
                if action == WAIT and monitor.failures:
                    log(f"API did not answer (reason={result}, consecutive={monitor.failures}/{self.s.threshold})")
                next_probe = self.clock() + self.s.interval
            self.sleep(TICK)


def main(argv: list[str]) -> int:
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    if not argv:
        log("usage: api_watchdog.py -- <command> [args...]")
        return EXIT_USAGE
    return Watchdog(argv, Settings.from_env()).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
