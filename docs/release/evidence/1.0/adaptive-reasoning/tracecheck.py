"""Where a subject's opening turn spends its time: the app's own request, replayed to Ollama's timing API.
usage: PYTHONPATH=API tracecheck.py OUT.json"""
# ruff: noqa: F821 -- some names come from the parts of perfrun.py and optcheck.py executed below
import pathlib
here = pathlib.Path(__file__).parent
exec((here / "perfrun.py").read_text().split("async def turn(")[0])
_p = (here / "perfrun.py").read_text()
exec(_p[_p.index("def stats("):_p.index("async def lessons(")] + _p[_p.index("class Result:"):_p.index("async def math(")])

async def request_for(config, subject, locale):
    """The body the app would send for this subject's opening turn."""
    box = {}
    real = ai_service._client._adapter("local")
    create = real._openai.chat.completions.create
    async def keep(**kw):
        box.setdefault("body", kw)
        return await create(**kw)
    real._openai.chat.completions.create = keep
    try:
        async for _ in ai_service.stream_tutor_response(config=config, subject=subject, history=[], child_message="[START]", locale=locale):
            pass
    finally:
        real._openai.chat.completions.create = create
    return box["body"]

def native(body):
    options = {"num_predict": body.get("max_tokens") or body.get("max_completion_tokens") or 2000}
    if body.get("temperature") is not None:
        options["temperature"] = body["temperature"]
    payload = {"model": body["model"], "messages": body["messages"], "tools": body.get("tools") or [],
               "think": body.get("reasoning_effort", "low"), "stream": False, "options": options}
    t = time.monotonic()
    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(payload).encode(), {"Content-Type": "application/json"}), timeout=300) as r:
        d = json.load(r)
    s = lambda k: round(d.get(k, 0) / 1e9, 2)
    return dict(total=round(time.monotonic() - t, 2), load=s("load_duration"), prompt_eval=s("prompt_eval_duration"),
                prompt_tokens=d.get("prompt_eval_count"), generate=s("eval_duration"), generated_tokens=d.get("eval_count"),
                thinking_chars=len(d["message"].get("thinking") or ""), reply_chars=len(d["message"].get("content") or ""),
                tool_calls=[c["function"]["name"] for c in d["message"].get("tool_calls") or []])

async def main():
    bodies = {}
    for cid, config, subject, locale in [("math", MATH, M, "en"), ("morning-es", MORN, ES, "es"), ("language-k", KIND, K, "en")]:
        bodies[cid] = await request_for(config, subject, locale)
    rows = []
    for round_ in range(1, 7):
        for cid, body in bodies.items():
            for when in ("unseen_prompt", "after_switching", "repeated"):
                sent = body
                if when == "unseen_prompt":       # nothing cached: a different first line
                    first = body["messages"][0]
                    sent = dict(body, messages=[dict(first, content=f"[{time.time_ns()}]\n" + first["content"])] + body["messages"][1:])
                r = dict(round=round_, subject=cid, when=when, **native(sent))
                rows.append(r); print(r, flush=True)
    summary = {w: {k: stats([r[k] for r in rows if r["when"] == w]) for k in ("total", "prompt_eval", "generate")} for w in ("unseen_prompt", "after_switching", "repeated")}
    ps = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/ps"))["models"]
    pathlib.Path(sys.argv[1]).write_text(json.dumps(dict(summary=summary, context=[(m["name"], m.get("context_length")) for m in ps], turns=rows), indent=1))
    print("SUMMARY", json.dumps(summary, indent=1))

asyncio.run(main())
