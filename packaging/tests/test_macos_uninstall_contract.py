"""Hermetic Bede Mac removal contract: no Docker daemon or user files touched."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "macos" / "uninstall.sh"

DOCKER = """#!/usr/bin/env bash
set -e
echo "$*" >> "$BEDE_MOCK_LOG"
if [[ "${1:-}" = info ]]; then
    [[ "${BEDE_MOCK_DOCKER_DOWN:-0}" != 1 ]]
elif [[ "${1:-}" = compose ]]; then
    [[ "${BEDE_MOCK_COMPOSE_FAIL:-0}" != 1 ]]
elif [[ "$1 $2" == "image ls" ]]; then
    echo "${BEDE_TAGS:-}"
elif [[ "$1 $2" == "image rm" ]]; then
    if [[ "${BEDE_IMAGE_FAIL:-}" == 1 ]]; then exit 1; fi
elif [[ "$1" == ps && "$*" == *working_dir* ]]; then
    if [[ -n "${BEDE_COMPOSE_ROOT+x}" ]]; then echo "root=$BEDE_COMPOSE_ROOT"; fi
elif [[ "$1" == ps && "$*" == *ancestor=* ]]; then
    echo "${BEDE_SHARED:-}"
elif [[ "${1:-}" = ps || "${1:-}" = volume ]]; then
    if [[ "${BEDE_MOCK_RESIDUAL:-0}" = 1 ]]; then echo "still-running"; fi
