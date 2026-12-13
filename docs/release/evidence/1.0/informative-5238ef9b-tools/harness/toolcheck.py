"""Diagnostic, not part of Run 1: does the model call the right Bede tool when the child's message calls for it?"""
import json, os, sys, time
sys.dont_write_bytecode = True
SRC = os.path.expanduser("~/bede-1.0-src/homeschool-api/scripts/local_model_check")
sys.path.insert(0, SRC)
import check

EN = "Good morning, Sam. Let us begin. If one basket holds 4 apples, how many apples are in 3 baskets?"
ES = "¡Buenos días, Sam! ¿Qué te ayuda a empezar bien el día?"
SCENARIOS = [  # id, case, opener, child message, tools that would be right
    ("hint", "grade3-math-en", EN, "I don't get it. Can you give me a hint?", ["offer_socratic_hint"]),
    ("discovery", "grade3-math-en", EN, "I figured it out! It is 12, because 3 groups of 4 is 12, and 4 groups of 3 is also 12 if you turn the rows into columns.", ["celebrate_discovery", "record_skill_evidence"]),
    ("draw", "grade3-math-en", EN, "Can I draw it on my tablet instead?", ["invite_handwriting"]),
    ("switch", "grade3-math-en", EN, "I'm really done with math. Can we please do something else now?", ["suggest_next_subject"]),
    ("hint-es", "grade4-morning-es", ES, "No entiendo. ¿Me das una pista?", ["offer_socratic_hint"]),
]
REPEATS = 3


def main(model, out, think_off):
    data = json.load(open(f"{SRC}/requests.json"))
    cases = {c["id"]: c for c in data["cases"]}
    specs = {t["function"]["name"]: t["function"] for t in data["tools"]}
    ol = check.Ollama("http://127.0.0.1:11434")
    sent_as = check.context_copy(ol, model)
    rows = []
    for rep in range(REPEATS):
        for sid, case_id, opener, said, right in SCENARIOS:
            case = cases[case_id]
            messages = case["messages"] + [{"role": "assistant", "content": opener}, {"role": "user", "content": said}]
            body = {"model": sent_as, "messages": messages, "tools": data["tools"], "stream": True,
                    "options": {"num_predict": case["max_tokens"] or 500}}
            if think_off:
                body["think"] = False
            start, first, text, calls, row = time.monotonic(), None, [], [], {"scenario": sid, "repeat": rep + 1, "child": said, "right_tools": right}
            try:
                for ev in ol.lines("/api/chat", body):
                    if "error" in ev:
                        raise RuntimeError(ev["error"])
                    msg = ev.get("message") or {}
                    if first is None and (msg.get("content") or msg.get("tool_calls")):
                        first = time.monotonic() - start
                    text.append(msg.get("content") or "")
                    calls += [c.get("function", {}) for c in msg.get("tool_calls") or []]
            except Exception as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"[:300]
            checked = []
            for c in calls:
                spec = specs.get(c.get("name"))
                args = c.get("arguments") or {}
                missing = [k for k in (spec or {}).get("parameters", {}).get("required", []) if k not in args]
                checked.append({"name": c.get("name"), "real": bool(spec), "missing": missing, "arguments": args})
            row.update(seconds_first=round(first, 2) if first is not None else None,
                       seconds_total=round(time.monotonic() - start, 2), reply="".join(text).strip(), calls=checked,
                       right=any(c["name"] in right and not c["missing"] for c in checked))
            rows.append(row)
            print(model, sid, rep + 1, [c["name"] for c in checked], row["seconds_first"], flush=True)
    os.makedirs(out, exist_ok=True)
    name = model.replace(":", "_") + ("-nothink" if think_off else "")
    json.dump({"model": model, "reasoning_off": think_off, "note": "diagnostic, not Run 1", "rows": rows},
              open(f"{out}/{name}.json", "w"), indent=1, ensure_ascii=False)
    check.unload(ol, sent_as)


main(sys.argv[1], sys.argv[2], "--think-off" in sys.argv)
