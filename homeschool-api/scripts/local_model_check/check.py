#!/usr/bin/env python3
"""How a local model runs Bede's real lesson turn on this computer.

Standard library only, so it runs on a Mac with nothing but its own Python.
run_on_mac.sh installs Ollama and picks the model; this does the measuring.
For each model it:

  1. downloads the model if Ollama does not have it (POST /api/pull);
  2. makes the same 32K-context copy Bede makes
     (services/adapters/ollama_context.py: POST /api/create with "from" and
     num_ctx 32768, same files, nothing downloaded);
  3. unloads it, so the first turn is measured cold, as after a restart;
  4. sends Bede's real first lesson turn from requests.json (its rules,
     constitution and 19 tools, about 17,000-19,000 tokens), then a
     follow-up turn with the child's answer, for each sample case.

It reports, per turn: load time, time to the first word, how many prompt
tokens the model actually read (if this is near 4,096 the prompt was cut),
prompt and reply speed in tokens per second, and whether the reply ended on
a question or called a real Bede tool; and per model, how much of it sits in
the GPU (GET /api/ps). These are measurements, not a quality verdict: read
the replies in the report before deciding anything.

Only a loopback Ollama is accepted. Nothing about a real child is sent: the
learner is the sample "Sam". The report is written to this computer only.

    python3 check.py --models ministral-3:3b granite3.3:8b
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
CONTEXT_TOKENS = 32768          # services/adapters/ollama_context.py
SUFFIX = "-bede-ctx"
CUT_PROMPT_BELOW = 15000        # a first turn reading fewer tokens than this was cut short
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def derived_name(model: str) -> str:
    """Same rule as ollama_context.derived_name (a test holds them equal)."""
    name, _, tag = model.rpartition(":")
    if not name or "/" in tag:
        name, tag = model, "latest"
    return f"{name}:{tag}{SUFFIX}{CONTEXT_TOKENS // 1024}k"


class Ollama:
    def __init__(self, url: str):
        host = urlsplit(url).hostname
        if host not in LOOPBACK:
            raise SystemExit(f"Refusing {url}: only an Ollama on this computer is checked.")
        self.url = url.rstrip("/")

    def _req(self, method, path, body=None, timeout=1800):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=timeout)

    def json(self, method, path, body=None, timeout=600):
        with self._req(method, path, body, timeout) as resp:
            return json.loads(resp.read() or b"{}")

    def lines(self, path, body, timeout=1800):
        with self._req("POST", path, body, timeout) as resp:
            for raw in resp:
                raw = raw.strip()
                if raw:
                    yield json.loads(raw)

    def installed(self) -> set:
        return {m["name"] for m in self.json("GET", "/api/tags").get("models", [])}

    def version(self) -> str:
        return self.json("GET", "/api/version").get("version", "?")


def pull(ol: Ollama, model: str) -> None:
    names = ol.installed()
    if model in names or f"{model}:latest" in names:
        print(f"  {model}: already downloaded")
        return
    print(f"  {model}: downloading (several GB; first time only)")
    last = -1
    for ev in ol.lines("/api/pull", {"model": model, "stream": True}, timeout=7200):
        if "error" in ev:
            raise RuntimeError(ev["error"])
        if ev.get("total"):
            pct = int(100 * ev.get("completed", 0) / ev["total"])
            if pct // 10 != last // 10:
                print(f"    {pct}%", flush=True)
                last = pct


def context_copy(ol: Ollama, model: str) -> str:
    copy = derived_name(model)
    ol.json("POST", "/api/create", {"model": copy, "from": model,
                                    "parameters": {"num_ctx": CONTEXT_TOKENS}, "stream": False})
    return copy


def unload(ol: Ollama, model: str) -> None:
    try:
        ol.json("POST", "/api/generate", {"model": model, "keep_alive": 0}, timeout=60)
    except urllib.error.URLError:
        pass


def turn(ol: Ollama, model: str, messages: list, tools: list, max_tokens) -> dict:
    """One streamed /api/chat turn with Ollama's own timings."""
    body = {"model": model, "messages": messages, "tools": tools, "stream": True,
            "options": {"num_predict": max_tokens or 500}}
    start = time.monotonic()
    first = None
    text, calls, final = [], [], {}
    for ev in ol.lines("/api/chat", body):
        if "error" in ev:
            raise RuntimeError(ev["error"])
        msg = ev.get("message") or {}
        if first is None and (msg.get("content") or msg.get("tool_calls")):
            first = time.monotonic() - start
        text.append(msg.get("content") or "")
        calls.extend(msg.get("tool_calls") or [])
        if ev.get("done"):
            final = ev
    ns = 1e9

    def rate(count, dur):
        return round(count / (dur / ns), 1) if count and dur else None

    reply = "".join(text).strip()
    tool_names = [c.get("function", {}).get("name") for c in calls]
    known = {t["function"]["name"] for t in tools}
    return {
        "seconds_total": round(time.monotonic() - start, 2),
        "seconds_to_first_word": round(first, 2) if first is not None else None,
        "seconds_loading": round(final.get("load_duration", 0) / ns, 2),
        "prompt_tokens_read": final.get("prompt_eval_count"),
        "prompt_tokens_per_second": rate(final.get("prompt_eval_count"), final.get("prompt_eval_duration")),
        "reply_tokens": final.get("eval_count"),
        "reply_tokens_per_second": rate(final.get("eval_count"), final.get("eval_duration")),
        "ends_on_a_question": reply.rstrip(" *_\"'”»)").endswith("?"),
        "tool_calls": tool_names,
        "tool_calls_all_real": all(n in known for n in tool_names),
        "reply": reply,
    }


