"""A child who answers again at once, with Kokoro still working and the math check behind the reply.
usage: PYTHONPATH=API queuecheck.py OUT.json"""
# ruff: noqa: F821 -- some names come from the parts of perfrun.py and optcheck.py executed below
import pathlib
here = pathlib.Path(__file__).parent
exec((here / "perfrun.py").read_text().split("async def turn(")[0])
_p = (here / "perfrun.py").read_text()
exec(_p[_p.index("def stats("):_p.index("async def lessons(")] + _p[_p.index("class Result:"):_p.index("async def math(")])
from services.ai_service import _HELP_REQUEST  # noqa: fail early if the check changed

seen = {}
_choose = ai_service.reasoning_policy.choose
def choose(*a, **k):
    c = _choose(*a, **k); seen["level"] = c.level; return c
ai_service.reasoning_policy.choose = choose

def sentences(text):
    return [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s]

async def turn(history, said, sent, voice):
    """One reply. `voice` collects the synthesis tasks, which are left running."""
    first = None; text = ""; spoken = {}; model_first = None; seen.clear()
    async def speak(parts):
        for part in parts:
            if voice["stop"]:
                return
            await asyncio.to_thread(say, part, "en"); spoken.setdefault("at", time.monotonic())
    async for chunk in ai_service.stream_tutor_response(config=MATH, subject=Subject.mathematics, history=history, child_message=said, locale="en", db=Stub(), role="child"):
        c = json.loads(chunk)
        if c["type"] == "done":
            continue
        first = first or time.monotonic()
        if not c.get("verified"):
            model_first = model_first or time.monotonic()
        text += c.get("content", "")
    done = time.monotonic()
    task = asyncio.create_task(speak(sentences(text)))
    while "at" not in spoken and not task.done():
        await asyncio.sleep(0.02)
    return dict(text_latency=round((first or done) - sent, 2), spoken_latency=round(spoken["at"] - sent, 2) if "at" in spoken else None,
                reply_done=round(done - sent, 2), reply=text.strip(), level=seen.get("level"), model_first=round((model_first or done) - sent, 2)), task

async def main():
    ai_service._record_skill_evidence = capture
    core.database.AsyncSessionLocal = Session
    ai_service._load_mastery_vector_readonly = no_vector
    opener = [ChatMessage(role="assistant", content=EN)]
    answers = ["12, because 4 and 4 and 4 makes 12", "7", "3 groups of 4 is 12", "16", "I counted 4, 8, 12"]
    rows = []
    for n, said in enumerate(answers * 8):
        arm = "at_once" if n % 2 == 0 else "after_check_and_voice"
        try:
            saved.clear(); voice = {"stop": False}
            a, speaking = await turn(opener, said, time.monotonic(), voice)
            checks = list(_background_tasks); ended = {}
            for c in checks:
                c.add_done_callback(lambda _c: ended.__setitem__("at", time.monotonic()))
            if arm != "at_once":
                await asyncio.gather(*checks, speaking, return_exceptions=True)
            voice_busy = not speaking.done()
            check_pending = any(not c.done() for c in checks)
            voice["stop"] = True        # the app stops the old line when the child speaks; the piece in hand finishes
            sent = time.monotonic()
            history = opener + [ChatMessage(role="user", content=said), ChatMessage(role="assistant", content=a["reply"] or "Tell me more.")]
            b, speaking2 = await turn(history, "Can you give me a hint?", sent, {"stop": False})
            await asyncio.gather(speaking, speaking2, *list(_background_tasks), return_exceptions=True)
            wait = round(max(0.0, ended.get("at", sent) - sent), 2)
            b.pop("reply")
            rows.append(dict(said=said, arm=arm, check_started=bool(checks), check_pending_at_send=check_pending,
                             voice_busy_at_send=voice_busy, wait_behind_check=wait, saved=[s["outcome"] for s in saved], **b))
            print(rows[-1], flush=True)
        except Exception as exc:
            rows.append(dict(said=said, arm=arm, error=f"{type(exc).__name__}: {exc}"[:200])); print(rows[-1], flush=True)
            await asyncio.gather(*list(_background_tasks), return_exceptions=True)
    summary = {}
    for arm in ("at_once", "after_check_and_voice"):
        r = [x for x in rows if x["arm"] == arm and "error" not in x]
        summary[arm] = dict(levels=sorted({x["level"] for x in r}), turns=len(r), check_pending=sum(x["check_pending_at_send"] for x in r), voice_busy=sum(x["voice_busy_at_send"] for x in r),
                            **{k: stats([x[k] for x in r]) for k in ("text_latency", "model_first", "spoken_latency", "wait_behind_check")})
    pathlib.Path(sys.argv[1]).write_text(json.dumps(dict(summary=summary, errors=sum('error' in x for x in rows), turns=rows), indent=1))
    print("SUMMARY", json.dumps(dict(summary, errors=sum("error" in x for x in rows)), indent=1))

asyncio.run(main())
