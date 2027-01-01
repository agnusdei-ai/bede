"""Hermetic contract for the leased-Mac erase tool.

Runs the real packaging/bundle/lease-return-erase.sh with stand-in macOS
commands on PATH. Nothing is erased: the tool never erases anything itself,
and "open" here only records what it was asked to open.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "packaging" / "bundle" / "lease-return-erase.sh"
SERIAL = "C02TESTSERIAL"

STUBS = {
    "uname": 'echo "${MOCK_UNAME:-Darwin}"',
    "sw_vers": 'echo "${MOCK_MACOS:-15.2}"',
    "sysctl": """case "$2" in
  hw.optional.arm64) echo "${MOCK_ARM64:-1}" ;;
  hw.model) echo "Mac16,10" ;;
esac""",
    "system_profiler": '[[ "${MOCK_T2:-0}" = 1 ]] && echo "Model Name: Apple T2 Security Chip" || true',
    "ioreg": 'echo "    \\"IOPlatformSerialNumber\\" = \\"${MOCK_SERIAL-' + SERIAL + '}\\""',
    "df": """echo "Filesystem 512-blocks Used Available Capacity Mounted on"
echo "/dev/disk9s1 100 1 99 1% ${MOCK_MOUNT:-/Volumes/RECORDS}" """,
    "open": 'echo "open $*" >> "$MOCK_LOG"',
    "docker": """echo "docker $*" >> "$MOCK_LOG"
case "$1" in
  info) [[ "${MOCK_DOCKER_DOWN:-0}" != 1 ]] ;;
  ps|volume) [[ -n "${MOCK_DOCKER_LEFT:-}" ]] && echo "$MOCK_DOCKER_LEFT" || true ;;