fi
"""

class RemovalContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root.resolve() / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        docker = self.bin / "docker"
        docker.write_text(DOCKER)
        docker.chmod(0o755)
        self.log = self.root / "docker.log"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
            "BEDE_MOCK_LOG": str(self.log),
        }
        self.outside = self.root / "never-delete.txt"
        self.outside.write_text("preserve")

    def install(self, context="campus", campus="campus_test"):
        if context == "campus":
            base = self.home / "Library/Application Support/Bede/Campus" / campus
        else:
            base = self.home / "Library/Application Support/Bede/Homeschool/local"
        operator = base / "bede-operator"
        operator.mkdir(parents=True)
        for file in ("RELEASE", "compose.yaml", ".env"):
            (operator / file).write_text("pilot")
        return base, operator

    def invoke(self, *args, **env):
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            env={**self.env, **{k: str(v) for k, v in env.items()}},
            capture_output=True,
            text=True,
        )

    def assertOutsidePreserved(self):
        self.assertEqual(self.outside.read_text(), "preserve")

    def older(self, context="campus", campus="campus_test"):
        base, op = self.install(context, campus)
        sha = "a" * 40
        prefix = "ghcr.io/agnusdei-ai/bede"
        (op / "RELEASE").write_text(sha)
        (op / "ARCH").write_text("arm64")
        (op / "RELEASE_PROVENANCE.json").write_text("{}")
        (op / "WIZARD_IMAGE").write_text(f"{prefix}-wizard:sha-{sha}-arm64")
        (base / "family.backup").write_text("fictional")
        return op, f"--previous={sha}", f"{prefix}-api:sha-{sha}-arm64"

    def test_previous_removal_preserves_records_and_only_targets_old_images(self):
        for context, campus in [("homeschool", ""), ("campus", "campus_test")]:
            with self.subTest(context=context):
                op, flag, tag = self.older(context, campus)
                tags = "\n".join([tag, tag.replace("a"*40, "b"*40), "postgres:16-alpine", "bede-fake:tag"])
                result = self.invoke(context, campus, flag, BEDE_TAGS=tags, BEDE_COMPOSE_ROOT=op)
                self.assertEqual(result.returncode, 0, result.stderr)
                log = self.log.read_text()
                self.assertEqual([s for s in log.splitlines() if s.startswith("image rm")], ["image rm " + tag])
                for forbidden in ["--volumes", "prune", "volume rm", "image rm -f"]:
                    self.assertNotIn(forbidden, log)
                self.assertEqual((op / ".env").read_text(), "pilot")
                self.assertEqual((op.parent / "family.backup").read_text(), "fictional")
                self.log.unlink()

    def test_previous_refuses_changed_release_or_wrong_project_before_stopping(self):
        op, flag, tag = self.older()
        self.assertNotEqual(self.invoke("campus", "campus_test", "--previous=" + "b"*40).returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertNotEqual(self.invoke("campus", "campus_test", flag, BEDE_COMPOSE_ROOT="/other").returncode, 0)
        self.assertNotEqual(self.invoke("campus", "campus_test", flag, BEDE_COMPOSE_ROOT="").returncode, 0)
        self.assertNotIn("down ", self.log.read_text())
        (op / "WIZARD_IMAGE").write_text("unrelated")
        self.assertNotEqual(self.invoke("campus", "campus_test", flag).returncode, 0)
        self.assertNotIn("down ", self.log.read_text())

    def test_previous_leaves_shared_images_and_reports_failed_cleanup(self):
        op, flag, tag = self.older()
        self.assertEqual(self.invoke("campus", "campus_test", flag, BEDE_TAGS=tag, BEDE_SHARED="in-use").returncode, 0)
        self.assertNotIn("image rm", self.log.read_text())
        self.assertNotEqual(self.invoke("campus", "campus_test", flag, BEDE_TAGS=tag, BEDE_IMAGE_FAIL=1).returncode, 0)
        self.assertTrue((op / "RELEASE").exists())
        self.assertTrue((op / ".env").exists())

    def test_campus_removal_scoped(self):
        base, _ = self.install()
        other, _ = self.install(campus="another_campus")
        r = self.invoke("campus", "campus_test")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(base.exists())
        self.assertTrue(other.exists())
        self.assertOutsidePreserved()
        self.assertIn("--volumes", self.log.read_text())
        self.assertIn("bede_campus_campus_test", self.log.read_text())

    def test_family_removal_keeps_reinstall_material(self):
        base, operator = self.install("homeschool")
        kit = base / "backup-kit"
        kit.write_text("fictional")
        for _ in range(2):
            r = self.invoke("homeschool", "")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(kit.read_text(), "fictional")
            self.assertEqual((operator / ".env").read_text(), "pilot")
            self.assertTrue((operator / "RELEASE").exists())
        calls = self.log.read_text()
        self.assertIn("bede_homeschool_local", calls)
        self.assertIn("down --remove-orphans", calls)
        self.assertNotIn("--volumes", calls)
        self.assertNotIn("image rm", calls)
        self.assertOutsidePreserved()

    def test_family_removal_does_not_accept_erase_flags(self):
        base, _ = self.install("homeschool")
        self.assertNotEqual(self.invoke("homeschool", "", "--erase-data").returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertTrue(base.exists())

    def test_reject_invalid_context_and_ids(self):
        for args in [("campus", "../escape"), ("campus", "UPPER"), ("campus", "x"), ("school", "campus_test"), ("homeschool", "campus_test")]:
            with self.subTest(args=args):
                self.assertNotEqual(self.invoke(*args).returncode, 0)
        self.assertOutsidePreserved()

    def test_missing_metadata_refuses_removal(self):
        base, operator = self.install()
        (operator / "RELEASE").unlink()
        self.assertNotEqual(self.invoke("campus", "campus_test").returncode, 0)
        self.assertTrue(base.exists())
        self.assertOutsidePreserved()

    def test_stopped_docker_refuses_removal(self):
        base, _ = self.install()
        self.assertNotEqual(self.invoke("campus", "campus_test", BEDE_MOCK_DOCKER_DOWN=1).returncode, 0)
        self.assertTrue(base.exists())

    def test_compose_failure_preserves_files(self):
        base, _ = self.install()
        self.assertNotEqual(self.invoke("campus", "campus_test", BEDE_MOCK_COMPOSE_FAIL=1).returncode, 0)
        self.assertTrue(base.exists())

    def test_residual_containers_preserve_files(self):
        base, _ = self.install()
        self.assertNotEqual(self.invoke("campus", "campus_test", BEDE_MOCK_RESIDUAL=1).returncode, 0)
        self.assertTrue(base.exists())

    def test_symlink_content_refuses_final_deletion(self):
        base, operator = self.install()
        (operator / "linked").symlink_to(self.outside)
        self.assertNotEqual(self.invoke("campus", "campus_test").returncode, 0)
        self.assertTrue(base.exists())
        self.assertOutsidePreserved()

    def test_lan_configuration_requires_overlay(self):
        base, operator = self.install()
        (operator / ".env").write_text("BEDE_LAN_ENABLED=true\n")
        self.assertNotEqual(self.invoke("campus", "campus_test").returncode, 0)
        self.assertTrue(base.exists())
        (operator / "compose.lan.yaml").write_text("services: {}\n")
        self.assertEqual(self.invoke("campus", "campus_test").returncode, 0)
        self.assertFalse(base.exists())


if __name__ == "__main__":
    unittest.main()
