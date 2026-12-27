"""The throwaway regression stack cannot contend for the host's 80/443."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class StackPortsTests(unittest.TestCase):
    def test_stack_uses_docker_allocated_loopback_ports(self):
        text = (ROOT / ".github/workflows/production-regression.yml").read_text()
        isolate = text.split("      - name: Isolate CI stack ports", 1)[1]
        isolate = isolate.split("        run: |\n", 1)[1].split("      - name:", 1)[0]
        boot = text.split("      - name: Start the full stack (as the wizard configured it)", 1)[1]
        boot = boot.split("        run: |\n", 1)[1].split("      # Real,", 1)[0]
        shell = lambda block: "\n".join(line[10:] for line in block.splitlines() if line.strip())
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            env = {**os.environ, "GITHUB_ENV": str(work / "env"), "GITHUB_RUN_ID": "123",
                   "GITHUB_RUN_ATTEMPT": "2", "PATH": f"{work}:{os.environ['PATH']}"}
            subprocess.run(["bash", "-c", shell(isolate)], cwd=work, env=env, check=True)
            override = (work / "ci-compose.override.yml").read_text()
            self.assertIn("ports: !override", override)
            self.assertEqual(override.count("host_ip: 127.0.0.1"), 2)
            self.assertNotIn("published:", override)
            docker = work / "docker"
            docker.write_text("#!/bin/bash\ncase \"$*\" in\n"
                              "  'compose up -d --build') exit 0;;\n"
                              "  'compose port caddy 80') echo 127.0.0.1:49152;;\n"
                              "  'compose port caddy 443') echo 127.0.0.1:49153;;\n"
                              "  *) exit 1;;\nesac\n")
            docker.chmod(0o755)
            subprocess.run(["bash", "-c", shell(boot)], cwd=work, env=env, check=True)
            evidence = (work / "env").read_text()
            self.assertIn("COMPOSE_PROJECT_NAME=bede-ci-123-2\n", evidence)
            self.assertIn("CI_HTTP_ORIGIN=http://localhost:49152\n", evidence)
            self.assertIn("CI_HTTPS_ORIGIN=https://localhost:49153\n", evidence)
            self.assertNotIn("https://localhost/api/health", text)
