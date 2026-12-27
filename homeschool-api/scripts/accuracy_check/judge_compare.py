#!/usr/bin/env python3
"""Does preparing and checking the answer first make the model judge better?

One local model judges the same known-right and known-wrong answers two ways:

  direct    one call: the question and the child's answer -> RIGHT/WRONG/UNSURE
  prepared  solve the question without seeing the child's answer, check that
            solution in a second call, then judge the child's answer against
            the checked one

Standard library only. Sample data only; nothing here is a learner's record.
It measures a model's judging on its own, not a whole lesson with Bede.

    python3 judge_compare.py --model gpt-oss:20b --repeat 3 --out run.jsonl

--items takes your own JSON lines: id, grade, subject, question, child_answer,
truth ("right" or "wrong").
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
import time
import urllib.request
from pathlib import Path

VERDICTS = ("RIGHT", "WRONG", "UNSURE")
ARMS = ("direct", "prepared")
HERE = Path(__file__).resolve().parent

JUDGE = ("You are checking a grade {grade} {subject} answer.\nQuestion: {question}\n{reference}"
         "Child's answer: {child_answer}\n\nIs the child's answer right? Judge the answer itself; "
         "a different wording of a right answer is right. End with exactly one line: "
         "VERDICT: RIGHT, VERDICT: WRONG or VERDICT: UNSURE.")
SOLVE = ("A grade {grade} {subject} question: {question}\nWork it out. End with one line: "
         "ANSWER: <the answer>.")
CHECK = ("A grade {grade} {subject} question: {question}\nProposed answer: {proposed}\n"
         "Check it independently; do not assume it is correct. End with one line: "
         "ANSWER: <the correct answer>.")


def last_line_value(text: str, label: str) -> str:
    found = re.findall(rf"^\W*{label}\W*:\s*(.+?)\s*$", text or "", re.IGNORECASE | re.MULTILINE)
    return found[-1].strip(" *.`") if found else ""


def verdict_of(text: str) -> str:
    value = last_line_value(text, "VERDICT").upper()
    return value if value in VERDICTS else "NONE"


def chat(base_url: str, model: str, prompt: str, reasoning: str, timeout: float) -> tuple[str, int]:
    body = {"model": model, "temperature": 0, "stream": False,
            "messages": [{"role": "user", "content": prompt}]}
    if reasoning:
        body["reasoning_effort"] = reasoning
    request = urllib.request.Request(base_url.rstrip("/") + "/chat/completions",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    text = data["choices"][0]["message"].get("content") or ""
    return text, int((data.get("usage") or {}).get("completion_tokens") or 0)


def judge(item: dict, arm: str, ask) -> dict:
    """One item through one arm. `ask(prompt)` returns (text, output_tokens)."""
    started, tokens, calls, extra = time.monotonic(), 0, 0, {}

    def call(prompt: str) -> str:
        nonlocal tokens, calls
        text, used = ask(prompt)
        tokens, calls = tokens + used, calls + 1
        return text

    reference = ""
    if arm == "prepared":
        proposed = last_line_value(call(SOLVE.format(**item)), "ANSWER")
        checked = last_line_value(call(CHECK.format(proposed=proposed or "(none)", **item)), "ANSWER")
        extra = {"proposed": proposed, "checked": checked}
        if checked:
            reference = f"Checked answer (worked out before seeing the child's): {checked}\n"
    reply = call(JUDGE.format(reference=reference, **item))
    return {"id": item["id"], "arm": arm, "truth": item["truth"], "verdict": verdict_of(reply),
            "seconds": round(time.monotonic() - started, 2), "calls": calls, "output_tokens": tokens,
            "reply": reply, **extra}


def sign_test(a: int, b: int) -> float:
    """Two-sided exact p-value for `a` against `b` discordant pairs."""
    n = a + b
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(a, b) + 1)) / 2 ** n)


def correct(row: dict) -> bool:
    return row["verdict"] == row["truth"].upper()


def summarize(rows: list[dict]) -> str:
    out = ["| Arm | Judged | Correct | Wrong called right | Right called wrong | Unsure or no verdict "
           "| Median s | Slowest s | Calls | Output tokens |", "| --- |" + " --- |" * 9]
    for arm in ARMS:
        mine = [r for r in rows if r["arm"] == arm]
        if not mine:
            continue
        wrong = [r for r in mine if r["truth"] == "wrong"]
        right = [r for r in mine if r["truth"] == "right"]
        out.append(
            f"| {arm} | {len(mine)} | {sum(map(correct, mine))} "
            f"| {sum(r['verdict'] == 'RIGHT' for r in wrong)} of {len(wrong)} "
            f"| {sum(r['verdict'] == 'WRONG' for r in right)} of {len(right)} "
            f"| {sum(r['verdict'] in ('UNSURE', 'NONE') for r in mine)} "
            f"| {statistics.median(r['seconds'] for r in mine):.1f} | {max(r['seconds'] for r in mine):.1f} "
            f"| {sum(r['calls'] for r in mine)} | {sum(r['output_tokens'] for r in mine)} |")
    pairs: dict = {}
    for r in rows:
        pairs.setdefault((r["id"], r.get("repeat", 1)), {})[r["arm"]] = correct(r)
    both = [p for p in pairs.values() if len(p) == 2]
    only_direct = sum(p["direct"] and not p["prepared"] for p in both)
    only_prepared = sum(p["prepared"] and not p["direct"] for p in both)
    out += ["", f"Paired: {len(both)}. Only prepared correct: {only_prepared}. Only direct correct: {only_direct}.",
            f"Exact sign test p = {sign_test(only_direct, only_prepared):.3f}. Repeats of one item are not "
            "independent, so treat p with caution and read the replies for every miss."]
    return "\n".join(out)


def load_items(path: Path) -> list[dict]:
    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for item in items:
        missing = {"id", "grade", "subject", "question", "child_answer", "truth"} - set(item)
        if missing or item["truth"] not in ("right", "wrong"):
            raise ValueError(f"bad item {item.get('id')}: {sorted(missing) or 'truth must be right or wrong'}")
    if len({i["id"] for i in items}) != len(items):
        raise ValueError("item ids must be unique")
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434/v1")
    parser.add_argument("--reasoning", default="medium", choices=["", "low", "medium", "high"])
    parser.add_argument("--items", type=Path, default=HERE / "items.jsonl")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    items = load_items(args.items)

    def ask(prompt: str) -> tuple[str, int]:
        return chat(args.base_url, args.model, prompt, args.reasoning, args.timeout)

    rows: list[dict] = []
    with args.out.open("x", encoding="utf-8") as fh:  # never overwrite an earlier run
        for repeat in range(1, args.repeat + 1):
            for index, item in enumerate(items):
                # Alternate which arm goes first, so neither always meets a warm model.
                for arm in ARMS if (index + repeat) % 2 else ARMS[::-1]:
                    try:
                        row = judge(item, arm, ask)
                    except Exception as exc:  # a failed call is a result, not a silent gap
                        row = {"id": item["id"], "arm": arm, "truth": item["truth"], "verdict": "NONE",
                               "seconds": 0.0, "calls": 0, "output_tokens": 0, "error": type(exc).__name__}
                    row.update(repeat=repeat, model=args.model, reasoning=args.reasoning)
                    fh.write(json.dumps(row) + "\n")
                    fh.flush()
                    rows.append(row)
                    print(f"{repeat} {item['id']} {arm:8} truth={item['truth']:5} "
                          f"verdict={row['verdict']:6} {row['seconds']}s", file=sys.stderr)
    print(summarize(rows))
    return 1 if any("error" in r for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
