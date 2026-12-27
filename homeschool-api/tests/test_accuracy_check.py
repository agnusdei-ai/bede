"""The direct-against-prepared judging script, against a stand-in model server."""
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[1] / "scripts" / "accuracy_check"
spec = importlib.util.spec_from_file_location("judge_compare", DIR / "judge_compare.py")
jc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jc)

ITEM = {"id": "a", "grade": "3", "subject": "math", "question": "What is 84 divided by 4?",
        "child_answer": "12", "truth": "wrong"}


def test_the_starter_items_are_balanced_and_their_math_truth_holds():
    items = jc.load_items(DIR / "items.jsonl")
    right = sum(i["truth"] == "right" for i in items)
    assert abs(right - (len(items) - right)) <= 2
    assert {i["grade"] for i in items} == {"K", *map(str, range(1, 13))}
    for item in items:
        if "expected" in item:
            assert (float(item["said"]) == float(item["expected"])) == (item["truth"] == "right"), item["id"]


def test_the_solver_and_checker_never_see_the_childs_answer():
    seen = []

    def ask(prompt):
        seen.append(prompt)
        return "ANSWER: 21\nVERDICT: WRONG", 5

    item = {**ITEM, "child_answer": "ZZ-CHILD-ZZ"}
    row = jc.judge(item, "prepared", ask)
    assert len(seen) == 3 and "ZZ-CHILD-ZZ" not in seen[0] + seen[1] and "ZZ-CHILD-ZZ" in seen[2]
    assert "Checked answer (worked out before seeing the child's): 21" in seen[2]
    assert row["calls"] == 3 and row["output_tokens"] == 15 and row["verdict"] == "WRONG"
    seen.clear()
    jc.judge(item, "direct", ask)
    assert len(seen) == 1 and "Checked answer" not in seen[0]


def test_both_arms_ask_the_judge_the_same_way_apart_from_the_reference():
    prompts = {}
    for arm in jc.ARMS:
        jc.judge(ITEM, arm, lambda p, arm=arm: (prompts.__setitem__(arm, p) or "ANSWER: 21", 0))
    assert prompts["prepared"].replace("Checked answer (worked out before seeing the child's): 21\n", "") \
        == prompts["direct"]


@pytest.mark.parametrize("text,want", [
    ("work\nVERDICT: WRONG", "WRONG"), ("**Verdict:** RIGHT.", "RIGHT"), ("VERDICT: UNSURE", "UNSURE"),
    ("I think it is right", "NONE"), ("VERDICT: RIGHT or WRONG", "NONE"), ("", "NONE")])
def test_only_a_stated_verdict_counts(text, want):
    assert jc.verdict_of(text) == want


def test_the_summary_counts_each_kind_of_error():
    rows = [{"id": i, "arm": a, "truth": t, "verdict": v, "seconds": 1.0, "calls": 1, "output_tokens": 1}
            for i, a, t, v in [("a", "direct", "wrong", "RIGHT"), ("a", "prepared", "wrong", "WRONG"),
                               ("b", "direct", "right", "WRONG"), ("b", "prepared", "right", "NONE")]]
    text = jc.summarize(rows)
    assert "| direct | 2 | 0 | 1 of 1 | 1 of 1 | 0 |" in text
    assert "| prepared | 2 | 1 | 0 of 1 | 0 of 1 | 1 |" in text
    assert "Only prepared correct: 1. Only direct correct: 0." in text


def test_a_run_over_http_writes_every_row_and_never_overwrites(tmp_path, capsys):
    bodies = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            reply = {"choices": [{"message": {"content": "ANSWER: 21\nVERDICT: WRONG"}}],
                     "usage": {"completion_tokens": 3}}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        items = tmp_path / "items.jsonl"
        items.write_text(json.dumps(ITEM) + "\n", encoding="utf-8")
        args = ["--model", "m", "--base-url", f"http://127.0.0.1:{server.server_port}/v1",
                "--items", str(items), "--repeat", "2", "--out", str(tmp_path / "run.jsonl")]
        assert jc.main(args) == 0
        rows = [json.loads(line) for line in (tmp_path / "run.jsonl").read_text().splitlines()]
        assert [(r["repeat"], r["arm"]) for r in rows] == [
            (1, "direct"), (1, "prepared"), (2, "prepared"), (2, "direct")]
        assert len(bodies) == 8 and {b["model"] for b in bodies} == {"m"}
        assert {(b["temperature"], b["reasoning_effort"]) for b in bodies} == {(0, "medium")}
        assert "| prepared | 2 | 2 |" in capsys.readouterr().out
        with pytest.raises(FileExistsError):
            jc.main(args)
    finally:
        server.shutdown()


def test_a_failed_call_is_recorded_not_dropped(tmp_path):
    items = tmp_path / "items.jsonl"
    items.write_text(json.dumps(ITEM) + "\n", encoding="utf-8")
    code = jc.main(["--model", "m", "--base-url", "http://127.0.0.1:1/v1", "--items", str(items),
                    "--out", str(tmp_path / "run.jsonl")])
    rows = [json.loads(line) for line in (tmp_path / "run.jsonl").read_text().splitlines()]
    assert code == 1 and len(rows) == 2 and all(r["verdict"] == "NONE" and r["error"] for r in rows)
