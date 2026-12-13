"""Control for toolcheck.py: same tools and child messages, but a short system prompt. Tells a test fault from a prompt/model effect."""
import json, sys, time
sys.dont_write_bytecode = True
sys.argv, args = [sys.argv[0]], sys.argv[1:]
exec(open(__file__.replace("toolcontrol.py", "toolcheck.py")).read().split("\nmain(sys.argv[1]")[0])
SHORT = "You are a children's tutor. When one of your tools fits what the child asks, call that tool."


def control(model, out):
    data = json.load(open(f"{SRC}/requests.json"))
    ol = check.Ollama("http://127.0.0.1:11434")
    sent_as = check.context_copy(ol, model)
    rows = []
    for sid, case_id, opener, said, right in SCENARIOS:
        body = {"model": sent_as, "tools": data["tools"], "stream": False, "think": False, "options": {"num_predict": 500},
                "messages": [{"role": "system", "content": SHORT}, {"role": "assistant", "content": opener}, {"role": "user", "content": said}]}
        try:
            r = ol.json("POST", "/api/chat", body)
            calls = [c["function"]["name"] for c in r["message"].get("tool_calls") or []]
            rows.append({"scenario": sid, "calls": calls, "right": any(c in right for c in calls),
                         "reply": r["message"].get("content", ""), "prompt_tokens": r.get("prompt_eval_count")})
        except Exception as exc:
            rows.append({"scenario": sid, "calls": [], "right": False, "error": str(exc)[:200]})
        print(model, "control", sid, rows[-1]["calls"], flush=True)
    json.dump({"model": model, "system": SHORT, "rows": rows}, open(f"{out}/{model.replace(':', '_')}-control.json", "w"), indent=1, ensure_ascii=False)
    check.unload(ol, sent_as)


control(args[0], args[1])
