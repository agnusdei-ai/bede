#!/usr/bin/env python3
"""Every outside image a family runs is fixed to one exact build.

A tag such as postgres:16-alpine can be moved to a different image at any time,
by its maintainer or by whoever takes over their account. A digest cannot. Each
outside image in docker-compose.yml and the shipped Dockerfiles is written
name:tag@sha256:<digest>; the tag says what it is, and the digest is what runs.

A fixed image also stops picking up the maintainer's security fixes by itself,
so `.github/workflows/base-images.yml` runs --update weekly and opens one pull
request with the new digests. That way a fix still arrives, after CI has run
against it.

    python3 scripts/base_images.py --check            # CI: refuse an unpinned image
    python3 scripts/base_images.py --update           # look up each tag and rewrite
    python3 scripts/base_images.py --ref caddy:2-alpine   # the pinned name

--update needs Docker and the registry. Standard library only.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = "docker-compose.yml"
# Never on a family's computer: the installer's own test harness.
NOT_SHIPPED = {"packaging/simulation/Dockerfile"}

_NAME = r"[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+"
_FROM = re.compile(r"^(FROM\s+(?:--platform=\S+\s+)?)(\S+)(.*)$", re.M)
_IMAGE = re.compile(r"^(\s*image:\s*)(\S+)(.*)$", re.M)
_PINNED = re.compile(rf"^({_NAME})@(sha256:[0-9a-f]{{64}})$")


class Use(NamedTuple):
    path: str
    line: int
    reference: str


def files(root: Path = ROOT) -> list[str]:
    tracked = subprocess.run(["git", "ls-files", "*Dockerfile", "*Dockerfile.*"], cwd=root,
                             capture_output=True, text=True, check=True).stdout.splitlines()
    return [COMPOSE, *sorted(p for p in tracked if p not in NOT_SHIPPED and not p.endswith(".dockerignore"))]


def _pattern(path: str) -> re.Pattern:
    return _IMAGE if path == COMPOSE else _FROM


def _stages(text: str) -> set[str]:
    return {m.group(1) for m in re.finditer(r"^FROM\s+.*\s+AS\s+(\S+)\s*$", text, re.M | re.I)}


def uses(path: str, text: str) -> list[Use]:
    """Outside images only: not an earlier stage of the same Dockerfile."""
    stages = _stages(text)
    return [Use(path, text.count("\n", 0, m.start(2)) + 1, m.group(2))
            for m in _pattern(path).finditer(text) if m.group(2) not in stages]


def all_uses(root: Path = ROOT) -> list[Use]:
    return [u for path in files(root) for u in uses(path, (root / path).read_text(encoding="utf-8"))]


def problems(found: list[Use]) -> list[tuple[Use, str]]:
    bad = [(u, "is not fixed to a digest") for u in found if not _PINNED.match(u.reference)]
    chosen: dict[str, str] = {}
    for use in found:
        match = _PINNED.match(use.reference)
        if match and chosen.setdefault(match.group(1), match.group(2)) != match.group(2):
            bad.append((use, "has a different digest here than in another file"))
    return bad


def tag_of(reference: str) -> str:
    return reference.split("@", 1)[0]


def look_up(tag: str) -> str:
    """The digest of the whole multi-platform image, so one pin serves both
    Apple silicon and Intel."""
    out = subprocess.run(["docker", "buildx", "imagetools", "inspect", tag, "--format", "{{.Manifest.Digest}}"],
                         capture_output=True, text=True, timeout=120)
    digest = out.stdout.strip()
    if out.returncode or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise RuntimeError(f"could not look up {tag}: {(out.stderr or digest).strip()[:300]}")
    return digest


def rewrite(path: str, text: str, digests: dict[str, str]) -> str:
    stages = _stages(text)

    def one(match: re.Match) -> str:
        reference = match.group(2)
        if reference in stages:
            return match.group(0)
        return f"{match.group(1)}{tag_of(reference)}@{digests[tag_of(reference)]}{match.group(3)}"

    return _pattern(path).sub(one, text)


def update(root: Path = ROOT, look=look_up) -> list[str]:
    """Every tag is looked up before any file is written, so a registry that
    stops answering halfway changes nothing."""
    digests = {tag: look(tag) for tag in sorted({tag_of(u.reference) for u in all_uses(root)})}
    changed = []
    for path in files(root):
        before = (root / path).read_text(encoding="utf-8")
        after = rewrite(path, before, digests)
        if after != before:
            (root / path).write_text(after, encoding="utf-8")
            changed.append(path)
    return changed


def pinned(tag: str, root: Path = ROOT) -> str:
    found = {u.reference for u in all_uses(root) if tag_of(u.reference) == tag and _PINNED.match(u.reference)}
    if len(found) != 1:
        raise RuntimeError(f"{tag} is not fixed to exactly one digest")
    return found.pop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--check", action="store_true")
    which.add_argument("--update", action="store_true")
    which.add_argument("--ref", metavar="NAME:TAG")
    args = parser.parse_args(argv)
    try:
        if args.ref:
            print(pinned(args.ref))
            return 0
        if args.update:
            changed = update()
            print("\n".join(f"updated {p}" for p in changed) or "Every image is already current.")
            return 0
    except (RuntimeError, subprocess.SubprocessError, OSError) as exc:
        print(f"::error::{exc}")
        return 2
    bad = problems(all_uses())
    for use, why in bad:
        try:
            fix = f" Current digest: {tag_of(use.reference)}@{look_up(tag_of(use.reference))}"
        except (RuntimeError, subprocess.SubprocessError, OSError):
            fix = ""
        print(f"::error file={use.path},line={use.line}::{use.reference} {why}. "
              f"Run python3 scripts/base_images.py --update.{fix}")
    if not bad:
        print("Every outside image is fixed to a digest.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
