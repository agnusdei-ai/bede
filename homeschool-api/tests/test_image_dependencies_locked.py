"""Every image a family runs installs the packages CI tested.

The API image used to install from requirements.in, which gives minimum
versions, while CI tested and audited requirements.lock.txt. A family who built
Bede a month after a release could run versions nobody had tested, and a package
poisoned after the release would have been picked up by itself.
"""
import re
import shlex
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

# Dockerfiles that never reach a family: a test harness for the installer.
NOT_SHIPPED = {"packaging/simulation/Dockerfile"}


def _dockerfiles() -> list[str]:
    found = [
        str(p.relative_to(REPO)) for p in REPO.rglob("Dockerfile*")
        if "node_modules" not in p.parts and not p.name.endswith(".dockerignore")
    ]
    return sorted(set(found) - NOT_SHIPPED)


def _pip_installs(text: str) -> list[str]:
    joined = re.sub(r"\\\n\s*", " ", text)
    lines = [l for l in joined.splitlines() if l.startswith("RUN ")]
    return [part.strip() for l in lines for part in re.split(r"&&|;", l[4:])
            if re.search(r"\bpip3?\s+install\b", part)]


def problem(command: str) -> str | None:
    """Why this pip install is not fixed to one exact set of packages."""
    words = shlex.split(command)
    args = words[words.index("install") + 1:]
    if any(a in ("-r", "--requirement") or a.startswith("--requirement=") for a in args):
        return None if "--require-hashes" in args else "installs a requirements file without --require-hashes"
    loose = [a for a in args if not a.startswith("-") and "==" not in a]
    return f"installs {loose} with no exact version" if loose else None


def test_the_scan_finds_the_images_it_is_about():
    files = _dockerfiles()
    assert {"homeschool-api/Dockerfile", "voice-service/Dockerfile", "deploy/demo/Dockerfile"} <= set(files)
    assert _pip_installs((REPO / "homeschool-api/Dockerfile").read_text())


@pytest.mark.parametrize("path", _dockerfiles())
def test_every_shipped_image_installs_locked_packages(path):
    bad = {c: why for c in _pip_installs((REPO / path).read_text()) if (why := problem(c))}
    assert not bad, f"{path}: {bad}"


def test_the_api_image_uses_the_lock_ci_tests():
    text = (REPO / "homeschool-api/Dockerfile").read_text()
    assert "COPY requirements.lock.txt ." in text
    assert "pip install --no-cache-dir --require-hashes -r requirements.lock.txt" in text
    # A later COPY of the whole folder is fine; installing from the .in is not.
    assert "-r requirements.in" not in text


@pytest.mark.parametrize("command,ok", [
    ("pip install --no-cache-dir -r requirements.in", False),
    ("pip install -r requirements.lock.txt", False),
    ("pip install httpx", False),
    ("pip install --require-hashes -r requirements.lock.txt", True),
    ("pip install --no-cache-dir segno==1.6.6", True),
])
def test_the_rule_itself(command, ok):
    assert (problem(command) is None) is ok
