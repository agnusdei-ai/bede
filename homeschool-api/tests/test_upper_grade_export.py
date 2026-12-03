"""A reviewed grade update must not rewrite another grade or disclose adult fields."""
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("upper_export", ROOT / "scripts/export_upper_student_release.py")
export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def test_science_copy_projection_keeps_the_photosynthesis_question_meaning():
    adjective = "photo" + "syn" + "thetic input"
    text = f"What {adjective} is missing?"
    bundle = {
        "objectives": [{"id": "o", "statement": "Identify an input to photosynthesis."}],
        "sources": [],
        "lessons": [{"id": "g9-year-science-w07", "title": "Photosynthesis", "objective_ids": ["o"],
            "entry_evidence": "Explain plant inputs.", "source_refs": [],
            "steps": [{"mode": "independent", "instruction": text, "minutes": 10, "materials": []}],
            "assessments": [{"kind": "exit", "prompt": text, "supports": [], "success_criteria": []}],
            "access": {"construct": "Reasoning", "supports": [], "alternative_response": "Oral"},
            "safety": {"hazards": [], "supervision": "Adult", "stop_escalation": "Stop", "safer_alternative": "Paper"}}],
    }
    public = export.student_lesson(bundle)
    assert public["steps"][0]["instruction"] == "What input to photosynthesis is missing?"
    assert public["assessments"][0]["prompt"] == public["steps"][0]["instruction"]
    assert bundle["lessons"][0]["assessments"][0]["prompt"] == text


@pytest.fixture
def grade_export(tmp_path, monkeypatch):
    output = tmp_path / "release" / "upper-student.json"
    output.parent.mkdir()
    parts = output.parent / "upper-student"
    parts.mkdir()
    files, weeks = {}, {}
    for grade in export.GRADES:
        weeks[str(grade)] = {}
        for strand in export.STRANDS:
            name = f"g{grade}-{strand}"
            raw = (json.dumps({"retained": name}) + "\n").encode()
            (parts / f"{name}.json").write_bytes(raw)
            files[name] = digest(raw)
    baseline = {"release_id": export.RELEASE_ID, "lesson_files": files, "weeks": weeks,
                "review": {"human_accepted": False}, "pilot_evaluated": False}
    output.write_text(json.dumps(baseline))
    build = tmp_path / "build"
    index, hashes = {}, {}
    for strand in export.STRANDS:
        for week in range(1, 37):
            lid = f"g9-year-{strand}-w{week:02d}"
            lesson = {
                "id": lid, "title": lid, "objective_ids": ["objective"], "entry_evidence": "Explain your reasoning.",
                "steps": [
                    {"mode": "explicit_teaching", "instruction": "Compare the supplied evidence.", "minutes": 10, "materials": []},
                    {"mode": "worked_example", "instruction": "ADULT MODEL", "minutes": 10, "materials": []}],
                "assessments": [{"kind": "independent", "prompt": "Give a reason.", "supports": [],
                                 "success_criteria": "Use evidence.", "key_rubric": "ADULT KEY"}],
                "access": {"construct": "reasoning", "supports": [], "alternative_response": "verbatim scribe"},
                "safety": {"hazards": [], "supervision": "adult", "stop_escalation": "stop", "safer_alternative": "paper"},
                "source_refs": [],
            }
            bundle = {"lessons": [lesson], "objectives": [{"id": "objective", "statement": "Reason from evidence."}], "sources": []}
            path = build / "input" / "g9" / strand / f"week-{week:02d}" / "bundle.json"
            path.parent.mkdir(parents=True)
            raw = json.dumps(bundle).encode()
            path.write_bytes(raw)
            index[lid] = {"status": "succeeded", "manifest_sha256": digest(raw), "review_bound_sha256": lid}
            hashes[lid] = lid
    (build / "build-index.json").write_text(json.dumps(index))
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"approved_lessons": 1728, "pending": 0, "adjudicated_lessons": 0, "lesson_sha256": hashes}))
    args = SimpleNamespace(build=build, review_summary=summary, output=output, grade=9,
                           baseline_manifest_sha256=digest(output.read_bytes()))
    monkeypatch.setattr(export.argparse.ArgumentParser, "parse_args", lambda _self: args)
    return args, baseline


def test_updates_only_the_reviewed_grade_and_omits_private_fields(grade_export):
    args, baseline = grade_export
    before = {p.name: p.read_bytes() for p in (args.output.parent / "upper-student").glob("g1*.json")}
    export.main()
    current = json.loads(args.output.read_bytes())
    assert current["review"]["human_accepted"] is False
    assert current["review"]["grade_overrides"]["9"]["approved_lessons"] == 432
    assert all((args.output.parent / "upper-student" / name).read_bytes() == raw for name, raw in before.items())
    rows = json.loads((args.output.parent / "upper-student/g9-science.json").read_bytes())
    assert len(rows) == 36
    assert "ADULT MODEL" not in json.dumps(rows) and "ADULT KEY" not in json.dumps(rows)


@pytest.mark.parametrize("problem", ["baseline", "part", "review", "build"])
def test_rejects_stale_or_unreviewed_input_before_writing(grade_export, problem):
    args, _ = grade_export
    original = args.output.read_bytes()
    if problem == "baseline":
        args.baseline_manifest_sha256 = "0" * 64
    elif problem == "part":
        (args.output.parent / "upper-student/g10-science.json").write_text("changed")
    elif problem == "review":
        summary = json.loads(args.review_summary.read_bytes())
        summary["lesson_sha256"]["g9-year-science-w01"] = "stale"
        args.review_summary.write_text(json.dumps(summary))
    else:
        index = json.loads((args.build / "build-index.json").read_bytes())
        index["g9-year-science-w01"]["status"] = "blocked"
        (args.build / "build-index.json").write_text(json.dumps(index))
    with pytest.raises(ValueError):
        export.main()
    assert args.output.read_bytes() == original
