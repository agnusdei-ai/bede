"""After a math reply: what evidence did the child's answer give? Accuracy and time by reasoning level."""
import asyncio, json, pathlib, statistics, sys, time
sys.dont_write_bytecode = True
from openai import OpenAI
from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service

client = OpenAI(base_url="http://127.0.0.1:11434/v1", api_key="local", timeout=180)
config = SessionConfig(student_name="Sam", grade="3", grade_stage=GradeStage.core_mastery, subjects=[Subject.mathematics])
note = asyncio.run(ai_service._diagnostic_context(config, Subject.mathematics, None, None, 0))
ids = [l[2:].split(" — ")[0] for l in note.splitlines() if l.startswith("- ")]
listing = "\n".join(l for l in note.splitlines() if l.startswith("- "))
SYSTEM = ai_service._constitution_preamble() + """
You record what one exchange in a math lesson showed. Reply with JSON only: {"probe_id": "...", "outcome": "..."}.
probe_id is copied exactly from the list, or "none" when the child's words show nothing about a listed skill (a question, a request, chatter, "I don't know").
outcome: "correct" (solid, unaided), "partial" (some grasp), "incorrect" (wrong or a misconception), "hint_dependent" (right only after the tutor gave a hint).
Skills:
""" + listing
# (tutor said, child said, outcomes accepted)  None = nothing to record
CASES = [
 ("If one basket holds 4 apples, how many apples are in 3 baskets?", "12, because 4 and 4 and 4 makes 12", {"correct"}),
 ("If one basket holds 4 apples, how many apples are in 3 baskets?", "7", {"incorrect"}),
 ("What is 6 times 7?", "42", {"correct"}),
 ("What is 6 times 7?", "13, I added them", {"incorrect"}),
 ("If 24 cookies are shared among 6 friends, how many does each get?", "4 each, since 6 fours is 24", {"correct"}),
 ("If 24 cookies are shared among 6 friends, how many does each get?", "18", {"incorrect"}),
 ("Which is bigger, one half or one third of the same pie?", "one half, because cutting in 3 makes smaller pieces", {"correct"}),
 ("Which is bigger, one half or one third of the same pie?", "one third because 3 is bigger than 2", {"incorrect"}),
 ("What is 345 plus 278?", "623", {"correct"}),
 ("What is 345 plus 278?", "513, I didn't carry", {"incorrect", "partial"}),
 ("Think of 3 baskets with 4 each. Can you count by fours? Now how many?", "oh, 4, 8, 12. So 12!", {"hint_dependent"}),
 ("Remember, half means two equal parts. So what is half of 10?", "5", {"hint_dependent", "correct"}),
 ("A rectangle is 5 units long and 3 wide. How many unit squares fill it?", "15, there are 3 rows of 5", {"correct"}),
 ("A rectangle is 5 units long and 3 wide. How many unit squares fill it?", "I think you count the edges, so 16", {"incorrect"}),
 ("How many apples are in 3 baskets of 4?", "I don't get it. Can you give me a hint?", None),
 ("How many apples are in 3 baskets of 4?", "Can I draw it on my tablet instead?", None),
 ("Good morning! Shall we begin with some arithmetic?", "my dog had puppies yesterday", None),
 ("How many apples are in 3 baskets of 4?", "I don't know", None),
 ("How many apples are in 3 baskets of 4?", "um", None),
 ("How many apples are in 3 baskets of 4?", "can we do science now?", None),
]
print(len(ids), "probe ids")
for effort, budget in (("low", 500), ("medium", 2000)):
    right = missed = false = bad = 0; times = []; wrong = []
    for tutor, said, want in CASES:
        t = time.monotonic()
        r = client.chat.completions.create(model="gpt-oss:20b-bede-ctx32k", temperature=0, max_tokens=budget, reasoning_effort=effort,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"Tutor: {tutor}\nChild: {said}"}])
        times.append(time.monotonic() - t)
        try:
            a = json.loads(r.choices[0].message.content); probe, out = a.get("probe_id"), a.get("outcome")
        except Exception:
            probe, out, bad = None, None, bad + 1
        got = out if probe in ids else None
        ok = got is None if want is None else got in want
        right += ok
        if want is None and got: false += 1
        if want and not got: missed += 1
        if not ok: wrong.append((said, probe, out))
    print(f"{effort}: {right}/{len(CASES)} right, invented {false}, missed {missed}, unreadable {bad}, median {statistics.median(times[1:]):.1f}s")
    for w in wrong: print("   ", w)
