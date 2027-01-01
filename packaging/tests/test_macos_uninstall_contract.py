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
elif [[ "${1:-}" = ps || "${1:-}" = volume ]]; then
    if [[ "${BEDE_MOCK_RESIDUAL:-0}" = 1 ]]; then echo "still-running"; fi
fi
"""

class RemovalContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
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
        self.own_engine(operator)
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

    def own_engine(self, operator, remove=0, start=0):
        """A Bede on its own engine: the real marker, stand-in engine calls."""
        (operator / ".bede-engine").touch()
        (operator / "bede-engine.sh").write_text(
            'bede_engine_env() { [[ -f "$1/.bede-engine" ]]; }\n'
            + "".join(f'bede_engine_{n}() {{ echo "engine {n}" >> "$BEDE_MOCK_LOG"; return {rc}; }}\n'
                      for n, rc in (("start", start), ("rest", 0), ("remove", remove))))

    def test_an_older_bede_is_never_removed_from_here(self):
        """Its records are in another engine, which is never asked."""
        for context in (("campus", "campus_test"), ("homeschool",)):
            base, operator = self.install(context[0])
            (operator / ".bede-engine").unlink()
            r = self.invoke(*context)
            self.assertEqual(r.returncode, 2)
            self.assertIn("Nothing was deleted", r.stderr)
            self.assertTrue((operator / ".env").exists())
        self.assertFalse(self.log.exists())

    def test_the_last_school_bede_takes_its_engine_with_it(self):
        for left in (0, 4):  # 4: another Bede still has records in the engine
            base, operator = self.install()
            self.own_engine(operator, remove=left)
            r = self.invoke("campus", "campus_test")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(base.exists())
        log = self.log.read_text()
        self.assertLess(log.index("engine start"), log.index("down --remove-orphans"))
        self.assertLess(log.index("down --remove-orphans"), log.index("engine remove"))

    def test_a_family_removal_stops_the_engine_and_never_removes_it(self):
        _, operator = self.install("homeschool")
        self.own_engine(operator)
        self.assertEqual(self.invoke("homeschool", "").returncode, 0)
        self.assertIn("engine rest", self.log.read_text())
        self.assertNotIn("engine remove", self.log.read_text())

    def test_an_engine_that_will_not_start_deletes_nothing(self):
        base, operator = self.install()
        self.own_engine(operator, start=3)
        r = self.invoke("campus", "campus_test")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Nothing was deleted", r.stderr)
        self.assertTrue(base.exists())
        self.assertNotIn("down", self.log.read_text() if self.log.exists() else "")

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

    def test_settings_of_records_kept_by_a_restore_go_only_when_the_data_goes(self):
        # The kept databases are in the volume: kept without --volumes, gone with it.
        for context, campus, stays in (("homeschool", "", True), ("campus", "campus_test", False)):
            with self.subTest(context=context):
                _, operator = self.install(context)
                held = [operator / name for name in (".env.kept-20260101000000", ".env.replaced-20260101-0000", ".env.before-20260101000000")]
                for one in held:
                    one.write_text("sample")
                self.assertEqual(self.invoke(context, campus).returncode, 0)
                self.assertEqual([one.exists() for one in held], [stays] * 3)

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

    def test_a_running_backup_or_restore_refuses_removal(self):
        script = self.root / "snapshot.sh"
        script.write_text("read -r _\n")
        for context, campus in (("campus", "campus_test"), ("homeschool", "")):
            with self.subTest(context=context):
                base, operator = self.install(context)
                (operator / "snapshot-lock").mkdir()
                running = subprocess.Popen(["bash", str(script)], stdin=subprocess.PIPE)
                (operator / "snapshot-lock/pid").write_text(f"{running.pid}\n")
                try:
                    r = self.invoke(context, campus)
                finally:
                    running.communicate(b"\n")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("backup or restore is running", r.stderr)
                self.assertTrue((operator / ".env").exists())
                self.assertFalse(self.log.exists())

    def test_a_leftover_backup_lock_does_not_block_removal(self):
        base, operator = self.install()
        (operator / "snapshot-lock").mkdir()
        (operator / "snapshot-lock/pid").write_text(f"{os.getpid()}\n")
        self.assertEqual(self.invoke("campus", "campus_test").returncode, 0)
        self.assertFalse(base.exists())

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
