#!/usr/bin/env python3
"""Release acceptance report for one exact commit (docs/release/ACCEPTANCE_TESTING.md).

  acceptance.py report --candidate SHA --results results.tsv [--identity-dir DIR] [--out report.md]
  acceptance.py record --candidate SHA --results results.tsv --check ID --result PASS --by WHO --note TEXT

`report` reads the CI checks from GitHub (through `gh`) and the Mac and
person checks from the results file. Anything with no evidence is NOT RUN, and
a skipped job is not a pass. A pass on an earlier commit counts only for a
check that names what it `depends_on`, and only when git shows none of those
files changed since; the report says which commit it came from. `record`
appends one result and never rewrites an earlier one.

Exit: 0 every check passed (or is waived / not applicable), 1 a check failed,
2 a check has not run, 3 bad usage or GitHub could not be read.
Standard library only; runs on the Mac's own Python 3.9.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / "config" / "acceptance" / "release-checks.json"
REPO = "agnusdei-ai/bede"
RESULTS = ("PASS", "FAIL", "NOT RUN", "WAIVED", "NOT APPLICABLE")
FIELDS = ("check", "candidate", "result", "utc", "by", "note")
# A pull request's run tests a merge that may never exist, so it is not
# evidence about a commit on main.
TRUSTED_EVENTS = {"push", "workflow_dispatch", "schedule", "merge_group"}
HOW = {"ci": "GitHub", "mac": "Script on the Mac", "person": "Person"}


class Unavailable(Exception):
    """GitHub could not be read. Never reported as a result."""


def gh(path: str) -> dict:
    try:
        done = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unavailable(f"gh could not run: {type(exc).__name__}") from exc
    if done.returncode:
        raise Unavailable(f"GitHub refused {path.split('?')[0]}")
    return json.loads(done.stdout)


def load_checks() -> list[dict]:
    return json.loads(CHECKS.read_text(encoding="utf-8"))["checks"]


def judge_jobs(run: dict, jobs: list[dict], wanted: list[str]) -> tuple[str, str]:
    """One workflow run's answer for the jobs a check needs."""
    where = f"run {run['id']}, {(run.get('updated_at') or '')[:10]}"
    if run.get("status") != "completed":
        return "NOT RUN", f"still running ({where})"
    failed, absent = [], []
    for name in wanted:
        # "Browser journeys (" is every job of that matrix; a full name is itself.
        whole = name.count("(") == name.count(")")
        hits = [j for j in jobs if (j["name"] == name if whole else j["name"].startswith(name))]
        ends = {j.get("conclusion") for j in hits}
        if ends & {"failure", "timed_out", "startup_failure"}:
            failed.append(name.rstrip(" ("))
        elif not hits or ends != {"success"}:
            absent.append(name.rstrip(" ("))
    if failed:
        return "FAIL", f"{', '.join(failed)} failed ({where})"
    if absent:
        return "NOT RUN", f"{', '.join(absent)} did not finish or was skipped ({where})"
    return "PASS", where


def ci_result(check: dict, sha: str, api=gh) -> tuple[str, str]:
    ev = check["evidence"]
    path = f".github/workflows/{ev['workflow']}"
    if "artifact" in ev:
        # Started by hand with the commit as an input: the run's own head_sha
        # is whatever main was that day. Its artifact names what it tested.
        name = ev["artifact"].format(sha=sha)
        found = api(f"actions/artifacts?name={name}&per_page=100")["artifacts"]
        ids = {a["workflow_run"]["id"] for a in found if a["name"] == name}
        runs = [api(f"actions/runs/{i}") for i in ids]
    else:
        runs = api(f"actions/workflows/{ev['workflow']}/runs?head_sha={sha}&per_page=100")["workflow_runs"]
        runs = [r for r in runs if r.get("head_sha") == sha]
    runs = [r for r in runs if r.get("path", "").split("@")[0] == path and r.get("event") in TRUSTED_EVENTS]
    if not runs:
        return "NOT RUN", f"{ev['workflow']} has no run for this commit"
    run = max(runs, key=lambda r: r["id"])
    jobs = api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
    return judge_jobs(run, jobs, ev["jobs"])


