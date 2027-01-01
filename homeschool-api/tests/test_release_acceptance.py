"""The release acceptance report (docs/release/ACCEPTANCE_TESTING.md).

Its one job is never to show a pass nobody earned, so most cases here are
about what must NOT count: another commit, a skipped job, a pull request's
run, a hand-entered CI result.
"""
import importlib.util
import json
import pathlib

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("acceptance", ROOT / "scripts/acceptance/acceptance.py")
acceptance = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(acceptance)

SHA, OTHER = "a" * 40, "b" * 40
CHECKS = acceptance.load_checks()
BY_ID = {c["id"]: c for c in CHECKS}


class GitHub:
    """Stands in for `gh api`: every CI job succeeds unless told otherwise."""

    def __init__(self, sha=SHA, event="push", status="completed", conclusions=None, path=None):
        self.sha, self.event, self.status = sha, event, status
        self.conclusions, self.path = conclusions or {}, path

    def __call__(self, url):
        if url.startswith("actions/artifacts"):
            name = url.split("name=")[1].split("&")[0]
            check = next(c for c in CHECKS if c["how"] == "ci" and c["evidence"].get("artifact", "").format(sha=self.sha) == name) \
                if self.sha in name else None
            return {"artifacts": [{"name": name, "workflow_run": {"id": self._id(check)}}] if check else []}
        if url.startswith("actions/workflows/"):
            check = next(c for c in CHECKS if c["how"] == "ci" and c["evidence"]["workflow"] == url.split("/")[2])
            return {"workflow_runs": [self._run(check)]}
        run_id = int(url.split("/")[2].split("?")[0])
        check = CHECKS[run_id]
        if url.endswith("jobs?per_page=100"):
            names = {j for c in CHECKS if c["how"] == "ci" and c["evidence"]["workflow"] == check["evidence"]["workflow"]
                     for j in c["evidence"]["jobs"]}
            return {"jobs": [{"name": n + ("x)" if n.count("(") > n.count(")") else ""),
                              "conclusion": self.conclusions.get(n, "success")} for n in names]}
        return self._run(check)

    def _id(self, check):
        return CHECKS.index(check)

    def _run(self, check):
        return {"id": self._id(check), "head_sha": self.sha, "event": self.event, "status": self.status,
                "updated_at": "2026-12-22T00:00:00Z",
                "path": self.path or f".github/workflows/{check['evidence']['workflow']}"}


def _row(check="voice-heard", candidate=SHA, result="PASS", by="Owner", note="clear"):
    return dict(zip(acceptance.FIELDS, (check, candidate, result, "2026-12-22T00:00:00Z", by, note)))


def _all_by_hand():
    return [_row(c["id"]) for c in CHECKS if c["how"] != "ci"]


def _result(rows, check):
    return next(r for r in rows if r["id"] == check)


def test_every_check_is_complete_and_named_once():
    assert len(BY_ID) == len(CHECKS)
    for c in CHECKS:
        assert c["how"] in acceptance.HOW and c["title"] and c["passes_when"], c["id"]
        assert c["applies_to"] and set(c["applies_to"]) <= {"release", "family", "school"}, c["id"]
        assert ("evidence" in c) == (c["how"] == "ci") and ("run" in c) == (c["how"] != "ci"), c["id"]


@pytest.mark.parametrize("check", [c for c in CHECKS if c["how"] == "ci"], ids=lambda c: c["id"])
def test_ci_checks_name_real_workflows_and_jobs(check):
    text = (ROOT / ".github/workflows" / check["evidence"]["workflow"]).read_text()
    jobs = yaml.safe_load(text)["jobs"]
    shown = []
    for key, job in jobs.items():
        name = job.get("name", key + (" (" if "matrix" in job.get("strategy", {}) else ""))
        shown.append(name.split("${{")[0])
    for wanted in check["evidence"]["jobs"]:
        assert any(wanted == s or (s.endswith("(") and wanted.startswith(s)) for s in shown), (wanted, shown)
    if "artifact" in check["evidence"]:
        prefix = check["evidence"]["artifact"].split("{sha}")[0]
        stem = prefix.split("ubuntu")[0].split("arm64")[0]
        assert f"name: {stem}" in text


