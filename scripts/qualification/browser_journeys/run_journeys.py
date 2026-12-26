#!/usr/bin/env python3
"""Cross-platform browser journeys against one local Bede service.

Runs on a real Windows or macOS runner (see
.github/workflows/cross-platform-browser-journeys.yml). Starts the real
`uvicorn main:app` with its real lifespan on a file-backed SQLite database,
the real homeschool-tutor build under `vite preview`, and a loopback model
stub. Seeds one sample household through the real API, then runs
journeys.cjs, which drives every requested browser at the same time against
this one service. Restarts the API mid-run when journeys.cjs asks.

Sample data only. No commercial model, no mail, no real learner.
Exits non-zero if any journey check fails.

    python run_journeys.py --sha <40-hex> --browsers chrome,msedge --out <dir>
    python run_journeys.py --sha <40-hex> --profile mobile --browsers webkit,chromium --out <dir>

The boundary profile drives known failure classes at their edge (open
redirect, wrong password, rejected token, back after logout, oversized and
non-image uploads, double-tapped approval, blank and over-long messages, a
child on parent pages, 200% text, lockout with recovery still reachable).

The mobile profile runs Playwright DEVICE EMULATION (iPhone and iPad on
WebKit, an Android phone on Chromium, each portrait and landscape). It is
labelled 'emulated' in the results and is never evidence about a physical
device; see docs/release/DEVICE_QUALIFICATION.md.

The run fails unless results.json exists and records every expected check:
a check that never ran is not a pass.
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
API_DIR = REPO / "homeschool-api"
UI_DIR = REPO / "homeschool-tutor"
API_PORT, UI_PORT, STUB_PORT = 18402, 18400, 18401
BROWSERS = {"chrome", "msedge", "webkit", "chromium", "firefox"}
PROFILES = {"desktop", "mobile", "boundary"}
# Playwright device descriptors per engine. Each runs on the engine its
# descriptor names: iPhone/iPad on WebKit, the Android phone on Chromium.
MOBILE_DEVICES = {
    "webkit": ["iPhone 15", "iPhone 15 landscape", "iPad Pro 11", "iPad Pro 11 landscape"],
    "chromium": ["Pixel 7", "Pixel 7 landscape"],
}
# Sample learner PINs, each strong under core/pin_policy.pin_is_strong and
# none a published example (checked when they were chosen).
SAMPLE_PINS = ["582916", "694217", "815372", "927481", "361948", "472915", "538164", "619382"]
# The Essay Studio writers' PINs: two writers per browser or device (a grade 7
# student and a grade 4 student marked ready to write), the same rules.
ESSAY_PINS = ["852884", "836221", "733888", "273016", "127220", "845513",
              "440942", "562369", "405149", "497113", "257856", "105665"]
# The full writing journey's own writer (journeys.cjs essayEnrichment): a grade
# 4 student who starts NOT ready to write, so the journey can watch a parent
# open Essay Studio to them. One per run, on the first browser or device.
ENRICHMENT_WRITER = {"name": "Sample Writer Story", "pin": "418273", "grade": "4"}
EVENTS: list[dict] = []


def own_group() -> dict:
    """Popen options putting a child in its own process group, so stopping it
    stops what it started too. `npx vite preview` is npx starting node: a
    signal to npx alone left node holding the port, and the next run failed
    with 'Port 18400 is already in use'."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def stop_all(procs) -> None:
    """Stop every process started with own_group(), and its children.
    Idempotent: a process that already exited is skipped."""
    live = [p for p in procs if p and p.poll() is None]
    for p in live:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    # Windows cannot delete a file another process still has open, so wait
    # for the processes to exit before the database is removed.
    for p in live:
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            if os.name != "nt":
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            p.kill()
            p.wait()


def ev(**k):
    k["t"] = round(time.time(), 3)
    EVENTS.append(k)
    print("EVENT", json.dumps(k), flush=True)


