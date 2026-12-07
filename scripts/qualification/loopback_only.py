#!/usr/bin/env python3
"""Run a measurement script with every non-loopback connection refused.

    python3 -I scripts/qualification/loopback_only.py <script.py> [args...]

Installs a Python audit hook before the script is loaded, then runs it as
``__main__`` with its own arguments. From then on, in this process:

  * a name lookup for anything but a loopback name is refused, and
  * a TCP or UDP connect or send to anything but a loopback address is
    refused (Unix sockets are allowed).

Each refusal raises PermissionError in the script, and is appended to the
file named by ``LOOPBACK_ONLY_LOG`` (destination only, never data) so the
evidence shows what was tried.

This is enforcement for this one Python process, at the socket calls Python
itself makes. It does not cover other processes (the model server, the
runner's own agent, the operating system's resolver), native code that opens
sockets without going through Python, or an event loop that bypasses
Python's socket module (uvloop; the measurement scripts use the standard
asyncio loop). The workflow states those limits next to the run.
"""
from __future__ import annotations

import ipaddress
import os
import runpy
import socket
import sys
import time

_LOOPBACK_NAMES = {"localhost", "ip6-localhost", "ip6-loopback"}


def _is_loopback(host: object) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    name = str(host).strip().strip("[]").lower().rstrip(".")
    if name in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(name.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _note(event: str, host: object) -> None:
    path = os.environ.get("LOOPBACK_ONLY_LOG")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{time.time():.3f} {event} refused host={host!r}\n")
    except OSError:
        pass


def _hook(event: str, args: tuple) -> None:
    if event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex"):
        if not _is_loopback(args[0]):
            _note(event, args[0])
            raise PermissionError(f"loopback only: name lookup for {args[0]!r} refused")
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        sock, address = args[0], args[1]
        if getattr(sock, "family", None) == socket.AF_UNIX:
            return
        if address is None and event == "socket.sendmsg":
            return  # an already-connected socket; its connect was checked
        host = address[0] if isinstance(address, tuple) and address else address
        if not _is_loopback(host):
            _note(event, host)
            raise PermissionError(f"loopback only: connection to {host!r} refused")


def install() -> None:
    sys.addaudithook(_hook)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    install()
    script = argv[0]
    sys.argv = [script, *argv[1:]]
    sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else (0 if code is None else 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
