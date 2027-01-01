"""Harden-Runner watches what our Linux test builds contact (docs/BUILD_TRAFFIC_WATCH.md).

It is a third-party tool with full control of the machine it runs on, so these
tests hold the terms it was let in on: the exact reviewed version, reporting
only, unable to fail a build, and never in a job that can publish, deploy or
read a secret.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
ACTION = "step-security/harden-runner"
REVIEWED = f"{ACTION}@2729a7c62761011636927c1fdd6ae297c79cf96c"  # v2.24.1

WATCHED = {
    ("test.yml", "demo-concurrency-test"),
    ("test.yml", "wizard-tests"),
    ("test.yml", "trust-service-tests"),
    ("test.yml", "mcp-server-tests"),
    ("frontend-tests.yml", "license-server-tests"),
    ("arm64-build-check.yml", "build"),
    ("production-regression.yml", "wizard-end-to-end"),
    ("production-regression.yml", "full-stack-boot"),
    ("license-server-deploy.yml", "verify"),
}


def _uses(job: dict) -> list[dict]:
    return [s for s in job.get("steps") or [] if str(s.get("uses", "")).startswith(ACTION)]


def _found() -> dict[tuple[str, str], tuple[dict, dict]]:
    found = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in workflow["jobs"].items():
            if _uses(job):
                found[(path.name, name)] = (workflow, job)
    return found


def _can_write(permissions) -> bool:
    # No permissions block means the repository default, which may be write.
    if permissions is None or isinstance(permissions, str):
        return permissions not in ("read-all",)
    return any(level == "write" for level in permissions.values())


def test_exactly_the_reviewed_jobs_are_watched() -> None:
    assert set(_found()) == WATCHED


@pytest.mark.parametrize("key", sorted(WATCHED), ids="/".join)
def test_it_runs_first_and_can_only_report(key) -> None:
    _, job = _found()[key]
    step = job["steps"][0]
    assert _uses(job) == [step], "it must be the first step, once, or it misses traffic"
    assert step["uses"] == REVIEWED
    # Exactly this input: `secure-registry` would reroute our package
    # downloads through another company, which is a separate decision.
    assert step["with"] == {"egress-policy": "audit"}
    assert step["continue-on-error"] is True
    assert step["timeout-minutes"] <= 5


@pytest.mark.parametrize("key", sorted(WATCHED), ids="/".join)
def test_it_never_sits_beside_a_key(key) -> None:
    workflow, job = _found()[key]
    assert not _can_write(job.get("permissions", workflow.get("permissions")))
    assert "environment" not in job
    assert "secrets." not in yaml.safe_dump(job)
    assert "secrets." not in yaml.safe_dump(workflow.get("env") or {})
