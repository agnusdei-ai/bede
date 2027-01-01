#!/usr/bin/env python3
"""The core family journey, once, from a clean Bede: setup, save, lesson, resume.

Starts one Bede of its own (the real API, the built app, a new empty database),
drives it in a real browser with core_journey.cjs, restarts the API twice, and
writes result.json. Sample data only.

    python run.py --out /tmp/core                       # stand-in model
    python run.py --out /tmp/core --model-url http://127.0.0.1:11434/v1 --model gpt-oss:20b

What makes a result trustworthy here:
* Nothing waits a guessed time. Every wait is for something observable: a
  health answer, a saved plan read back, a finished reply, a focused control.
* Nothing is retried. The first attempt is the result.
* Each run has its own folder, database, ports and processes, and removes only
  those. It never touches another Bede.
* The product's commit and the harness's own SHA-256 are recorded separately.
* A stand-in result says so. It is evidence about the harness and the app, never
  about tutoring with the release model.
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import platform
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "browser_journeys"))
from run_journeys import npx, own_group, stop_all, wait_http  # noqa: E402

STUB = HERE.parent / "browser_journeys" / "model_stub.py"
HARNESS = [HERE / "run.py", HERE / "core_journey.cjs", STUB, HERE.parent / "browser_journeys" / "run_journeys.py"]


def harness_sha256() -> str:
    """One digest over every file that decides a result, in a fixed order."""
    total = hashlib.sha256()
    for f in HARNESS:
        total.update(f.name.encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return total.hexdigest()


def product_revision(repo: Path) -> dict:
    """The product commit, and every product file that differs from it. Harness
    files are left out: they are recorded by their own digest."""
    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, check=True).stdout
    changed = [line[3:] for line in git("status", "--porcelain", "--untracked-files=all").splitlines()
               if not line[3:].startswith("scripts/qualification/")]
    return {"commit": git("rev-parse", "HEAD").strip(), "uncommitted": changed}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--product", default=str(HERE.parents[2]), help="checkout of the Bede under test, with the app's packages installed")
    ap.add_argument("--model-url", help="the release model's address; without it a stand-in answers")
    ap.add_argument("--model", help="the release model's name")
    ap.add_argument("--browser", default="chromium", choices=["chromium", "chrome", "msedge", "webkit"])
    a = ap.parse_args()
    if bool(a.model_url) != bool(a.model):
        raise SystemExit("--model-url and --model go together")
    repo = Path(a.product).resolve()
    app = repo / "homeschool-tutor"
    if not (app / "node_modules").exists():
        raise SystemExit("install the app's packages first: npm ci in homeschool-tutor")

    run_id = time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)
    out = Path(a.out).resolve() / run_id
    (out / "ctl").mkdir(parents=True)
    # Built here, every run: an app built earlier could be from another commit,
    # and the result would name a commit that was never tested.
    with open(out / "build.log", "w") as built:
        if subprocess.run(["npm", "run", "build"], cwd=app, stdout=built, stderr=subprocess.STDOUT).returncode:
            raise SystemExit("the app did not build: " + str(out / "build.log"))
    api_port, ui_port, stub_port = free_port(), free_port(), free_port()
    password = "sample-" + secrets.token_hex(12)
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith(("STRIPE_", "AZURE_"))}
    env.update(
        PRODUCTION="false", DISABLE_API_DOCS="true", EDUCATOR_PILOT_ENABLED="false",
        HF_HUB_OFFLINE="1",  # no check uses speech; never fetch its model
        DATABASE_URL="sqlite+aiosqlite:///" + (out / "core.db").as_posix(),
        SECRET_KEY=secrets.token_hex(32), MASTER_SECRET=secrets.token_hex(32),
        PARENT_PASSWORD=password, CHILD_PIN="739184",
        LOCAL_LLM_BASE_URL=a.model_url or f"http://127.0.0.1:{stub_port}/v1", LOCAL_LLM_MODEL=a.model or "sample-stub",
        BEDE_FORCE_ADAPTER="local", TRANSCRIPTION_PROVIDER="local", LOCAL_TTS_URL="", TTS_PROVIDER="none",
        CORS_ORIGINS=f"http://127.0.0.1:{ui_port}", PYTHONUTF8="1",
    )
    procs: list[subprocess.Popen] = []
    api: dict = {"proc": None}
    atexit.register(lambda: stop_all([api["proc"], *procs]))

    def start(cmd, log, **kw):
        return subprocess.Popen(cmd, stdout=(out / log).open("ab"), stderr=subprocess.STDOUT, **own_group(), **kw)

    def start_api():
        api["proc"] = start([sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(api_port),
                             "--workers", "1", "--no-access-log"], "api.log", cwd=repo / "homeschool-api", env=env)
        wait_http(f"http://127.0.0.1:{api_port}/health", api["proc"], "Bede's server")

    if not a.model_url:
        procs.append(start([sys.executable, str(STUB), str(stub_port), str(out)], "stub.log"))
        wait_http(f"http://127.0.0.1:{stub_port}/v1/models", procs[-1], "the stand-in model", 30)
    start_api()
    conf = out / "vite.preview.mjs"
    conf.write_text("export default {root: %s, preview: {host: '127.0.0.1', port: %d, strictPort: true, proxy: {'/api': "
                    "{target: %s, changeOrigin: true, rewrite: (p) => p.replace(/^\\/api/, '')}}}}\n"
                    % (json.dumps((repo / "homeschool-tutor").as_posix()), ui_port, json.dumps(f"http://127.0.0.1:{api_port}")))
    procs.append(start([npx(), "vite", "preview", "--config", str(conf)], "preview.log", cwd=repo / "homeschool-tutor"))
    wait_http(f"http://127.0.0.1:{ui_port}/", procs[-1], "Bede's pages", 90)

    notice = hashlib.sha256((repo / "homeschool-api" / "data" / "consent_notice.txt").read_bytes()).hexdigest()
    fixture = {"ui": f"http://127.0.0.1:{ui_port}", "out": str(out), "ctl": str(out / "ctl"), "browser": a.browser,
               "notice": notice, "stand_in": not a.model_url, "reply_ms": 60_000 if not a.model_url else 300_000}
    (out / "fixture.json").write_text(json.dumps(fixture))
    drive = start(["node", str(HERE / "core_journey.cjs")], "journey.log",
                  env=dict(env, FIX=str(out / "fixture.json"), PARENT_PASSWORD=password))
    procs.append(drive)
    asked, done = out / "ctl" / "restart", out / "ctl" / "restarted"
    while drive.poll() is None:
        if asked.exists():
            asked.unlink()
            api["proc"].kill()
            api["proc"].wait()
            start_api()
            done.write_text("")
        try:
            drive.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            pass
    stop_all([api["proc"], *procs])
    (out / "core.db").unlink(missing_ok=True)

    checks_file = out / "checks.json"
    checks = json.loads(checks_file.read_text()) if checks_file.exists() else []
    expected = json.loads((out / "expected.json").read_text()) if (out / "expected.json").exists() else ["the journey started"]
    ran = {c["name"] for c in checks}
    result = {
        "run": run_id, "product": product_revision(repo), "harness_sha256": harness_sha256(),
        "model": {"stand_in": not a.model_url, "name": a.model or "sample-stub"},
        "browser": a.browser, "computer": platform.platform(), "attempt": "first, not retried",
        "checks": checks, "not_run": [n for n in expected if n not in ran],
    }
    result["passed"] = drive.returncode == 0 and not result["not_run"] and all(c["ok"] for c in checks)
    (out / "result.json").write_text(json.dumps(result, indent=1))
    for c in checks:
        print("PASS" if c["ok"] else "FAIL", c["name"], "" if c["ok"] else "- " + c["detail"])
    for n in result["not_run"]:
        print("NOT RUN", n)
    print(f"{'PASSED' if result['passed'] else 'FAILED'} {'(stand-in model)' if not a.model_url else a.model} {out}")
    if not result["passed"]:
        print((out / "journey.log").read_text(errors="replace")[-3000:])
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
