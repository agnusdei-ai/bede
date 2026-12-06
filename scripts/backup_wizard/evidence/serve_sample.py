"""Run the backup setup pages against a temporary Postgres holding Bede's real
schema and two sample learners, for looking at in a browser (browser_check.cjs).
Destinations are temporary folders: a working "drive", an unplugged one, a
read-only one and a cloud folder. Run as a user other than root. Ctrl-C ends
it and removes the temporary database.

    python3 scripts/backup_wizard/evidence/serve_sample.py [port]
"""
import os
import shutil
import signal
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent)]
import test_backup_wizard as t  # noqa: E402
import backup_core as core  # noqa: E402
import wizard  # noqa: E402


class _Factory:
    made: list = []

    def mktemp(self, name):
        path = Path(tempfile.mkdtemp(prefix=name))
        self.made.append(path)
        return path


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
    gen = t.live.__wrapped__(_Factory())
    live = next(gen)
    root = Path(tempfile.mkdtemp(prefix="bede-sample-"))
    bede = root / "bede"
    bede.mkdir()
    usb, ro, cloud = root / "BACKUP DRIVE", root / "OLD DRIVE", root / "iCloud Drive"
    for d in (usb, ro, cloud):
        d.mkdir()
    ro.chmod(0o555)
    dests = [core.parse_destinations("", bede)[0],
             core.Destination("d1", "removable", "BACKUP DRIVE", str(usb)),
             core.Destination("d2", "removable", "TRAVEL USB", str(root / "unplugged")),
             core.Destination("d3", "removable", "OLD DRIVE", str(ro)),
             core.Destination("d4", "cloud_folder", "iCloud Drive", str(cloud))]
    wizard.BEDE_DIR = bede
    wizard.reset(env=live["env"], destinations=dests)
    server = ThreadingHTTPServer(("127.0.0.1", port), wizard.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: wizard._shutdown.set())
    print(f"READY http://localhost:{port}", flush=True)
    try:
        wizard._shutdown.wait()
    finally:
        server.shutdown()
        ro.chmod(0o755)
        shutil.rmtree(root, ignore_errors=True)
        try:
            next(gen)
        except StopIteration:
            pass
        for path in _Factory.made:
            shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    main()
