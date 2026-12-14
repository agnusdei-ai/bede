"""End to end on this Mac: Bede's own content check and a lesson turn with a picture. usage: PYTHONPATH=API picturecheck.py"""
import asyncio, base64, json, os, sys, time
sys.dont_write_bytecode = True
from services import ai_service, content_screen
from models.schemas import GradeStage, SessionConfig, Subject, ChatMessage

async def main():
    cfg = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery, subjects=[Subject.mathematics])
    base = os.path.expanduser("~/Bede-Acceptance/vision-audio")
    out = []
    for name in ["sum_right", "sum_wrong", "apples", "shapes"]:
        b64 = base64.b64encode(open(f"{base}/inputs/{name}.png", "rb").read()).decode()
        t = time.monotonic(); row = {"input": name}
        try:
            await content_screen.screen_images(ai_service._client, [("image/png", b64)], "lesson"); row["check"] = "passed"
        except Exception as exc:
            row["check"] = f"{type(exc).__name__} {exc}"[:120]
        row["check_s"] = round(time.monotonic() - t, 1)
        t = time.monotonic(); text, tools, first = "", [], None
        async for chunk in ai_service.stream_tutor_response(config=cfg, subject=Subject.mathematics,
                history=[ChatMessage(role="assistant", content="Draw or write your answer for me.")],
                child_message="Here is my work.", drawing_image=b64):
            c = json.loads(chunk)
            if c["type"] != "done":
                first = first or round(time.monotonic() - t, 1)
                text += c.get("content", ""); tools.append(c["type"])
        row.update(first_s=first, total_s=round(time.monotonic() - t, 1), events=sorted(set(tools)), reply=text)
        out.append(row); print(json.dumps(row, ensure_ascii=False)[:600], flush=True)
        json.dump(out, open(base + "/end-to-end.json", "w"), indent=1, ensure_ascii=False)

asyncio.run(main())
