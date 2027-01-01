"""The backend QA step must give the full suite room to finish.

scripts/qa/runner.py kills a test command after --timeout seconds (default
900) and reports it as a failure. The full backend suite reached about 14
minutes on a hosted runner, so a slower runner killed a suite that was
passing (#851, Backend regression tests run 43791656138, "timed out after 900
seconds"). It took 27 minutes on 2026-12-24, so the step passes 2700. A limit at or below the suite's own run time
turns runner speed into a red check, which is exactly what a timeout must not
do.
"""
import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/test.yml"
MIN_SECONDS = 2700


def _backend_runner_step() -> str:
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    for job in jobs.values():
        for step in job.get("steps", []):
            run = str(step.get("run", ""))
            if "scripts/qa/runner.py" in run and "--scope backend" in run:
                return run
    raise AssertionError("no backend QA runner step in test.yml")


def test_the_backend_suite_gets_at_least_forty_five_minutes():
    run = _backend_runner_step()
    match = re.search(r"--timeout\s+(\d+)", run)
    assert match, "the backend QA step relies on the runner's 900 s default"
    assert int(match.group(1)) >= MIN_SECONDS


def test_the_timeout_stays_within_what_the_runner_accepts():
    run = _backend_runner_step()
    assert int(re.search(r"--timeout\s+(\d+)", run).group(1)) <= 3600


def test_every_test_file_is_in_exactly_one_part():
    import importlib.util

    root = WORKFLOW.parents[2]
    # By path: this folder has a "scripts" package of its own.
    spec = importlib.util.spec_from_file_location("qa_runner", root / "scripts/qa/runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    share = runner.share
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    parts = jobs["api-tests"]["strategy"]["matrix"]["part"]
    assert f"--part ${{{{ matrix.part }}}}/{len(parts)}" in _backend_runner_step()
    assert parts == list(range(1, len(parts) + 1))
    api = root / "homeschool-api"
    dealt = [x for part in parts
             for x in share(["python", "-m", "pytest", "tests/", "-q"], api, part, len(parts))[3:] if x != "-q"]
    assert sorted(dealt) == sorted(str(f.relative_to(api)) for f in (api / "tests").rglob("test_*.py"))
    # A short list of affected files is split the same way, and none is lost.
    few = ["tests/test_snapshot.py", "tests/test_open_sessions.py"]
    split = [share(["python", "-m", "pytest", *few, "-q"], api, part, len(parts)) for part in parts]
    assert sorted(x for argv in split for x in argv[3:] if x != "-q") == sorted(few) and [] in split


def test_no_part_is_left_with_most_of_the_slow_files():
    import importlib.util
    import json

    root = WORKFLOW.parents[2]
    spec = importlib.util.spec_from_file_location("qa_runner", root / "scripts/qa/runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    api = root / "homeschool-api"
    slow = json.loads(runner.SLOW_TESTS.read_text())["files"]
    assert [name for name in slow if not (api / name).is_file()] == [], "a slow file that is gone: take it out"
    parts = yaml.safe_load(WORKFLOW.read_text())["jobs"]["api-tests"]["strategy"]["matrix"]["part"]
    load = [sum(slow.get(name, 0) for name in runner.share(["python", "-m", "pytest", "tests/"], api, part, len(parts))[3:])
            for part in parts]
    assert max(load) < 1.3 * sum(load) / len(load), load
