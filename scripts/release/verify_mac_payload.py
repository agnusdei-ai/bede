#!/usr/bin/env python3
"""Refuse a Mac app that holds anything its own source did not put there.

  verify_mac_payload.py --app "Bede Installer.app" --rebuilt dist/bede-operator \
      --source CHECKOUT --sha SHA --arch arm64

The release workflow rebuilds the installation files from the exact commit and
this compares them, byte for byte, with the ones inside the app. It does not
prove the compiled BedeInstaller program, because Swift does not build the
same bytes twice: that one is covered by the build run it came from and by
Apple's own scan. Standard library only.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Written by the build run itself, so there is no source copy to compare.
GENERATED = {"IMAGE_DIGESTS", "RELEASE_PROVENANCE.json", "IMAGE_SIZES.txt", "PAYLOAD_METRICS.txt"}
REQUIRED = {"IMAGE_DIGESTS", "RELEASE_PROVENANCE.json"}
# build-app.sh leaves these out of the native app.
LEFT_OUT = {"Install-Bede.command", "Verify-Bede.command"}
APP_FILES = {
    "Contents/Info.plist", "Contents/MacOS/BedeInstaller", "Contents/_CodeSignature/CodeResources",
    "Contents/Resources/BedeIcon.png", "Contents/Resources/BedeInstaller.icns",
    "Contents/Resources/BedeUninstall.sh",
}
FROM_SOURCE = {
    "Contents/Resources/BedeIcon.png": "packaging/macos/BedeIcon.png",
    "Contents/Resources/BedeUninstall.sh": "packaging/macos/uninstall.sh",
}
PAYLOAD = "Contents/Resources/bede-operator/"
PROGRAMS = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf", b"\x7fELF", b"MZ")


def files(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_symlink() or not p.is_dir()}


def problems(app: Path, rebuilt: Path, source: Path, sha: str, arch: str) -> list[str]:
    found: list[str] = []
    inside = files(app)
    for name in sorted(inside):
        path = app / name
        if path.is_symlink() or not path.is_file():
            found.append(f"not an ordinary file: {name}")
        elif name != "Contents/MacOS/BedeInstaller" and path.read_bytes()[:4].startswith(PROGRAMS):
            found.append(f"unexpected program: {name}")
    if found:
        return found

    shell = {n for n in inside if not n.startswith(PAYLOAD)}
    found += [f"unexpected file: {n}" for n in sorted(shell - APP_FILES)]
    found += [f"missing file: {n}" for n in sorted(APP_FILES - shell)]
    found += [f"differs from the source: {n}" for n, origin in FROM_SOURCE.items()
              if n in shell and (app / n).read_bytes() != (source / origin).read_bytes()]

    got = {n[len(PAYLOAD):] for n in inside if n.startswith(PAYLOAD)}
    want = files(rebuilt) - LEFT_OUT - GENERATED
    found += [f"unexpected file: {PAYLOAD}{n}" for n in sorted(got - want - GENERATED)]
    found += [f"missing file: {PAYLOAD}{n}" for n in sorted((want | REQUIRED) - got)]
    found += [f"differs from the source: {PAYLOAD}{n}" for n in sorted(want & got)
              if (app / PAYLOAD / n).read_bytes() != (rebuilt / n).read_bytes()]

    if "IMAGE_DIGESTS" in got:
        lines = (app / PAYLOAD / "IMAGE_DIGESTS").read_text().splitlines()
        names = [line.split(" ")[0] for line in lines if re.fullmatch(r"\S+ sha256:[0-9a-f]{64}", line)]
        expected = [f"ghcr.io/agnusdei-ai/bede-{c}:sha-{sha}-{arch}" for c in ("api", "ui", "trust", "voice", "wizard")]
        if len(names) != len(lines) or sorted(names) != sorted([*expected, "postgres:16-alpine", "caddy:2-alpine"]):
            found.append("IMAGE_DIGESTS does not list exactly the seven expected images")
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    for name in ("app", "rebuilt", "source"):
        ap.add_argument(f"--{name}", required=True, type=Path)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--arch", required=True, choices=("arm64", "amd64"))
    a = ap.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", a.sha) or not a.app.is_dir() or not a.rebuilt.is_dir():
        print("Bad arguments", file=sys.stderr)
        return 2
    found = problems(a.app, a.rebuilt, a.source, a.sha, a.arch)
    for line in found:
        print(f"::error::{line}")
    if not found:
        print("Every installation file matches the source, and nothing extra is inside.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
