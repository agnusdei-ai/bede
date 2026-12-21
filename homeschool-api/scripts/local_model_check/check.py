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
     constitution and that subject's tools), then a
     follow-up turn with the child's answer, for each sample case.

It reports, per turn: load time, time to the first answer text a child would
see (not the model's thinking, and not a tool call that shows nothing), how
many prompt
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
import re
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
CUT_PROMPT_BELOW = 10000        # a first turn holds about 13,000 or more; fewer than this was cut short
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
# 1.0 reports the wait against this; it is not a pass or fail limit
# (docs/release/MAC_ACCEPTANCE_1.0.md).
REFERENCE_SECONDS = 30
# Tool calls that put text in front of the child, with the arguments any one of
# which the card needs (ai_service._render_tool_card; a test holds them to it).
CARD_TOOLS = {
    "request_narration": ("prompt",),
    "invite_handwriting": ("prompt",),
    "invite_map_practice": (),
    "invite_logic_practice": (),
    "invite_music_practice": (),
    "invite_practice": ("area",),
    "invite_classical_practice": (),       # the server composes this card
    "invite_essay_studio": (),
    "invite_orators_studio": (),
    "offer_socratic_hint": ("hint_question",),
    "celebrate_discovery": ("encouragement", "specific_insight"),
    "connect_to_faith": ("connection",),
}
# The app asks the model again only after one of these, and never after a
# terminal one (services/tool_registry.py; the same test).
REACTABLE_TOOLS = {"show_visual_aid", "assess_narration"}
TERMINAL_TOOLS = {"suggest_next_subject"}
MAX_ROUNDS = 3                  # ai_service._MAX_TOOL_LOOP_ROUNDS
# gpt-oss thinks out of the reply's token budget. Bede asks for low on an
# opening turn and usually medium once the child has said something, with more
# room (services/reasoning_policy.py; openai_compatible_adapter; a test holds
# the figure). Without these the check measured a turn Bede never sends.
THINKING_MAX_TOKENS = 2000


def as_bede_sends(model: str, max_tokens, opening: bool) -> dict:
    """The reply budget and reasoning level for this turn, as request fields."""
    budget = max_tokens or 500
    if "gpt-oss" not in model:
        return {"options": {"num_predict": budget}}
    if opening:
        return {"options": {"num_predict": budget}, "think": "low"}
    return {"options": {"num_predict": max(budget, THINKING_MAX_TOKENS)}, "think": "medium"}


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


def shows_text(call: dict) -> bool:
    """Whether this tool call renders a card the child can read."""
    fn = call.get("function") or {}
    needs = CARD_TOOLS.get(fn.get("name"))
    if needs is None:
        return False
    args = fn.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return False
    return not needs or (isinstance(args, dict) and any(str(args.get(k) or "").strip() for k in needs))


def turn(ol: Ollama, model: str, messages: list, tools: list, max_tokens, opening: bool = True) -> dict:
    """One turn over /api/chat as Bede runs it, with Ollama's own timings.

    The load, prompt and speed figures are the first request's. The waits run
    from that request to the first output of any kind, and to the first answer
    text a child would see; the second is None when the turn showed none.
    """
    start = time.monotonic()
    first_output = first_text = None
    convo = list(messages)
    text, calls, final, rounds = [], [], None, 0
    settings = as_bede_sends(model, max_tokens, opening)
    while rounds < MAX_ROUNDS:
        rounds += 1
        body = {"model": model, "messages": convo, "tools": tools, "stream": True, **settings}
        said, round_calls, done = [], [], {}
        for ev in ol.lines("/api/chat", body):
            if "error" in ev:
                raise RuntimeError(ev["error"])
            msg = ev.get("message") or {}
            content, new_calls = msg.get("content") or "", msg.get("tool_calls") or []
            now = time.monotonic() - start
            if first_output is None and (content or new_calls):
                first_output = now
            if first_text is None and (content.strip() or any(shows_text(c) for c in new_calls)):
                first_text = now
            said.append(content)
            round_calls.extend(new_calls)
            if ev.get("done"):
                done = ev
        if final is None:
            final = done
        text.extend(said)
        calls.extend(round_calls)
        names = [c.get("function", {}).get("name") for c in round_calls]
        if first_text is not None or not REACTABLE_TOOLS.intersection(names) or TERMINAL_TOOLS.intersection(names):
            break
        convo = convo + [{"role": "assistant", "content": "".join(said), "tool_calls": round_calls}]
        convo += [{"role": "tool", "tool_name": n, "content": '{"ok": true}'} for n in names]
    ns = 1e9

    def rate(count, dur):
        return round(count / (dur / ns), 1) if count and dur else None

    def seconds(value):
        return round(value, 2) if value is not None else None

    reply = "".join(text).strip()
    tool_names = [c.get("function", {}).get("name") for c in calls]
    known = {t["function"]["name"] for t in tools}
    return {
        "seconds_total": round(time.monotonic() - start, 2),
        "seconds_to_first_word": seconds(first_text),
        "seconds_to_first_output": seconds(first_output),
        "rounds": rounds,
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


def opener(turn_result: dict, learner: str) -> dict:
    """The 1.0 pass line for a first turn (docs/release/RELEASE_RECORD_1.0.md,
    assessed 2026-12-19): it shows text, greets the learner by name and ends
    on a question, with no error. Bede's tools answer something the child has
    done, so a first turn needs none; tool calls are reported, not required.
    This check talks to Ollama directly, so Bede's own safety-check message
    cannot appear here; an error is any failure that stops the turn."""
    reply = turn_result.get("reply") or ""
    missing = []
    if not reply:
        missing.append("no text")
    if learner and not re.search(rf"\b{re.escape(learner)}\b", reply):
        missing.append(f"no greeting by name ({learner})")
    if not turn_result.get("ends_on_a_question"):
        missing.append("does not end on a question")
    return {"passes": not missing, "missing": missing}


def check_model(ol: Ollama, model: str, data: dict) -> dict:
    out = {"model": model, "cases": []}
    try:
        pull(ol, model)
        copy = context_copy(ol, model)
        out["sent_as"] = copy
        for case in data["cases"]:
            unload(ol, copy)
            print(f"  {model}: {case['id']} (first turn, cold)", flush=True)
            first = turn(ol, copy, case["messages"], case["tools"], case["max_tokens"])
            follow_msgs = case["messages"] + [{"role": "assistant", "content": first["reply"] or "…"},
                                              {"role": "user", "content": case["follow_up"]}]
            print(f"  {model}: {case['id']} (follow-up turn)", flush=True)
            second = turn(ol, copy, follow_msgs, case["tools"], case["max_tokens"], opening=False)
            first["opener"] = opener(first, data.get("learner", ""))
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
    rows = ["| Model | Case | Prompt tokens read | Cut? | Load s | Cold: first answer text s | Prompt tok/s | Reply tok/s | Warm: first answer text s | In GPU | Ends on ? | Opener | Tools |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]

    def wait(t):
        value = t["seconds_to_first_word"]
        return "NO TEXT" if value is None else value
    for m in report["models"]:
        if m["status"] != "RAN":
            rows.append(f"| {m['model']} | — | {m['status']}: {m.get('error', '')} |" + " |" * 10)
            continue
        for c in m["cases"]:
            f, s = c["first_turn"], c["follow_up"]
            rows.append("| " + " | ".join(str(x) for x in (
                m["model"], c["case"], f["prompt_tokens_read"], "YES" if c["prompt_was_cut"] else "no",
                f["seconds_loading"], wait(f), f["prompt_tokens_per_second"],
                f["reply_tokens_per_second"], wait(s),
                c["where_it_runs"].get("share_in_gpu"), f["ends_on_a_question"],
                "PASS" if f["opener"]["passes"] else "FAIL: " + "; ".join(f["opener"]["missing"]),
                ", ".join(f["tool_calls"]) or "—")) + " |")
    head = (f"# Local model check, {report['when']}\n\n"
            f"Machine: {report['machine']}. Ollama {report['ollama']}.\n\n"
            "Measurements only; read the replies in the JSON report before deciding anything. "
            "'Cut? YES' means the model read fewer tokens than Bede's first turn holds. "
            "'Cold' is the first turn after unloading the model; 'warm' is the follow-up. 'First answer text' "
            "is text the child would see, not thinking or a silent tool call; 'NO TEXT' means the turn showed "
            f"none. 'Opener' is the 1.0 pass line for a first turn: text, a greeting by the learner's name and a "
            "closing question, with no error. 'Tools' is reported, not required. "
            f"{REFERENCE_SECONDS} s is a reference for reporting, not a pass or fail limit. Speech is "
            "not measured here.\n\n")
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
