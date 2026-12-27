"""Test the read-only pre-sales monitoring policy without calling either Worker."""
import importlib.util
import json
from pathlib import Path
from urllib.error import URLError

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("licensing_health_monitor", ROOT / "scripts/check_licensing_health.py")
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)


def report(*, membership=False, staging=False):
    checks = dict.fromkeys(monitor.CORE_CHECKS, True)
    if membership or staging:
        checks.update(dict.fromkeys(monitor.MEMBERSHIP_CHECKS, True))
    if staging:
        checks.update(dict.fromkeys(monitor.STRIPE_CHECKS, True))
        checks["email_allowlist_restricted"] = True
    return {"ok": True, "checks": checks, "info": {
        "stripe_key_mode": "test" if staging else "unset", "deposit_checkout": "off",
        "email_allowlist": "restricted" if staging else "none",
        "last_stripe_reconciliation": "never" if staging else "not_configured",
        "tax_obligations": {"required": 0, "none": 0, "unresolved": 51},
    }}


def verify(body, *, status=200, checkout=503, staging=False, require_membership=False):
    return monitor.validate_health(status, json.dumps(body).encode(), checkout,
                                   staging=staging, require_membership=require_membership)


def test_current_closed_legacy_production_is_not_a_false_alarm():
    assert verify(report()) == []
    assert verify(report(membership=True), require_membership=True) == []
    assert set(verify(report(), require_membership=True)) == set(monitor.MEMBERSHIP_CHECKS)


def test_partially_reported_membership_checks_do_not_pass():
    body = report()
    body["checks"]["schema_0011"] = True
    assert verify(body) == ["schema_0012"]


def test_isolated_staging_has_no_cron_and_may_report_never():
    body = report(staging=True)
    assert verify(body, staging=True) == []
    body["checks"]["email_allowlist_restricted"] = False
    assert "email_allowlist_restricted" in verify(body, staging=True)
    body = report(staging=True)
    body["info"]["stripe_key_mode"] = "live"
    assert "stripe_key_mode" in verify(body, staging=True)


@pytest.mark.parametrize("field", monitor.CORE_CHECKS + monitor.MEMBERSHIP_CHECKS)
def test_missing_or_failed_core_checks_are_reported(field):
    body = report(membership=True)
    body["checks"][field] = False
    assert field in verify(body, require_membership=True)
    del body["checks"][field]
    assert field in verify(body, require_membership=True)


def test_open_checkout_and_deposit_are_reported_even_if_health_says_ok():
    body = report()
    body["checks"]["stripe_prices"] = True
    body["info"]["deposit_checkout"] = "requested"
    assert set(verify(body, checkout=200)) == {
        "checkout_not_closed", "annual_checkout_open", "deposit_checkout_open",
    }


def test_wrong_environment_and_live_reconciliation_failure():
    body = report()
    body["info"]["stripe_key_mode"] = "test"
    assert "stripe_key_mode" in verify(body)
    body["info"]["stripe_key_mode"] = "live"
    body["checks"].update(dict.fromkeys(monitor.STRIPE_CHECKS, True))
    assert "last_stripe_reconciliation" in verify(body)
    body["info"]["last_stripe_reconciliation"] = "ok"
    assert verify(body) == []


def test_bad_health_status_malformed_body_and_aggregate_failure():
    assert "health_http_status" in verify(report(), status=503)
    body = report()
    body["ok"] = False
    assert "health_not_ok" in verify(body)
    assert monitor.validate_health(200, b"not JSON", 503, staging=False,
                                   require_membership=False) == ["health_unreadable"]
    assert monitor.validate_health(200, b"x" * 65_537, 503, staging=False,
                                   require_membership=False) == ["health_response_too_large"]


def test_endpoint_check_reads_only_two_public_paths(monkeypatch):
    calls = []
    def fetch(url, read_body):
        calls.append((url, read_body))
        if read_body:
            return 200, json.dumps(report()).encode()
        return 503, b""
    monkeypatch.setattr(monitor, "fetch", fetch)
    assert monitor.check_endpoint(monitor.PRODUCTION_URL, staging=False, require_membership=False) == []
    assert calls == [(monitor.PRODUCTION_URL + "/v1/health", True),
                     (monitor.PRODUCTION_URL + "/checkout/family-annual", False)]
    def fail(*args):
        raise URLError("unavailable")
    monkeypatch.setattr(monitor, "fetch", fail)
    assert monitor.check_endpoint(monitor.PRODUCTION_URL, staging=False,
                                  require_membership=False) == ["endpoint_unreachable"]


def test_workflow_schedules_read_only_monitor_and_preserves_legacy_policy():
    path = ROOT / ".github/workflows/licensing-health-live.yml"
    text = path.read_text()
    data = yaml.safe_load(text)
    assert set(data.get("on", data.get(True))) == {"schedule", "workflow_dispatch"}
    assert data["permissions"] == {"contents": "read"}
    assert "secrets." not in text and "wrangler" not in text
    assert "persist-credentials: false" in text
    assert "--production-policy legacy-closed" in text
