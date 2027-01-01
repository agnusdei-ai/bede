"""scripts/base_images.py on small sample repositories, and on this one."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("base_images", ROOT / "scripts" / "base_images.py")
images = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(images)

A, B = "sha256:" + "a" * 64, "sha256:" + "b" * 64


class BaseImages(unittest.TestCase):
    def sample(self, compose, **dockerfiles):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "docker-compose.yml").write_text(compose)
        for name, text in dockerfiles.items():
            (root / name).mkdir()
            (root / name / "Dockerfile").write_text(text)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        return root

    def test_a_plain_tag_is_refused_with_its_place(self):
        root = self.sample("services:\n  db:\n    image: postgres:16-alpine\n", ui=f"FROM node:24-alpine@{A} AS builder\nFROM nginx:alpine\n")
        bad = {(u.path, u.line, u.reference) for u, _ in images.problems(images.all_uses(root))}
        self.assertEqual(bad, {("docker-compose.yml", 3, "postgres:16-alpine"), ("ui/Dockerfile", 2, "nginx:alpine")})

    def test_an_earlier_stage_is_not_an_outside_image(self):
        root = self.sample(f"x:\n  image: caddy:2-alpine@{A}\n", ui=f"FROM node:24-alpine@{A} AS base\nFROM base\n")
        self.assertEqual(images.problems(images.all_uses(root)), [])

    def test_two_digests_for_one_tag_are_refused(self):
        root = self.sample(f"db:\n  image: postgres:16-alpine@{A}\nbackup:\n  image: postgres:16-alpine@{B}\n")
        self.assertEqual(len(images.problems(images.all_uses(root))), 1)

    def test_update_changes_only_the_digest(self):
        root = self.sample(f"  image: postgres:16-alpine@{A}  # note\n", ui="FROM --platform=linux/arm64 node:24-alpine AS builder\nFROM nginx:alpine\nRUN true\n")
        changed = images.update(root, look=lambda tag: B)
        self.assertEqual(changed, ["docker-compose.yml", "ui/Dockerfile"])
        self.assertEqual((root / "docker-compose.yml").read_text(), f"  image: postgres:16-alpine@{B}  # note\n")
        self.assertEqual((root / "ui/Dockerfile").read_text(),
                         f"FROM --platform=linux/arm64 node:24-alpine@{B} AS builder\nFROM nginx:alpine@{B}\nRUN true\n")
        self.assertEqual(images.pinned("postgres:16-alpine", root), f"postgres:16-alpine@{B}")
        self.assertEqual(images.update(root, look=lambda tag: B), [])

    def test_a_registry_that_stops_answering_changes_nothing(self):
        root = self.sample("  image: caddy:2-alpine\n", ui="FROM nginx:alpine\n")

        def look(tag):
            if tag.startswith("nginx"):
                raise RuntimeError("no answer")
            return A

        with self.assertRaises(RuntimeError):
            images.update(root, look=look)
        self.assertEqual((root / "docker-compose.yml").read_text(), "  image: caddy:2-alpine\n")

    def test_this_repository_is_pinned(self):
        found = images.all_uses()
        self.assertGreaterEqual({images.tag_of(u.reference) for u in found},
                                {"postgres:16-alpine", "caddy:2-alpine", "nginx:alpine", "python:3.12-slim"})
        self.assertEqual(images.problems(found), [])

    def test_the_release_build_uses_the_pinned_images(self):
        build = (ROOT / ".github/workflows/build-bede-operator.yml").read_text()
        self.assertIn('pinned="$(python3 scripts/base_images.py --ref "$image")"', build)
        self.assertNotIn('docker pull "$image"', build)


if __name__ == "__main__":
    unittest.main()
