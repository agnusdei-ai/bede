# ruff: noqa: F821  (names come from the sibling script this one exec()s)
"""The committed lesson path with Kokoro speaking each reply. usage: PYTHONPATH=API voicecheck.py OUT.json turns_per_case"""
import asyncio, io, json, re, sys, time, urllib.request, wave
sys.dont_write_bytecode = True
exec(open("optcheck.py").read().split("arm, subject_now, seen")[0].split("from models.schemas")[0])
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
exec("M, ES, K" + open("optcheck.py").read().split("M, ES, K")[1].split("ALWAYS = ")[0])
from services import ai_service
calls = []
ai_service.log_event_nowait = lambda event, **kw: calls.append(str(kw.get("detail", "")))

def say(text, locale):
    t = time.monotonic()
    req = urllib.request.Request("http://127.0.0.1:5055/synthesize", json.dumps({"text": text, "locale": locale}).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    with wave.open(io.BytesIO(data)) as w:
        seconds = w.getnframes() / w.getframerate()
    return round(time.monotonic() - t, 2), round(seconds, 1)

async def main():
    rows = []
    for attempt in range(1, int(sys.argv[2]) + 1):
        for cid, config, subject, locale, opener, said, right in CASES:
            calls.clear()
            history = [ChatMessage(role="assistant", content=opener)] if opener else []
            t0 = time.monotonic(); first = first_audio = None; text = ""; spoken = None
            async for chunk in ai_service.stream_tutor_response(config=config, subject=subject, history=history, child_message=said, locale=locale):
                c = json.loads(chunk)
                if c["type"] == "done":
                    continue
                first = first or round(time.monotonic() - t0, 2)
                text += c.get("content", "")
                end = re.search(r"[.?!](\s|$)", text)
                if spoken is None and end:
                    spoken = asyncio.create_task(asyncio.to_thread(say, text[:end.end()].strip(), locale))
                    spoken.add_done_callback(lambda _: globals().__setitem__("heard", time.monotonic()))
            if spoken is None and text.strip():
                spoken = asyncio.create_task(asyncio.to_thread(say, text.strip(), locale)); spoken.add_done_callback(lambda _: globals().__setitem__("heard", time.monotonic()))
            made = await spoken if spoken else (None, None)
            first_audio = round(globals()["heard"] - t0, 2) if spoken else None
            used = [d.split("tool=")[1].split()[0] for d in calls if d.startswith("tool=")]
            empty = text.strip() == ai_service.empty_turn_response(locale)
            ok = not empty and bool(text.strip()) and (bool(right & set(used)) if right else True)
            rows.append(dict(case=cid, attempt=attempt, ok=ok, used=used, empty=empty, first_text_s=first, first_audio_s=first_audio,
                             voice_s=made[0], audio_s=made[1], reply=text.strip()))
            json.dump(rows, open(sys.argv[1], "w"), indent=1, ensure_ascii=False)
            print(attempt, cid, "ok" if ok else "MISS", f"text={first} audio={first_audio} voice={made[0]}s/{made[1]}s", used, flush=True)

asyncio.run(main())
