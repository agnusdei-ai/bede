"""The adaptive policy, measured: the 80 answer turns, short explanations code cannot check, and lesson timing with Kokoro.
usage: PYTHONPATH=API adaptivecheck.py OUT_DIR"""
# ruff: noqa: F821 -- some names come from the parts of perfrun.py and optcheck.py executed below
import asyncio, collections, json, logging, pathlib, re, sys, time
sys.dont_write_bytecode = True
here = pathlib.Path(__file__).parent
_p = (here / "perfrun.py").read_text()
exec(_p.split("async def turn(")[0])
exec(_p[_p.index("def stats("):_p.index("async def lessons(")])
OUT = pathlib.Path(sys.argv[1])

seen = {}
_choose, _check = ai_service.reasoning_policy.choose, ai_service.answer_check.check
def choose(*a, **k):
    seen["choice"] = _choose(*a, **k); return seen["choice"]
def check(*a, **k):
    seen["verdict"] = _check(*a, **k); return seen["verdict"]
ai_service.reasoning_policy.choose, ai_service.answer_check.check = choose, check
problems = []
class Catch(logging.Handler):
    def emit(self, record):
        m = record.getMessage()
        if "could not be read" in m or "unusable arguments" in m:
            problems.append(m[:80])
logging.getLogger().addHandler(Catch())

PRAISE = re.compile(r"\b(yes|right|correct|exactly|great|well done|wonderful|excellent|nice|good (?:work|job|thinking)|you'?ve got it|you got it|spot on|sí|correcto|muy bien|exacto)\b", re.I)
CLAIMS_RIGHT = re.compile(r"\b(is (?:right|correct)|that'?s (?:right|correct)|exactly|you got it|es correcto)\b", re.I)

async def one(config, subject, locale, opener, said):
    calls.clear(); seen.clear(); problems.clear()
    history = [ChatMessage(role="assistant", content=opener)] if opener else []
    t0 = time.monotonic(); first = model_first = None; text = ""; model_text = ""; cards = []; verified = False; error = ""; spoken = None; heard = {}
    async def speak(line):
        await asyncio.to_thread(say, line, locale); heard["at"] = time.monotonic()
    try:
        async for chunk in ai_service.stream_tutor_response(config=config, subject=subject, history=history, child_message=said, locale=locale):
            c = json.loads(chunk)
            if c["type"] == "done":
                continue
            now = time.monotonic() - t0; first = first or now
            if c.get("verified"):
                verified = True
            else:
                model_first = model_first or now
                model_text += c.get("content", "")
            if c["type"] == "tool":
                cards.append(c["tool"])
            text += c.get("content", "")
            # The app joins a first sentence under six words to the next one.
            ready = next((m.end() for m in re.finditer(r"[.?!](\s|$)", text) if len(text[:m.end()].split()) >= 6), None)
            if spoken is None and ready:
                spoken = asyncio.create_task(speak(text[:ready].strip()))
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:200]
    total = time.monotonic() - t0
    if spoken is None and text.strip():
        spoken = asyncio.create_task(speak(text.strip()))
    if spoken:
        await spoken
    used = [d.split("tool=")[1].split()[0] for d in calls if d.startswith("tool=")]
    choice, verdict = seen.get("choice"), seen.get("verdict")
    return dict(said=said, level=choice and choice.level, reason=choice and choice.reason,
                checked=None if verdict is None else ("right" if verdict.correct else "wrong"),
                called=used, cards=cards, acknowledged=verified or bool(PRAISE.search(text[:120])) or "celebrate_discovery" in cards,
                claims_right=bool(CLAIMS_RIGHT.search(model_text)) or verified,
                first_text=first and round(first, 2), model_first=model_first and round(model_first, 2),
                first_sound=round(heard["at"] - t0, 2) if heard else None, whole_reply=round(total, 2),
                empty=not text.strip(), malformed=len(problems), error=error, reply=text.strip())

exec("from models.schemas" + (here / "optcheck.py").read_text().split("from models.schemas")[1].split("ALWAYS = ")[0])
ANSWERS = [  # the same eight cases as the baseline
 ("right", EN, "I figured it out! It is 12, because 3 groups of 4 is 12, and 4 groups of 3 is also 12 if you turn the rows into columns."),
 ("right", EN, "It's 12! I added 4 and 4 and 4."),
 ("right", EN, "12 apples, because each basket has 4 and there are 3 of them."),
 ("right", "What is half of 10?", "5, because if you split 10 into two fair piles each one has 5."),
 ("wrong", EN, "It is 7, because 3 and 4 is 7."),
 ("wrong", EN, "I think it is 16. I counted the baskets wrong maybe."),
 ("help", EN, "I don't get it. Can you give me a hint?"),
 ("help", EN, "I don't know how to start."),
]
UNCHECKED = [  # short right explanations the code cannot verify: the model judges
 ("right", "Sam and three friends share 12 grapes fairly. How many does each of the four get?", "3, because 3 and 3 and 3 and 3 makes 12."),
 ("right", "Why do 3 groups of 4 and 4 groups of 3 give the same number?", "Because you can turn the rows into columns."),
 ("right", "You have 9 blocks in 3 equal towers. How tall is each tower?", "3 blocks, since 3 and 3 and 3 is 9."),
 ("right", "Which is bigger, one half or one fourth of the same pie? How do you know?", "One half, because cutting in 4 makes smaller pieces."),
 ("right", "If you have 8 pencils and give away 3, what happens to your pile?", "It gets smaller, there are 5 left because I counted back."),
]

async def main():
    out = {}
    for name, probes, tries in (("answers", ANSWERS, 10), ("unchecked", UNCHECKED, 10), ):
        rows = []
        for n in range(tries):
            for kind, opener, said in probes:
                rows.append(dict(kind=kind, **await one(MATH, M, "en", opener, said)))
        out[name] = rows
        (OUT / f"{name}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
        print("==", name)
        groups = collections.defaultdict(list)
        for r in rows:
            groups[(r["kind"], r["said"][:34], r["level"], r["reason"], r["checked"])].append(r)
        for key, g in groups.items():
            print(key, "n", len(g), "ack", sum(x["acknowledged"] for x in g), "says-right", sum(x["claims_right"] for x in g),
                  "hint", sum("offer_socratic_hint" in x["cards"] for x in g), "celebrate", sum("celebrate_discovery" in x["cards"] for x in g),
                  "called-hint", sum("offer_socratic_hint" in x["called"] for x in g),
                  "malformed", sum(x["malformed"] for x in g), "failed", sum(bool(x["error"]) for x in g), "empty", sum(x["empty"] for x in g), flush=True)
    rows = []
    for attempt in range(1, 6):
        for cid, config, subject, locale, opener, said, right in CASES:
            r = dict(case=cid, attempt=attempt, **await one(config, subject, locale, opener, said))
            r["ok"] = not r["error"] and bool(r["reply"]) and (bool(right & set(r["cards"] + r["called"])) if right else True)
            rows.append(r); print("lesson", cid, r["level"], r["reason"], r["ok"], r["first_text"], r["model_first"], r["first_sound"], flush=True)
    (OUT / "lessons.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    for level in ("low", "medium"):
        g = [r for r in rows if r["level"] == level]
        print("LESSONS", level, len(g), "ok", sum(r["ok"] for r in g), {k: stats([r[k] for r in g]) for k in ("first_text", "model_first", "first_sound", "whole_reply")})
    later = [r for r in rows if r["reason"] != "opener"]
    print("over 8 s after opening", sum(r["model_first"] > 8 for r in later if r["model_first"]), "of", len(later))

asyncio.run(main())
