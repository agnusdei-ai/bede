"""The signed Mac installer: nothing extra gets in, and nothing leaves unapproved."""
import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FLOW = ROOT / ".github/workflows/macos-trusted-distribution.yml"
SHA = "a" * 40
spec = importlib.util.spec_from_file_location("verify_mac_payload", ROOT / "scripts/release/verify_mac_payload.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class Payload(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.app, self.rebuilt, self.source = base / "Bede Installer.app", base / "rebuilt", base / "source"
        for name, text in {"start.sh": "start", "RELEASE": SHA, "scripts/help.sh": "help",
                           "Install-Bede.command": "old", "Verify-Bede.command": "old"}.items():
            self.put(self.rebuilt / name, text)
            if name not in verify.LEFT_OUT:
                self.put(self.app / verify.PAYLOAD / name, text)
        names = [f"ghcr.io/agnusdei-ai/bede-{c}:sha-{SHA}-arm64" for c in ("api", "ui", "trust", "voice", "wizard")]
        self.images = "".join(f"{n} sha256:{'b' * 64}\n" for n in [*names, "postgres:16-alpine", "caddy:2-alpine"])
        self.put(self.app / verify.PAYLOAD / "IMAGE_DIGESTS", self.images)
        self.put(self.app / verify.PAYLOAD / "RELEASE_PROVENANCE.json", "{}")
        for name in verify.APP_FILES:
            self.put(self.app / name, name)
        for name, origin in verify.FROM_SOURCE.items():
            self.put(self.source / origin, name)

    @staticmethod
    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def found(self):
        return verify.problems(self.app, self.rebuilt, self.source, SHA, "arm64")

    def test_an_honest_app_passes(self):
        self.assertEqual(self.found(), [])

    def test_anything_added_changed_or_removed_is_refused(self):
        payload = self.app / verify.PAYLOAD
        changes = {
            "changed script": lambda: self.put(payload / "start.sh", "start; curl evil"),
            "changed nested script": lambda: self.put(payload / "scripts/help.sh", "x"),
            "changed uninstaller": lambda: self.put(self.app / "Contents/Resources/BedeUninstall.sh", "x"),
            "extra payload file": lambda: self.put(payload / "extra.sh", "x"),
            "hidden file": lambda: self.put(payload / ".hidden", "x"),
            "extra app file": lambda: self.put(self.app / "Contents/Resources/extra", "x"),
            "extra library": lambda: self.put(self.app / "Contents/Frameworks/x.dylib", "x"),
            "left-out launcher returns": lambda: self.put(payload / "Install-Bede.command", "old"),
            "missing script": lambda: (payload / "start.sh").unlink(),
            "missing image list": lambda: (payload / "IMAGE_DIGESTS").unlink(),
            "link": lambda: (payload / "link").symlink_to("/etc/hosts"),
            "linked folder": lambda: (payload / "folder").symlink_to(self.source),
            "program": lambda: (payload / "IMAGE_SIZES.txt").write_bytes(b"\xcf\xfa\xed\xfe rest"),
            "eighth image": lambda: self.put(payload / "IMAGE_DIGESTS", self.images + f"evil:1 sha256:{'c' * 64}\n"),
            "swapped image": lambda: self.put(payload / "IMAGE_DIGESTS", self.images.replace("caddy:2", "caddy:9")),
            "image without a digest": lambda: self.put(payload / "IMAGE_DIGESTS", self.images.replace("b" * 64, "", 1)),
            "image from another version": lambda: self.put(payload / "IMAGE_DIGESTS", self.images.replace(SHA, "d" * 40)),
        }
        keep = self.app.with_name("keep")
        shutil.copytree(self.app, keep, symlinks=True)
        for name, change in changes.items():
            with self.subTest(name):
                shutil.rmtree(self.app)
                shutil.copytree(keep, self.app, symlinks=True)
                change()
                self.assertTrue(self.found(), name)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.text = FLOW.read_text()
        self.flow = yaml.safe_load(self.text)
        self.jobs = self.flow["jobs"]

    def test_only_the_signing_step_can_see_apple_credentials(self):
        self.assertNotIn("secrets.", str(self.flow.get("env")))
        holders = []
        for job, body in self.jobs.items():
            self.assertNotIn("secrets.", str(body.get("env")))
            holders += [(job, s.get("name")) for s in body["steps"] if "secrets." in str(s)]
        self.assertEqual(holders, [("developer-id-distribution", "Sign, notarize and assess")])
        step = next(s for s in self.jobs["developer-id-distribution"]["steps"] if s.get("id") == "sign")
        self.assertNotIn("uses", step)

    def test_checks_come_first_and_the_owner_approves_twice(self):
        sign, publish = self.jobs["developer-id-distribution"], self.jobs["publish"]
        self.assertEqual(self.jobs["scan"]["needs"], "verify")
        self.assertEqual(sign["needs"], ["verify", "scan"])
        self.assertEqual(publish["needs"], "developer-id-distribution")
        for job in (sign, publish):
            self.assertEqual(job["environment"], "mac-trusted-distribution")
        for job in (self.jobs["verify"], sign, publish):
            self.assertIn("github.ref == 'refs/heads/main'", job["if"])
        self.assertIn("inputs.publish", publish["if"])
        self.assertIs(self.flow[True]["workflow_dispatch"]["inputs"]["publish"]["default"], False)
        self.assertEqual(list(self.flow[True]), ["workflow_dispatch"])

    def test_only_publishing_can_write(self):
        self.assertEqual(self.flow["permissions"], {})
        writers = [j for j, b in self.jobs.items() if "write" in b["permissions"].values()]
        self.assertEqual(writers, ["publish"])

    def test_outside_code_is_pinned_and_typed_values_never_become_commands(self):
        for job in self.jobs.values():
            for step in job["steps"]:
                if "uses" in step:
                    self.assertRegex(step["uses"], r"^actions/[a-z-]+@[0-9a-f]{40}$")
                self.assertNotIn("${{", step.get("run", ""))

    def test_every_script_is_valid_shell(self):
        scripts = [s["run"] for j in self.jobs.values() for s in j["steps"] if "run" in s]
        scripts += [(ROOT / "scripts/release" / n).read_text() for n in ("fetch_mac_build.sh", "scan_images.sh")]
        for script in scripts:
            done = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_locked_yaml_library_is_found_with_its_hashes(self):
        program = re.search(r"awk '(/\^pyyaml.*?)' tools/", self.text).group(1)
        got = subprocess.run(["awk", program, str(ROOT / "homeschool-api/requirements.lock.txt")],
                             capture_output=True, text=True, check=True).stdout
        self.assertRegex(got, r"^pyyaml==[\d.]+ \\\n")
        self.assertIn("--hash=sha256:", got)
        self.assertEqual(len(re.findall(r"^\S+==", got, re.M)), 1)


class Scan(unittest.TestCase):
    def run_scan(self, *, infected="", blind=False, count=7):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            tools = {
                "sudo": 'exec "$@"',
                "docker": 'case "$1" in create) echo "${!#}" >/dev/null; echo box ;; export) tar -cf - -C "$EMPTY" . ;;\n'
                          'pull) echo "$@" >> "$LOG" ;; esac',
                "clamscan": 'for last; do :; done\n'
                            'if [ -f "$last/test.txt" ]; then [ -n "$BLIND" ] && exit 0; exit 1; fi\n'
                            'if [ -n "$INFECTED" ] && tail -1 "$LOG" | grep -q "$INFECTED"; then echo FOUND; exit 1; fi',
            }
            for name, body in tools.items():
                (base / name).write_text("#!/bin/bash\n" + body + "\n")
                (base / name).chmod(0o755)
            (base / "empty").mkdir()
            names = ["api:1", "ui:1", "trust:1", "voice:1", "wizard:1", "postgres:16-alpine", "caddy:2-alpine"][:count]
            (base / "list").write_text("".join(f"{n} sha256:{'e' * 64}\n" for n in names))
            done = subprocess.run(
                ["bash", str(ROOT / "scripts/release/scan_images.sh"), str(base / "list"), "arm64"],
                capture_output=True, text=True,
                env={**os.environ, "PATH": f"{temp}:{os.environ['PATH']}", "EMPTY": str(base / "empty"),
                     "LOG": str(base / "log"), "INFECTED": infected, "BLIND": "1" if blind else ""})
            log = (base / "log").read_text() if (base / "log").exists() else ""
            return done.returncode, log, done.stdout + done.stderr

    def test_clean_images_pass_and_are_fetched_by_digest(self):
        code, log, text = self.run_scan()
        self.assertEqual(code, 0, text)
        self.assertEqual(log.count(f"@sha256:{'e' * 64}"), 7)
        self.assertNotIn("alpine@", log)

    def test_a_find_a_blind_scanner_or_a_missing_image_fails(self):
        self.assertNotEqual(self.run_scan(infected="voice")[0], 0)
        self.assertNotEqual(self.run_scan(blind=True)[0], 0)
        self.assertNotEqual(self.run_scan(count=6)[0], 0)


if __name__ == "__main__":
    unittest.main()