def where_it_runs(ol: Ollama, model: str) -> dict:
    for m in ol.json("GET", "/api/ps").get("models", []):
        if m.get("name") == model or m.get("model") == model:
            size, vram = m.get("size") or 0, m.get("size_vram") or 0
            return {"memory_gb": round(size / 1e9, 1),
                    "share_in_gpu": f"{round(100 * vram / size)}%" if size else None,
                    "context": m.get("context_length")}
    return {}


def check_model(ol: Ollama, model: str, data: dict) -> dict:
    out = {"model": model, "cases": []}
    try:
        pull(ol, model)
        copy = context_copy(ol, model)
        out["sent_as"] = copy
        for case in data["cases"]:
            unload(ol, copy)
            print(f"  {model}: {case['id']} (first turn, cold)", flush=True)
            first = turn(ol, copy, case["messages"], data["tools"], case["max_tokens"])
            follow_msgs = case["messages"] + [{"role": "assistant", "content": first["reply"] or "…"},
                                              {"role": "user", "content": case["follow_up"]}]
            print(f"  {model}: {case['id']} (follow-up turn)", flush=True)
            second = turn(ol, copy, follow_msgs, data["tools"], case["max_tokens"])
            out["cases"].append({"case": case["id"], "first_turn": first, "follow_up": second,
                                 "prompt_was_cut": (first["prompt_tokens_read"] or 0) < CUT_PROMPT_BELOW,
                                 "where_it_runs": where_it_runs(ol, copy)})
        out["status"] = "RAN"
    except (urllib.error.URLError, RuntimeError, OSError) as exc:
        out["status"] = "ERROR"
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def machine() -> dict:
    info = {"os": platform.platform(), "machine": platform.machine()}
    if sys.platform == "darwin":
        def sysctl(key):
            try:
                return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True).stdout.strip()
            except OSError:
                return ""
        info["chip"] = sysctl("machdep.cpu.brand_string")
        mem = sysctl("hw.memsize")
        info["memory_gb"] = round(int(mem) / 2**30) if mem.isdigit() else None
    return info


def markdown(report: dict) -> str:
    rows = ["| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for m in report["models"]:
        if m["status"] != "RAN":
            rows.append(f"| {m['model']} | — | {m['status']}: {m.get('error', '')} |" + " |" * 9)
            continue
        for c in m["cases"]:
            f, s = c["first_turn"], c["follow_up"]
            rows.append("| " + " | ".join(str(x) for x in (
                m["model"], c["case"], f["prompt_tokens_read"], "YES" if c["prompt_was_cut"] else "no",
                f["seconds_loading"], f["seconds_to_first_word"], f["prompt_tokens_per_second"],
                f["reply_tokens_per_second"], s["seconds_to_first_word"],
                c["where_it_runs"].get("share_in_gpu"), f["ends_on_a_question"],
                ", ".join(f["tool_calls"]) or "—")) + " |")
    head = (f"# Local model check, {report['when']}\n\n"
            f"Machine: {report['machine']}. Ollama {report['ollama']}.\n\n"
            "Measurements only; read the replies in the JSON report before deciding anything. "
            "'Cut? YES' means the model read fewer tokens than Bede's first turn holds.\n\n")
    return head + "\n".join(rows) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--models", nargs="+", required=True)
    p.add_argument("--url", default="http://127.0.0.1:11434")
    p.add_argument("--out", type=Path, default=Path.cwd() / "bede-local-model-check")
    args = p.parse_args()
    ol = Ollama(args.url)
    data = json.loads((HERE / "requests.json").read_text(encoding="utf-8"))
    report = {"when": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
              "machine": machine(), "ollama": ol.version(), "requests_date": data["date"], "models": []}
    for model in args.models:
        print(f"Checking {model}", flush=True)
        report["models"].append(check_model(ol, model, data))
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (args.out / f"check-{stamp}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    md = markdown(report)
    (args.out / f"check-{stamp}.md").write_text(md, encoding="utf-8")
    print("\n" + md)
    print(f"Report: {args.out / ('check-' + stamp + '.md')} (and .json with every reply)")
    return 0 if all(m["status"] == "RAN" for m in report["models"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
