"""The core family journey's own rules (scripts/qualification/core_journey):
it waits for things it can see, never a guessed time; the first attempt is the
result; and a stand-in model is never reported as the release model. Read from
the source because breaking one of these makes runs pass, not fail."""
import importlib.util
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "scripts" / "qualification" / "core_journey"
DRIVER = (HERE / "core_journey.cjs").read_text()


def _run():
    spec = importlib.util.spec_from_file_location("core_journey_run", HERE / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_never_waits_a_guessed_time_or_tries_again():
    assert not re.search(r"waitForTimeout|networkidle|\bretry|attempt\s*<", DRIVER)
    # The one timer is a limit on waiting for the restart, which fails the run.
    assert len(re.findall(r"setTimeout\(", DRIVER)) == 1 and "did not come back after its restart" in DRIVER


def test_every_declared_check_is_made_exactly_once():
    declared = re.findall(r"'([^']+)'", DRIVER.split("const EXPECTED = [", 1)[1].split("];", 1)[0])
    made = re.findall(r"await check\('([^']+)'", DRIVER)
    assert declared == made and len(set(made)) == len(made) == 13


def test_the_product_and_the_harness_are_recorded_apart(tmp_path):
    run = _run()
    assert {f.name for f in run.HARNESS} >= {"run.py", "core_journey.cjs", "model_stub.py"}
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q")
    (tmp_path / "app.py").write_text("1")
    git("add", "."), git("commit", "-qm", "x")
    (tmp_path / "app.py").write_text("2")
    (tmp_path / "scripts" / "qualification").mkdir(parents=True)
    (tmp_path / "scripts" / "qualification" / "run.py").write_text("harness only")
    found = run.product_revision(tmp_path)
    assert re.fullmatch(r"[0-9a-f]{40}", found["commit"]) and found["uncommitted"] == ["app.py"]


def test_a_stand_in_result_says_so():
    source = (HERE / "run.py").read_text()
    assert '"model": {"stand_in": not a.model_url,' in source and "(stand-in model)" in source
