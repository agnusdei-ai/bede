"""DIAGNOSTIC ONLY. Lives on the throwaway branch claude/platform-check-macos15; never for merge.

What it is for: on the macOS 15 runner two groups of tests failed because a child Python server
"never came up" (3 header-check tests) or never accepted the request (the stub-delay test, whose
readiness loop falls through silently and then times out). Both started the child with stdout and
stderr sent to /dev/null, so the reason was thrown away. This module records, for each child
server: the launch (argv with the code body replaced by its hash, working directory, a short
allow-list of environment names), the child's stdout and stderr from process creation, every
readiness attempt, whether the process was alive, and what owned the port; plus a few control
measurements (how long a child Python takes to start, whether loopback works inside one process,
whether a minimal child listener is reachable from its parent). It never records the full
environment, credentials, license keys or learner data.

The report is printed by conftest.pytest_terminal_summary, so it appears on success and failure.
"""
import hashlib
import os
import platform
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

RECORDS: list = []
_HANDLES: dict = {}
_T0 = time.monotonic()
_CONTROLS_DONE = False

# Names only: nothing that can hold a secret.
ENV_ALLOW = ("PATH", "TMPDIR", "PYTHONPATH", "VIRTUAL_ENV", "pythonLocation", "LANG", "LC_ALL",
             "PYTHONDONTWRITEBYTECODE", "PYTHONUNBUFFERED", "STUB_BIND", "STUB_NONSTREAM_DELAY_S",
             "CI", "RUNNER_OS", "RUNNER_ARCH", "ImageOS", "ImageVersion")


def rec(kind: str, **fields) -> None:
    RECORDS.append({"kind": kind, "t": round(time.monotonic() - _T0, 3), **fields})


def _env_subset(env) -> dict:
    env = os.environ if env is None else env
    return {k: env[k] for k in ENV_ALLOW if k in env}


def _run(cmd, timeout=10) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (p.stdout + p.stderr).strip()[:1500]
    except Exception as e:  # noqa: BLE001 - a diagnostic must never raise
        return f"{type(e).__name__}: {e}"


def _tail(path: Path, n: int = 4000) -> str:
    try:
        return path.read_bytes()[:n].decode("utf-8", "replace")
    except OSError as e:
        return f"<unreadable: {e}>"


def count_lines(path) -> "int | None":
    try:
        return len(Path(path).read_text(encoding="utf-8").splitlines())
    except OSError:
        return None


def _spawn_cost(label: str, code: str) -> dict:
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    return {label: round(time.monotonic() - t0, 3), f"{label}_rc": p.returncode}


def _in_process_loopback() -> dict:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    t0 = time.monotonic()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            result = "connected"
    except OSError as e:
        result = f"{type(e).__name__} errno={e.errno}"
    finally:
        srv.close()
    return {"result": result, "seconds": round(time.monotonic() - t0, 3), "port": port}


_CHILD_LISTENER = (
    "import socket,time\n"
    "s=socket.socket();s.bind(('127.0.0.1',0));s.listen(5)\n"
    "print(s.getsockname()[1],flush=True)\n"
    "s.settimeout(1.0);end=time.time()+10\n"
    "while time.time()<end:\n"
    "    try:\n"
    "        c,_=s.accept();c.close();print('accepted',flush=True)\n"
    "    except socket.timeout:\n"
    "        pass\n"
)


def _child_listener_reachable() -> dict:
    """A minimal child that only listens: is it reachable from its parent?"""
    t0 = time.monotonic()
    p = subprocess.Popen([sys.executable, "-c", _CHILD_LISTENER], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    lines: list = []

    def reader():
        for line in p.stdout:
            lines.append((round(time.monotonic() - t0, 3), line.strip()))

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    deadline = time.monotonic() + 15
    while not lines and time.monotonic() < deadline and p.poll() is None:
        time.sleep(0.05)
    out = {"child_printed_port_after_s": lines[0][0] if lines else None, "child_exit": p.poll()}
    if lines:
        port = int(lines[0][1])
        c0 = time.monotonic()
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=3):
                out["parent_connect"] = "connected"
        except OSError as e:
            out["parent_connect"] = f"{type(e).__name__} errno={e.errno}"
        out["parent_connect_seconds"] = round(time.monotonic() - c0, 3)
        time.sleep(1.5)
        out["child_saw_connection"] = any(x[1] == "accepted" for x in lines)
    else:
        out["child_stderr"] = (p.stderr.read() if p.poll() is not None else "<child still running>")[:1500]
    p.kill()
    return out


def _timed(label, fn):
    t0 = time.monotonic()
    try:
        value = repr(fn())[:120]
    except Exception as e:  # noqa: BLE001
        value = f"{type(e).__name__}: {e}"
    return {label: {"seconds": round(time.monotonic() - t0, 3), "value": value}}