esac""",
}


class LeaseReturnErase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / "home"
        self.home.mkdir()
        self.records = root / "usb"
        self.records.mkdir()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name, body in STUBS.items():
            stub = bin_dir / name
            stub.write_text("#!/usr/bin/env bash\n" + body + "\n")
            stub.chmod(0o755)
        self.log = root / "calls.log"
        self.log.write_text("")
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "MOCK_LOG": str(self.log),
            "BEDE_NO_DIALOGS": "1",
        }

    def run_tool(self, mode="local", confirm=SERIAL, record_dir=None, **mocks):
        args = ["bash", str(SCRIPT), "--mode", mode, "--operator", "Sample Operator",
                "--record-dir", str(record_dir or self.records), "--confirm", confirm]
        env = {**self.env, **{k: str(v) for k, v in mocks.items()}}
        return subprocess.run(args, env=env, capture_output=True, text=True)

    def opened(self):
        return [line for line in self.log.read_text().splitlines() if line.startswith("open ")]

    def records_written(self):
        return sorted(p.name for p in self.records.iterdir())

    def test_local_erase_writes_the_record_then_opens_erase_assistant(self):
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        names = self.records_written()
        self.assertEqual(len(names), 3, names)
        record = json.loads(next(self.records.glob("*.json")).read_text())
        self.assertEqual(record["serial"], SERIAL)
        self.assertEqual(record["status"], "erase_started")
        self.assertIn("NIST SP 800-88 Rev. 2", record["standard"])
        self.assertTrue(record["bede_removed"])
        check = subprocess.run(["shasum", "-a", "256", "-c", next(self.records.glob("*.sha256")).name],
                               cwd=self.records, capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertEqual(len(self.opened()), 1)
        # Erase Assistant where macOS has it, else the Transfer or Reset pane.
        self.assertTrue("Erase Assistant" in self.opened()[0]
                        or "Transfer-Reset-Settings" in self.opened()[0], self.opened())

    def test_mdm_mode_writes_the_record_and_opens_nothing(self):
        r = self.run_tool(mode="mdm")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("EraseDevice", r.stdout)
        self.assertEqual(self.opened(), [])
        self.assertEqual(json.loads(next(self.records.glob("*.json")).read_text())["mode"], "mdm")

    def assertRefusedUntouched(self, r):
        self.assertNotEqual(r.stdout.count("BEDE_ERASE|handed_off"), 1, r.stdout)
        self.assertEqual(self.opened(), [], r.stdout)

    def test_refuses_while_bede_is_installed(self):
        (self.home / "Library/Application Support/Bede/Campus/sample/bede-operator").mkdir(parents=True)
        r = self.run_tool()
        self.assertEqual(r.returncode, 2)
        self.assertIn("still installed", r.stdout)
        self.assertRefusedUntouched(r)
        self.assertEqual(self.records_written(), [])

    def test_refuses_while_bede_containers_remain(self):
        r = self.run_tool(MOCK_DOCKER_LEFT="bede_campus_sample")
        self.assertEqual(r.returncode, 2)
        self.assertRefusedUntouched(r)
        self.assertEqual(self.records_written(), [])

    def test_refuses_while_bedes_engine_is_still_here(self):
        (self.home / ".bede-engine").mkdir()
        r = self.run_tool()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("engine Bede runs on", r.stdout + r.stderr)

    def test_docker_not_running_is_recorded_not_blocking(self):
        r = self.run_tool(MOCK_DOCKER_DOWN=1)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("not running", json.loads(next(self.records.glob("*.json")).read_text())["docker_check"])

    def test_refuses_a_mac_that_cannot_be_cryptographically_erased(self):
        r = self.run_tool(MOCK_ARM64=0, MOCK_T2=0)
        self.assertEqual(r.returncode, 2)
        self.assertIn("NIST SP 800-88", r.stdout)
        self.assertRefusedUntouched(r)

    def test_accepts_an_intel_mac_with_a_t2_chip(self):
        r = self.run_tool(MOCK_ARM64=0, MOCK_T2=1)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("T2", json.loads(next(self.records.glob("*.json")).read_text())["chip"])

    def test_refuses_macos_older_than_12(self):
        r = self.run_tool(MOCK_MACOS="11.7")
        self.assertEqual(r.returncode, 2)
        self.assertRefusedUntouched(r)

    def test_refuses_to_write_the_record_to_the_disk_being_erased(self):
        r = self.run_tool(MOCK_MOUNT="/System/Volumes/Data")
        self.assertEqual(r.returncode, 2)
        self.assertIn("about to be erased", r.stdout)
        self.assertRefusedUntouched(r)
        self.assertEqual(self.records_written(), [])

    def test_a_wrong_serial_erases_nothing(self):
        r = self.run_tool(confirm="WRONG")
        self.assertIn("didn't match", r.stdout)
        self.assertRefusedUntouched(r)
        self.assertEqual(self.records_written(), [])

    def test_serial_confirmation_ignores_case_and_spaces(self):
        r = self.run_tool(confirm=" c02test serial ")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_unreadable_serial_stops(self):
        r = self.run_tool(MOCK_SERIAL="")
        self.assertEqual(r.returncode, 1)
        self.assertRefusedUntouched(r)

    def test_only_runs_on_a_mac(self):
        r = self.run_tool(MOCK_UNAME="Linux")
        self.assertEqual(r.returncode, 2)
        self.assertRefusedUntouched(r)

    def test_the_tool_never_erases_by_itself(self):
        # No disk command of its own: the erase is Apple's, approved by an admin.
        source = SCRIPT.read_text()
        for forbidden in ("diskutil erase", "diskutil secureErase", "rm -rf", "srm ", "dd if="):
            self.assertNotIn(forbidden, source)

    def test_ships_in_the_bundle_and_not_in_the_installer_app(self):
        bundle = (ROOT / "packaging/build_operator_bundle.py").read_text()
        self.assertIn("packaging/bundle/lease-return-erase.sh", bundle)
        self.assertIn("packaging/bundle/Erase This Mac for Lease Return.command", bundle)
        self.assertNotIn("lease-return-erase", (ROOT / "packaging/macos/build-app.sh").read_text())


if __name__ == "__main__":
    unittest.main()
