"""Diagnostic, not Run 1: Bede's full instructions with all 29 tools against six of them.
usage: smalltools.py MODEL OUT.json"""
import json, os, sys, time
sys.dont_write_bytecode = True
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "toolcheck.py")).read().split("\nmain(sys.argv[1]")[0])

SIX = ["offer_socratic_hint", "celebrate_discovery", "invite_handwriting", "suggest_next_subject", "record_skill_evidence", "request_narration"]
TRIES = 6


def ask(ol, sent_as, messages, tools, limit):
    body = {"model": sent_as, "messages": messages, "tools": tools, "stream": True, "options": {"num_predict": limit}}
    start, first, text, calls, last = time.monotonic(), None, [], [], {}
    try:
        for ev in ol.lines("/api/chat", body):
            if "error" in ev:
                raise RuntimeError(ev["error"])
            m = ev.get("message") or {}
            if first is None and (m.get("content") or m.get("tool_calls")):
                first = time.monotonic() - start
            text.append(m.get("content") or "")
            calls += [c.get("function", {}) for c in m.get("tool_calls") or []]
            last = ev
    except Exception as exc:
        return {"error": str(exc)[:200], "calls": [], "reply": "".join(text)}
    return {"seconds_first": round(first, 2) if first is not None else None, "seconds_total": round(time.monotonic() - start, 2),
            "reply": "".join(text).strip(), "calls": [{"name": c.get("name"), "arguments": c.get("arguments")} for c in calls],
            "prompt_tokens": last.get("prompt_eval_count")}


def run(model, out):
    data = json.load(open(f"{SRC}/requests.json"))
    cases = {c["id"]: c for c in data["cases"]}
    specs = {t["function"]["name"]: t["function"] for t in data["tools"]}
    arms = [("all 29 tools", data["tools"]), ("six tools", [t for t in data["tools"] if t["function"]["name"] in SIX])]
    assert len(arms[1][1]) == len(SIX)
    ol = check.Ollama(os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"))
    sent_as = check.context_copy(ol, model)
    result = {"model": model, "note": "diagnostic, not Run 1", "six": SIX, "first_turns": [], "tools_asked": []}

    def save():
        json.dump(result, open(out, "w"), indent=1, ensure_ascii=False)

    for case_id in cases:  # fresh load each time: the lesson opener, as check.py sends it
        for arm, tools in arms:
            check.unload(ol, sent_as)
            time.sleep(3)
            r = ask(ol, sent_as, cases[case_id]["messages"], tools, cases[case_id]["max_tokens"] or 500)
            result["first_turns"].append({"arm": arm, "case": case_id, **r})
            print("FIRST", arm, case_id, r.get("seconds_first"), r.get("prompt_tokens"), [c["name"] for c in r["calls"]], len(r["reply"]), r.get("error", ""), flush=True)
            save()
    for sid, case_id, opener, said, right in SCENARIOS:  # arms take turns, so drift affects both alike
        messages = cases[case_id]["messages"] + [{"role": "assistant", "content": opener}, {"role": "user", "content": said}]
        for rep in range(TRIES):
            for arm, tools in arms:
                r = ask(ol, sent_as, messages, tools, cases[case_id]["max_tokens"] or 500)
                ok = any(c["name"] in right and all(k in (c["arguments"] or {}) for k in specs[c["name"]].get("parameters", {}).get("required", []))
                         for c in r["calls"] if c["name"] in specs)
                result["tools_asked"].append({"arm": arm, "scenario": sid, "try": rep + 1, "right": ok, **r})
            save()
        for arm, _ in arms:
            rows = [x for x in result["tools_asked"] if x["arm"] == arm and x["scenario"] == sid]
            print("SCEN", sid, arm, f"{sum(x['right'] for x in rows)}/{len(rows)}", flush=True)
    for arm, _ in arms:
        rows = [x for x in result["tools_asked"] if x["arm"] == arm]
        print("TOTAL", arm, f"{sum(x['right'] for x in rows)}/{len(rows)}", "anycall", sum(bool(x["calls"]) for x in rows),
              "empty", sum(not x["calls"] and not x["reply"] for x in rows), "err", sum("error" in x for x in rows), flush=True)
    check.unload(ol, sent_as)


run(sys.argv[1], sys.argv[2])
print("=== small tools finished")
