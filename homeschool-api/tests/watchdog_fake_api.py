"""A stand-in for uvicorn that tests/test_api_watchdog.py runs under the real
scripts/api_watchdog.py. Standard library only; configured by environment.

FAKE_PORT        port to listen on (127.0.0.1)
FAKE_MODE        ok | status503 | model_down | hang | exit | never_listen
FAKE_START_DELAY seconds before listening (a slow start)
FAKE_HANG_AFTER  answers before it stops answering (mode hang)
FAKE_EXIT_AFTER  seconds before exiting with code 3 (mode exit)
FAKE_IGNORE_TERM 1 = ignore SIGTERM (forces the watchdog's SIGKILL)
FAKE_ANSWER_STATUS  HTTP status of each answer before a hang (mode hang; 200)
FAKE_LOG         file: "listening" per process, one line per request
                 answered, "term" on SIGTERM
"""
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ["FAKE_PORT"])
MODE = os.environ.get("FAKE_MODE", "ok")
LOG = os.environ.get("FAKE_LOG", os.devnull)
HANG_AFTER = int(os.environ.get("FAKE_HANG_AFTER", "1"))
answered = 0


def note(line: str) -> None:
    with open(LOG, "a") as f:
        f.write(line + "\n")


def on_term(_signum, _frame):
    note("term")
    if os.environ.get("FAKE_IGNORE_TERM") == "1":
        return
    sys.exit(0)


signal.signal(signal.SIGTERM, on_term)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        global answered
        if MODE == "hang" and answered >= HANG_AFTER:
            note("hung")
            while True:  # never answer: the event loop is stuck
                time.sleep(3600)
        answered += 1
        if MODE == "hang":
            status, body = int(os.environ.get("FAKE_ANSWER_STATUS", "200")), {"status": "ok"}
        elif MODE == "status503":
            status, body = 503, {"status": "error", "database": "unreachable"}
        elif MODE == "model_down":
            status, body = 200, {"status": "ok", "model": {"state": "not_ready"}, "ready": False}
        else:
            status, body = 200, {"status": "ok"}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        note(f"answered {status}")


if MODE == "exit":
    threading.Timer(float(os.environ.get("FAKE_EXIT_AFTER", "0.5")), lambda: os._exit(3)).start()

time.sleep(float(os.environ.get("FAKE_START_DELAY", "0")))
if MODE == "never_listen":
    while True:
        time.sleep(3600)
server = HTTPServer(("127.0.0.1", PORT), Handler)
note("listening")
server.serve_forever()
