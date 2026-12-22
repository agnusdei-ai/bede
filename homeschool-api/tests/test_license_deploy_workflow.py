"""The licence server's deploy workflow, guarded against its PARSED YAML.

.github/workflows/license-server-deploy.yml can write to production: it applies
D1 migrations to `bede-licenses` and deploys the `bede-license-server` Worker
behind licensing.agnusdei.ai. Manual-only is the interim policy (an unattended
deploy needs a separate, explicit owner decision), so every property that keeps
it manual and contained is asserted here against what GitHub will read:

  * `workflow_dispatch` is the only trigger, with a required commit SHA;
  * every job that holds the Cloudflare token runs in the
    `licensing-production` environment, whose required reviewer gates it;
  * no `${{ }}` expression is pasted into a `run:` script, inputs included;
  * every Linux job runs on the pinned Ubuntu, and every action is pinned by a
    full SHA this repository already uses;
  * the preflight refuses unless checkout stays shut;
  * the token appears only as an `env:` value, never in a script, a `with:`,
    a summary or a job-level environment.

Each assertion was verified by breaking the property it guards (recorded in
the pull request). docs/LICENSE_SERVER_SETUP.md, "Deploying with the manual
workflow".
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "license-server-deploy.yml"

ENVIRONMENT = "licensing-production"
PINNED_UBUNTU = "ubuntu-24.04"
TOKEN = "CLOUDFLARE_API_TOKEN"
# Jobs that can write to Cloudflare or read the Worker's configuration.
CREDENTIALED_JOBS = ("preflight", "deploy", "rollback")


def _load(text: str | None = None) -> dict:
    doc = yaml.safe_load(WORKFLOW.read_text() if text is None else text)
    doc["_on"] = doc.get("on", doc.get(True))  # PyYAML parses bare `on` as True
    return doc


def _jobs(doc: dict | None = None) -> dict:
    return (doc or _load())["jobs"]


def _steps(job: str, doc: dict | None = None) -> list[dict]:
    return _jobs(doc)[job]["steps"]


# ── triggers ────────────────────────────────────────────────────────────────

def _triggers(doc: dict) -> set[str]:
    on = doc["_on"]
    return {on} if isinstance(on, str) else set(on)


def test_workflow_dispatch_is_the_only_trigger():
    assert _triggers(_load()) == {"workflow_dispatch"}, (
        "The licence-server deploy is manual-only. A push, schedule, "
        "workflow_run or any other trigger makes it unattended, which needs a "
        "separate, explicit owner decision first."
    )


def test_the_trigger_guard_catches_a_second_trigger():
    text = WORKFLOW.read_text().replace("on:\n  workflow_dispatch:", "on:\n  push:\n    branches: [main]\n  workflow_dispatch:", 1)
    assert _triggers(_load(text)) != {"workflow_dispatch"}


def test_the_inputs_are_a_required_sha_an_action_and_an_optional_version():
    inputs = _load()["_on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"commit_sha", "action", "rollback_version_id"}
    assert inputs["commit_sha"]["required"] is True
    assert inputs["action"]["type"] == "choice"
    assert inputs["action"]["options"] == ["deploy", "rollback"]


def test_the_sha_is_shape_checked_and_must_be_on_main():
    steps = _steps("inputs")
    shape = next(s for s in steps if s.get("name") == "Check the inputs")
    assert "^[0-9a-f]{40}$" in shape["run"]
    assert 'refs/heads/main' in shape["run"]
    assert shape["env"]["COMMIT_SHA"] == "${{ inputs.commit_sha }}"
    reach = next(s for s in steps if s.get("name") == "Require the commit to be on main")
    assert 'git merge-base --is-ancestor "$COMMIT_SHA" origin/main' in reach["run"]
    # Every other job waits for these checks.
    for job in ("verify", "rollback"):
        assert _jobs()[job]["needs"] == "inputs"


# ── the environment gate ────────────────────────────────────────────────────

def _environment_name(job: dict) -> str | None:
    env = job.get("environment")
    return env.get("name") if isinstance(env, dict) else env


@pytest.mark.parametrize("job", CREDENTIALED_JOBS)
def test_every_credentialed_job_runs_in_the_production_environment(job):
    assert _environment_name(_jobs()[job]) == ENVIRONMENT, (
        f"{job} holds the Cloudflare token and must run in the "
        f"{ENVIRONMENT} environment, whose required reviewer approves it."
    )


def test_any_job_that_mentions_the_token_is_environment_gated():
    for name, job in _jobs().items():
        if TOKEN in yaml.safe_dump(job):
            assert _environment_name(job) == ENVIRONMENT, name


def test_the_deploy_waits_for_the_preflight_and_the_preflight_for_the_tests():
    jobs = _jobs()
    assert jobs["deploy"]["needs"] == "preflight"
    assert jobs["preflight"]["needs"] == "verify"
    assert "environment" not in jobs["verify"], "the test job needs no credential"
    assert "environment" not in jobs["inputs"]


# ── no expression in a shell script ─────────────────────────────────────────

def _run_scripts(doc: dict) -> list[tuple[str, str]]:
    return [
        (f"{job}/{step.get('name', step.get('uses', '?'))}", step["run"])
        for job, body in doc["jobs"].items()
        for step in body.get("steps", [])
        if "run" in step
    ]


def _interpolated(doc: dict) -> list[str]:
    return [where for where, script in _run_scripts(doc) if "${{" in script]


def test_no_expression_is_interpolated_into_a_run_script():
    offenders = _interpolated(_load())
    assert not offenders, (
        "An expression is pasted into a shell script. Actions substitutes it "
        "into the script text before bash parses it; pass it through `env:` "
        f"and use \"$VAR\" instead: {offenders}"
    )


def test_the_interpolation_guard_catches_an_input_in_run():
    text = WORKFLOW.read_text().replace(
        'test "$head" = "$COMMIT_SHA"', 'test "$head" = "${{ inputs.commit_sha }}"', 1
    )
    assert _interpolated(_load(text))


# ── runner and action pins ──────────────────────────────────────────────────

def test_every_job_runs_on_the_pinned_ubuntu():
    for name, job in _jobs().items():
        assert job["runs-on"] == PINNED_UBUNTU, name


def test_every_action_is_pinned_by_a_sha_already_used_in_this_repo():
    others = "\n".join(p.read_text() for p in WORKFLOWS.glob("*.yml") if p != WORKFLOW)
    for job in _jobs().values():
        for step in job["steps"]:
            ref = step.get("uses")
            if not ref:
                continue
            name, _, sha = ref.partition("@")
            assert re.fullmatch(r"[0-9a-f]{40}", sha), ref
            assert f"{name}@{sha}" in others, f"{ref} is not a pin this repository already uses"


def test_the_token_is_read_only_and_no_debug_logging_is_set():
    doc = _load()
    assert doc["permissions"] == {"contents": "read"}
    for job in doc["jobs"].values():
        assert "permissions" not in job or job["permissions"] == {"contents": "read"}
    assert "ACTIONS_STEP_DEBUG" not in WORKFLOW.read_text()
    assert "ACTIONS_RUNNER_DEBUG" not in WORKFLOW.read_text()


# ── checkout stays shut ─────────────────────────────────────────────────────

def _checkout_shut_step(doc: dict) -> dict | None:
    return next((s for s in _steps("preflight", doc) if s.get("name") == "Refuse unless checkout stays shut"), None)


def test_the_preflight_refuses_unless_checkout_stays_shut():
    step = _checkout_shut_step(_load())
    assert step is not None, "the preflight lost its checkout-shut check"
    script = step["run"]
    # The comparisons themselves, not just the names: a name survives in the
    # success message after its check is deleted (found by breaking it).
    for needle in (
        '(vars.STRIPE_CHECKOUT_LOOKUP_KEYS ?? "").trim() !== ""',
        '(vars.FAMILY_DEPOSIT_CHECKOUT ?? "").trim() !== ""',
        "/export const DEPOSIT_PURCHASE_OPEN = false;/.test(pricingTs)",
        "offer_restrictions?.eligibility_rules_decided !== false",
        "if (problems.length)",
        "process.exit(1)",
    ):
        assert needle in script, needle
    names = [s.get("name") for s in _steps("preflight")]
    # Before anything touches Cloudflare.
    assert names.index("Refuse unless checkout stays shut") < names.index("Dry-run build")


def test_the_checkout_shut_guard_catches_its_removal():
    doc = _load()
    doc["jobs"]["preflight"]["steps"] = [
        s for s in doc["jobs"]["preflight"]["steps"] if s.get("name") != "Refuse unless checkout stays shut"
    ]
    assert _checkout_shut_step(doc) is None


def test_the_deploy_passes_no_var_override():
    """`wrangler deploy` sets the vars from wrangler.jsonc, which is what the
    preflight checked. A --var would set one the check never saw."""
    for _, script in _run_scripts(_load()):
        assert "--var" not in script


def test_migrations_are_applied_before_the_worker_is_deployed():
    runs = [s.get("run", "") for s in _steps("deploy")]
    apply = next(i for i, r in enumerate(runs) if "d1 migrations apply bede-licenses --remote" in r)
    deploy = next(i for i, r in enumerate(runs) if r.strip().startswith("npx wrangler deploy") and "--dry-run" not in r)
    smoke = next(i for i, s in enumerate(_steps("deploy")) if s.get("name") == "Smoke check the live site")
    assert apply < deploy < smoke


# ── the token appears only as an env: value ─────────────────────────────────

def _token_misuses(doc: dict) -> list[str]:
    problems: list[str] = []
    for name, job in doc["jobs"].items():
        for key in ("env", "with", "outputs"):
            if TOKEN in yaml.safe_dump(job.get(key) or {}):
                problems.append(f"{name}: job-level {key}")
        for step in job.get("steps", []):
            where = f"{name}/{step.get('name', step.get('uses', '?'))}"
            for key, value in step.items():
                if key == "env":
                    for var, expr in (value or {}).items():
                        if "secrets." in str(expr) and not (var == TOKEN and expr == "${{ secrets.CLOUDFLARE_API_TOKEN }}"):
                            problems.append(f"{where}: {var} carries a secret")
                    continue
                if TOKEN in str(value) or "secrets." in str(value):
                    problems.append(f"{where}: {key}")
    if "secrets." in yaml.safe_dump({k: v for k, v in doc.items() if k != "jobs"}):
        problems.append("top level")
    return problems


def test_the_token_appears_only_as_an_env_value():
    problems = _token_misuses(_load())
    assert not problems, f"The Cloudflare token appears outside a step's env: {problems}"


def test_the_token_guard_catches_a_token_on_a_command_line():
    text = WORKFLOW.read_text().replace(
        'run: npx wrangler d1 migrations apply bede-licenses --remote',
        'run: CLOUDFLARE_API_TOKEN="${{ secrets.CLOUDFLARE_API_TOKEN }}" npx wrangler d1 migrations apply bede-licenses --remote',
        1,
    )
    assert _token_misuses(_load(text))


def test_the_workflow_uses_no_secret_but_the_cloudflare_token():
    text = WORKFLOW.read_text()
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", text)) == {TOKEN}
