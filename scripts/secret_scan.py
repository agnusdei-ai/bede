#!/usr/bin/env python3
"""Refuse a commit that carries a real key.

The repository is public, so a key pushed here is public the moment it lands,
and deleting it in a later commit does not take it back. This reads the lines
each commit ADDS, commit by commit, so a key added and removed inside one pull
request is still found.

    python3 scripts/secret_scan.py --range BASE..HEAD   # a pull request
    python3 scripts/secret_scan.py --all                # every commit

It looks only for keys with a recognizable shape, from services Bede uses, so a
match is nearly always real. It is not a guarantee: a password or a key with no
fixed prefix is not recognized. GitHub's own secret scanning and push
protection (Settings > Code security) should be on as well, since they stop the
push itself.

The report never prints any part of a key: CI logs here are public. It gives
the kind, commit, file and line, and a fingerprint (the start of the SHA-256),
which is what .github/secret-scan-allowlist.json uses to record a value that is
known to be harmless, with the reason.

Exit 0: nothing found. 1: a key was found. 2: the scan could not run, which is
never reported as clean. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Iterator, NamedTuple

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = ROOT / ".github" / "secret-scan-allowlist.json"

_END = r"(?![A-Za-z0-9_-])"
KINDS = {
    "Anthropic API key": r"sk-ant-[a-z0-9]{2,12}-[A-Za-z0-9_-]{40,}",
    "OpenAI API key": r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}" + "|" + r"\bsk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}",
    "Stripe live key": r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}",
    "Stripe test key": r"\b(?:sk|rk)_test_[A-Za-z0-9]{40,}",
    "Stripe webhook secret": r"\bwhsec_[A-Za-z0-9+/]{32,}",
    "Resend API key": r"\bre_[A-Za-z0-9]{8}_[A-Za-z0-9]{24}" + _END,
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{36,}" + "|" + r"\bgithub_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}",
    "npm token": r"\bnpm_[A-Za-z0-9]{36}" + _END,
    "PyPI token": r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}",
    "AWS access key": r"\b(?:AKIA|ASIA)[A-Z2-7]{16}" + _END,
    "Google API key": r"\bAIza[A-Za-z0-9_-]{35}" + _END,
    "Slack token": r"\bxox[abprs]-[0-9]{10,}-[A-Za-z0-9-]{20,}",
    "Render API key": r"\brnd_[A-Za-z0-9]{28,}",
    # A header alone is how tests and docs talk about a key; a line of key
    # material under it is the key.
    "Private key": r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----(?:\\n|\s)*[A-Za-z0-9+/=]{40,}",
}
PATTERNS = {kind: re.compile(pattern) for kind, pattern in KINDS.items()}


class Finding(NamedTuple):
    kind: str
    commit: str
    path: str
    line: int
    fingerprint: str


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def looks_made_up(value: str) -> bool:
    """A stand-in such as sk-ant-api03-xxxxxxxx: very few different
    characters in its random part, or the same short run over and over."""
    body = re.sub(r"^(?:sk-ant-[a-z0-9]+-|sk-[a-z]+-|[A-Za-z]+_(?:live_|test_)?|-----BEGIN[^-]*-----)", "", value)
    return len(set(body)) < 10


def scan_block(text: str) -> Iterator[tuple[str, str, int]]:
    """(kind, value, offset) for each key in a run of added lines."""
    for kind, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            if not looks_made_up(match.group(0)):
                yield kind, match.group(0), match.start()


def scan_patch(lines: Iterable[str]) -> Iterator[Finding]:
    """Read `git log -p -U0` output. Consecutive added lines are joined, so a
    private key that spans lines is seen whole."""
    commit = path = ""
    number = start = 0
    block: list[str] = []

    def flush() -> Iterator[Finding]:
        if block:
            text = "\n".join(block)
            for kind, value, offset in scan_block(text):
                yield Finding(kind, commit, path, start + text.count("\n", 0, offset), fingerprint(value))
            block.clear()

    in_header = False
    for raw in lines:
        line = raw.rstrip("\n")
        if line.startswith("\x01commit "):
            yield from flush()
            commit, path, in_header = line.split(" ", 1)[1], "", True
        elif line.startswith("diff --git "):
            yield from flush()
            in_header = True
        elif in_header and line.startswith("+++ "):
            path = line[4:].removeprefix("b/").strip('"')
        elif line.startswith("@@ "):
            yield from flush()
            in_header = False
            found = re.match(r"@@ -\S+ \+(\d+)", line)
            number = int(found.group(1)) if found else 0
        elif not in_header and line.startswith("+"):
            if not block:
                start = number
            block.append(line[1:])
            number += 1
        elif not in_header and line.startswith("-"):
            continue
    yield from flush()


def load_allowlist(path: Path = ALLOWLIST) -> dict[str, str]:
    entries = json.loads(path.read_text(encoding="utf-8"))["allowed"]
    for entry in entries:
        if not re.fullmatch(r"[0-9a-f]{16}", entry.get("fingerprint", "")) or not entry.get("reason", "").strip():
            raise ValueError("every allowed entry needs a 16-character fingerprint and a reason")
    return {entry["fingerprint"]: entry["reason"] for entry in entries}


def scan_git(revisions: list[str], cwd: Path = ROOT) -> list[Finding]:
    # --diff-merges=first-parent: a key can be added while resolving a merge.
    command = ["git", "log", "-p", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--text",
               "--diff-merges=first-parent", "--format=%x01commit %H", *revisions]
    process = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8", errors="replace")
    assert process.stdout and process.stderr
    found = list(scan_patch(process.stdout))
    error = process.stderr.read()
    if process.wait() != 0:
        raise RuntimeError(error.strip() or "git log failed")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--range", help="commits to read, as BASE..HEAD")
    which.add_argument("--all", action="store_true", help="every commit reachable from any branch or tag")
    args = parser.parse_args(argv)
    try:
        allowed = load_allowlist()
        shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout.strip()
        if shallow != "false":
            raise RuntimeError("this is a shallow copy, so some commits cannot be read")
        found = scan_git(["--all"] if args.all else [args.range, "--"])
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"::error::The secret scan could not run, so nothing was checked: {exc}")
        return 2
    new = sorted({f for f in found if f.fingerprint not in allowed})
    for f in new:
        print(f"::error file={f.path},line={f.line}::{f.kind} in commit {f.commit[:12]}, {f.path}:{f.line} "
              f"(fingerprint {f.fingerprint})")
    if new:
        print("\nTreat each key as public: replace it at the service that issued it first. Removing it from "
              "the code does not help on its own. If a value is known to be harmless, record its fingerprint "
              "and the reason in .github/secret-scan-allowlist.json.")
        return 1
    print(f"No keys found ({len(found)} known harmless).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
