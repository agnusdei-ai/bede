# ruff: noqa: F821  (names come from the sibling script this one exec()s)
"""Score the real math check: the 20 written exchanges (two addition ones relabelled none) and the held-out hint cases."""
import asyncio, inspect, pathlib, statistics, sys, time
sys.dont_write_bytecode = True
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from services import ai_service

here = pathlib.Path(__file__).parent
exec((here / "hintcases.py").read_text())
src = (here / "evidencecheck.py").read_text()
exec(src[src.index("# (tutor said"):src.index("print(len(ids)")])
# Addition is not on the grade 3 list, which is authoritative: nothing to record.
CASES = [(t, s, None if s.startswith(("623", "513")) else w) for t, s, w in CASES]
SETS = {"written-20": [([("assistant", t)], s, w) for t, s, w in CASES], "hints-held-out": HELD_OUT}
config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery, subjects=[Subject.mathematics])
takes_history = "history" in inspect.signature(ai_service._math_evidence_in).parameters

async def main():
    for name, cases in SETS.items():
        right = independent = invented = 0; times = []
        for turns, said, want in cases:
            history = [ChatMessage(role=r, content=c) for r, c in turns]
            t = time.monotonic()
            last = next(m.content for m in reversed(history) if m.role == "assistant")
            found = await ai_service._math_evidence_in(config, history if takes_history else last, said)
            times.append(time.monotonic() - t)
            got = found["outcome"] if found else None
            ok = got is None if want is None else got in (want if isinstance(want, set) else {want})
            right += ok; invented += bool(want is None and got)
            independent += bool(want == "hint_dependent" and got == "correct")
            if not ok: print(f"    {name} wrong: {said!r} wanted {want} got {got}")
        print(f"{name}: {right}/{len(cases)} right, invented {invented}, helped-recorded-as-alone {independent}, median {statistics.median(times[1:] or times):.1f}s, max {max(times):.1f}s")
asyncio.run(main())
