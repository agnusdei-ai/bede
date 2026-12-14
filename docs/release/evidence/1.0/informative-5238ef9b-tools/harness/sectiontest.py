"""Diagnostic, not Run 1: add Bede's instruction sections back one at a time and count right tool calls.
usage: sectiontest.py MODEL OUT.json [--think-off] [--only step,step]"""
import json, os, re, sys, time
sys.dont_write_bytecode = True
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "toolcheck.py")).read().split("\nmain(sys.argv[1]")[0])

NUDGE = "When one of your tools fits what the child asks, call that tool."
HEAD = re.compile(r"^(<constitution>|<active_learning_boundary>|<persona>|<sacred_rules>|<ethical_boundaries>|<physical_safety_guardrails>|<ai_literacy_guardrails>|<books_and_quotation>|<tools_guidance>|<diagnostic_guidance>|CURRENT SUBJECT:|COMPOSITION THIS SESSION:|<what_you_noticed_about_the_work>|[A-Z ]+SKILL DIAGNOSTIC)", re.M)


def sections(text):
    marks = [(m.start(), m.group(1).strip("<>:")) for m in HEAD.finditer(text)]
    if not marks or marks[0][0] > 0:
        marks = [(0, "preamble")] + marks
    ends = [p for p, _ in marks[1:]] + [len(text)]
    out = [(n, text[p:e]) for (p, n), e in zip(marks, ends)]
    assert "".join(t for _, t in out) == text
    return out


def run(model, out, think_off, only):
    data = json.load(open(f"{SRC}/requests.json"))
    cases = {c["id"]: c for c in data["cases"]}
    specs = {t["function"]["name"]: t["function"] for t in data["tools"]}
    split = {i: sections(cases[i]["messages"][0]["content"]) for i in {s[1] for s in SCENARIOS}}
    names = []
    for secs in split.values():
        for i, (n, _) in enumerate(secs):
            if n not in names:
                names.insert(names.index(secs[i - 1][0]) + 1 if i else 0, n)
    print("sections", [(n, len(t)) for n, t in split["grade3-math-en"]], flush=True)
    steps = [("none", [], ""), ("nudge only", [], NUDGE)]
    steps += [(f"+ {n}", names[: k + 1], "") for k, n in enumerate(names)]
    steps += [("full + nudge", names, NUDGE)]
    ol = check.Ollama("http://127.0.0.1:11434")
    sent_as = check.context_copy(ol, model)
    results = []
    for step, keep, extra in steps:
        if only and step not in only:
            continue
        rows = []
        for sid, case_id, opener, said, right in SCENARIOS:
            case = cases[case_id]
            system = "".join(t for n, t in split[case_id] if n in keep)
            if extra:
                system = (system + "\n\n" + extra).strip()
            messages = ([{"role": "system", "content": system}] if system else []) + case["messages"][1:] + [
                {"role": "assistant", "content": opener}, {"role": "user", "content": said}]
            for rep in range(REPEATS):
                body = {"model": sent_as, "messages": messages, "tools": data["tools"], "stream": False,
                        "options": {"num_predict": case["max_tokens"] or 500}}
                if think_off:
                    body["think"] = False
                row = {"scenario": sid, "repeat": rep + 1, "right": False, "calls": []}
                try:
                    r = ol.json("POST", "/api/chat", body)
                    msg = r.get("message") or {}
                    for c in msg.get("tool_calls") or []:
                        f = c["function"]
                        need = specs.get(f["name"], {}).get("parameters", {}).get("required", [])
                        ok = f["name"] in specs and all(k in (f.get("arguments") or {}) for k in need)
                        row["calls"].append(f["name"])
                        row["right"] = row["right"] or (ok and f["name"] in right)
                    row.update(reply=msg.get("content", ""), prompt_tokens=r.get("prompt_eval_count"),
                               reply_tokens=r.get("eval_count"), done_reason=r.get("done_reason"))
                except Exception as exc:
                    row["error"] = str(exc)[:200]
                rows.append(row)
        results.append({"step": step, "sections": keep, "nudge": bool(extra),
                        "system_chars": sum(len(t) for n, t in split["grade3-math-en"] if n in keep), "rows": rows})
        by = {s[0]: sum(x["right"] for x in rows if x["scenario"] == s[0]) for s in SCENARIOS}
        print(f"STEP {step}: {sum(x['right'] for x in rows)}/{len(rows)} {by} anycall={sum(bool(x['calls']) for x in rows)} "
              f"empty={sum(not x['calls'] and not (x.get('reply') or '').strip() for x in rows)} err={sum('error' in x for x in rows)} "
              f"tokens={rows[0].get('prompt_tokens')}", flush=True)
        json.dump({"model": model, "reasoning_off": think_off, "note": "diagnostic, not Run 1", "steps": results},
                  open(out, "w"), indent=1, ensure_ascii=False)
    check.unload(ol, sent_as)


only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else None
os.makedirs(os.path.dirname(sys.argv[2]), exist_ok=True)
run(sys.argv[1], sys.argv[2], "--think-off" in sys.argv, only)
print("=== sections finished")
