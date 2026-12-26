#!/usr/bin/env python3
"""
Run-by-hand outcomes evidence report for ONE child, from that child's parent
export. Counts only; nothing reports home. See docs/OUTCOMES_EVIDENCE.md.

    cd homeschool-api
    python3 scripts/outcomes_evidence.py export.json                     # Markdown to stdout
    python3 scripts/outcomes_evidence.py export.json --json              # JSON to stdout
    python3 scripts/outcomes_evidence.py export.json --since 2026-11-01 --until 2026-11-30
    python3 scripts/outcomes_evidence.py export.json --md-out report.md --json-out report.json

The input is the JSON a parent downloads from GET /pod/students/{student}/review
(services/student_export.py), saved to a file. The script reads that file and
nothing else: no network, no database. The report never prints the child's
name or any message, essay or answer text, so it can be shared.

Like every backend script, run it in the backend's own environment (its .env):
it imports the diagnostic engines so their own thresholds are used.

This is NOT run in CI; its logic is tested by tests/test_outcomes_evidence.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import outcomes_evidence as oe  # noqa: E402


def load_export(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    exports = list(oe.iter_exports(data))
    if len(exports) != 1:
        raise SystemExit(
            "Expected exactly one child's parent export (the JSON from "
            f"GET /pod/students/<student>/review); found {len(exports)}."
        )
    return exports[0]


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Counts-only evidence of learning for one child.")
    p.add_argument("export", type=Path, help="the child's saved parent export (JSON)")
    p.add_argument("--since", help="first day of the window, YYYY-MM-DD (inclusive)")
    p.add_argument("--until", help="last day of the window, YYYY-MM-DD (inclusive)")
    p.add_argument("--as-of", help="the date to judge 'too early to tell' against (default: --until, else today)")
    p.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    p.add_argument("--json-out", type=Path, help="also write the JSON report here")
    p.add_argument("--md-out", type=Path, help="also write the Markdown report here")
    args = p.parse_args(argv)

    try:
        window = oe.window_from(args.since, args.until)
        as_of = oe.parse_date(args.as_of) or window.until or date.today()
    except ValueError as exc:
        p.error(f"dates must be YYYY-MM-DD ({exc})")

    report = oe.build_report(load_export(args.export), window=window, as_of=as_of)
    as_json = json.dumps(report, indent=2)
    markdown = oe.render_markdown(report)

    if args.json_out:
        args.json_out.write_text(as_json, encoding="utf-8")
    if args.md_out:
        args.md_out.write_text(markdown, encoding="utf-8")
    print(as_json if args.json else markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