def test_scripts_a_check_points_at_exist():
    for c in CHECKS:
        for word in c.get("run", "").replace(",", " ").split():
            if "/" in word and word.endswith((".sh", ".py", ".md")):
                assert (ROOT / word).exists(), (c["id"], word)


def test_everything_passing_is_settled_but_left_to_the_owner():
    rows = acceptance.evaluate(SHA, _all_by_hand(), None, GitHub())
    code, text = acceptance.verdict(rows)
    assert code == 0 and "owner decides" in text


def test_a_release_starts_with_nothing_passed():
    rows = acceptance.evaluate(SHA, [], None, GitHub(sha=OTHER))
    assert {r["result"] for r in rows} == {"NOT RUN"}
    assert acceptance.verdict(rows)[0] == 2


def test_another_commits_result_does_not_count():
    rows = acceptance.evaluate(SHA, [_row(candidate=OTHER)], None, GitHub())
    assert _result(rows, "voice-heard")["result"] == "NOT RUN"


# Owner, 2026-12-24: keep valid evidence instead of rerunning everything.

@pytest.mark.parametrize("diff,expected", [([], "PASS"), (["docker-compose.yml"], "NOT RUN"), (None, "NOT RUN")],
                         ids=["unchanged", "changed", "git cannot say"])
def test_an_earlier_pass_carries_only_while_nothing_it_covers_changed(diff, expected):
    asked = []
    rows = acceptance.evaluate(SHA, [_row(candidate=OTHER)], None, GitHub(),
                               lambda old, new, paths: asked.append((old, new, paths)) or diff)
    row = _result(rows, "voice-heard")
    assert row["result"] == expected and OTHER[:8] in row["note"]
    assert asked == [(OTHER, SHA, BY_ID["voice-heard"]["depends_on"])]


def test_an_earlier_failure_or_an_unlisted_check_never_carries():
    same = lambda *_: []
    later_fail = {**_row(candidate="c" * 40, result="FAIL"), "utc": "2026-12-23T00:00:00Z"}
    rows = acceptance.evaluate(SHA, [_row(candidate=OTHER), later_fail, _row("lessons", OTHER)], None, GitHub(), same)
    assert _result(rows, "voice-heard")["result"] == _result(rows, "lessons")["result"] == "NOT RUN"


def test_the_later_row_wins_when_two_results_share_a_time():
    rows = acceptance.evaluate(SHA, [_row(candidate=OTHER), _row(candidate="c" * 40, result="FAIL")], None,
                               GitHub(), lambda *_: [])
    assert _result(rows, "voice-heard")["result"] == "NOT RUN"


def test_this_commits_own_result_wins_over_a_carried_one():
    rows = acceptance.evaluate(SHA, [_row(candidate=OTHER), _row(result="FAIL")], None, GitHub(), lambda *_: [])
    assert _result(rows, "voice-heard")["result"] == "FAIL"


def test_what_a_check_covers_is_real_and_build_checks_name_nothing():
    for c in CHECKS:
        for path in c.get("depends_on", []):
            assert (ROOT / path).exists(), (c["id"], path)
        if c["how"] == "ci" or "identity" in c or c["id"] in ("app-window-install", "lessons", "family-run"):
            assert "depends_on" not in c, c["id"]


def test_git_is_really_asked():
    head = acceptance.subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                                     text=True).stdout.strip()
    empty_tree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    assert acceptance.changed_paths(head, head, ["scripts"]) == []
    assert "scripts/acceptance/acceptance.py" in acceptance.changed_paths(empty_tree, head, ["scripts/acceptance"])
    assert acceptance.changed_paths("f" * 40, head, ["scripts"]) is None


@pytest.mark.parametrize("github", [
    GitHub(event="pull_request"), GitHub(status="in_progress"), GitHub(path=".github/workflows/other.yml"),
    GitHub(conclusions={"api-tests (": "skipped"}), GitHub(conclusions={"api-tests (": "cancelled"}),
], ids=["pull request", "still running", "other workflow", "skipped", "cancelled"])
def test_what_is_not_a_ci_pass(github):
    rows = acceptance.evaluate(SHA, _all_by_hand(), None, github)
    assert _result(rows, "backend-tests")["result"] == "NOT RUN"
    assert acceptance.verdict(rows)[0] == 2


