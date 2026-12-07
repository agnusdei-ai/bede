"""Serves the backup tool's recovery pages against sample installs, for
looking at them in a browser (run by hand, as a non-root user, with Postgres
16's programs). Builds install A with two sample learners, backs it up to a
temporary "drive", builds an empty install B, and serves B's tool on
127.0.0.1:8767. Prints `READY <url> <key>`; the key is a throwaway made for
this run and protects only sample data. Ctrl+C or SIGTERM cleans up.
"""
from __future__ import annotations

import os
import signal
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("BACKUP_WIZARD_PORT", "8767")

import pytest  # noqa: E402,F401  (the test helpers import it)
import test_recovery as t  # noqa: E402
import recovery_key  # noqa: E402
import wizard  # noqa: E402


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="bede-recovery-sample-"))
    (root / "pg").mkdir()
    gen = t.start_cluster(root / "pg")
    cluster = next(gen)
    a = t.Install(cluster, root, "sample_a")
    a.app_records("seed")
    drive = root / "drive"
    drive.mkdir()
    key = recovery_key.generate()
    t.backup_of(a, drive, key)
    b = t.Install(cluster, root, "sample_b")
    w = t.tool(b, drive)
    print(f"READY http://localhost:{w.port} {key.lower()}", flush=True)
    stop = {"now": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))
    try:
        while not stop["now"]:
            signal.pause() if hasattr(signal, "pause") else None
    except KeyboardInterrupt:
        pass
    finally:
        w.close()
        try:
            next(gen)
        except StopIteration:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