def _name_lookup_costs() -> dict:
    """Measure what HTTPServer.server_bind does between bind and listen."""
    import http.server
    import socketserver
    out = {}
    out.update(_timed("gethostname", socket.gethostname))
    out.update(_timed("gethostbyaddr_127.0.0.1", lambda: socket.gethostbyaddr("127.0.0.1")))
    out.update(_timed("getfqdn_127.0.0.1", lambda: socket.getfqdn("127.0.0.1")))
    out.update(_timed("getfqdn_127.0.0.1_second_call", lambda: socket.getfqdn("127.0.0.1")))

    def stock():
        s = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
        s.server_close()

    class NoLookup(http.server.HTTPServer):
        def server_bind(self):
            socketserver.TCPServer.server_bind(self)
            self.server_name, self.server_port = self.server_address[:2]

    def nolookup():
        s = NoLookup(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
        s.server_close()

    out.update(_timed("construct_stock_HTTPServer", stock))
    out.update(_timed("construct_HTTPServer_without_lookup", nolookup))
    return out


def ensure_controls() -> None:
    global _CONTROLS_DONE
    if _CONTROLS_DONE:
        return
    _CONTROLS_DONE = True
    host = {"platform": platform.platform(), "machine": platform.machine(),
            "python": sys.version.split()[0], "executable": sys.executable, "cwd": os.getcwd(),
            "cpu_count": os.cpu_count(), "loadavg": [round(x, 2) for x in os.getloadavg()],
            "env": _env_subset(None)}
    if sys.platform == "darwin":
        fw = "/usr/libexec/ApplicationFirewall/socketfilterfw"
        host["firewall_global_state"] = _run([fw, "--getglobalstate"])
        host["firewall_block_all"] = _run([fw, "--getblockall"])
        host["firewall_stealth"] = _run([fw, "--getstealthmode"])
        host["sw_vers"] = _run(["sw_vers"])
    rec("host", **host)
    spawn = {}
    spawn.update(_spawn_cost("child_python_pass_s", "pass"))
    spawn.update(_spawn_cost("child_python_import_http_server_s",
                             "from http.server import HTTPServer, BaseHTTPRequestHandler"))
    rec("control-child-start-cost", **spawn)
    rec("control-name-lookup-costs", **_name_lookup_costs())
    rec("control-in-process-loopback", **_in_process_loopback())
    rec("control-child-listener-reachable-from-parent", **_child_listener_reachable())


def launch(label: str, argv: list, *, cwd=None, env=None, port=None) -> dict:
    ensure_controls()
    d = Path(tempfile.mkdtemp(prefix="diag-", dir="/tmp"))
    out, err = open(d / "stdout.txt", "wb"), open(d / "stderr.txt", "wb")
    shown, code_info = [], None
    for i, a in enumerate(argv):
        if i > 0 and argv[i - 1] == "-c":
            code_info = {"sha256": hashlib.sha256(a.encode()).hexdigest(), "chars": len(a)}
            shown.append("<code>")
        else:
            shown.append(a)
    t0 = time.monotonic()
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=out, stderr=err)
    h = {"label": label, "proc": proc, "t0": t0, "dir": d, "out": out, "err": err, "port": port}
    _HANDLES[proc.pid] = h
    rec("launch", label=label, argv=shown, code=code_info, cwd=cwd or os.getcwd(),
        env=_env_subset(env), pid=proc.pid, port=port,
        loadavg=[round(x, 2) for x in os.getloadavg()])
    return h


def wait_ready(h: dict, *, attempts: int, sleep_s: float, connect_timeout: float) -> bool:
    """The tests' own readiness loop, unchanged in what it waits for, but recorded."""
    rows = []
    for i in range(attempts):
        a0 = time.monotonic()
        try:
            with socket.create_connection(("127.0.0.1", h["port"]), timeout=connect_timeout):
                outcome = "ok"
        except OSError as e:
            outcome = f"{type(e).__name__} errno={e.errno}"
        rows.append((i, round(a0 - h["t0"], 3), round(time.monotonic() - a0, 3), outcome,
                     h["proc"].poll()))
        if outcome == "ok":
            break
        time.sleep(sleep_s)
    counts: dict = {}
    for r in rows:
        counts[r[3]] = counts.get(r[3], 0) + 1
    ok = rows[-1][3] == "ok"
    rec("readiness", label=h["label"], ok=ok, attempts=len(rows), outcome_counts=counts,
        first_rows=rows[:3], last_rows=rows[-3:], total_s=round(time.monotonic() - h["t0"], 3),
        exit_status=h["proc"].poll(),
        window={"attempts": attempts, "sleep_s": sleep_s, "connect_timeout_s": connect_timeout})
    return ok


def explain_failure(h: dict, extended_s: float = 30.0) -> None:
    """The readiness window ran out. Keep watching, and record what the child and the port look like."""
    proc, late = h["proc"], None
    e0 = time.monotonic()
    while time.monotonic() - e0 < extended_s and proc.poll() is None:
        try:
            socket.create_connection(("127.0.0.1", h["port"]), timeout=1).close()
            late = round(time.monotonic() - h["t0"], 3)
            break
        except OSError:
            time.sleep(0.5)
    rec("late-readiness", label=h["label"], came_up_after_s=late, alive=proc.poll() is None,
        exit_status=proc.poll(), watched_extra_s=round(time.monotonic() - e0, 3))
    rec("port-owner", label=h["label"], lsof=_run(["lsof", "-nP", f"-iTCP:{h['port']}"]))
    finish(proc)


def finish(proc) -> None:
    h = _HANDLES.get(proc.pid)
    if not h:
        return
    h["out"].flush()
    h["err"].flush()
    rec("child-final", label=h["label"], alive=proc.poll() is None, exit_status=proc.poll(),
        stdout=_tail(h["dir"] / "stdout.txt"), stderr=_tail(h["dir"] / "stderr.txt"))
