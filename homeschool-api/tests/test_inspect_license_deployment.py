"""The production Worker inspection never relies on preview or local git state."""

import importlib.util
import io
import json
import contextlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "inspect_license_deployment.py"
spec = importlib.util.spec_from_file_location("inspect_license_deployment", SCRIPT)
inspector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspector)

ACCOUNT = "a" * 32
TOKEN = "sample-read-only-token"
DEPLOYMENT_ID = "12345678-1234-4234-8234-123456789abc"
DOMAIN = {
    "hostname": inspector.DOMAIN,
    "service": inspector.PROJECT,
    "environment": "production",
    "enabled": True,
}
DEPLOYMENT = {
    "id": DEPLOYMENT_ID,
    "created_on": "2026-12-20T12:00:00Z",
    "versions": [{"version_id": "sample", "percentage": 100}],
}


class InspectorTests(unittest.TestCase):
    def test_production_worker_selected_not_preview(self):
        preview = {**DOMAIN, "hostname": "preview." + inspector.DOMAIN,
                   "environment": "preview"}
        older = {**DEPLOYMENT, "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}
        with patch.object(inspector, "_get", side_effect=[
            [preview, DOMAIN], {"deployments": [DEPLOYMENT, older]},
        ]) as get:
            report = inspector.inspect(ACCOUNT, TOKEN)
        self.assertEqual(report, {
            "project": inspector.PROJECT,
            "domain": inspector.DOMAIN,
            "production_deployment_id": DEPLOYMENT_ID,
            "source_sha": None,
            "source_provenance": "unavailable",
            "timestamp": "2026-12-20T12:00:00+00:00",
            "deployment_status": "serving_traffic",
        })
        self.assertIn("/scripts/bede-license-server/deployments", get.call_args_list[1].args[0])
        self.assertNotIn("pages", str(get.call_args_list))

    def test_missing_credential_or_account_fails_before_network(self):
        with patch.object(inspector, "_get") as get:
            for account, token in [(None, TOKEN), ("bad", TOKEN), (ACCOUNT, None),
                                   (ACCOUNT, "bad\nheader")]:
                with self.subTest(account=account, token=token):
                    with self.assertRaises(inspector.Unavailable):
                        inspector.inspect(account, token)
            get.assert_not_called()

    def test_wrong_or_ambiguous_domain_fails_closed(self):
        for domains in [
            [], [{**DOMAIN, "hostname": "wrong.example"}],
            [{**DOMAIN, "service": "other"}],
            [{**DOMAIN, "environment": "preview"}],
            [{**DOMAIN, "enabled": False}], [DOMAIN, DOMAIN],
        ]:
            with self.subTest(domains=domains), patch.object(inspector, "_get", return_value=domains):
                with self.assertRaises(inspector.Unavailable):
                    inspector.inspect(ACCOUNT, TOKEN)

    def test_authentication_error_is_sanitized(self):
        error = HTTPError("https://example.invalid", 403, TOKEN, {}, None)
        with patch.object(inspector, "build_opener") as opener:
            opener.return_value.open.side_effect = error
            with self.assertRaises(inspector.Unavailable):
                inspector.inspect(ACCOUNT, TOKEN)

    def test_only_allowlisted_fields_are_returned(self):
        deployment = {**DEPLOYMENT, "annotations": {"message": TOKEN},
                      "source": TOKEN, "author_email": TOKEN}
        with patch.object(inspector, "_get", side_effect=[[DOMAIN], {"deployments": [deployment]}]):
            report = inspector.inspect(ACCOUNT, TOKEN)
        self.assertNotIn(TOKEN, json.dumps(report))
        self.assertIsNone(report["source_sha"])
        self.assertEqual(report["source_provenance"], "unavailable")

    def test_missing_and_invalid_deployment_fail_closed(self):
        for result in [{}, {"deployments": []},
                       {"deployments": [{**DEPLOYMENT, "created_on": "bad"}]},
                       {"deployments": [{**DEPLOYMENT, "versions": []}]}]:
            with self.subTest(result=result), patch.object(
                inspector, "_get", side_effect=[[DOMAIN], result]
            ):
                with self.assertRaises(inspector.Unavailable):
                    inspector.inspect(ACCOUNT, TOKEN)

    def test_cli_with_missing_configuration_does_not_read_other_environment(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT)], env={"UNRELATED": TOKEN},
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout), {
            "status": "credential_or_configuration_unavailable",
        })
        self.assertNotIn(TOKEN, proc.stdout + proc.stderr)

    def test_get_uses_get_and_rejects_redirects(self):
        payload = json.dumps({"success": True, "result": []}).encode()
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(payload)
        with patch.object(inspector, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertEqual(inspector._get("/accounts/example", TOKEN), [])
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(request.get_header("Authorization"), "Bearer " + TOKEN)
            self.assertIsInstance(opener.call_args.args[0], inspector.NoRedirect)
        self.assertIsNone(inspector.NoRedirect().redirect_request(None, None, 302, "", {}, ""))

    def test_main_calls_read_only_api_and_prints_only_report(self):
        responses = []
        for result in ([DOMAIN], {"deployments": [DEPLOYMENT]}):
            response = unittest.mock.MagicMock()
            response.__enter__.return_value = io.BytesIO(
                json.dumps({"success": True, "result": result}).encode()
            )
            responses.append(response)
        out = io.StringIO()
        with patch.dict(inspector.os.environ, {
            "BEDE_CF_ACCOUNT_ID": ACCOUNT, "BEDE_CF_INSPECTION_TOKEN": TOKEN,
        }, clear=True), patch.object(inspector, "build_opener") as opener:
            opener.return_value.open.side_effect = responses
            with contextlib.redirect_stdout(out):
                self.assertEqual(inspector.main(), 0)
        self.assertEqual(json.loads(out.getvalue())["production_deployment_id"], DEPLOYMENT_ID)
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertEqual(opener.return_value.open.call_count, 2)
        for call in opener.return_value.open.call_args_list:
            self.assertEqual(call.args[0].get_method(), "GET")
            self.assertTrue(call.args[0].full_url.startswith(inspector.API + "/accounts/"))


if __name__ == "__main__":
    unittest.main()
