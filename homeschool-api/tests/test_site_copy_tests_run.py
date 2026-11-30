"""
Every node:test file under scripts/ is run by CI, or is named below with the
reason it is not.

Four of them (offer-copy, privacy-readability, socratic-copy, faq-reader) sat
in scripts/ passing, with nothing anywhere running them, so a regression in the
site copy they check would have merged green. They now run in
.github/workflows/faq-reader.yml, which has no path filter. A test file nobody
runs is decoration; this fails the moment a new one is added without a runner.

Comments are stripped before searching, because a workflow comment that names
a file (as faq-reader.yml's does, to say why demo-launch is NOT run) is not a
step that runs it.
"""
from __future__ import annotations

import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[2]

# Files deliberately not run yet, each with its reason. An entry must still be
# unrun (see the last test), so an exemption cannot outlive its reason.
_NOT_RUN = {
    "scripts/demo-launch.test.mjs": (
        "tests 12 and 13 expect mailto onboarding links that the home and "
        "homeschool pages replaced with /inquire/ links; whether the test or "
        "the pages change is the owner's decision"
    ),
    "scripts/faq-browser/release-config.test.mjs": (
        "imports @playwright/test; wiring it in after faq-reader.yml's npm ci "
        "has not been verified"
    ),
}


def _runner_text() -> str:
    sources = list((_ROOT / ".github" / "workflows").glob("*.yml"))
    sources += [_ROOT / p for p in ("demo/package.json", "homeschool-tutor/package.json",
                                    "license-server/package.json", "scripts/faq-browser/package.json")]
    lines = []
    for path in sources:
        if path.exists():
            lines += [l for l in path.read_text().splitlines() if not l.lstrip().startswith("#")]
    return "\n".join(lines)


def _test_files() -> list[str]:
    return sorted(str(p.relative_to(_ROOT)) for p in (_ROOT / "scripts").rglob("*.test.mjs")
                  if "node_modules" not in p.parts)


@pytest.mark.parametrize("rel", _test_files())
def test_every_script_test_is_run_or_named(rel):
    if rel in _NOT_RUN:
        return
    name = pathlib.PurePosixPath(rel).name
    assert name in _runner_text(), f"{rel} is not run by any workflow or package.json script"


@pytest.mark.parametrize("rel", sorted(_NOT_RUN))
def test_an_exemption_does_not_outlive_its_reason(rel):
    assert (_ROOT / rel).exists(), f"{rel} is gone; drop its exemption"
    assert pathlib.PurePosixPath(rel).name not in _runner_text(), f"{rel} now runs; drop its exemption"


def test_the_site_copy_checks_run_on_every_pull_request():
    wf = (_ROOT / ".github" / "workflows" / "faq-reader.yml").read_text()
    step = next(l for l in wf.splitlines() if l.strip().startswith("run: node --test scripts/offer-copy"))
    for name in ("offer-copy", "privacy-readability", "socratic-copy", "faq-reader"):
        assert f"scripts/{name}.test.mjs" in step
    assert "paths:" not in wf, "faq-reader.yml gained a path filter; the site copy checks would stop running on every PR"


def test_adding_a_script_test_runs_this_suite():
    wf = (_ROOT / ".github" / "workflows" / "test.yml").read_text()
    line = next(l for l in wf.splitlines() if "grep -qE" in l)
    assert r"scripts/.*\.test\.mjs" in line.split("'")[1].strip("^()").split("|")
