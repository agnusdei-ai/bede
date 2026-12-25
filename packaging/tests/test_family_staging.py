"""The installer must remain a single build with isolated, fail-closed staging."""
import base64
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import sys
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))
sys.path.insert(0, str(ROOT / "scripts/setup_wizard"))
sys.path.insert(0, str(ROOT / "homeschool-api"))
import pairing
from stage_family import configure


class FamilyStagingTests(unittest.TestCase):
    def test_public_identity_is_build_only(self):
        with TemporaryDirectory() as directory:
            api = Path(directory)
            core = api / "core"
            core.mkdir()
            for file in ("licensing.py", "family_profile.py"):
                shutil.copyfile(ROOT / "homeschool-api/core" / file, core / file)
            profile = core / "family_profile.py"
            initial = profile.read_text()
            production = (core / "licensing.py").read_text().split("BEGIN PUBLIC KEY-----\n")[1].splitlines()[0]
            public = base64.b64encode(bytes.fromhex("302a300506032b6570032100") + os.urandom(32)).decode()
            fingerprint = lambda key: hashlib.sha256(base64.b64decode(key)).hexdigest()
            for key, digest in [(production, fingerprint(production)), ("", ""), (public, "0" * 64)]:
                with self.assertRaises(ValueError):
                    configure(api, key, digest)
                self.assertEqual(profile.read_text(), initial)
            configure(api, public, fingerprint(public))
            self.assertIn(public, profile.read_text())
            with self.assertRaises(ValueError):
                configure(api, public, fingerprint(public))

    def test_recovery_reuses_device_but_never_persists_the_request(self):
        with TemporaryDirectory() as directory, patch.object(pairing, "exchange", return_value={}):
            first, second = pairing.Pairing(), pairing.Pairing()
            first.start(directory, "fixture@example.invalid")
            second.start(directory, "fixture@example.invalid")
            self.assertEqual(first.device, second.device)
            self.assertTrue(first.request != second.request)
            path = Path(directory) / ".family-device"
            self.assertEqual(path.read_text(), first.device)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_paired_family_never_has_to_enter_a_license_key(self):
        import wizard

        session = pairing.Pairing()
        with patch.object(wizard, "_pair", session):
            pages = [wizard.pairing_page()]
            session.request = "pending"
            pages.append(wizard.pairing_page())
            session.grant = "confirmed"
            pages.append(wizard.pairing_page())
            session.license = "internal"
            pages.append(wizard.render_form())
        for page in pages:
            self.assertNotIn("license key", page.lower())
            self.assertNotIn('name="license_key"', page)
        self.assertIn("Adult email", pages[0])
        self.assertIn("Confirmation code", pages[1])
        self.assertIn("Check membership", pages[2])
        self.assertIn("Email confirmed", pages[3])

    def test_invalid_code_and_redirect_never_activate(self):
        session = pairing.Pairing()
        with self.assertRaises(pairing.SetupError):
            session.confirm("bad")
        with self.assertRaises(pairing.SetupError):
            session.activate()
        with patch.object(pairing.http.client, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 302
            response.read.return_value = b""
            with self.assertRaises(pairing.SetupError):
                pairing.exchange("/v1/pair/start", {})
            connection.assert_called_once_with("bede-license-server-staging.agnusdei.workers.dev", timeout=15)
            connection.return_value.request.assert_called_once()

    def test_staging_dispatch_cannot_publish_registry_images(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/build-bede-operator.yml").read_text())["jobs"]
        pushes = [s for s in jobs["package"]["steps"] if "docker push" in s.get("run", "")]
        self.assertTrue(pushes)
        for step in pushes:
            self.assertEqual(step["if"], "env.FAMILY_STAGE != 'true'")

if __name__ == "__main__":
    unittest.main()
