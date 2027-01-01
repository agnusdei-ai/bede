"""Static guards for the Mac/Windows exact-SHA candidate packaging contract.

These tests are not a substitute for signing, installer or device qualification.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


class MacWindowsCandidateContract(unittest.TestCase):
    def test_both_native_candidates_share_exact_operator_build(self):
        workflow = (ROOT / ".github/workflows/build-bede-operator.yml").read_text()
        self.assertIn("package-mac-pilot:", workflow)
        self.assertIn("package-windows-standard:", workflow)
        windows = workflow.split("  package-windows-standard:", 1)[1]
        self.assertIn("needs: package", windows)
        self.assertIn("name: bede-standard-linux-amd64-${{ github.event.pull_request.head.sha || github.sha }}", windows)
        self.assertIn("RELEASE_PROVENANCE.json", windows)
        self.assertIn("BedeRelease.iss", windows)
        self.assertIn("Get-FileHash", windows)
        self.assertIn("Bede-Engineering-Windows-amd64.exe", windows)
        self.assertIn("NOT_FOR_DISTRIBUTION.txt", windows)
        self.assertIn("Get-AuthenticodeSignature", windows)
        self.assertIn("name: bede-windows-engineering-unsigned-amd64-${{ github.event.pull_request.head.sha || github.sha }}", windows)
        mac = workflow.split("  package-mac-pilot:", 1)[1].split("  package-windows-standard:", 1)[0]
        self.assertIn("bede-standard-linux-arm64-${{ github.event.pull_request.head.sha || github.sha }}", mac)
        self.assertIn("Bede-Engineering-Mac-arm64.dmg", mac)
        self.assertIn("NOT_FOR_DISTRIBUTION.txt", mac)

    def test_manual_native_targets_always_have_the_standard_bundle(self):
        workflow = (ROOT / ".github/workflows/build-bede-operator.yml").read_text()
        standard = workflow.split("- name: Publish standard network installer separately", 1)[1]
        standard, offline = standard.split("- name: Publish complete Offline installer separately", 1)
        self.assertNotIn("\n        if:", standard)
        self.assertIn("name: bede-standard-linux-${{ matrix.arch }}-", standard)
        self.assertIn("if-no-files-found: error", standard)
        self.assertIn("' bundles ')", offline.split("  prepilot-browser:", 1)[0])
        for job, next_job in (
            ("package-mac-pilot", "package-windows-standard"),
            ("package-windows-standard", "package-linux-native"),
            ("package-linux-native", "package-mac-intel"),
            ("package-mac-intel", None),
        ):
            section = workflow.split(f"  {job}:", 1)[1]
            if next_job:
                section = section.split(f"  {next_job}:", 1)[0]
            with self.subTest(job=job):
                self.assertRegex(section, r"needs: (package\n|\[package, )")
                self.assertIn("name: bede-standard-linux-", section)

    def test_pr_artifacts_pin_the_real_head_not_the_temporary_merge_sha(self):
        workflow = (ROOT / ".github/workflows/build-bede-operator.yml").read_text()
        expression = "${{ github.event.pull_request.head.sha || github.sha }}"
        self.assertIn(f"SOURCE_SHA: {expression}", workflow)
        self.assertIn(f"RELEASE_SHA: {expression}", workflow)
        self.assertNotIn("GITHUB_SHA", workflow)
        checkout = "uses: actions/checkout@"
        for section in workflow.split(checkout)[1:]:
            before_next_step = section.split("\n      - ", 1)[0]
            self.assertIn(f"ref: {expression}", before_next_step)
            self.assertIn("persist-credentials: false", before_next_step)
        self.assertEqual(workflow.count(checkout), 10)
        self.assertIn('run: test "$(git rev-parse HEAD)" = "$SOURCE_SHA"', workflow)
        self.assertIn('os.environ["SOURCE_SHA"]', workflow)
        self.assertIn("$env:SOURCE_SHA", workflow)

    def test_windows_native_exe_uses_sealed_payload_not_git_checkout(self):
        iss = (ROOT / "packaging/windows/BedeRelease.iss").read_text()
        self.assertIn('Source: "release-payload\\*"', iss)
        self.assertIn("Install-Bede.ps1", iss)
        self.assertNotIn("Setup-Bede.ps1", iss)
        script = (ROOT / "packaging/bundle/Install-Bede.ps1").read_text()
        for required in (
            "RELEASE_PROVENANCE.json", "IMAGE_DIGESTS", "WIZARD_IMAGE",
            "Get-Content -LiteralPath", "BedeEngine.ps1", "pull",
            "tag", "'--pull','never'", "--cacert",
            "BEDE_INSTALL_CONTEXT", "COMPOSE_PROJECT_NAME",
        ):
            self.assertIn(required, script)
        self.assertNotIn("Invoke-WebRequest", script)
        self.assertNotIn("git clone", script)
        self.assertNotIn("git pull", script)
        self.assertNotIn("docker build", script)
        self.assertIn("if ($entries.Count -ne ($components.Count + $allowedThirdParty.Count))", script)
        self.assertIn("sha256:[0-9a-f]{64}", script)
        self.assertIn("Start-Process 'https://localhost'", script)


    def test_intel_mac_native_provenance_preserves_runtime_evidence(self):
        workflow = (ROOT / ".github/workflows/build-bede-operator.yml").read_text()
        intel = workflow.split("  package-mac-intel:", 1)[1]
        self.assertIn('cmp "$RUNNER_TEMP/bede-intel-source/bede-operator-standard/RELEASE_PROVENANCE.json" "$app/Contents/Resources/bede-operator/RELEASE_PROVENANCE.json"', intel)
        self.assertLess(intel.index('codesign --verify --deep --strict "$app"'), intel.index("MACOS_VERSION="))
        self.assertLess(intel.index("hdiutil create"), intel.index("MACOS_VERSION="))
        script = textwrap.dedent(intel.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
        source_sha = "a" * 40
        runtime = {
            "source_sha": source_sha, "architecture": "amd64",
            "os": "ubuntu-24.04", "signing": "unsigned",
            "notarization": "not_applicable", "pilot_go": "HOLD",
        }
        for scenario in ("valid", "wrong source", "wrong architecture", "wrong OS", "wrong digest"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                payload = root / "bede-intel-source/bede-operator-standard"
                payload.mkdir(parents=True)
                release = root / "dist/mac-intel-engineering"
                release.mkdir(parents=True)
                candidate = runtime.copy()
                if scenario == "wrong source":
                    candidate["source_sha"] = "b" * 40
                if scenario == "wrong architecture":
                    candidate["architecture"] = "arm64"
                if scenario == "wrong OS":
                    candidate["os"] = "macOS 15.0"
                runtime_bytes = (json.dumps(candidate) + "\n").encode()
                (payload / "RELEASE_PROVENANCE.json").write_bytes(runtime_bytes)
                dmg = release / "Bede-Engineering-Mac-amd64.dmg"
                dmg.write_bytes(b"test DMG")
                digest = hashlib.sha256(dmg.read_bytes()).hexdigest()
                checksum = digest if scenario != "wrong digest" else "0" * 64
                (release / (dmg.name + ".sha256")).write_text(f"{checksum}  {dmg.name}\n")
                result = subprocess.run(
                    [sys.executable, "-c", script], cwd=root,
                    env={**os.environ, "SOURCE_SHA": source_sha, "RUNNER_TEMP": temp,
                         "MACOS_VERSION": "15.0", "GITHUB_SERVER_URL": "https://github.com",
                         "GITHUB_REPOSITORY": "agnusdei-ai/bede", "GITHUB_RUN_ID": "123"},
                    capture_output=True, text=True,
                )
                if scenario != "valid":
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse((release / "RELEASE_PROVENANCE.json").exists())
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                evidence = json.loads((release / "RELEASE_PROVENANCE.json").read_text())
                self.assertEqual(evidence["source_sha"], source_sha)
                self.assertEqual(evidence["architecture"], "amd64")
                self.assertEqual(evidence["os"], "macOS 15.0")
                self.assertIn("DMG not separately signed", evidence["signing"])
                self.assertEqual(evidence["notarization"], "none (not notarized)")
                self.assertEqual(evidence["digest"], digest)
                self.assertEqual(evidence["runtime_provenance_sha256"], hashlib.sha256(runtime_bytes).hexdigest())
                self.assertEqual((release / evidence["runtime_provenance"]).read_bytes(), runtime_bytes)
                self.assertEqual((payload / "RELEASE_PROVENANCE.json").read_bytes(), runtime_bytes)
                self.assertEqual(evidence["physical_mac"], "NOT_RUN")
                self.assertEqual(evidence["engineering_acceptance"], "NOT_SIGNED")
                self.assertEqual(evidence["pilot_go"], "HOLD")
                self.assertFalse(evidence["prior_qualification_carries_to_this_sha"])

    def test_mac_signing_selects_and_verifies_the_expected_team(self):
        workflow = (ROOT / ".github/workflows/macos-trusted-distribution.yml").read_text()
        preflight = next(line.strip() for line in workflow.splitlines()
                         if line.strip().startswith('[[ "$APPLE_TEAM_ID" =~'))
        for team in ("TEAMID1234", "short", "teamid1234", "TEAMID123!", ""):
            with self.subTest(team=team):
                result = subprocess.run(
                    ["bash", "-c", preflight], env={**os.environ, "APPLE_TEAM_ID": team},
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode == 0, team == "TEAMID1234")

        # Exercise the actual workflow shell block without a signing key or an Apple service.
        signing = workflow.split('          identity="$(security find-identity', 1)[1]
        signing = '          identity="$(security find-identity' + signing.split(
            "          # Apple's approval", 1)[0]
        script = "set -euo pipefail\n" + textwrap.dedent(signing)
        expected_team = "TEAMID1234"
        wrong_team = "WRONG12345"
        expected_hash = "A" * 40
        wrong_hash = "B" * 40
        expected = f'  1) {expected_hash} "Developer ID Application: Bede ({expected_team})"'
        wrong = f'  2) {wrong_hash} "Developer ID Application: Another Team ({wrong_team})"'
        duplicate = f'  3) {wrong_hash} "Developer ID Application: Bede Renewal ({expected_team})"'
        installer = expected.replace("Developer ID Application", "Developer ID Installer")
        malformed = expected.replace(expected_hash, "Z" * 40)

        for scenario, identities, signed_team, verify_exit, result_expected, should_sign in (
            ("expected only", expected, expected_team, "0", True, True),
            ("wrong team first", wrong + "\n" + expected, expected_team, "0", True, True),
            ("wrong team only", wrong, expected_team, "0", False, False),
            ("multiple expected identities", expected + "\n" + duplicate, expected_team, "0", False, False),
            ("installer certificate", installer, expected_team, "0", False, False),
            ("malformed fingerprint", malformed, expected_team, "0", False, False),
            ("missing identity", "", expected_team, "0", False, False),
            ("post-sign team mismatch", expected, wrong_team, "0", False, True),
            ("missing signed team", expected, "", "0", False, True),
            ("signature verification failed", expected, expected_team, "1", False, True),
        ):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                keychain = root / "bede-release.keychain-db"
                app = root / "Bede Installer.app"
                sign_log = root / "sign-log"
                security = root / "security"
                security.write_text(
                    '#!/bin/bash\nset -eu\n'
                    '[[ "$*" == "find-identity -v -p codesigning $keychain" ]]\n'
                    'printf "%s\\n" "$MOCK_IDENTITIES"\n'
                )
                codesign = root / "codesign"
                codesign.write_text(
                    '#!/bin/bash\nset -eu\ncase "$1" in\n'
                    '  --force) printf "%s\\0" "$@" > "$SIGN_LOG" ;;\n'
                    '  --verify) exit "$MOCK_VERIFY_EXIT" ;;\n'
                    '  --display) printf "TeamIdentifier=%s\\n" "$MOCK_SIGNED_TEAM" >&2 ;;\n'
                    '  *) exit 90 ;;\nesac\n'
                )
                security.chmod(0o700)
                codesign.chmod(0o700)
                result = subprocess.run(
                    ["bash", "-c", script], capture_output=True, text=True,
                    env={**os.environ, "PATH": temp + os.pathsep + os.environ["PATH"],
                         "APPLE_TEAM_ID": expected_team, "keychain": str(keychain),
                         "app": str(app), "MOCK_IDENTITIES": identities,
                         "MOCK_SIGNED_TEAM": signed_team, "MOCK_VERIFY_EXIT": verify_exit,
                         "SIGN_LOG": str(sign_log)},
                )
                self.assertEqual(result.returncode == 0, result_expected, result.stderr)
                self.assertEqual(sign_log.exists(), should_sign)
                if should_sign:
                    args = sign_log.read_bytes().decode().split("\0")[:-1]
                    self.assertEqual(args[args.index("--sign") + 1], expected_hash)
                    self.assertEqual(args[args.index("--keychain") + 1], str(keychain))
                    self.assertEqual(args[-1], str(app))

    def test_distribution_signing_is_manual_and_fail_closed(self):
        mac = (ROOT / ".github/workflows/macos-trusted-distribution.yml").read_text()
        windows = (ROOT / ".github/workflows/windows-trusted-distribution.yml").read_text()
        self.assertIn("workflow_dispatch:", mac)
        self.assertIn("Developer ID sign and notarize", mac)
        self.assertIn("stapler validate", mac)
        self.assertIn("environment: windows-trusted-distribution", windows)
        self.assertIn("workflow_dispatch:", windows)
        self.assertIn("if: github.ref == 'refs/heads/main'", windows)
        self.assertIn("run.head_sha", windows)
        self.assertIn("run.conclusion", windows)
        self.assertIn("Get-AuthenticodeSignature", windows)
        self.assertIn("sig.Status -ne 'Valid'", windows)
        self.assertIn("Unexpected code signing publisher identity", windows)
        self.assertNotIn("  pull_request:", windows)
        self.assertNotIn("  push:", windows)

    def test_every_systems_installer_is_opened_backed_up_and_restored_for_real(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/build-bede-operator.yml").read_text())["jobs"]
        runs = {name: "\n".join(step.get("run", "") for step in job["steps"]) for name, job in jobs.items()}
        self.assertIn("bash packaging/tests/app_opens.sh", runs["package-linux-native"])
        for name, needs, script in (("mac-opens", "package-mac-intel", "packaging/tests/app_opens.sh"),
                                    ("windows-opens", "package-windows-standard", "packaging/tests/windows_app_opens.ps1")):
            self.assertEqual(jobs[name]["needs"], needs)
            self.assertNotIn("continue-on-error", str(jobs[name]))
            self.assertIn(script, runs[name])
        # What the Windows one answers for the person must be all the window asks with.
        window = (ROOT / "packaging/windows/BedeControl.ps1").read_text(encoding="utf-8-sig")
        check = (ROOT / "packaging/tests/windows_app_opens.ps1").read_text()
        for box in set(re.findall(r"New-Object System\.Windows\.Forms\.\w*Dialog|\[[\w.]+\]::(?:Show|InputBox)\(", window)):
            self.assertIn(f"@('{box}'", check)

    def test_windows_checks_bedes_own_certificate_in_a_way_that_can_pass(self):
        # curl.exe uses Windows' own checks, which refuse a private certificate
        # with no revocation list unless told otherwise (curl, schannel_verify.c).
        # Never by skipping the check: no -k beside --cacert, no --ssl-no-revoke.
        # The one unchecked request only makes Bede issue its certificate.
        trigger = "Invoke-BedeProbe 'curl.exe' @('-k','-s','--max-time','5','https://localhost/api/health') | Out-Null"
        for script in ("packaging/bundle/Install-Bede.ps1", "packaging/tests/windows_app_opens.ps1"):
            lines = [x.strip() for x in (ROOT / script).read_text(encoding="utf-8-sig").splitlines()
                     if "curl.exe" in x and "https://localhost" in x and x.strip() != trigger]
            self.assertTrue(lines, script)
            for line in lines:
                self.assertIn("--cacert", line)
                self.assertIn("--ssl-revoke-best-effort", line)
                # No -k in any bundle of short options, quoted or not.
                self.assertNotRegex(line, r"--ssl-no-revoke|--insecure|(?<![\w-])-(?!-)\w*k\w*(?![\w-])")


if __name__ == "__main__":
    unittest.main()
