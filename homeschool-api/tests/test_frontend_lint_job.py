"""The frontend lint gate fails only for lint, never for a stale branch.

`frontend-tests.yml` runs `npm run lint` in `homeschool-tutor-tests` (#923).
On a pull request GitHub runs the workflow file from the MERGE ref (the PR on
top of today's main), but the test jobs checked out the PR HEAD. A branch cut
before #923 therefore got main's Lint step with its own package.json, which
has no `lint` script, and failed with "npm error Missing script: lint" for
nothing the branch did. Every open branch older than the gate went red at
once, and kept doing so on every push until it merged main.

The fix is to check out the tree the workflow came from (`github.sha`: the
merge commit on a pull request, the pushed commit on a push), so the steps,
the scripts they call and the lint configuration are always one commit. The
selector diffs the PR's base against that same proposed integration SHA,
so its plan and recorded evidence describe the tree that is actually tested.

The gate itself stays: a lint ERROR still fails the job. These guards keep
both halves true.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "frontend-tests.yml"
TUTOR = REPO / "homeschool-tutor"
TEST_JOBS = ["homeschool-tutor-tests", "demo-tests", "license-server-tests"]


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def _checkout_ref(job: dict) -> str | None:
    for step in job.get("steps", []):
        if str(step.get("uses", "")).startswith("actions/checkout"):
            return (step.get("with") or {}).get("ref")
    raise AssertionError("no checkout step")


def test_every_test_job_checks_out_the_tree_its_workflow_came_from() -> None:
    jobs = _jobs()
    for name in TEST_JOBS:
        ref = _checkout_ref(jobs[name])
        assert ref == "${{ github.sha }}", (
            f"{name} checks out {ref!r}. On a pull request that pairs main's steps with the "
            "branch's own scripts, and a branch older than a new step fails for nothing it did."
        )
        assert "head.sha" not in str(ref)


def test_selectors_use_the_checked_out_proposed_integration_revision() -> None:
    jobs = _jobs()
    for name in TEST_JOBS:
        select = next(s for s in jobs[name]["steps"] if s.get("name") == "Select affected tests")
        assert select["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
        assert select["env"]["HEAD_SHA"] == _checkout_ref(jobs[name]) == "${{ github.sha }}"
        assert 'test "$(git rev-parse HEAD)" = "$HEAD_SHA"' in select["run"]
        assert select["run"].index('test "$(git rev-parse HEAD)"') < select["run"].index("selector.py")


def test_selectors_keep_full_main_integration_and_affected_branch_testing() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert workflow["env"]["FULL_INTEGRATION"] == (
        "${{ github.event_name != 'pull_request' || "
        "(github.base_ref == 'main' && !github.event.pull_request.draft) }}"
    )
    jobs = workflow["jobs"]
    for name in TEST_JOBS:
        select = next(s for s in jobs[name]["steps"] if s.get("name") == "Select affected tests")
        assert """if [ -z "$BASE_SHA" ]; then
  python3 scripts/qa/selector.py --full --head "$HEAD_SHA" --output qa-plan.json
elif [ "$FULL_INTEGRATION" = true ]; then
  python3 scripts/qa/selector.py --base "$BASE_SHA" --head "$HEAD_SHA" --full --output qa-plan.json
else
  python3 scripts/qa/selector.py --base "$BASE_SHA" --head "$HEAD_SHA" --output qa-plan.json
fi""" in select["run"]


def test_the_lint_gate_still_runs_before_the_tests() -> None:
    names = [s.get("name", "") for s in _jobs()["homeschool-tutor-tests"]["steps"]]
    assert "Lint" in names, "the lint gate was removed; fix the lint error instead"
    assert names.index("Lint") < names.index("Run affected tests, type checks and capture evidence")
    lint = next(s for s in _jobs()["homeschool-tutor-tests"]["steps"] if s.get("name") == "Lint")
    assert lint["run"].strip() == "npm run lint" and "continue-on-error" not in lint


def test_the_script_the_gate_calls_exists_with_its_configuration() -> None:
    scripts = json.loads((TUTOR / "package.json").read_text())["scripts"]
    assert scripts.get("lint", "").startswith("eslint")
    assert any((TUTOR / name).exists() for name in ("eslint.config.js", "eslint.config.mjs", "eslint.config.ts"))