def print_log_tails(out: Path) -> None:
    """Artifacts are not always reachable by whoever reads the run, so a
    failing run also prints the end of the service logs it depended on.
    Sample data only; these logs carry no credentials."""
    for name in ("api.log", "stub.log", "preview.log"):
        f = out / name
        if f.exists():
            tail = f.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
            sys.stdout.write(f"\n===== last {len(tail)} lines of {name} =====\n" + "\n".join(tail) + "\n")
    sys.stdout.flush()


def wait_http(url: str, proc: subprocess.Popen | None, what: str, timeout: float = 240) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            raise SystemExit(f"{what} exited during startup ({proc.returncode})")
        try:
            if httpx.get(url, timeout=3).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit(f"{what} not ready within {timeout}s")


def make_fixtures(out: Path) -> Path:
    """A sample graded quiz page as PNG and as an image PDF (Pillow only)."""
    from PIL import Image, ImageDraw
    fx = out / "fixtures"
    fx.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    lines = ["Sample quiz - Ancient Egypt", "1. Which river flooded every year?  Nile   (correct)",
             "2. What was the ruler called?  king   (x)  pharoh", "3. What did they make paper from?  reeds  (x)",
             "4. On which continent is Egypt?  Africa  (correct)"]
    for i, line in enumerate(lines):
        d.text((80, 120 + i * 90), line, fill="black")
    img.save(fx / "quiz.png")
    img.save(fx / "quiz.pdf", "PDF", resolution=150)
    img.convert("RGB").save(fx / "quiz.jpg", "JPEG", quality=85)
    # Boundary fixtures: just over the 25 MB per-file limit (refused in the
    # browser before anything is sent), and text named .png (refused by the
    # server's content check on the real bytes, never read).
    with (fx / "oversize.jpg").open("wb") as f:
        f.write(b"\xff\xd8\xff\xe0")
        f.truncate(25 * 1024 * 1024 + 1024)
    (fx / "not-an-image.png").write_text("This is plain text with an image file name.\n" * 50)
    return fx


#: A household saves at most this many students at once (PodConfigsRequest),
#: and the parent's Setup save sends every student, so the learners and the
#: essay writers together must fit.
POD_MAX_STUDENTS = 10


def essay_writers(slots: int, learners: int, reserve: int = 0) -> dict:
    """The Essay Studio writers, one per chosen slot (browser or emulated
    device), alternating a grade 7 writer (narrative) and a grade 4 writer
    marked ready (fable). The household must still fit one Setup save, so
    there are at most POD_MAX_STUDENTS - learners writers, spread across the
    slots so every engine still writes (a single slot gets one of each).
    Seeded only when journeys.cjs reaches the essay journeys (ctl/seed_essay),
    so the household the other journeys edit is unchanged while they run.
    `reserve` keeps places free for students seeded beside them (the full
    writing journey's writer)."""
    room = POD_MAX_STUDENTS - learners - reserve
    if slots == 1:
        chosen = [0, 0]
    else:
        k = max(0, min(slots, room))
        chosen = sorted({round(j * (slots - 1) / (k - 1)) for j in range(k)}) if k > 1 else list(range(k))
    if len(chosen) > len(ESSAY_PINS) or len(chosen) > room:
        raise SystemExit(f"{len(chosen)} essay writers do not fit ({room} places, {len(ESSAY_PINS)} PINs)")
    return {f"Sample Writer {chr(65 + n)}{grade}": {"pin": ESSAY_PINS[n], "grade": grade, "slot": slot}
            for n, (slot, grade) in enumerate((slot, "7" if n % 2 == 0 else "4") for n, slot in enumerate(chosen))}


