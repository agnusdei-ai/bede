"""gpt-oss judges each performance from the notes a detector heard. usage: PYTHONPATH=API judgecheck.py"""
import json, pathlib, statistics, sys, time
sys.dont_write_bytecode = True
from openai import OpenAI
from services.ai_service import _constitution_preamble

OUT = pathlib.Path.home() / "Bede-Acceptance/music"
MODEL = "gpt-oss:20b-bede-ctx32k"
NAMES = "C C# D D# E F F# G G# A A# B".split()
name = lambda notes: " ".join("+".join(f"{NAMES[m % 12]}{m // 12 - 1}" for m in g) for g in notes) or "(nothing)"
client = OpenAI(base_url="http://127.0.0.1:11434/v1", api_key="local", timeout=120)
TASK = ("A child was asked to play these notes, and a note detector wrote down what it heard. Decide whether "
        "the two are the same notes in the same order. Answer with JSON only: "
        '{"correct": true or false, "say": "one or two kind sentences to the child; if wrong, name the first place that differs"}')

def judge(asked, heard):
    t = time.monotonic()
    r = client.chat.completions.create(model=MODEL, max_tokens=800, reasoning_effort="low", response_format={"type": "json_object"},
        messages=[{"role": "system", "content": _constitution_preamble() + "\n\n" + TASK},
                  {"role": "user", "content": f"Asked: {name(asked)}\nHeard: {name(heard)}"}])
    try:
        v = json.loads(r.choices[0].message.content)
    except Exception:
        v = {}
    return v.get("correct"), v.get("say", ""), round(time.monotonic() - t, 2)

rows = json.load(open(OUT / "detectors.json"))
out = []
for det in ("pyin", "basic_pitch"):
    for r in rows:
        verdict, say, s = judge(r["asked"], r[det])
        truth = r["played"] == r["asked"]
        out.append(dict(detector=det, piece=r["piece"], style=r["style"], kind=r["kind"], asked=name(r["asked"]), played=name(r["played"]),
                        heard=name(r[det]), truth=truth, verdict=verdict, verdict_right=verdict == truth,
                        judge_matches_heard=verdict == (r[det] == r["asked"]), say=say, seconds=s))
        json.dump(out, open(OUT / "judged.json", "w"), indent=1)
    d = [x for x in out if x["detector"] == det]
    print(det, f"end to end {sum(x['verdict_right'] for x in d)}/{len(d)}", f"judge right about what it was given {sum(x['judge_matches_heard'] for x in d)}/{len(d)}",
          f"wrongly told a right player they were wrong: {sum(x['truth'] and x['verdict'] is False for x in d)}",
          f"praised a wrong one: {sum(not x['truth'] and x['verdict'] is True for x in d)}", "median s", statistics.median(x["seconds"] for x in d), flush=True)