def test_one_failed_matrix_job_fails_the_check_and_the_release():
    rows = acceptance.evaluate(SHA, _all_by_hand(), None, GitHub(conclusions={"Browser journeys (": "failure"}))
    assert _result(rows, "browser-journeys")["result"] == "FAIL"
    assert acceptance.verdict(rows)[0] == 1


def test_a_failed_attempt_stays_visible_after_a_pass():
    rows = acceptance.evaluate(SHA, [_row(result="FAIL"), _row()], None, GitHub())
    row = _result(rows, "voice-heard")
    assert row["result"] == "PASS" and "1 earlier failed attempt" in row["note"]


@pytest.mark.parametrize("bad", [
    _row(check="backend-tests"), _row(check="nothing"), _row(candidate="abc123"), _row(result="OK"),
    _row(by=" "), _row(result="WAIVED", note=""), {**_row(), "utc": "2026-12-24"},
], ids=["CI by hand", "unknown check", "short commit", "unknown result", "nobody", "waiver with no reason", "date without a time"])
def test_a_result_that_cannot_be_trusted_is_refused(tmp_path, bad):
    path = tmp_path / "results.tsv"
    with pytest.raises(ValueError):
        acceptance.record(path, bad)
    assert not path.exists()


def test_recording_keeps_what_was_there(tmp_path):
    path = tmp_path / "results.tsv"
    acceptance.record(path, _row(result="FAIL", note="two\tcolumns\nand lines"))
    first = path.read_text()
    acceptance.record(path, _row())
    assert path.read_text().startswith(first)
    assert [r["result"] for r in acceptance.read_results(path)] == ["FAIL", "PASS"]


def test_a_waiver_is_shown_as_a_waiver():
    rows = acceptance.evaluate(SHA, [_row(result="WAIVED", note="accepted for the pilot")], None, GitHub())
    assert "| WAIVED |" in acceptance.render(SHA, rows)


@pytest.mark.parametrize("lines,expected", [
    (f"candidate\t{SHA}\nmode\tartifact\nutc\tx\ncheckout\tPASS\tok\nmodel\tINFO\tready\n", "PASS"),
    (f"candidate\t{OTHER}\nmode\tartifact\nutc\tx\ncheckout\tPASS\tok\n", "NOT RUN"),
    (f"candidate\t{SHA}\nmode\tartifact\nutc\tx\ncheckout\tPASS\tok\nzip\tFAIL\tno\n", "FAIL"),
    (f"candidate\t{SHA}\nmode\tartifact\nutc\tx\ncheckout\tPASS\tok\nzip\tNOT RUN\tno\n", "NOT RUN"),
    (f"candidate\t{SHA}\nmode\tartifact\nutc\tx\n", "NOT RUN"),
], ids=["pass", "another commit", "fail", "one unread", "empty"])
def test_the_macs_own_identity_record_is_read(tmp_path, lines, expected):
    (tmp_path / "identity-artifact.txt").write_text(lines)
    rows = acceptance.evaluate(SHA, [], tmp_path, GitHub())
    assert _result(rows, "build-identity")["result"] == expected


def test_github_being_unreachable_is_not_an_answer(tmp_path, monkeypatch, capsys):
    def down(_path):
        raise acceptance.Unavailable("no network")
    monkeypatch.setattr(acceptance.evaluate, "__defaults__", (down, acceptance.changed_paths))
    out = tmp_path / "report.md"
    assert acceptance.main(["report", "--candidate", SHA, "--out", str(out)]) == 3
    assert not out.exists()


def test_committed_results_are_readable():
    found = list((ROOT / "docs/release/evidence").glob("*/acceptance/*/results.tsv"))
    assert found
    for path in found:
        assert {r["candidate"][:8] for r in acceptance.read_results(path)} == {path.parent.name}


def test_ci_runs_this_suite_when_the_checklist_changes():
    lines = [l for l in (ROOT / ".github/workflows/test.yml").read_text().splitlines() if "grep -qE" in l]
    for path in ("scripts/acceptance/", r"docs/release/ACCEPTANCE_TESTING\.md", "config/"):
        assert any(f"|{path}|" in l for l in lines), path
