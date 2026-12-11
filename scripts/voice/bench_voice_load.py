#!/usr/bin/env python3
"""Run by hand (not CI): how the real voice behaves on a small machine.

Starts voice-service/server.py with the real Kokoro files pinned to ONE CPU
core, sends 12 fixed lines (6 short sentences and 6 pieces of about 200
characters, 3 of each in English and Spanish), and prints each line's time for
BEDE_VOICE_THREADS 1 and 2, with 1 or 3 requests in flight, three runs each.
It also measures what an abandoned request costs: three requests are sent and
their clients hang up at once; a fourth line is then timed.

  python3 scripts/voice/bench_voice_load.py --voice-dir DIR --python PY \
      [--cpu 0] [--runs 3] [--abandon]

Pinning: `taskset -c <cpu>` on the voice process (Linux); the render plan the
demo runs on is 1 CPU. The text sent is fixed sample text, no learner data.
"""
import argparse, json, os, socket, statistics, subprocess, sys, tempfile, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHORT_EN = ["Look at the little bird.", "What do you notice here?", "Tell me what happened next.",
            "Good, say that again slowly.", "Count the three apples.", "Now it is your turn."]
LONG_EN = ["The river ran past the old mill and the children watched the water turn the great wheel, "
           "while the miller told them how the grain became flour and then bread for the whole village."] * 3
SHORT_ES = ["Mira el pajarito.", "Qué notas aquí?", "Cuéntame qué pasó después."]
LONG_ES = ["El río pasaba junto al viejo molino y los niños miraban cómo el agua movía la gran rueda, "
           "mientras el molinero les contaba cómo el grano se volvía harina y luego pan para todo el pueblo."] * 3
# 6 short (3 en, 3 es) and 6 long (3 en, 3 es)
LINES = [(t, "en") for t in SHORT_EN[:3]] + [(t, "es") for t in SHORT_ES] + \
        [(t, "en") for t in LONG_EN] + [(t, "es") for t in LONG_ES]


def post(port, text, locale, timeout=120):
    body = json.dumps({"text": text, "locale": locale, "format": "aac"}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/synthesize", body, {"Content-Type": "application/json"})
    t = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return time.time() - t, len(data)


def start(port, voice_dir, py, cpu, threads):
    env = dict(os.environ, BEDE_VOICE_HOST="127.0.0.1", BEDE_VOICE_PORT=str(port),
               BEDE_VOICE_DIR=voice_dir, BEDE_VOICE_THREADS=str(threads))
    cmd = ["taskset", "-c", str(cpu), "nice", "-n", "10", py, "-I", os.path.join(ROOT, "voice-service/server.py")]
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1).read()
            return p
        except Exception:
            time.sleep(0.5)
    p.kill(); raise SystemExit("voice did not start")


def rss_mb(pid):
    for l in open(f"/proc/{pid}/status"):
        if l.startswith("VmHWM"):
            return int(l.split()[1]) / 1024


def run_batch(port, inflight):
    """Every line is submitted at once to a pool of `inflight` workers, so a
    line's time includes waiting behind earlier lines, as a phone's does."""
    with ThreadPoolExecutor(inflight) as ex:
        sent = time.time()
        futs = [ex.submit(lambda i=i: post(port, *i)[0]) for i in LINES]
        times = [f.result() for f in futs]  # each includes waiting on the voice's one lock
    return time.time() - sent, times


def abandon(port, n, hold):
    """Open n requests and hang up after `hold` seconds without reading."""
    socks = []
    for _ in range(n):
        s = socket.create_connection(("127.0.0.1", port))
        body = json.dumps({"text": LONG_EN[0], "locale": "en", "format": "aac"}).encode()
        s.sendall(b"POST /synthesize HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        socks.append(s)
    time.sleep(hold)
    for s in socks:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice-dir", required=True); ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--cpu", default="0"); ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--threads", default="1,2"); ap.add_argument("--inflight", default="1,3")
    ap.add_argument("--abandon", action="store_true"); ap.add_argument("--port", type=int, default=5911)
    a = ap.parse_args()
    for th in [int(x) for x in a.threads.split(",")]:
        p = start(a.port, a.voice_dir, a.python, a.cpu, th)
        try:
            post(a.port, "Warm up.", "en")  # first call loads lazy things
            for fl in [int(x) for x in a.inflight.split(",")]:
                for run in range(a.runs):
                    wall, svc = run_batch(a.port, fl)
                    print(f"threads={th} inflight={fl} run={run+1} wall_s={wall:.1f} "
                          f"mean_line_s={statistics.mean(svc):.2f} max_line_s={max(svc):.2f} peak_rss_mb={rss_mb(p.pid):.0f}", flush=True)
            if a.abandon:
                ok = []
                for run in range(a.runs):
                    abandon(a.port, 3, 0.5)
                    t = time.time(); post(a.port, SHORT_EN[0], "en"); ok.append(time.time() - t)
                print(f"threads={th} after 3 abandoned long lines, a short line took (s): "
                      + ", ".join(f"{x:.1f}" for x in ok), flush=True)
        finally:
            p.terminate(); p.wait()

if __name__ == "__main__":
    main()
