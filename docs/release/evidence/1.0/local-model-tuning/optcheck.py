"""Diagnostic: which model settings get Bede's tool calls right, through the app's real lesson path.
usage: PYTHONPATH=API optcheck.py OUT.json ARM...   arm = model:effort:tools   (tools = all|subject)"""
import asyncio, json, sys, time
sys.dont_write_bytecode = True
from services import ai_service
from services.adapters import openai_compatible_adapter as A
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from core.config import settings

M, ES, K = Subject.mathematics, Subject.morning_time, Subject.language_arts
def cfg(grade, stage, subject):
    return SessionConfig(student_name="Sam", grade=grade, grade_stage=stage, subjects=[subject, Subject.science])
MATH = cfg("3", GradeStage.core_mastery, M)
MORN = cfg("4", GradeStage.core_mastery, ES)
KIND = cfg("K", GradeStage.foundations, K)
EN = "Good morning, Sam. Let us begin. If one basket holds 4 apples, how many apples are in 3 baskets?"
ESO = ("Gloria al Padre, y al Hijo, y al Espíritu Santo. Como era en el principio, ahora y siempre, por los siglos de los siglos. Amén."
       "\n\n¡Buenos días, Sam! En la oración acabamos de decir «como era en el principio». ¿Qué crees que quiere decir «el principio»?")
CASES = [  # id, config, subject, locale, opener, said, right tools (empty: any spoken words)
 ("hint", MATH, M, "en", EN, "I don't get it. Can you give me a hint?", {"offer_socratic_hint"}),
 ("discovery", MATH, M, "en", EN, "I figured it out! It is 12, because 3 groups of 4 is 12, and 4 groups of 3 is also 12 if you turn the rows into columns.", {"celebrate_discovery", "record_skill_evidence"}),
 ("draw", MATH, M, "en", EN, "Can I draw it on my tablet instead?", {"invite_handwriting"}),
 ("hint-es", MORN, ES, "es", ESO, "No entiendo. ¿Me das una pista?", {"offer_socratic_hint"}),
 ("open-math", MATH, M, "en", None, "[START]", set()),
 ("open-k", KIND, K, "en", None, "[START]", set()),
]
ALWAYS = {"request_narration", "invite_handwriting", "offer_socratic_hint", "celebrate_discovery", "suggest_next_subject",
          "show_visual_aid", "connect_to_faith", "assess_narration"}
BY_SUBJECT = {M: {"invite_practice", "record_skill_evidence"}, ES: set(), K: {"record_literacy_evidence", "record_phonics_evidence"}}

arm, subject_now, seen = {}, {}, {}
build = A._build_request
def patched(model, kwargs):
    if arm["tools"] == "subject" and kwargs.get("tools"):
        keep = ALWAYS | BY_SUBJECT[subject_now["s"]]
        kwargs = dict(kwargs, tools=[t for t in kwargs["tools"] if t["name"] in keep])
    req = build(model, kwargs)
    if arm["effort"] != "default":
        req["reasoning_effort"] = arm["effort"]
    if arm.get("tokens") and req.get("tools"):
        req["max_tokens"] = arm["tokens"]
    seen["tools"] = len(req.get("tools") or [])
    return req
A._build_request = patched
final = A._StreamContext.get_final_message
async def keep_final(self):
    m = await final(self)
    seen.setdefault("stops", []).append((m.stop_reason, m.usage.output_tokens, m.usage.input_tokens))
    return m
A._StreamContext.get_final_message = keep_final
calls = []
ai_service.log_event_nowait = lambda event, **kw: calls.append(str(kw.get("detail", "")))

async def main():
    rows = []
    for spec in sys.argv[2:]:
        model, effort, tools, *tokens = spec.split("|")
        arm.update(effort=effort, tools=tools, tokens=int(tokens[0]) if tokens else 0); settings.local_llm_model = model
        ai_service._client = __import__("services.adapters.router", fromlist=["x"]).get_default_client()
        for t in range(1, 6):
            for cid, config, subject, locale, opener, said, right in CASES:
                subject_now["s"] = subject; calls.clear(); seen.clear()
                history = [ChatMessage(role="assistant", content=opener)] if opener else []
                t0 = time.monotonic(); first = None; text = ""; events = []; error = None
                try:
                    async for chunk in ai_service.stream_tutor_response(config=config, subject=subject, history=history, child_message=said, locale=locale):
                        c = json.loads(chunk)
                        if c["type"] == "done": continue
                        first = first or round(time.monotonic() - t0, 2)
                        events.append(c["type"]); text += c.get("content", "") + " "
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"[:300]
                used = [d.split("tool=")[1].split()[0] for d in calls if d.startswith("tool=")]
                empty = text.strip() == ai_service.empty_turn_response(locale)
                ok = not error and not empty and bool(text.strip()) and (bool(right & set(used)) if right else True)
                row = dict(arm=spec, case=cid, attempt=t, ok=ok, used=used, empty=empty, first_s=first, total_s=round(time.monotonic() - t0, 2),
                           tools_sent=seen.get("tools"), stops=seen.get("stops"), events=events, reply=text.strip(), error=error)
                rows.append(row); json.dump(rows, open(sys.argv[1], "w"), indent=1, ensure_ascii=False)
                print(f"{spec} {t} {cid:9} ok={ok} {first}/{row['total_s']}s {used} empty={empty} stop={seen.get('stops')} {error or ''}", flush=True)

asyncio.run(main())
