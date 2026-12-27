"""The licence server's deploy workflow, guarded against its PARSED YAML.

.github/workflows/license-server-deploy.yml can write to production: it applies
D1 migrations to `bede-licenses` and deploys the `bede-license-server` Worker
behind licensing.agnusdei.ai. Manual-only is the interim policy (an unattended
deploy needs a separate, explicit owner decision), so every property that keeps
it manual and contained is asserted here against what GitHub will read:

  * `workflow_dispatch` is the only trigger, with a required commit SHA;
  * every job that holds the Cloudflare token runs in the
    `bede-licensing-production` environment, whose main-only
    deployment-branch policy gates it (no approval step, owner 2026-12-22);
  * credentialed jobs check out without persisted credentials and verify HEAD;
  * no `${{ }}` expression is pasted into a `run:` script, inputs included;
  * every Linux job runs on the pinned Ubuntu, and every action is pinned by a
    full SHA this repository already uses;
  * the preflight refuses unless checkout stays shut (including keep_vars and
    secrets that would shadow the checkout vars), and fails without a
    rollback target, which is wired into the deploy job;
  * the smoke checks look for what they claim to;
  * the token appears only as an `env:` value.

Every assertion reads the real workflow. Each was verified by breaking the
property it guards in the real file (recorded in the pull request).
docs/LICENSE_SERVER_SETUP.md, "Deploying with the manual workflow".
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "license-server-deploy.yml"

ENVIRONMENT = "bede-licensing-production"
PINNED_UBUNTU = "ubuntu-24.04"
TOKEN = "CLOUDFLARE_API_TOKEN"  # the variable wrangler reads
SECRET = "CLOUDFLARE_LIC_API_TOKEN"  # the GitHub environment secret that fills it
# Jobs that can write to Cloudflare or read the Worker's configuration.
CREDENTIALED_JOBS = ("preflight", "deploy", "rollback")
CHECKOUT = "actions/checkout@"


def _load() -> dict:
    doc = yaml.safe_load(WORKFLOW.read_text())
    doc["_on"] = doc.get("on", doc.get(True))  # PyYAML parses bare `on` as True
    return doc


def _jobs() -> dict:
    return _load()["jobs"]


def _steps(job: str) -> list[dict]:
    return _jobs()[job]["steps"]


def _step(job: str, name: str) -> dict:
    found = [s for s in _steps(job) if s.get("name") == name]
    assert found, f"{job} has no step named {name!r}"
    return found[0]


def _names(job: str) -> list[str]:
    return [s.get("name", s.get("uses", "")) for s in _steps(job)]


# ── triggers ────────────────────────────────────────────────────────────────

def test_workflow_dispatch_is_the_only_trigger():
    on = _load()["_on"]
    triggers = {on} if isinstance(on, str) else set(on)
    assert triggers == {"workflow_dispatch"}, (
        "The licence-server deploy is manual-only. A push, schedule, "
        "workflow_run or any other trigger makes it unattended, which needs a "
        "separate, explicit owner decision first."
    )


def test_the_inputs_are_a_required_sha_an_action_and_an_optional_version():
    inputs = _load()["_on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"commit_sha", "action", "rollback_version_id"}
    assert inputs["commit_sha"]["required"] is True
    assert inputs["action"]["type"] == "choice"
    assert inputs["action"]["options"] == ["deploy", "rollback"]


def test_the_sha_is_shape_checked_and_must_be_on_main():
    shape = _step("inputs", "Check the inputs")
    assert "^[0-9a-f]{40}$" in shape["run"]
    assert "refs/heads/main" in shape["run"]
    assert shape["env"]["COMMIT_SHA"] == "${{ inputs.commit_sha }}"
    reach = _step("inputs", "Require the commit to be on main")
    assert 'git merge-base --is-ancestor "$COMMIT_SHA" origin/main' in reach["run"]
    for job in ("verify", "rollback"):
        assert _jobs()[job]["needs"] == "inputs"


def test_the_file_says_the_environment_not_the_file_is_the_main_only_control():
    text = WORKFLOW.read_text()
    assert "MAIN ONLY IS ENFORCED BY THE ENVIRONMENT, NOT BY THIS FILE" in text


# ── the environment gate ────────────────────────────────────────────────────

def _environment_name(job: dict) -> str | None:
    env = job.get("environment")
    return env.get("name") if isinstance(env, dict) else env


@pytest.mark.parametrize("job", CREDENTIALED_JOBS)
def test_every_credentialed_job_runs_in_the_production_environment(job):
    assert _environment_name(_jobs()[job]) == ENVIRONMENT, (
        f"{job} holds the Cloudflare token and must run in the "
        f"{ENVIRONMENT} environment, which only main may use."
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


@pytest.mark.parametrize("job", ("verify",) + CREDENTIALED_JOBS)
def test_jobs_check_out_the_exact_sha_without_persisted_credentials_and_verify_head(job):
    steps = _steps(job)
    checkouts = [s for s in steps if str(s.get("uses", "")).startswith(CHECKOUT)]
    assert len(checkouts) == 1, job
    with_ = checkouts[0]["with"]
    assert with_["persist-credentials"] is False, job
    assert with_["ref"] == "${{ inputs.commit_sha }}", job
    head = _step(job, "Verify HEAD is the requested commit")
    assert 'test "$(git rev-parse HEAD)" = "$COMMIT_SHA"' in head["run"], job
    assert head["env"]["COMMIT_SHA"] == "${{ inputs.commit_sha }}"
    # The HEAD check comes straight after the checkout, before anything runs.
    assert steps.index(head) == steps.index(checkouts[0]) + 1, job


def test_the_inputs_job_checkout_does_not_persist_credentials():
    checkout = next(s for s in _steps("inputs") if str(s.get("uses", "")).startswith(CHECKOUT))
    assert checkout["with"]["persist-credentials"] is False


# ── no expression in a shell script ─────────────────────────────────────────

def test_no_expression_is_interpolated_into_a_run_script():
    offenders = [
        f"{job}/{step.get('name', '?')}"
        for job, body in _jobs().items()
        for step in body["steps"]
        if "run" in step and "${{" in step["run"]
    ]
    assert not offenders, (
        "An expression is pasted into a shell script. Actions substitutes it "
        "into the script text before bash parses it; pass it through `env:` "
        f"and use \"$VAR\" instead: {offenders}"
    )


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
    text = WORKFLOW.read_text()
    assert "ACTIONS_STEP_DEBUG" not in text
    assert "ACTIONS_RUNNER_DEBUG" not in text


# ── checkout stays shut ─────────────────────────────────────────────────────

CHECKOUT_SHUT = "Refuse unless checkout stays shut"


def test_the_preflight_refuses_unless_checkout_stays_shut():
    script = _step("preflight", CHECKOUT_SHUT)["run"]
    # The comparisons themselves, not just the names: a name survives in the
    # success message after its check is deleted (found by breaking it).
    for needle in (
        '(vars.STRIPE_CHECKOUT_LOOKUP_KEYS ?? "").trim() !== ""',
        '(vars.FAMILY_DEPOSIT_CHECKOUT ?? "").trim() !== ""',
        '"STRIPE_TEST_CLOCK_CHECKOUT" in vars',
        "cfg.keep_vars === true",
        "/export const DEPOSIT_PURCHASE_OPEN = false;/.test(pricingTs)",
        "offer_restrictions?.eligibility_rules_decided !== false",
        "if (problems.length)",
        "process.exit(1)",
    ):
        assert needle in script, needle
    names = _names("preflight")
    # Before anything touches Cloudflare.
    assert names.index(CHECKOUT_SHUT) < names.index("Dry-run build")


def test_the_preflight_refuses_secrets_that_would_shadow_the_checkout_vars():
    script = _step("preflight", "Check the Worker's secrets (names only)")["run"]
    assert 'const forbidden = ["STRIPE_CHECKOUT_LOOKUP_KEYS", "FAMILY_DEPOSIT_CHECKOUT", "STRIPE_TEST_CLOCK_CHECKOUT"];' in script
    assert "if (shadowing.length)" in script
    assert 'const required = ["ED25519_PRIVATE_KEY", "RESEND_API_KEY", "RESEND_FROM_ADDRESS"];' in script
    assert "wrangler secret list --format json" in script


def test_the_deploy_passes_no_var_override():
    """`wrangler deploy` sets the vars from wrangler.jsonc, which is what the
    preflight checked. A --var would set one the check never saw."""
    for job in _jobs().values():
        for step in job["steps"]:
            assert "--var" not in step.get("run", "")


def test_migrations_are_applied_before_the_worker_is_deployed():
    names = _names("deploy")
    assert _step("deploy", "Apply migrations")["run"] == "npx wrangler d1 migrations apply bede-licenses --remote"
    assert _step("deploy", "Deploy the Worker")["run"].startswith("npx wrangler deploy ")
    assert (
        names.index("Apply migrations")
        < names.index("Deploy the Worker")
        < names.index("Confirm the new version is serving")
        < names.index("Smoke check the live site")
    )


# ── rollback target ─────────────────────────────────────────────────────────

def test_the_preflight_fails_without_a_rollback_target():
    step = _step("preflight", "Record the current version (the rollback target)")
    assert step["id"] == "current"
    script = step["run"]
    assert "Refusing to deploy without a rollback target" in script
    fallback = re.search(r'\.json"\)" \|\| \{(.*?)\n\s*\}', script, re.S)
    assert fallback and "exit 1" in fallback.group(1), "an unreadable version must fail the job"
    assert "Rollback target: could not be read" not in script
    assert 'echo "version_id=$version_id" >> "$GITHUB_OUTPUT"' in script


def test_the_rollback_target_is_wired_from_preflight_into_deploy():
    jobs = _jobs()
    assert jobs["preflight"]["outputs"]["rollback_version_id"] == "${{ steps.current.outputs.version_id }}"
    expected = "${{ needs.preflight.outputs.rollback_version_id }}"
    for name in ("Confirm the new version is serving", "Smoke check the live site"):
        assert _step("deploy", name)["env"]["ROLLBACK_TARGET"] == expected, name
    confirm = _step("deploy", "Confirm the new version is serving")["run"]
    assert 'if [ "$serving" = "$ROLLBACK_TARGET" ]; then' in confirm


def test_the_rollback_checks_the_version_and_reports_checkout_shut():
    names = _names("rollback")
    check = _step("rollback", "Require the version to belong to this Worker")["run"]
    assert "wrangler versions list --json" in check and "process.exit(1)" in check
    assert names.index("Require the version to belong to this Worker") < names.index("Roll back the Worker")
    smoke = _step("rollback", "Smoke check the live site")["run"]
    assert '[ "$checkout" = "503" ]' in smoke
    assert "checkout_open" in smoke
    assert "Rollback health verification failed. Recovery unverified" in smoke
    assert "rollback succeeded" not in smoke.lower()


def _health_check(job: str) -> str:
    smoke = _step(job, "Smoke check the live site")["run"]
    found = re.search(r"if ! node -e '(.*?)' \"\$health\"", smoke, re.S)
    assert found, "the health check moved; update this test"
    return found.group(1)


CORE_HEALTH_CHECKS = (
    "database", "delivery_ledger", "signing_key", "email_key", "email_sender",
    "schema_0008", "schema_0009", "schema_0010", "schema_0011", "schema_0012",
)


def _closed_health() -> dict:
    return {
        "ok": True,
        "checks": dict.fromkeys(CORE_HEALTH_CHECKS, True),
        "info": {
            "stripe_key_mode": "unset", "deposit_checkout": "off",
            "portal_configuration": "unset", "product_tax_code": "unset",
            "tax_obligations": {"required": 0, "none": 0, "unresolved": 51},
            "last_stripe_reconciliation": "not_configured",
        },
    }


def _run_health_check(job: str, tmp_path, body: str):
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    health = tmp_path / "health.json"
    health.write_text(body)
    return subprocess.run(
        [node, "-e", _health_check(job), str(health)],
        capture_output=True, text=True, timeout=30,
    )


@pytest.mark.parametrize("job", ("deploy", "rollback"))
@pytest.mark.parametrize("body", ("", "<html>502 Bad Gateway</html>", "null", '{"ok": true}'))
def test_health_check_rejects_unreadable_response(job, tmp_path, body):
    result = _run_health_check(job, tmp_path, body)
    assert result.returncode == 1
    assert result.stdout.strip() == "unreadable"


@pytest.mark.parametrize("job", ("deploy", "rollback"))
@pytest.mark.parametrize("field", CORE_HEALTH_CHECKS)
@pytest.mark.parametrize("missing", (True, False))
def test_health_check_rejects_missing_or_failed_core_check(job, tmp_path, field, missing):
    body = _closed_health()
    if missing:
        del body["checks"][field]
    else:
        body["checks"][field] = False
    result = _run_health_check(job, tmp_path, json.dumps(body))
    assert result.returncode == 1
    assert field in result.stdout.split()


@pytest.mark.parametrize("job", ("deploy", "rollback"))
@pytest.mark.parametrize(("path", "value", "verdict"), (
    (("ok",), False, "health_not_ok"),
    (("checks", "stripe_prices"), True, "checkout_open"),
    (("checks", "offer_restrictions_enforced"), False, "checkout_open"),
    (("info", "deposit_checkout"), "requested", "deposit_checkout"),
    (("info", "stripe_key_mode"), "test", "stripe_key_mode"),
    (("info", "stripe_key_mode"), "unknown", "stripe_key_mode"),
))
def test_health_check_rejects_unhealthy_or_open_commerce(job, tmp_path, path, value, verdict):
    body = _closed_health()
    target = body
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    result = _run_health_check(job, tmp_path, json.dumps(body))
    assert result.returncode == 1
    assert verdict in result.stdout.split()


@pytest.mark.parametrize("job", ("deploy", "rollback"))
@pytest.mark.parametrize("mode", ("unset", "live"))
def test_health_check_allows_healthy_closed_checkout(job, tmp_path, mode):
    body = _closed_health()
    body["info"]["stripe_key_mode"] = mode
    if mode == "live":
        body["checks"].update(stripe_secret_key=True, stripe_webhook_secret=True,
                              operator_alert_email=True, stripe_key_mode_matches=True)
    result = _run_health_check(job, tmp_path, json.dumps(body))
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("job", ("deploy", "rollback"))
def test_smoke_checks_require_fresh_http_200_health(job):
    smoke = _step(job, "Smoke check the live site")["run"]
    assert 'rm -f "$health"' in smoke
    assert 'health_code="$(curl -s -o "$health" -w ' in smoke
    assert "'%{http_code}'" in smoke
    assert '[ "$health_code" = "200" ]' in smoke


# ── smoke checks ────────────────────────────────────────────────────────────

def test_the_deploy_smoke_check_checks_what_it_claims():
    smoke = _step("deploy", "Smoke check the live site")["run"]
    for needle in (
        '[ "$code" = "200" ]',
        'grep -q "Founding families" "$page"',
        'grep -q "Paid membership is not open yet" "$page"',
        '[ "$checkout" = "503" ]',
        '"$base/checkout/family-annual"',
        '"$base/v1/health"',
        'if (h.ok !== true) bad.push("health_not_ok")',
        '"stripe_prices" in c || "offer_restrictions_enforced" in c',
        'deposit_checkout !== "off"',
        'if [ "$ok" != "1" ]; then',
    ):
        assert needle in smoke, needle


# ── the token appears only as an env: value ─────────────────────────────────

def test_the_token_appears_only_as_an_env_value():
    problems: list[str] = []
    for name, job in _jobs().items():
        for key in ("env", "with", "outputs"):
            if TOKEN in yaml.safe_dump(job.get(key) or {}):
                problems.append(f"{name}: job-level {key}")
        for step in job["steps"]:
            where = f"{name}/{step.get('name', step.get('uses', '?'))}"
            for key, value in step.items():
                if key == "env":
                    for var, expr in (value or {}).items():
                        if "secrets." in str(expr) and not (var == TOKEN and expr == "${{ secrets." + SECRET + " }}"):
                            problems.append(f"{where}: {var} carries a secret")
                    continue
                if TOKEN in str(value) or "secrets." in str(value):
                    problems.append(f"{where}: {key}")
    assert not problems, f"The Cloudflare token appears outside a step's env: {problems}"


def test_the_workflow_uses_no_secret_but_the_cloudflare_token():
    text = WORKFLOW.read_text()
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", text)) == {SECRET}