def seed_essayists(api_url: str, parent_password: str, notice: str, essayists: dict,
                   enrichment: dict | None = None) -> None:
    """Add the Essay Studio writers to the household through the real API: a
    fresh parent sign-in (the API may have restarted), elevation for the PINs,
    one save of their plans, and a PIN each. Upserts only these students. The
    full writing journey's writer is saved NOT ready to write: the journey's
    parent is the one who marks them ready."""
    api = httpx.Client(base_url=api_url, headers={"User-Agent": "journeys-seed"}, timeout=30)
    tok = api.post("/auth/login", json={"role": "parent", "credential": parent_password}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    api.post("/auth/elevate", json={"password": parent_password}, headers=h).raise_for_status()
    cfgs = [{"student_name": n, "grade": w["grade"], "grade_stage": "6-8" if w["grade"] == "7" else "3-5",
             "subjects": ["language_arts"], "voice_required": False,
             **({"essay_ready_to_write": True} if w["grade"] == "4" else {})} for n, w in essayists.items()]
    if enrichment:
        cfgs.append({"student_name": enrichment["name"], "grade": enrichment["grade"], "grade_stage": "3-5",
                     "subjects": ["language_arts"], "voice_required": False})
    r = api.post("/pod/configs", json={"configs": cfgs, "consent_notice_hash": notice}, headers=h)
    if r.status_code not in (200, 201, 204):
        raise SystemExit(f"seed essay writers -> {r.status_code} {r.text[:200]}")
    pins = {n: w["pin"] for n, w in essayists.items()}
    if enrichment:
        pins[enrichment["name"]] = enrichment["pin"]
    for n, pin in pins.items():
        r = api.put(f"/pod/child-pins/{n}", json={"pin": pin}, headers=h)
        if r.status_code != 204:
            raise SystemExit(f"seed essay writer pin -> {r.status_code}")


def npx() -> str:
    exe = shutil.which("npx") or shutil.which("npx.cmd")
    if not exe:
        raise SystemExit("npx not found")
    return exe


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sha", required=True)
    ap.add_argument("--browsers", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--profile", default="desktop", choices=sorted(PROFILES))
    a = ap.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", a.sha):
        raise SystemExit("--sha must be a 40-character lowercase commit SHA")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    if head != a.sha:
        raise SystemExit(f"checked-out HEAD {head} is not the candidate {a.sha}")
    browsers = [b.strip() for b in a.browsers.split(",") if b.strip()]
    if not browsers or set(browsers) - BROWSERS:
        raise SystemExit(f"unknown browser in {browsers}")
    devices: list[str] = []
    if a.profile == "mobile":
        if set(browsers) - set(MOBILE_DEVICES):
            raise SystemExit(f"the mobile profile runs on {sorted(MOBILE_DEVICES)} only, got {browsers}")
        devices = [d for b in browsers for d in MOBILE_DEVICES[b]]
    slots = len(devices) if devices else len(browsers)
    if a.profile == "boundary":
        slots = max(slots, 2)  # a child needs a sibling to be refused
    if slots > len(SAMPLE_PINS):
        raise SystemExit(f"{slots} learners requested, {len(SAMPLE_PINS)} sample PINs available")
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "ctl").mkdir(exist_ok=True)
    fixtures = make_fixtures(out)

    # One learner per browser (or per emulated device); the household parent
    # and every child sign in at once.
    learners = {f"Sample Learner {chr(65 + i)}": pin for i, pin in enumerate(SAMPLE_PINS[:slots])}
    enrichment = None if a.profile == "boundary" else dict(ENRICHMENT_WRITER)
    essayists = {} if a.profile == "boundary" else essay_writers(slots, len(learners), reserve=1)
    parent_password = "sample-" + secrets.token_hex(12)
    env = {k: v for k, v in os.environ.items()
           if not k.endswith("_API_KEY") and not k.startswith(("STRIPE_", "AZURE_"))}
    env.update(
        PRODUCTION="false", DISABLE_API_DOCS="true", EDUCATOR_PILOT_ENABLED="false",
        DATABASE_URL="sqlite+aiosqlite:///" + (out / "journeys.db").as_posix(),
        SECRET_KEY=secrets.token_hex(32), MASTER_SECRET=secrets.token_hex(32),
        PARENT_PASSWORD=parent_password, CHILD_PIN="739184",
        LOCAL_LLM_BASE_URL=f"http://127.0.0.1:{STUB_PORT}/v1", LOCAL_LLM_MODEL="sample-stub",
        BEDE_FORCE_ADAPTER="local", TRANSCRIPTION_PROVIDER="local",
        MCP_EXTERNAL_ENABLED="false", LOCUTO_IPC_ENABLED="false",
        # Every browser here shares the runner's loopback address; a real LAN gives each device its own.
        RATE_LIMIT_AUTH_PER_MINUTE="600", RATE_LIMIT_API_PER_MINUTE="6000",
        # These journeys drive many learners at once against a stand-in model
        # to test the app under concurrency, not the household's six-child
        # admission limit (services/lesson_seats.py, tested on its own in
        # homeschool-api/tests/test_lesson_seats.py). 0 turns that limit off
        # for this environment only; what counts as a passed journey is
        # unchanged, and the production default stays 6.
        MAX_CHILDREN_AT_ONCE="0",
        CORS_ORIGINS=f"http://127.0.0.1:{UI_PORT}", PYTHONUTF8="1",
    )
    procs: list[subprocess.Popen] = []
    api_state = {"proc": None, "starts": 0}
    # Registered before anything starts, so a failure while seeding (before
    # the try below) still stops every server.
    atexit.register(lambda: stop_all([api_state["proc"], *procs]))
    stub = subprocess.Popen([sys.executable, str(HERE / "model_stub.py"), str(STUB_PORT), str(out)],
                            stdout=(out / "stub.log").open("ab"), stderr=subprocess.STDOUT, **own_group())
    procs.append(stub)

    def start_api():
        api_state["starts"] += 1
        api_state["proc"] = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(API_PORT),
             "--workers", "1", "--no-access-log"], cwd=API_DIR, env=env,
            stdout=(out / "api.log").open("ab"), stderr=subprocess.STDOUT, **own_group())
        wait_http(f"http://127.0.0.1:{API_PORT}/health", api_state["proc"], "uvicorn main:app")

    t0 = time.time()
    start_api()
    ev(e="api_started", boot_s=round(time.time() - t0, 2), sha=a.sha)

    api = httpx.Client(base_url=f"http://127.0.0.1:{API_PORT}", headers={"User-Agent": "journeys-seed"}, timeout=30)
    tok = api.post("/auth/login", json={"role": "parent", "credential": parent_password}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    api.post("/auth/elevate", json={"password": parent_password}, headers=h).raise_for_status()
    notice = hashlib.sha256((API_DIR / "data" / "consent_notice.txt").read_bytes()).hexdigest()
    cfgs = [{"student_name": n, "grade": "4", "grade_stage": "3-5", "subjects": ["history", "mathematics"],
             "voice_required": False} for n in learners]
    r = api.post("/pod/configs", json={"configs": cfgs, "consent_notice_hash": notice}, headers=h)
    if r.status_code not in (200, 201, 204):
        raise SystemExit(f"seed pod configs -> {r.status_code}")
    for n, pin in learners.items():
        r = api.put(f"/pod/child-pins/{n}", json={"pin": pin}, headers=h)
        if r.status_code != 204:
            raise SystemExit(f"seed child pin -> {r.status_code}")
    ev(e="household_seeded", learners=len(learners))

    conf = out / "vite.preview.mjs"
    conf.write_text("export default {root: %s, preview: {host: '127.0.0.1', port: %d, strictPort: true, "
                    "proxy: {'/api': {target: %s, changeOrigin: true, "
                    "rewrite: (p) => p.replace(/^\\/api/, '')}}}}\n"
                    % (json.dumps(UI_DIR.as_posix()), UI_PORT, json.dumps(f"http://127.0.0.1:{API_PORT}")))
    preview = subprocess.Popen([npx(), "vite", "preview", "--config", str(conf)], cwd=UI_DIR,
                               stdout=(out / "preview.log").open("ab"), stderr=subprocess.STDOUT, **own_group())
    procs.append(preview)
    wait_http(f"http://127.0.0.1:{UI_PORT}/", preview, "vite preview", timeout=90)

    fixture = {"ui": f"http://127.0.0.1:{UI_PORT}", "api": f"http://127.0.0.1:{API_PORT}",
               "learners": learners, "essayists": essayists, "enrichment": enrichment, "browsers": browsers, "fixtures": str(fixtures),
               "out": str(out), "ctl": str(out / "ctl"),
               "os": sys.platform, "os_detail": platform.platform(), "sha": a.sha,
               "profile": a.profile, "devices": devices}
    (out / "fixture.json").write_text(json.dumps(fixture))
    load_env = dict(env, FIX=str(out / "fixture.json"), JOURNEY_PARENT_PASSWORD=parent_password)
    load = subprocess.Popen(["node", str(HERE / "journeys.cjs")], env=load_env,
                            stdout=(out / "journeys.log").open("ab"), stderr=subprocess.STDOUT, **own_group())
    procs.append(load)
    rc = None
    try:
        while rc is None:
            rc = load.poll()
            seed = out / "ctl" / "seed_essay"
            if seed.exists():
                seed.unlink()
                seed_essayists(f"http://127.0.0.1:{API_PORT}", parent_password, notice, essayists, enrichment)
                ev(e="essayists_seeded", writers=len(essayists) + (1 if enrichment else 0))
                (out / "ctl" / "essay_seeded").write_text(str(time.time()))
            req = out / "ctl" / "restart"
            if req.exists():
                req.unlink()
                api_state["proc"].kill()
                api_state["proc"].wait()
                ev(e="api_killed")
                (out / "ctl" / "killed").write_text(str(time.time()))
                time.sleep(5)
                t0 = time.time()
                start_api()
                ev(e="api_restarted", boot_s=round(time.time() - t0, 2))
                (out / "ctl" / "restarted").write_text(str(time.time()))
            time.sleep(0.2)
    finally:
        ev(e="journeys_exit", rc=rc)
        (out / "events.json").write_text(json.dumps(EVENTS, indent=1))
        stop_all([api_state["proc"], *procs])
        try:
            (out / "journeys.db").unlink(missing_ok=True)
        except PermissionError as exc:
            print(f"could not remove journeys.db: {exc}", flush=True)
    # The log holds emoji; a Windows console's cp1252 cannot print them, and a
    # crash here hid the real result. Write bytes, replacing what won't encode.
    text = (out / "journeys.log").read_text(encoding="utf-8", errors="replace")
    sys.stdout.buffer.write(text.encode(sys.stdout.encoding or "utf-8", errors="replace"))
    sys.stdout.flush()
    rc = rc or completeness_failure(out)
    if rc:
        print_log_tails(out)
    return rc or 0


def completeness_failure(out: Path) -> int:
    """Non-zero unless results.json exists, every expected check is present,
    and nothing failed. Guards the case where the journeys process exits 0
    without having produced complete evidence."""
    f = out / "results.json"
    if not f.exists():
        print("FAIL no results.json was written; the run produced no evidence", flush=True)
        return 1
    summary = json.loads(f.read_text(encoding="utf-8")).get("summary", {})
    problems = []
    if summary.get("missing_checks"):
        problems.append(f"{len(summary['missing_checks'])} expected checks never ran")
    if not summary.get("expected_checks"):
        problems.append("no expected checks were declared")
    if summary.get("failed_checks") or summary.get("failed_steps"):
        problems.append("failed checks or steps")
    for p in problems:
        print(f"FAIL {p}", flush=True)
    return 1 if problems else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as exc:
        if exc.code not in (0, None) and not isinstance(exc.code, int):
            print(exc.code, flush=True)
            for i, arg in enumerate(sys.argv):
                if arg == "--out" and i + 1 < len(sys.argv):
                    print_log_tails(Path(sys.argv[i + 1]))
            raise SystemExit(1)
        raise
