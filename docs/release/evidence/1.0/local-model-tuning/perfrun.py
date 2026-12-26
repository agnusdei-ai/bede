# ruff: noqa: F821  (names come from the sibling script this one exec()s)
"""One run: lesson turns at medium and low with Kokoro, the math check and what it delays, note checking, memory."""
import asyncio, base64, io, json, os, pathlib, re, statistics, subprocess, sys, time, urllib.request, wave
sys.dont_write_bytecode = True
here = pathlib.Path(__file__).parent
exec((here / "optcheck.py").read_text().split("arm, subject_now, seen")[0].split("from models.schemas")[0])
import core.database
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
exec("M, ES, K" + (here / "optcheck.py").read_text().split("M, ES, K")[1].split("ALWAYS = ")[0])
from core.audit import _background_tasks
from services import ai_service, play_back
OUT = pathlib.Path(sys.argv[1]); calls = []; saved = []
ai_service.log_event_nowait = lambda event, **kw: calls.append(str(kw.get("detail", "")))

def say(text, locale):
    req = urllib.request.Request("http://127.0.0.1:5055/synthesize", json.dumps({"text": text, "locale": locale}).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()

async def turn(config, subject, locale, history, said, **extra):
    calls.clear(); t0 = time.monotonic(); first = None; text = ""; spoken = None; heard = {}
    async def speak(line):
        await asyncio.to_thread(say, line, locale); heard["at"] = time.monotonic()
    async for chunk in ai_service.stream_tutor_response(config=config, subject=subject, history=history, child_message=said, locale=locale, **extra):
        c = json.loads(chunk)
        if c["type"] == "done":
            continue
        first = first or time.monotonic() - t0
        text += c.get("content", "")
        end = re.search(r"[.?!](\s|$)", text)
        if spoken is None and end:
            spoken = asyncio.create_task(speak(text[:end.end()].strip()))
    total = time.monotonic() - t0
    if spoken is None and text.strip():
        spoken = asyncio.create_task(speak(text.strip()))
    if spoken:
        await spoken
    used = [d.split("tool=")[1].split()[0] for d in calls if d.startswith("tool=")]
    return dict(first_text=round(first or total, 2), first_sound=round(heard["at"] - t0, 2) if spoken else None,
                whole_reply=round(total, 2), used=used, empty=text.strip() == ai_service.empty_turn_response(locale), reply=text.strip())

def stats(values):
    v = sorted(x for x in values if x is not None)
    return dict(n=len(v), median=round(statistics.median(v), 2), p90=round(v[max(0, int(len(v) * .9 + .999) - 1)], 2), max=round(v[-1], 2))

async def lessons():
    rows = []
    for attempt in range(1, 6):
        for i, (cid, config, subject, locale, opener, said, right) in enumerate(CASES):
            for level in (("medium", "low") if (attempt + i) % 2 else ("low", "medium")):
                config.quick_replies = level == "low"
                r = await turn(config, subject, locale, [ChatMessage(role="assistant", content=opener)] if opener else [], said)
                r.update(case=cid, level=level, attempt=attempt, opening=opener is None,
                         ok=not r["empty"] and bool(r["reply"]) and (bool(right & set(r["used"])) if right else True))
                rows.append(r)
                print("lesson", attempt, cid, level, r["ok"], r["first_text"], r["first_sound"], flush=True)
    return rows

class Result:
    def scalar_one_or_none(self): return None
    def scalars(self): return self
    def all(self): return []
    def first(self): return None
    def scalar(self): return None
    def __iter__(self): return iter(())
class Stub:
    async def get(self, *a, **k): return None
    async def execute(self, *a, **k): return Result()
    def in_transaction(self): return False
    async def commit(self): pass
    async def flush(self): pass
    async def rollback(self): pass
    def add(self, *a): pass
class Session:
    async def __aenter__(self): return object()
    async def __aexit__(self, *a): return False
async def capture(db, demo_code, config, subject, tool_input, session_id=None):
    saved.append(tool_input); return True
async def no_vector(*a, **k): return None, 0

async def math():
    """A math answer, then the child's next turn: at once, or after the check has finished."""
    ai_service._record_skill_evidence = capture
    core.database.AsyncSessionLocal = Session
    ai_service._load_mastery_vector_readonly = no_vector
    config = MATH.model_copy(update={"quick_replies": False})
    opener = [ChatMessage(role="assistant", content=EN)]
    rows = []
    for n, said in enumerate(["12, because 4 and 4 and 4 makes 12", "7", "3 groups of 4 is 12", "16", "I counted 4, 8, 12"] * 2):
        at_once = n % 2 == 0
        saved.clear()
        await turn(config, Subject.mathematics, "en", opener, said, db=Stub(), role="child")
        t = time.monotonic()
        pending = list(_background_tasks)
        if not at_once:
            await asyncio.gather(*pending, return_exceptions=True)
        check_s = round(time.monotonic() - t, 2) if not at_once else None
        nxt = await turn(config, Subject.mathematics, "en", opener, "Can you give me a hint?")
        await asyncio.gather(*list(_background_tasks), return_exceptions=True)
        rows.append(dict(said=said, sent_at_once=at_once, check_started=bool(pending), check_s=check_s,
                         next_first_text=nxt["first_text"], saved=[s["outcome"] for s in saved]))
        print("math", rows[-1], flush=True)
    return rows

def notes():
    rows = []
    for level in ("3", "6", "9"):
        for seed in range(10):
            asked = play_back.melody(level, seed)
            wav = base64.b64decode(play_back.melody_sound(asked))
            t = time.monotonic(); heard = play_back.hear(wav)
            rows.append(dict(level=level, seconds=round(time.monotonic() - t, 2), right=[h % 12 for h in heard] == [a % 12 for a in asked]))
    return rows

async def main():
    result = {"lessons": await lessons(), "math": await math(), "play_it_back": notes()}
    by = lambda level: [r for r in result["lessons"] if r["level"] == level]
    summary = {}
    for level in ("medium", "low"):
        rows = by(level); later = [r for r in rows if not r["opening"]]
        slow = run = 0; tripped = False
        for r in later:
            run = run + 1 if r["first_text"] > 8 else 0; tripped |= run >= 2
        summary[level] = dict(turns=len(rows), right=sum(r["ok"] for r in rows), empty=sum(r["empty"] for r in rows),
                              first_text=stats([r["first_text"] for r in rows]), first_sound=stats([r["first_sound"] for r in rows]),
                              whole_reply=stats([r["whole_reply"] for r in rows]), over_8s_after_opening=sum(r["first_text"] > 8 for r in later),
                              fallback_would_trip=tripped)
    m = result["math"]
    summary["math"] = dict(check_seconds=stats([r["check_s"] for r in m]), saved=sum(bool(r["saved"]) for r in m), answers=len(m),
                           next_turn_first_text_sent_at_once=stats([r["next_first_text"] for r in m if r["sent_at_once"]]),
                           next_turn_first_text_after_check=stats([r["next_first_text"] for r in m if not r["sent_at_once"]]))
    p = result["play_it_back"]
    summary["play_it_back"] = dict(right=sum(r["right"] for r in p), of=len(p), seconds=stats([r["seconds"] for r in p]))
    loaded = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/ps"))["models"]
    summary["memory_gb"] = {m_["name"]: round(m_["size"] / 1e9, 1) for m_ in loaded}
    result["summary"] = summary
    OUT.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print("SUMMARY", json.dumps(summary, indent=1))

asyncio.run(main())