def read_results(path: Path | None) -> list[dict]:
    if path is None or not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    known = {c["id"]: c for c in load_checks()}
    for n, row in enumerate(rows, 2):
        problem = result_problem(known, row)
        if problem:
            raise ValueError(f"{path.name} line {n}: {problem}")
    return rows


def result_problem(known: dict, row: dict) -> str | None:
    if tuple(row) != FIELDS or None in row.values():
        return "expected the columns " + ", ".join(FIELDS)
    if row["check"] not in known:
        return f"unknown check {row['check']!r}"
    if not re.fullmatch(r"[0-9a-f]{40}", row["candidate"]):
        return "candidate must be the full 40-character commit"
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", row["utc"]):
        return "utc must look like 2026-12-24T18:30:00Z"
    if row["result"] not in RESULTS:
        return f"result must be one of {', '.join(RESULTS)}"
    if known[row["check"]]["how"] == "ci" and row["result"] in ("PASS", "FAIL", "NOT RUN"):
        return "this check is read from GitHub and cannot be entered by hand"
    if not row["by"].strip() or not row["note"].strip():
        return "say who checked it and what they saw"
    return None


def identity_result(check: dict, folder: Path | None, sha: str) -> tuple[str, str] | None:
    """verify-candidate-build.sh's own record, when it is for this commit."""
    if folder is None or "identity" not in check:
        return None
    path = folder / check["identity"]
    if not path.exists():
        return None
    rows = [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines() if line]
    head = {r[0]: r[1] for r in rows[:3] if len(r) == 2}
    if head.get("candidate") != sha:
        return "NOT RUN", f"{path.name} is for another commit"
    lines = [r for r in rows if len(r) == 3 and r[1] != "INFO"]
    bad = [r[0] for r in lines if r[1] == "FAIL"]
    unread = [r[0] for r in lines if r[1] not in ("PASS", "FAIL")]
    if bad:
        return "FAIL", ", ".join(bad)
    if unread or not lines:
        return "NOT RUN", ", ".join(unread) or f"{path.name} holds no checks"
    return "PASS", f"{len(lines)}/{len(lines)} ({path.name})"


def changed_paths(old: str, new: str, paths: list[str]) -> list[str] | None:
    """Files under `paths` that differ between two commits, or None if git cannot say."""
    try:
        done = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", old, new, "--", *paths],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None if done.returncode else done.stdout.split("\n")[:-1]


def carried_result(check: dict, sha: str, results: list[dict], changed) -> tuple[str, str] | None:
    """The latest earlier result, if it passed and nothing the check covers has changed since."""
    earlier = [r for r in results if r["check"] == check["id"] and r["candidate"] != sha]
    if not check.get("depends_on") or not earlier:
        return None
    last = max(reversed(earlier), key=lambda r: r["utc"])  # on a tie, the later row
    if last["result"] != "PASS":
        return None
    diff = changed(last["candidate"], sha, check["depends_on"])
    if diff is None:
        return "NOT RUN", f"passed on {last['candidate'][:8]}, but git could not compare the two commits"
    if diff:
        return "NOT RUN", f"passed on {last['candidate'][:8]}, but {diff[0]} changed since" + (
            f" (and {len(diff) - 1} more)" if len(diff) > 1 else "")
    return "PASS", (f"carried from {last['candidate'][:8]}, nothing it covers has changed: "
                    f"{last['note']} ({last['by']}, {last['utc'][:10]})")


