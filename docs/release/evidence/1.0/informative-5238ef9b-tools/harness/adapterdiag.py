"""Diagnostic, not Run 1: what gpt-oss sends through Bede's own OpenAI-compatible adapter.
usage: adapterdiag.py SRC_API OUT.json   (run with PYTHONPATH=SRC_API)"""
import asyncio, json, os, sys, time
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, "toolcheck.py")).read().split("\nmain(sys.argv[1]")[0])
from openai import AsyncOpenAI
from services.adapters import openai_compatible_adapter as A

SIX = ["offer_socratic_hint", "celebrate_discovery", "invite_handwriting", "suggest_next_subject", "record_skill_evidence", "request_narration"]
MODEL = "gpt-oss:20b"
PRAYER = "Gloria al Padre, y al Hijo, y al Espíritu Santo. Como era en el principio, ahora y siempre, por los siglos de los siglos. Amén."
ES_FIXED = PRAYER + "\n\n¡Buenos días, Sam! En la oración acabamos de decir «como era en el principio». ¿Qué crees que quiere decir «el principio»?"
out_path = sys.argv[2]
data = json.load(open(f"{SRC}/requests.json"))
cases = {c["id"]: c for c in data["cases"]}
tools = [{"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]}
         for t in data["tools"] if t["function"]["name"] in SIX]
SCEN = {s[0]: s for s in SCENARIOS}


class Tee:
    def __init__(self, raw, seen):
        self.raw, self.seen = raw, seen

    async def __aiter__(self):
        t0 = time.monotonic()
        async for chunk in self.raw:
            self.seen.append((round(time.monotonic() - t0, 2), chunk.model_dump(exclude_unset=True)))
            yield chunk


async def one(client, request, label):
    seen, events, row = [], [], {"label": label}
    ctx = A._StreamContext(None, request)
    start = time.monotonic()
    try:
        ctx._raw = Tee(await client.chat.completions.create(stream=True, stream_options={"include_usage": True}, **request), seen)
        async for ev in ctx:
            events.append(ev)
        final = await ctx.get_final_message()
        row["adapter_stop_reason"] = final.stop_reason
        row["adapter_tools"] = [{"name": b.name, "input": b.input} for b in final.content if b.type == "tool_use"]
    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {exc}"[:400]
    text, think, args, names, finish, usage = "", "", {}, {}, None, None
    for _, c in seen:
        usage = c.get("usage") or usage
        for ch in c.get("choices") or []:
            d = ch.get("delta") or {}
            finish = ch.get("finish_reason") or finish
            text += d.get("content") or ""
            think += d.get("reasoning") or d.get("reasoning_content") or ""
            for tc in d.get("tool_calls") or []:
                f = tc.get("function") or {}
                names[tc.get("index", 0)] = f.get("name") or names.get(tc.get("index", 0))
                args[tc.get("index", 0)] = args.get(tc.get("index", 0), "") + (f.get("arguments") or "")
    row.update(seconds=round(time.monotonic() - start, 2), finish_reason=finish, reply=text, thinking_chars=len(think),
               raw_tool_calls=[{"name": names[i], "arguments": args.get(i, "")} for i in names], usage=usage)
    print(label, "|", row.get("error", finish), "| think", len(think), "| out", (usage or {}).get("completion_tokens"),
          "| reply", len(text), repr(text[:90]), "|", [(c["name"], c["arguments"][:110]) for c in row["raw_tool_calls"]], flush=True)
    return row


async def run():
    ol = check.Ollama("http://127.0.0.1:11434")
    sent_as = check.context_copy(ol, MODEL)
    client = AsyncOpenAI(base_url="http://127.0.0.1:11434/v1", api_key="local", max_retries=0)
    rows = []

    def req(case_id, extra):
        case = cases[case_id]
        return A._build_request(sent_as, {"system": case["messages"][0]["content"], "tools": tools, "max_tokens": 500,
                                          "messages": case["messages"][1:] + extra})

    async def keep(r, label):
        rows.append(await one(client, r, label))
        json.dump(rows, open(out_path, "w"), indent=1, ensure_ascii=False)

    check.unload(ol, sent_as); time.sleep(3)
    for i in range(1, 5):
        await keep(req("gradeK-language-en", []), f"kindergarten-opener {'cold' if i == 1 else 'warm'} {i}")
    for sid, opener in (("discovery", None), ("switch", None), ("hint-es", ES_FIXED)):
        _, case_id, op, said, _ = SCEN[sid]
        for i in range(1, 7):
            await keep(req(case_id, [{"role": "assistant", "content": opener or op}, {"role": "user", "content": said}]), f"{sid} {i}")

    # Replay: the second round of a turn after a tool call, as the app builds it and as the OpenAI wire format expects it.
    said = "Tell me about the painting we saw."
    use = {"type": "tool_use", "id": "call_1", "name": "show_visual_aid", "input": {"visual_aid_id": "x"}}
    result = {"found": True, "title": "The Angelus", "artist": "Jean-François Millet"}
    history = [{"role": "assistant", "content": EN}, {"role": "user", "content": said},
               {"role": "assistant", "content": [use]},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": json.dumps(result)}]}]
    as_app = req("grade3-math-en", history)
    print("WIRE AS APP:", json.dumps(as_app["messages"][-3:], ensure_ascii=False), flush=True)
    fixed = dict(as_app, messages=as_app["messages"][:-2] + [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function",
         "function": {"name": use["name"], "arguments": json.dumps(use["input"])}}]},
        {"role": "tool", "tool_call_id": "call_1", "content": json.dumps(result)}])
    for i in range(1, 4):
        await keep(as_app, f"replay as-app {i}")
        await keep(fixed, f"replay openai-format {i}")


asyncio.run(run())
