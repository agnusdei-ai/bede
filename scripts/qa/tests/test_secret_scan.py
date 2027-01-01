"""scripts/secret_scan.py, on real git repositories made for each case.

Sample keys are put together from pieces at run time, so this file never holds
one and the scan stays clean on itself."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import random
import string
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("secret_scan", ROOT / "scripts" / "secret_scan.py")
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)

_rand = random.Random(7)


def chars(n, alphabet=string.ascii_letters + string.digits):
    return "".join(_rand.choice(alphabet) for _ in range(n))


SAMPLES = {
    "Anthropic API key": "sk-" + "ant-api03-" + chars(90),
    "OpenAI API key": "sk-" + "proj-" + chars(60),
    "Stripe live key": "sk_" + "live_" + chars(40),
    "Stripe test key": "rk_" + "test_" + chars(60),
    "Stripe webhook secret": "whsec" + "_" + chars(40),
    "Resend API key": "re" + "_" + chars(8) + "_" + chars(24),
    "GitHub token": "gh" + "p_" + chars(36),
    "npm token": "npm" + "_" + chars(36),
    "PyPI token": "pypi-" + "AgEIcHlwaS5vcmc" + chars(60),
    "AWS access key": "AK" + "IA" + chars(16, "ABCDEFGHJKMNPQRSTUVWXYZ234567"),
    "Google API key": "AI" + "za" + chars(35),
    "Slack token": "xox" + "b-123456789012-" + chars(30),
    "Render API key": "rnd" + "_" + chars(32),
    "Private key": "-----BEGIN " + "PRIVATE KEY-----\n" + chars(64) + "\n",
}


class Repo:
    def __init__(self, folder):
        self.path = Path(folder)
        self.git("init", "-q", "-b", "main")
        self.commit("README.md", "hello\n")

    def git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
                   GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
        return subprocess.run(["git", *args], cwd=self.path, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, name, text):
        (self.path / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")


class SecretScan(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Repo(folder.name)
        self.base = self.repo.git("rev-parse", "HEAD")

    def run_main(self, allowed=(), args=None):
        listing = self.repo.path.parent / f"{self.repo.path.name}-allow.json"
        listing.write_text(json.dumps({"allowed": list(allowed)}))
        self.addCleanup(listing.unlink, missing_ok=True)
        out = io.StringIO()
        with patch.object(scan, "ROOT", self.repo.path), patch.object(scan.scan_git, "__defaults__", (self.repo.path,)), \
                patch.object(scan.load_allowlist, "__defaults__", (listing,)), contextlib.redirect_stdout(out):
            code = scan.main(args or ["--range", f"{self.base}..HEAD"])
        return code, out.getvalue()

    def test_every_kind_is_found_and_never_printed(self):
        self.assertEqual(set(SAMPLES), set(scan.KINDS))
        for kind, value in SAMPLES.items():
            with self.subTest(kind):
                self.repo.commit("config.txt", f"first\nkey = {value}\n")
                code, out = self.run_main()
                self.assertEqual(code, 1, kind)
                self.assertIn(kind, out)
                self.assertIn("config.txt:2", out)
                random_part = value.split("\n")[1] if "\n" in value else value[-20:]
                self.assertNotIn(random_part, out)
                self.base = self.repo.git("rev-parse", "HEAD")

    def test_a_key_removed_later_in_the_same_change_is_still_found(self):
        bad = self.repo.commit("a.py", f"KEY = '{SAMPLES['GitHub token']}'\n")
        self.repo.commit("a.py", "KEY = ''\n")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(bad[:12], out)

    def test_a_key_added_while_merging_is_found(self):
        self.repo.git("checkout", "-q", "-b", "side")
        self.repo.commit("side.txt", "side\n")
        self.repo.git("checkout", "-q", "main")
        self.repo.commit("main.txt", "main\n")
        self.repo.git("merge", "-q", "--no-commit", "--no-ff", "side")
        self.repo.commit("merged.txt", SAMPLES["Resend API key"] + "\n")
        self.assertEqual(self.run_main()[0], 1)

    def test_ordinary_text_and_stand_ins_pass(self):
        self.repo.commit("doc.md", "\n".join([
            "# ANTHROPIC_API_KEY=sk-" + "ant-...", "sk-" + "ant-api03-" + "x" * 60, "RESEND_API_KEY=re" + "_...",
            "ghp" + "_" + "b" * 40, "STRIPE=sk_" + "test_123", "-----BEGIN " + "PRIVATE KEY-----",
            "the whole of it is a re_read_of_the_lesson plan", "sha256:" + "a1b2" * 16]) + "\n")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)

    def test_an_allowed_value_passes_and_only_that_value(self):
        value = SAMPLES["AWS access key"]
        self.repo.commit("t.py", value + "\n")
        entry = {"fingerprint": hashlib.sha256(value.encode()).hexdigest()[:16], "reason": "sample"}
        self.assertEqual(self.run_main([entry])[0], 0)
        self.repo.commit("u.py", SAMPLES["Google API key"] + "\n")
        self.assertEqual(self.run_main([entry])[0], 1)

    def test_a_scan_that_cannot_run_is_never_clean(self):
        self.assertEqual(self.run_main(args=["--range", "nosuch..HEAD"])[0], 2)
        self.assertEqual(self.run_main([{"fingerprint": "abc", "reason": "x"}])[0], 2)
        self.assertEqual(self.run_main([{"fingerprint": "a" * 16, "reason": " "}])[0], 2)

    def test_the_real_allowlist_loads_and_the_workflow_reads_whole_history(self):
        self.assertTrue(scan.load_allowlist(ROOT / ".github" / "secret-scan-allowlist.json"))
        workflow = (ROOT / ".github" / "workflows" / "secret-scan.yml").read_text(encoding="utf-8")
        self.assertIn("fetch-depth: 0", workflow)
        self.assertIn('secret_scan.py --range "${BASE_SHA}..${HEAD_SHA}"', workflow)
        self.assertNotIn("paths:", workflow)


if __name__ == "__main__":
    unittest.main()
