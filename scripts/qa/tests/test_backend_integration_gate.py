"""The backend gate cannot turn a failure or missing result into a pass."""
import os
from pathlib import Path
import subprocess
import unittest


class BackendIntegrationGateTests(unittest.TestCase):
    def test_backend_gate_is_fail_closed(self):
        workflow = Path(__file__).resolve().parents[3] / ".github/workflows/test.yml"
        block = workflow.read_text().split("  backend-merge-gate:", 1)[1]
        command = "\n".join(line[10:] for line in block.split("        run: |\n", 1)[1].split("      - name:", 1)[0].splitlines()
                            if line.strip())
        jobs = ("API", "AUDIT", "GOVERNANCE", "LOCKFILE", "CONCURRENCY", "WIZARD", "TRUST", "MCP")
        for relevant, result, changes, overrides, passed in (
            ("true", "success", "success", {}, True),
            ("false", "skipped", "success", {}, True),
            ("true", "success", "success", {"API_RESULT": "failure"}, False),
            ("true", "success", "success", {"AUDIT_RESULT": "skipped"}, False),
            ("true", "success", "success", {"API_RESULT": "cancelled"}, False),
            ("false", "skipped", "failure", {}, False),
            ("", "skipped", "success", {}, False),
        ):
            with self.subTest(relevant=relevant, changes=changes, overrides=overrides):
                env = {**os.environ, "RELEVANT": relevant, "CHANGES_RESULT": changes,
                       "EVENT_NAME": "push", "BASE_REF": "", "FULL_INTEGRATION": "true",
                       **{name + "_RESULT": result for name in jobs}, **overrides}
                completed = subprocess.run(["bash", "-c", command], env=env, capture_output=True)
                self.assertEqual(completed.returncode == 0, passed)


    def test_ready_main_and_draft_gate_outcomes(self):
        root = Path(__file__).resolve().parents[3] / ".github/workflows"
        for name, job, relevant, results in (
            ("test.yml", "backend-merge-gate", {"RELEVANT": "true"},
             {key + "_RESULT": "success" for key in (
                 "API", "AUDIT", "GOVERNANCE", "LOCKFILE", "CONCURRENCY", "WIZARD", "TRUST", "MCP")}),
            ("frontend-tests.yml", "frontend-merge-gate",
             {"RELEVANT": "true", "TUTOR": "true", "DEMO": "true", "LICENSE": "true"},
             {key + "_RESULT": "success" for key in ("AUDIT", "TUTOR", "DEMO", "LICENSE")}),
        ):
            block = (root / name).read_text().split(f"  {job}:", 1)[1]
            command = "\n".join(line[10:] for line in block.split("        run: |\n", 1)[1].split("      - name:", 1)[0].splitlines()
                                if line.strip())
            env = {**os.environ, **relevant, **results, "CHANGES_RESULT": "success",
                   "BASE_REF": "main", "EVENT_NAME": "pull_request"}
            for full, expected in (("true", True), ("false", False)):
                with self.subTest(workflow=name, full=full):
                    outcome = subprocess.run(["bash", "-c", command],
                                             env={**env, "FULL_INTEGRATION": full}, capture_output=True)
                    self.assertEqual(outcome.returncode == 0, expected)
            if job == "frontend-merge-gate":
                outcome = subprocess.run(["bash", "-c", command],
                                         env={**env, "FULL_INTEGRATION": "true", "DEMO_RESULT": "failure"},
                                         capture_output=True)
                self.assertNotEqual(outcome.returncode, 0)

    def test_integration_workflows_cancel_only_superseded_pr_runs(self):
        root = Path(__file__).resolve().parents[3] / ".github/workflows"
        for name, scope in (("test.yml", "backend"), ("frontend-tests.yml", "frontend"),
                            ("production-regression.yml", "deployment")):
            with self.subTest(workflow=name):
                text = (root / name).read_text()
                # Stable, workflow-specific PR groups; independent groups for
                # pushes and manual dispatches, including rerun attempts.
                block = text.split("\nconcurrency:\n", 1)[1].split("\n\n", 1)[0]
                self.assertIn("group: bede-" + scope + "-${{ github.event_name == 'pull_request' "
                              "&& format('pr-{0}', github.event.pull_request.number) "
                              "|| format('run-{0}-{1}', github.run_id, github.run_attempt) }}", block)
                self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", block)
