"""The signed Mac installer: nothing extra gets in, and nothing leaves unapproved."""
import importlib.util
import os
import re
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
        self.app, self.rebuilt = base / "Bede Installer.app", base / "rebuilt.app"
        names = [f"ghcr.io/agnusdei-ai/bede-{c}:sha-{SHA}-arm64" for c in ("api", "ui", "trust", "voice", "wizard")]
        self.images = "".join(f"{n} sha256:{'b' * 64}\n" for n in [*names, "postgres:16-alpine", "caddy:2-alpine"])
        content = {verify.PROGRAM: "program", "Contents/Info.plist": "0.1.0", "Contents/Resources/BedeIcon.png": "icon",
                   verify.PAYLOAD + "start.sh": "start", verify.PAYLOAD + "scripts/help.sh": "help",
                   verify.PAYLOAD + "RELEASE": SHA, verify.PAYLOAD + "IMAGE_DIGESTS": self.images,
                   verify.PAYLOAD + "RELEASE_PROVENANCE.json": "{}"}
        for root in (self.app, self.rebuilt):
            for name, text in content.items():
                self.put(root / name, text)

    @staticmethod
    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def found(self):
        return verify.problems(self.app, self.rebuilt, SHA, "arm64")

    def test_an_honest_app_passes(self):
        self.assertEqual(self.found(), [])

    def test_anything_added_changed_or_removed_is_refused(self):
        inside = self.app / verify.PAYLOAD
        changes = {
            "changed program": lambda: self.put(self.app / verify.PROGRAM, "other"),
            "changed settings": lambda: self.put(self.app / "Contents/Info.plist", "1.0.0"),
            "changed icon": lambda: self.put(self.app / "Contents/Resources/BedeIcon.png", "x"),
            "changed script": lambda: self.put(inside / "start.sh", "start; curl evil"),
            "changed nested script": lambda: self.put(inside / "scripts/help.sh", "x"),
            "extra file": lambda: self.put(inside / "extra.sh", "x"),
            "hidden file": lambda: self.put(inside / ".hidden", "x"),
            "extra library": lambda: self.put(self.app / "Contents/Frameworks/x.dylib", "x"),
            "missing script": lambda: (inside / "start.sh").unlink(),
            "missing image list": lambda: (inside / "IMAGE_DIGESTS").unlink(),
            "link": lambda: (inside / "link").symlink_to("/etc/hosts"),
            "linked folder": lambda: (inside / "folder").symlink_to(self.rebuilt),
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.setUp()
                inside = self.app / verify.PAYLOAD
                change()
                self.assertTrue(self.found(), name)

    def test_the_build_records_are_checked_even_though_they_are_copied_across(self):
        records = {
            "a program": ("IMAGE_SIZES.txt", b"\xcf\xfa\xed\xfe rest"),
            "a script": ("PAYLOAD_METRICS.txt", b"#!/bin/sh\nevil"),
            "an eighth image": ("IMAGE_DIGESTS", (self.images + f"evil:1 sha256:{'c' * 64}\n").encode()),
            "another image": ("IMAGE_DIGESTS", self.images.replace("caddy:2", "caddy:9").encode()),
            "no digest": ("IMAGE_DIGESTS", self.images.replace("b" * 64, "", 1).encode()),
            "another version": ("IMAGE_DIGESTS", self.images.replace(SHA, "d" * 40).encode()),
        }
        for name, (file, data) in records.items():
            with self.subTest(name):
                self.setUp()
                for root in (self.app, self.rebuilt):
                    (root / verify.PAYLOAD / file).write_bytes(data)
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
        scripts += [(ROOT / "scripts/release" / n).read_text() for n in ("fetch_mac_build.sh", "scan_images.sh", "retry.sh")]
        for script in scripts:
            done = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_commit_that_was_never_on_main_is_refused(self):
        steps = self.jobs["verify"]["steps"]
        names = [s.get("name") for s in steps]
        check = names.index("The source must be part of main's own history")
        self.assertLess(check, names.index("Exact source of the build"))
        with tempfile.TemporaryDirectory() as temp:
            tools = Path(temp) / "tools"

            def git(*args):
                return subprocess.run(["git", "-C", str(tools), "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
                                      check=True, capture_output=True, text=True).stdout.strip()

            def commit(name, folder=""):
                target = tools / folder / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(name)
                git("add", ".")
                git("commit", "-qm", name)
                return git("rev-parse", "HEAD")

            tools.mkdir()
            git("init", "-qb", "main")
            commit("zero")
            old = commit("one")
            head = commit("two")
            git("checkout", "-qb", "side", old)
            stray = commit("stray")
            git("tag", "main")
            git("checkout", "-q", "refs/heads/main")
            flow = commit("w.yml", ".github/workflows")
            after = commit("three")

            def allowed(source, now, publish="false"):
                return subprocess.run(["bash", "-c", steps[check]["run"]], cwd=temp, capture_output=True, env={
                    **os.environ, "SOURCE_SHA": source, "GITHUB_SHA": now, "PUBLISH": publish}).returncode == 0

            self.assertTrue(allowed(old, head))
            self.assertTrue(allowed(old, head, "true"))
            self.assertFalse(allowed(stray, head))
            self.assertTrue(allowed(old, after))
            self.assertFalse(allowed(old, after, "true"))
            self.assertFalse(allowed(flow, after, "true"))
            self.assertTrue(allowed(flow, flow, "true"))

    def test_the_locked_yaml_library_is_found_with_its_hashes(self):
        program = re.search(r"awk '(/\^pyyaml.*?)' tools/", self.text).group(1)
        got = subprocess.run(["awk", program, str(ROOT / "homeschool-api/requirements.lock.txt")],
                             capture_output=True, text=True, check=True).stdout
        self.assertRegex(got, r"^pyyaml==[\d.]+ \\\n")
        self.assertIn("--hash=sha256:", got)
        self.assertEqual(len(re.findall(r"^\S+==", got, re.M)), 1)


class Scan(unittest.TestCase):
    def run_scan(self, *, infected="", blind=False, count=7, place="bad"):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            tools = {
                "sudo": 'exec "$@"',
                "docker": 'case "$1" in create) echo "${!#}" >/dev/null; echo box ;; export) if [ -n "$INFECTED" ] && tail -1 "$LOG" | grep -q "$INFECTED"; then tar -cf - -C "$BAD" .; else tar -cf - -C "$EMPTY" .; fi ;;\n'
                          'pull) echo "$@" >> "$LOG" ;; esac',
                "clamscan": 'for last; do :; done\n'
                            'if [ -f "$last/test.txt" ]; then [ -n "$BLIND" ] && exit 0; exit 1; fi\n'
                            'if grep -rq BAD_CONTENT "$last"; then echo FOUND; exit 1; fi',
            }
            for name, body in tools.items():
                (base / name).write_text("#!/bin/bash\n" + body + "\n")
                (base / name).chmod(0o755)
            (base / "empty").mkdir()
            (base / "bad" / place).parent.mkdir(parents=True)
            (base / "bad" / place).write_text("BAD_CONTENT")
            names = ["api:1", "ui:1", "trust:1", "voice:1", "wizard:1", "postgres:16-alpine", "caddy:2-alpine"][:count]
            (base / "list").write_text("".join(f"{n} sha256:{'e' * 64}\n" for n in names))
            done = subprocess.run(
                ["bash", str(ROOT / "scripts/release/scan_images.sh"), str(base / "list"), "arm64"],
                capture_output=True, text=True,
                env={**os.environ, "PATH": f"{temp}:{os.environ['PATH']}", "EMPTY": str(base / "empty"), "BAD": str(base / "bad"),
                     "LOG": str(base / "log"), "INFECTED": infected, "BLIND": "1" if blind else ""})
            log = (base / "log").read_text() if (base / "log").exists() else ""
            return done.returncode, log, done.stdout + done.stderr

    def test_clean_images_pass_and_are_fetched_by_digest(self):
        code, log, text = self.run_scan()
        self.assertEqual(code, 0, text)
        self.assertEqual(log.count(f"@sha256:{'e' * 64}"), 7)
        self.assertNotIn("alpine@", log)

    def test_a_find_a_blind_scanner_or_a_missing_image_fails(self):
        for place in ("bad", "opt/app/dev/bad", "dev/bad", "a/.hidden/bad"):
            self.assertNotEqual(self.run_scan(infected="voice", place=place)[0], 0, place)
        self.assertNotEqual(self.run_scan(blind=True)[0], 0)
        self.assertNotEqual(self.run_scan(count=6)[0], 0)


if __name__ == "__main__":
    unittest.main()
