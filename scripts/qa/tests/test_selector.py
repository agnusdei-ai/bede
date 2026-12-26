"""Dependency graph, policy boundary, diff parsing and fail-closed tests."""
import importlib.util
import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("selector", Path(__file__).resolve().parents[1] / "selector.py")
selector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(selector)


class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "homeschool-api/services").mkdir(parents=True)
        (self.root / "homeschool-api/tests").mkdir(parents=True)
        (self.root / "homeschool-api/services/example.py").write_text("def value(): return 1\n")
        (self.root / "homeschool-api/tests/test_example.py").write_text(
            "from services.example import value\n"
            "def test_value(): assert value() == 1\n")
        (self.root / "homeschool-tutor/src").mkdir(parents=True)
        (self.root / "homeschool-tutor/src/Widget.tsx").write_text(
            "export const Widget = () => null;\n")
        (self.root / "homeschool-tutor/src/Widget.test.tsx").write_text(
            "import { Widget } from './Widget'\n")
        # All three workspace roots exist in the real monorepo. A missing
        # workspace correctly fails closed, so the sample fixture must
        # model the unaffected license-server root as present.
        (self.root / "license-server").mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email", "ci@example.invalid"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "CI"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "base"], cwd=self.root, check=True)
        self.base = selector.git(self.root, "rev-parse", "HEAD")

    def test_full_integration_plan_keeps_exact_revision_and_diff(self):
        self.commit("homeschool-api/services/example.py", "def value(): return 2\n")
        head = selector.git(self.root, "rev-parse", "HEAD")
        result = subprocess.run(
            [sys.executable, str(Path(selector.__file__)), "--repo", str(self.root),
             "--base", self.base, "--head", head, "--full"],
            check=True, capture_output=True, text=True,
        )
        plan = json.loads(result.stdout)
        self.assertEqual(plan["head"], head)
        self.assertEqual(plan["merge_base"], self.base)
        self.assertEqual(plan["changed_modules"], ["homeschool-api/services/example.py"])
        self.assertTrue(plan["scopes"]["backend"]["full"])
        self.assertIn(["python", "-m", "pytest", "tests/", "-q"],
                      [cmd["argv"] for cmd in plan["commands"]])

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, name: str, body: str):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "change"], cwd=self.root, check=True)

    def test_every_backend_file_the_frontend_filter_names_selects_a_suite(self):
        """The workflow fails when its filter says relevant and the selector
        picks nothing, so each backend file it names must be mapped."""
        root = Path(__file__).resolve().parents[3]
        workflow = (root / ".github/workflows/frontend-tests.yml").read_text(encoding="utf-8")
        line = next(l for l in workflow.splitlines() if "grep -qE" in l and "homeschool-tutor/" in l)
        pattern = line.split("'^(", 1)[1].rsplit(")'", 1)[0]
        named = [p.replace("\\.", ".") for p in pattern.split("|") if p.startswith("homeschool-api/")]
        self.assertTrue(named)
        for path in named:
            scopes = selector.select(root, [path])["scopes"]
            self.assertTrue(
                any(scopes[p]["full"] or scopes[p]["tests"] for p in selector.PACKAGES), path)

    def test_unchanged_importers_discover_changed_python_unit(self):
        plan = selector.select(self.root, ["homeschool-api/services/example.py"])
        self.assertFalse(plan["scopes"]["backend"]["full"])
        self.assertEqual(plan["scopes"]["backend"]["tests"], ["tests/test_example.py"])
        self.assertEqual(plan["commands"][0]["argv"][-2:], ["tests/test_example.py", "-q"])

    def test_ts_importers_discover_affected_component_tests(self):
        plan = selector.select(self.root, ["homeschool-tutor/src/Widget.tsx"])
        self.assertEqual(plan["scopes"]["homeschool-tutor"]["tests"], ["src/Widget.test.tsx"])
        self.assertFalse(plan["scopes"]["homeschool-tutor"]["full"])

    def test_backend_test_reading_a_frontend_file_is_selected(self):
        (self.root / "homeschool-api/tests/test_reads_widget.py").write_text(
            'PATH = "homeschool-tutor/src/Widget.tsx"\n')
        plan = selector.select(self.root, ["homeschool-tutor/src/Widget.tsx"])
        self.assertIn("tests/test_reads_widget.py", plan["scopes"]["backend"]["tests"])

    def test_backend_test_reading_a_top_level_doc_is_selected(self):
        (self.root / "homeschool-api/tests/test_reads_guide.py").write_text(
            'PATH = "CLAUDE.md"\n')
        plan = selector.select(self.root, ["CLAUDE.md"])
        self.assertEqual(plan["scopes"]["backend"]["tests"], ["tests/test_reads_guide.py"])

    def test_backend_test_reading_a_folder_selects_files_in_it(self):
        (self.root / "homeschool-api/tests/test_reads_locales.py").write_text(
            'DIRS = ["demo/src/i18n/"]\n')
        plan = selector.select(self.root, ["demo/src/i18n/locales/en.json"])
        self.assertIn("tests/test_reads_locales.py", plan["scopes"]["backend"]["tests"])

    def test_a_shallow_folder_mention_selects_nothing(self):
        (self.root / "homeschool-api/tests/test_mentions_demo.py").write_text(
            'NOTE = "see demo/ and demo/src/"\n')
        plan = selector.select(self.root, ["demo/src/i18n/locales/en.json"])
        self.assertNotIn("tests/test_mentions_demo.py", plan["scopes"]["backend"]["tests"])

    def test_unmapped_source_fails_closed(self):
        plan = selector.select(self.root, ["unknown-engine/x.go"])
        self.assertTrue(all(x["full"] for x in plan["scopes"].values()))
        self.assertTrue(plan["critical"])

    def test_auth_boundary_always_expands(self):
        plan = selector.select(self.root, ["homeschool-api/core/campus_policy.py"])
        self.assertTrue(plan["scopes"]["backend"]["full"])
        self.assertTrue(plan["critical"])

    def test_backend_voice_contract_runs_both_consuming_clients(self):
        plan = selector.select(self.root, [
            "homeschool-api/services/streaming_transcription.py"
        ])
        self.assertTrue(plan["critical"])
        self.assertTrue(plan["scopes"]["homeschool-tutor"]["full"])
        self.assertTrue(plan["scopes"]["demo"]["full"])
        self.assertFalse(plan["scopes"]["license-server"]["full"])
        self.assertIn(
            ["npm", "test"],
            [c["argv"] for c in plan["commands"] if c["scope"] == "demo"],
        )

    def test_shared_api_contract_broadens_frontend_and_backend(self):
        plan = selector.select(self.root, ["demo/src/api.ts"])
        self.assertTrue(all(x["full"] for x in plan["scopes"].values()))

    def test_missing_import_mapping_fails_closed(self):
        plan = selector.select(self.root, ["homeschool-api/services/unmapped.py"])
        self.assertTrue(plan["scopes"]["backend"]["full"])

    def test_docs_contract_maps_to_specific_test(self):
        plan = selector.select(self.root, ["docs/DECISIONS.md"])
        self.assertIn("tests/test_decision_register.py", plan["scopes"]["backend"]["tests"])

    def test_site_aeo_contracts_run_targeted_backend_guard(self):
        # Public crawl contracts must select assertions rather than be skipped.
        for path in ("site/sitemap.xml", "site/robots.txt", "site/llms.txt",
                     "site/schools/index.html", "site/schools/assets.css"):
            with self.subTest(path=path):
                plan = selector.select(self.root, [path])
                backend = plan["scopes"]["backend"]
                self.assertEqual(backend["tests"], ["tests/test_site_aeo.py"])
                self.assertFalse(backend["full"])
                self.assertFalse(plan["critical"])

    def test_rename_includes_old_and_new_paths(self):
        old = self.root / "homeschool-api/services/example.py"
        new = self.root / "homeschool-api/services/renamed.py"
        old.rename(new)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "rename"], cwd=self.root, check=True)
        fork, names = selector.changed_files(self.root, self.base, "HEAD")
        self.assertEqual(fork, self.base)
        self.assertIn("homeschool-api/services/example.py", names)
        self.assertIn("homeschool-api/services/renamed.py", names)

    def test_branch_diffs_use_merge_base(self):
        self.commit("homeschool-api/services/example.py", "def value(): return 2\n")
        _, names = selector.changed_files(self.root, self.base, "HEAD")
        self.assertEqual(names, ["homeschool-api/services/example.py"])

    def test_dynamic_import_broadens_scope(self):
        (self.root / "homeschool-tutor/src/Widget.tsx").write_text("import('./other')\n")
        plan = selector.select(self.root, ["homeschool-tutor/src/Widget.tsx"])
        self.assertTrue(plan["scopes"]["homeschool-tutor"]["full"])

    def test_empty_diff_does_not_create_vacuous_pass(self):
        plan = selector.select(self.root, [])
        self.assertTrue(all(x["full"] for x in plan["scopes"].values()))


if __name__ == "__main__":
    unittest.main()
