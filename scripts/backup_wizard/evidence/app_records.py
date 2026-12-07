"""Seeds or reads sample learners THROUGH Bede's own app, for the recovery
tests (scripts/backup_wizard/test_recovery.py).

Runs the real FastAPI app (homeschool-api/main.py, real lifespan) under
uvicorn on 127.0.0.1, signs in as the parent over HTTP, and either saves two
sample learners' plans (`seed`) or lists the plans the app can decrypt
(`read`). The database, MASTER_SECRET and the rest come from the
environment the test sets. Sample data only; nothing leaves this computer.

    python app_records.py seed|read|serve
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

API = Path(__file__).resolve().parents[3] / "homeschool-api"
sys.path.insert(0, str(API))
os.chdir(API)

_SUFFIX = os.environ.get("APP_SAMPLE_SUFFIX", "")
SAMPLES = [
    {"student_name": "Sample Learner One" + _SUFFIX, "grade": "3", "current_unit": "SAMPLE-UNIT-ONE" + _SUFFIX},
    {"student_name": "Sample Learner Two" + _SUFFIX, "grade": "5", "current_unit": "SAMPLE-UNIT-TWO" + _SUFFIX},
]


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(port: int):
    import uvicorn
    import main
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, lifespan="on",
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    import httpx
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=2, trust_env=False).status_code == 200:
                return server
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("app did not start")


def signed_in(base: str):
    import httpx
    client = httpx.Client(base_url=base, timeout=60, trust_env=False, headers={"User-Agent": "bede-recovery-test"})
    r = client.post("/auth/login", json={"role": "parent", "credential": os.environ["PARENT_PASSWORD"]})
    r.raise_for_status()
    client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return client


def main() -> int:
    what = sys.argv[1]
    port = int(os.environ.get("APP_PORT") or _port())
    server = serve(port)
    base = f"http://127.0.0.1:{port}"
    if what == "serve":
        print(json.dumps({"url": base}), flush=True)
        while True:
            time.sleep(3600)
    client = signed_in(base)
    if what == "seed":
        from core import consent
        configs = [{"student_name": s["student_name"], "grade": s["grade"], "grade_stage": "3-5",
                    "current_unit": s["current_unit"],
                    "subjects": ["mathematics", "art_music"]} for s in SAMPLES]
        r = client.post("/pod/configs", json={"configs": configs, "consent_notice_hash": consent.notice_hash()})
        if r.status_code >= 300:
            print(json.dumps({"error": r.status_code, "body": r.text[:300]}))
            return 1
    r = client.get("/pod/configs")
    r.raise_for_status()
    print(json.dumps(sorted([c["student_name"], c.get("current_unit")] for c in r.json())), flush=True)
    # The app runs in a daemon thread; leave without waiting for its shutdown.
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
