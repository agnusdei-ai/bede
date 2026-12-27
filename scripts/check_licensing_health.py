#!/usr/bin/env python3
"""Read-only check of the closed production and isolated staging license servers."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PRODUCTION_URL = "https://licensing.agnusdei.ai"
STAGING_URL = "https://bede-license-server-staging.agnusdei.workers.dev"
CORE_CHECKS = (
    "database", "delivery_ledger", "schema_0008", "schema_0009", "schema_0010",
    "signing_key", "email_key", "email_sender",
)
MEMBERSHIP_CHECKS = ("schema_0011", "schema_0012")
STRIPE_CHECKS = ("stripe_secret_key", "stripe_webhook_secret", "operator_alert_email",
                 "stripe_key_mode_matches")


def fetch(url: str, read_body: bool) -> tuple[int, bytes]:
    """Make one GET using the same curl transport as the deploy smoke check."""
    with tempfile.TemporaryDirectory() as directory:
        body_file = Path(directory) / "response.json"
        command = ["curl", "--silent", "--show-error", "--max-time", "20",
                   "--output", str(body_file) if read_body else os.devnull,
                   "--write-out", "%{http_code}"]
        if read_body:
            command.extend(("--max-filesize", "65536"))
        # curl does not follow redirects by default. Do not add --location.
        result = subprocess.run(command + [url], capture_output=True, text=True, timeout=25)
        if result.returncode != 0 or not result.stdout.isdecimal():
            raise OSError("public health request failed")
        return int(result.stdout), body_file.read_bytes() if read_body else b""


def validate_health(status: int, body: bytes, checkout: int, *, staging: bool,
                    require_membership: bool) -> list[str]:
    """Return fixed check names only. Never log response content."""
    failures = []
    if status != 200:
        failures.append("health_http_status")
    if checkout != 503:
        failures.append("checkout_not_closed")
    if len(body) > 65_536:
        return failures + ["health_response_too_large"]
    try:
        report = json.loads(body)
    except (ValueError, UnicodeError):
        return failures + ["health_unreadable"]
    if not isinstance(report, dict):
        return failures + ["health_unreadable"]
    checks, info = report.get("checks"), report.get("info")
    if not isinstance(checks, dict) or not isinstance(info, dict):
        return failures + ["health_unreadable"]
    if report.get("ok") is not True:
        failures.append("health_not_ok")
    required = list(CORE_CHECKS)
    # A pre-membership production Worker may not report either new schema.
    # If either check appears, both must pass. After the owner deploys the
    # membership Worker, the explicit production policy also requires both.
    if staging or require_membership or any(key in checks for key in MEMBERSHIP_CHECKS):
        required.extend(MEMBERSHIP_CHECKS)
    if staging:
        required.append("email_allowlist_restricted")
        if info.get("email_allowlist") != "restricted":
            failures.append("email_allowlist")
    mode = info.get("stripe_key_mode")
    if mode not in (("test",) if staging else ("unset", "live")):
        failures.append("stripe_key_mode")
    if staging or mode == "live":
        required.extend(STRIPE_CHECKS)
    failures.extend(key for key in required if checks.get(key) is not True)
    if "stripe_prices" in checks or "offer_restrictions_enforced" in checks:
        failures.append("annual_checkout_open")
    if info.get("deposit_checkout") != "off":
        failures.append("deposit_checkout_open")
    # Isolated staging intentionally runs without scheduled reconciliation.
    # Production with Stripe unset has no subscriptions to reconcile. Once
    # live Stripe is configured, require a successful recorded run. The API
    # reports the outcome, not its age, so freshness is not proven here.
    outcome = info.get("last_stripe_reconciliation")
    if staging and outcome not in ("never", "ok"):
        failures.append("last_stripe_reconciliation")
    if not staging and mode == "live" and outcome != "ok":
        failures.append("last_stripe_reconciliation")
    return failures


def check_endpoint(base: str, *, staging: bool, require_membership: bool) -> list[str]:
    try:
        status, body = fetch(base + "/v1/health", True)
        checkout, _ = fetch(base + "/checkout/family-annual", False)
    except (subprocess.TimeoutExpired, TimeoutError, OSError):
        return ["endpoint_unreachable"]
    return validate_health(status, body, checkout, staging=staging,
                           require_membership=require_membership)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--production-policy", required=True,
                        choices=("legacy-closed", "membership-closed"))
    policy = parser.parse_args().production_policy
    failed = False
    for name, base, staging in (("Production", PRODUCTION_URL, False), ("Staging", STAGING_URL, True)):
        problems = check_endpoint(base, staging=staging,
                                  require_membership=policy == "membership-closed")
        if problems:
            print(f"{name}: FAIL ({', '.join(problems)})", file=sys.stderr)
            failed = True
        else:
            print(f"{name}: PASS (expected health checks; checkout closed)")
    print("Checks are read-only. Inbox delivery and reconciliation freshness are not proven.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
