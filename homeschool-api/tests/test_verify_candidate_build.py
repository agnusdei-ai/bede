"""scripts/mac/verify-candidate-build.sh, artifact step.

Runs the real script against a stand-in `gh` that serves one workflow run and
one zip, so each identity check is shown to refuse the thing it guards: a run
of another commit, a failed run, a zip whose bytes differ from GitHub's
recorded digest, a DMG that does not match its .sha256, and provenance naming
another commit. The installed step needs Docker and hdiutil and runs on the
owner's Mac only.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]  # homeschool-api/tests -> repo root
SCRIPT = ROOT / "scripts" / "mac" / "verify-candidate-build.sh"
HEAD = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                      text=True).stdout.strip()
OTHER = "0" * 40

pytestmark = pytest.mark.skipif(not (shutil.which("shasum") and shutil.which("unzip")),
                                reason="needs shasum and unzip")


def _setup(tmp_path, *, run_sha=HEAD, conclusion="success", prov_sha=HEAD,
           bad_dmg=False, tamper_zip=False):
    name = f"bede-mac-engineering-unnotarized-arm64-{HEAD}"
    dmg = b"sample dmg bytes"
    zpath = tmp_path / "served.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("Bede-Engineering-Mac-arm64.dmg", dmg)
        digest = hashlib.sha256(b"other" if bad_dmg else dmg).hexdigest()
        z.writestr("Bede-Engineering-Mac-arm64.dmg.sha256", f"{digest}  Bede-Engineering-Mac-arm64.dmg\n")
        z.writestr("RELEASE_PROVENANCE.json", json.dumps({"source_sha": prov_sha}))
    recorded = "sha256:" + hashlib.sha256(zpath.read_bytes()).hexdigest()
    if tamper_zip:
        zpath.write_bytes(zpath.read_bytes() + b"\0")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    gh = bin_ / "gh"
    gh.write_text(f"""#!/bin/sh
case "$2" in
  */actions/runs/123) echo "{run_sha} workflow_dispatch completed {conclusion} Bede build" ;;
  */actions/runs/123/artifacts*) echo "77 {recorded} false" ;;
  */actions/artifacts/77/zip) cat '{zpath}' ;;
  *) echo "unexpected $*" >&2; exit 9 ;;
esac
""")
    gh.chmod(0o755)
    return bin_, name


def _run(tmp_path, bin_):
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", HOME=str(tmp_path))
    return subprocess.run(["bash", str(SCRIPT), "artifact", "--candidate", HEAD, "--run", "123",
                           "--dir", str(tmp_path / "out")], env=env, capture_output=True, text=True,
                          timeout=60)


def test_the_candidates_own_build_passes(tmp_path):
    bin_, _ = _setup(tmp_path)
    r = _run(tmp_path, bin_)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "All identity checks passed" in r.stdout
    record = (tmp_path / "out" / "identity-artifact.txt").read_text()
    for check in ("checkout", "run-commit", "run-result", "zip-sha256", "dmg-sha256", "provenance"):
        assert f"{check}\tPASS" in record


@pytest.mark.parametrize("kwargs, failing", [
    ({"run_sha": OTHER}, "run-commit"),
    ({"conclusion": "failure"}, "run-result"),
    ({"tamper_zip": True}, "zip-sha256"),
    ({"bad_dmg": True}, "dmg-sha256"),
    ({"prov_sha": OTHER}, "provenance"),
])
def test_each_mismatch_is_refused(tmp_path, kwargs, failing):
    bin_, _ = _setup(tmp_path, **kwargs)
    r = _run(tmp_path, bin_)
    assert r.returncode == 1, r.stdout
    assert "Do not test this build" in r.stdout
    assert f"{failing}\tFAIL" in (tmp_path / "out" / "identity-artifact.txt").read_text()


def test_a_short_commit_is_refused():
    r = subprocess.run(["bash", str(SCRIPT), "artifact", "--candidate", HEAD[:12], "--run", "1"],
                       capture_output=True, text=True)
    assert r.returncode == 2


def test_a_failed_download_is_recorded_as_not_run_and_never_passes(tmp_path):
    bin_, _ = _setup(tmp_path)
    gh = bin_ / "gh"
    gh.write_text(gh.read_text().replace("*/actions/artifacts/77/zip) cat", "*/actions/artifacts/77/zip) echo blocked >&2; exit 1; cat"))
    r = _run(tmp_path, bin_)
    assert r.returncode == 1
    record = (tmp_path / "out" / "identity-artifact.txt").read_text()
    assert "zip-download\tNOT RUN" in record and "zip-sha256" not in record
