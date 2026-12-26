"""The local servers these tests start must listen without waiting on a name lookup.

`http.server.HTTPServer.server_bind` binds the port, then calls `socket.getfqdn(host)`
(a reverse name lookup), and only afterwards does `server_activate` call `listen()`.
Between those two steps the port is bound but nothing accepts: a client sees one
"connection refused" (before the bind) and then timeouts, not a refusal. On GitHub's
macos-15 runner that lookup took about 35 s, every time, so a test that allowed a few
seconds for its server to come up reported "the test server never came up" even though
the server was healthy, alive and silent (run 50726047259, evidence in
PLATFORM-DEPENDENT-FAILURES.md, section C).

The lookup is not under the test's control, so the test servers must not make it. These
tests make the lookup deliberately slow in the server process and require the server to
accept connections anyway. The three header-check tests exercise the same server shape
through their own `_serve`, so the header case is covered here too.
"""
import os
import runpy  # noqa: F401  (named in the child program below)
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.test_live_header_check_script import _free_port, _serve

_STUB = Path(__file__).resolve().parents[2] / "scripts" / "qualification" / "browser_journeys" / "model_stub.py"
SLOW_LOOKUP = "import socket, time\nsocket.getfqdn = lambda *a, **k: (time.sleep(30), 'slow.invalid')[1]\n"


def _accepts(port: int, within_s: float) -> bool:
    end = time.monotonic() + within_s
    while time.monotonic() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def test_the_model_stub_accepts_connections_while_a_name_lookup_is_slow(tmp_path):
    port = _free_port()
    program = (
        SLOW_LOOKUP
        + "import runpy, sys\n"
        + f"sys.argv = [{str(_STUB)!r}, {str(port)!r}, {str(tmp_path)!r}]\n"
        + f"runpy.run_path({str(_STUB)!r}, run_name='__main__')\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", program], env=dict(os.environ),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert _accepts(port, within_s=8), "the stub waited on a name lookup before it would accept connections"
    finally:
        proc.kill()
        proc.wait(timeout=5)


@pytest.mark.parametrize("mode", ["healthy", "intermediary", "regressed"])
def test_the_header_check_test_servers_accept_connections_while_a_name_lookup_is_slow(mode):
    port = _free_port()
    proc = _serve(mode, port, prelude=SLOW_LOOKUP, attempts=40)   # about 10 s allowed; the lookup takes 30 s
    proc.kill()
    proc.wait(timeout=5)