def evaluate(sha: str, results: list[dict], identity: Path | None, api=gh, changed=changed_paths) -> list[dict]:
    out = []
    for check in load_checks():
        mine = [r for r in results if r["check"] == check["id"] and r["candidate"] == sha]
        if mine:
            last = mine[-1]
            earlier = sum(r["result"] == "FAIL" for r in mine[:-1])
            note = f"{last['note']} ({last['by']}, {last['utc'][:10]})"
            if earlier:
                note += f"; {earlier} earlier failed attempt{'s' if earlier > 1 else ''} on record"
            result = last["result"]
        elif check["how"] == "ci":
            result, note = ci_result(check, sha, api)
        else:
            result, note = (
                identity_result(check, identity, sha) or carried_result(check, sha, results, changed)
                or ("NOT RUN", "no result for this commit"))
        out.append({**check, "result": result, "note": note})
    return out


def verdict(rows: list[dict]) -> tuple[int, str]:
    count = {r: sum(x["result"] == r for x in rows) for r in RESULTS}
    tally = ", ".join(f"{n} {r.lower()}" for r, n in count.items() if n)
    if count["FAIL"]:
        return 1, f"Not accepted: {tally}."
    if count["NOT RUN"]:
        return 2, f"Not complete: {tally}."
    return 0, f"Every check is settled: {tally}. The owner decides whether to release."


def render(sha: str, rows: list[dict]) -> str:
    cell = lambda s: " ".join(str(s).split()).replace("|", "\\|")
    out = [f"# Acceptance report for `{sha}`", "",
           f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by `scripts/acceptance/acceptance.py`. "
           "A result from an earlier commit counts only where the row says it was carried.", "", f"**{verdict(rows)[1]}**", ""]
    for how, label in HOW.items():
        out += [f"## Checked by: {label}", "", "| Check | Result | Applies to | Evidence |", "| --- | --- | --- | --- |"]
        out += [f"| {cell(r['title'])} | {r['result']} | {', '.join(r['applies_to'])} | {cell(r['note'])} |"
                for r in rows if r["how"] == how]
        out.append("")
    todo = [r for r in rows if r["result"] == "NOT RUN"]
    if todo:
        out += ["## Still to do", ""]
        for r in todo:
            step = r.get("run") or f"run `{r['evidence']['workflow']}` for this commit"
            out.append(f"- **{r['title']}**: {step}. Passes when {r['passes_when']}.")
        out.append("")
    return "\n".join(out)


def record(path: Path, row: dict) -> None:
    problem = result_problem({c["id"]: c for c in load_checks()}, row)
    if problem:
        raise ValueError(problem)
    read_results(path)  # refuse to add to a damaged file
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, FIELDS, delimiter="\t", lineterminator="\n")
        if new:
            writer.writeheader()
        writer.writerow({k: " ".join(v.split()) for k, v in row.items()})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Release acceptance report for one exact commit")
    sub = parser.add_subparsers(dest="mode", required=True)
    rep, rec = sub.add_parser("report"), sub.add_parser("record")
    for p in (rep, rec):
        p.add_argument("--candidate", required=True)
        p.add_argument("--results", type=Path, required=p is rec)
    rep.add_argument("--earlier", type=Path, action="append", default=[],
                     help="results.tsv of an earlier candidate (repeatable)")
    rep.add_argument("--identity-dir", type=Path)
    rep.add_argument("--out", type=Path)
    for name in ("--check", "--result", "--by", "--note"):
        rec.add_argument(name, required=True)
    rec.add_argument("--utc", default=f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")
    args = parser.parse_args(argv)
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", args.candidate):
            raise ValueError("--candidate must be the full 40-character commit")
        if args.mode == "record":
            record(args.results, dict(zip(FIELDS, (args.check, args.candidate, args.result, args.utc, args.by, args.note))))
            return 0
        results = [r for path in [*args.earlier, args.results] for r in read_results(path)]
        rows = evaluate(args.candidate, results, args.identity_dir)
    except (ValueError, Unavailable) as exc:
        print(f"acceptance: {exc}", file=sys.stderr)
        return 3
    text = render(args.candidate, rows)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    code, summary = verdict(rows)
    print(summary if args.out else text)
    return code


if __name__ == "__main__":
    sys.exit(main())
