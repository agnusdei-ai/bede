#!/usr/bin/env python3
"""Refuse a Mac app that holds anything its own source did not put there.

  verify_mac_payload.py --app "Bede Installer.app" --rebuilt "rebuilt/Bede Installer.app" --sha SHA --arch arm64

The release workflow builds the whole app again from the exact commit, on the
same kind of runner, and this compares every file, the program included, byte
for byte. The few records the build run wrote itself cannot be rebuilt, so they
must be plain data, and the image list must name exactly the seven images.
Standard library only.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PAYLOAD = "Contents/Resources/bede-operator/"
PROGRAM = "Contents/MacOS/BedeInstaller"
# Written by the build run. The caller copies them into the rebuilt app.
RECORDS = {PAYLOAD + n for n in ("IMAGE_DIGESTS", "RELEASE_PROVENANCE.json", "IMAGE_SIZES.txt", "PAYLOAD_METRICS.txt")}
REQUIRED = {PROGRAM, "Contents/Info.plist", PAYLOAD + "start.sh", PAYLOAD + "RELEASE",
            PAYLOAD + "IMAGE_DIGESTS", PAYLOAD + "RELEASE_PROVENANCE.json"}


def files(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_symlink() or not p.is_dir()}


def is_text(data: bytes) -> bool:
    try:
        return "\0" not in data.decode("utf-8") and not data.startswith(b"#!")
    except UnicodeDecodeError:
        return False


def problems(app: Path, rebuilt: Path, sha: str, arch: str) -> list[str]:
    got, want = files(app), files(rebuilt)
    found = [f"not an ordinary file: {n}" for n in sorted(got) if (app / n).is_symlink() or not (app / n).is_file()]
    if found:
        return found
    found += [f"unexpected file: {n}" for n in sorted(got - want)]
    found += [f"missing file: {n}" for n in sorted((want | REQUIRED) - got)]
    found += [f"differs from the source: {n}" for n in sorted(got & want)
              if (app / n).read_bytes() != (rebuilt / n).read_bytes()]
    found += [f"not plain text: {n}" for n in sorted(got & RECORDS) if not is_text((app / n).read_bytes())]
    if PAYLOAD + "IMAGE_DIGESTS" in got and not found:
        lines = (app / PAYLOAD / "IMAGE_DIGESTS").read_text().splitlines()
        names = [line.split(" ")[0] for line in lines if re.fullmatch(r"\S+ sha256:[0-9a-f]{64}", line)]
        expected = [f"ghcr.io/agnusdei-ai/bede-{c}:sha-{sha}-{arch}" for c in ("api", "ui", "trust", "voice", "wizard")]
        if len(names) != len(lines) or sorted(names) != sorted([*expected, "postgres:16-alpine", "caddy:2-alpine"]):
            found.append("IMAGE_DIGESTS does not list exactly the seven expected images")
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True, type=Path)
    ap.add_argument("--rebuilt", required=True, type=Path)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--arch", required=True, choices=("arm64", "amd64"))
    a = ap.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", a.sha) or not a.app.is_dir() or not a.rebuilt.is_dir():
        print("Bad arguments", file=sys.stderr)
        return 2
    found = problems(a.app, a.rebuilt, a.sha, a.arch)
    for line in found:
        print(f"::error::{line}")
    if not found:
        print("Every file, the program included, matches a fresh build of the source.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
