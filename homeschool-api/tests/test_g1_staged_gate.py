"""
g1-staged-qualification.yml skips its 12-minute suite on pull requests that
touch nothing it reads, without ever leaving its check pending. That needs
test.yml's shape exactly: the workflow runs on every pull request (no
`paths:`), a `changes` job decides, and the suite job is skipped by its own
`if:`, which a required status check accepts. A `paths:` filter instead
would leave the check pending forever on a docs-only pull request.
"""
from __future__ import annotations

from pathlib import Path

import yaml

WF = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "g1-staged-qualification.yml"


def _wf() -> dict:
    return yaml.safe_load(WF.read_text())


def test_the_workflow_runs_on_every_pull_request():
    on = _wf()[True]
    assert "pull_request" in on and not (on["pull_request"] or {}).get("paths")
    assert "workflow_dispatch" in on


def test_the_suite_is_gated_by_a_changes_job():
    jobs = _wf()["jobs"]
    suite = jobs["g1-security"]
    assert suite["needs"] == "changes"
    assert suite["if"] == "needs.changes.outputs.relevant == 'true'"
    run = jobs["changes"]["steps"][-1]["run"]
    # A dispatch (no base) always runs the suite, and homeschool-api/ is relevant.
    assert 'if [ -z "$BASE_SHA" ]; then\n  echo "relevant=true"' in run
    pattern = next(l for l in run.splitlines() if "grep -qE" in l).split("'")[1]
    assert pattern.startswith("^(homeschool-api/|")
