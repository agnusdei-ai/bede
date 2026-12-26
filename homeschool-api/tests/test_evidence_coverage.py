"""
scripts/evidence_coverage.py computes Bede's evidence coverage from the code.
These tests pin that computation against the real modules, and fail, naming
the one line to add, whenever something that produces evidence appears with
no Route in the script's registry, or a subject is left unclassified.

Every guard here was verified by breaking it (see the PR that added it).
"""
from __future__ import annotations

import importlib.util
import inspect
import re
import sys
from pathlib import Path

import pytest

from models.schemas import VALID_GRADES, Subject

API_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = API_ROOT / "scripts" / "evidence_coverage.py"
HOW_TO_ADD = (
    "Add one `Route(...)` line to ROUTES in homeschool-api/scripts/evidence_coverage.py "
    "(see its docstring), then a section for it in docs/ASSESSMENT_METHODS.md."
)


def _load():
    spec = importlib.util.spec_from_file_location("evidence_coverage_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cov():
    return _load()


def _registered_areas(cov) -> set[str]:
    return {a for r in cov.ROUTES for a in r.areas}


# ── Completeness: nothing that produces evidence goes unregistered ──────────

def test_route_keys_are_unique_and_kinds_known(cov):
    keys = [r.key for r in cov.ROUTES]
    assert len(keys) == len(set(keys))
    for r in cov.ROUTES:
        assert r.kind in cov.KINDS, r.key


def test_every_summary_engine_has_a_route(cov):
    from routers.diagnostic import _SUMMARY_BUILDERS
    missing = sorted(set(_SUMMARY_BUILDERS) - _registered_areas(cov))
    assert not missing, (
        f"routers/diagnostic._SUMMARY_BUILDERS has {missing} with no Route. {HOW_TO_ADD}"
    )


def test_every_engine_module_has_a_route(cov):
    """A new services/diagnostic/<engine>.py with a calibration threshold is an
    engine before it reaches _SUMMARY_BUILDERS."""
    areas = _registered_areas(cov)
    unregistered = []
    for path in sorted((API_ROOT / "services" / "diagnostic").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        if not re.search(r"^CALIBRATION_THRESHOLD\s*=", source, re.M):
            continue
        if path.stem == "mastery":
            area = "mathematics"
        else:
            m = re.search(r'^SUBJECT_AREA\s*=\s*"([^"]+)"', source, re.M)
            # An engine serving several rows names them all (classical_languages).
            many = re.search(r'^SUBJECT_AREAS\s*=\s*\(([^)]*)\)', source, re.M)
            area = m.group(1) if m else path.stem
        for one in (re.findall(r'"([^"]+)"', many.group(1)) if many and not m else [area]):
            if one not in areas:
                unregistered.append(f"{path.name} (subject_area {one!r})")
    assert not unregistered, f"Engines with no Route: {unregistered}. {HOW_TO_ADD}"


def test_every_ledger_area_constant_has_a_route(cov):
    areas = _registered_areas(cov)
    found = {}
    for folder in ("services", "routers"):
        for path in (API_ROOT / folder).rglob("*.py"):
            for m in re.finditer(r'^(?:LEDGER_SUBJECT_AREA|SUBJECT_AREA)\s*=\s*"([^"]+)"',
                                 path.read_text(encoding="utf-8"), re.M):
                found[m.group(1)] = path.relative_to(API_ROOT).as_posix()
    missing = sorted(f"{area} ({where})" for area, where in found.items() if area not in areas)
    assert not missing, f"Work-record or engine areas with no Route: {missing}. {HOW_TO_ADD}"


def test_every_record_activity_call_site_is_owned_by_a_route(cov):
    owned = {f for r in cov.ROUTES for f in r.call_sites}
    calling = set()
    for folder in ("services", "routers"):
        for path in (API_ROOT / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if re.search(r"(?<!def )\brecord_activity\(", text) and path.name != "activity.py":
                calling.add(path.relative_to(API_ROOT).as_posix())
    missing = sorted(calling - owned)
    assert not missing, (
        f"These files write the work record but no Route lists them in call_sites: {missing}. {HOW_TO_ADD}"
    )
    stale = sorted(owned - calling)
    assert not stale, f"Routes list call_sites that no longer write the work record: {stale}"


def test_every_tutor_evidence_recorder_is_owned_by_a_route(cov):
    from services import ai_service
    source = inspect.getsource(ai_service)
    recorders = set(re.findall(r"^async def (_record_\w+_evidence)\(", source, re.M))
    owned = {f for r in cov.ROUTES for f in r.recorders}
    assert recorders - owned == set(), (
        f"ai_service has evidence recorders no Route owns: {sorted(recorders - owned)}. {HOW_TO_ADD}"
    )
    assert owned - recorders == set(), f"Routes name recorders that do not exist: {sorted(owned - recorders)}"


def test_every_prompt_loader_is_owned_by_a_route(cov):
    loaders = set(cov.prompt_loaders_in_code())
    owned = {r.prompt_loader for r in cov.ROUTES if r.prompt_loader}
    assert loaders == owned, (
        f"ai_service's _load_*_vector_readonly loaders {sorted(loaders)} and the Routes' prompt_loader "
        f"values {sorted(owned)} disagree. A loader reads an engine's estimate back into the lesson "
        f"prompt: set prompt_loader on that engine's Route."
    )


def test_every_prompt_loader_is_called_by_the_lesson(cov):
    """A loader that the lesson never calls does not reach the prompt."""
    from services import ai_service
    lesson = inspect.getsource(ai_service.stream_tutor_response)
    for loader in cov.prompt_loaders_in_code():
        assert f"{loader}(" in lesson, f"{loader} is not called by stream_tutor_response"


def test_every_subject_is_classified(cov):
    unclassified = [s.value for s in cov.unclassified_subjects()]
    assert not unclassified, (
        f"Subjects with no evidence route and no stated reason: {unclassified}. Either add a Route "
        f"covering them, or add a line with the reason to INTENTIONALLY_NOT_ASSESSED or NOT_YET_ASSESSED "
        f"in homeschool-api/scripts/evidence_coverage.py."
    )


def test_a_subject_that_gained_a_route_leaves_not_yet_assessed(cov):
    covered = set(cov.subjects_with_route())
    stale = sorted(s.value for s in cov.NOT_YET_ASSESSED if s in covered)
    assert not stale, (
        f"{stale} now have an evidence route: delete their lines from NOT_YET_ASSESSED in "
        f"homeschool-api/scripts/evidence_coverage.py."
    )


def test_the_two_reason_lists_do_not_overlap(cov):
    assert not set(cov.INTENTIONALLY_NOT_ASSESSED) & set(cov.NOT_YET_ASSESSED)


# ── The computation against the real modules ───────────────────────────────

def test_subject_denominator_is_the_enum(cov):
    data = cov.compute()
    assert data["subjects_total"] == len(Subject)
    assert data["subjects_with_route_count"] == len(data["subjects_with_route"])
    assert data["unclassified"] == []


def test_tracked_counts_read_the_engines(cov):
    from services import assessment_interop, essay_studio, map_practice
    from services.diagnostic import (
        composition, geography, history, language_exposure, literacy, music, nature_study, phonics,
        picture_study,
        science, skill_map,
    )
    tracked = cov.tracked_counts()
    assert tracked["mathematics"] == len(skill_map.all_skill_ids())
    assert tracked["phonics"] == len(phonics.DOMAINS)
    assert tracked["literacy"] == (
        len(literacy.DOMAINS) + len(literacy.UPPER_DOMAINS) + len(literacy.EARLY_DOMAINS))
    assert tracked["composition"] == len(composition.DOMAINS)
    assert tracked["argument"] == len(essay_studio.ARGUMENT_DOMAINS)
    assert tracked["science"] == len(science.DOMAINS) + len(science.UPPER_DOMAINS)
    assert tracked["nature_study"] == len(nature_study.DOMAINS) + len(nature_study.UPPER_DOMAINS)
    assert tracked["music_knowledge"] == len(music.DOMAINS) + len(music.UPPER_DOMAINS)
    assert tracked["picture_study"] == len(picture_study.DOMAINS) + len(picture_study.UPPER_DOMAINS)
    assert tracked["language_exposure"] == len(language_exposure.LANGUAGES)
    # Map Practice's route is the K-2 work-record levels; grades 3-12 are geography's.
    assert tracked["map_practice"] == len({s for lv in map_practice.K2_LEVELS for s in map_practice.SKILLS[lv]})
    assert tracked["geography"] == len(geography.DOMAINS) == len(map_practice.UPPER_SKILLS)
    assert tracked["history"] == len(history.DOMAINS) + len(history.UPPER_DOMAINS)
    assert tracked["dibels"] == len(assessment_interop.DIBELS_MEASURES)
    assert tracked["k2_rounds"] is None and tracked["marked_quiz"] is None


def test_subject_gates_are_the_real_gates(cov):
    from services import ai_service, essay_studio, k2_practice, orators_studio
    routes = {r.key: r for r in cov.ROUTES}
    assert set(cov.route_subjects(routes["literacy"])) == set(ai_service._LITERACY_CHECKIN_SUBJECTS)
    assert set(cov.route_subjects(routes["science"])) == set(ai_service._SCIENCE_CHECKIN_SUBJECTS)
    assert set(cov.route_subjects(routes["nature_study"])) == set(ai_service._NATURE_CHECKIN_SUBJECTS)
    assert set(cov.route_subjects(routes["music_knowledge"])) == set(ai_service._MUSIC_CHECKIN_SUBJECTS)
    assert set(cov.route_subjects(routes["picture_study"])) == set(ai_service._PICTURE_STUDY_CHECKIN_SUBJECTS)
    assert set(cov.route_subjects(routes["language_exposure"])) == (
        set(ai_service._LANGUAGE_CHECKIN_SUBJECTS) | set(ai_service._CLASSICAL_LANGUAGE_SUBJECTS)
    )
    assert set(cov.route_subjects(routes["map_practice"])) == set(ai_service._MAP_PRACTICE_SUBJECTS)
    assert set(cov.route_subjects(routes["geography"])) == set(ai_service._UPPER_MAP_PRACTICE_SUBJECTS)
    assert set(cov.route_subjects(routes["history"])) == set(ai_service._HISTORY_CHECKIN_SUBJECTS)
    # Grades: Map Practice's work-record route is K-2; geography and history are 3-12.
    assert cov.route_grades(routes["map_practice"]) == ("K", "1", "2")
    upper = tuple(g for g in cov.VALID_GRADES if g not in ("K", "1", "2"))
    assert cov.route_grades(routes["geography"]) == upper
    assert cov.route_grades(routes["history"]) == upper
    assert set(cov.route_subjects(routes["argument"])) == set(essay_studio.ESSAY_SUBJECTS)
    assert set(cov.route_subjects(routes["orators_studio"])) == set(orators_studio.STUDIO_SUBJECTS)
    assert set(cov.route_subjects(routes["k2_rounds"])) == {
        s for a in k2_practice.ENABLED_AREAS for s in k2_practice.AREA_SUBJECTS[a]
    }


def test_latin_and_greek_routes_read_the_classical_engine(cov):
    from services.diagnostic import classical_languages
    routes = {r.key: r for r in cov.ROUTES}
    tracked = cov.tracked_counts()
    for language, subject in (("latin", Subject.latin), ("greek", Subject.greek)):
        assert cov.route_subjects(routes[language]) == (subject,)
        assert tracked[language] == len(classical_languages.DOMAINS[language])
        assert cov.route_grades(routes[language]) == tuple(VALID_GRADES)


def test_narration_is_counted_only_outside_the_faith_subjects(cov):
    from services import ai_service
    routes = {r.key: r for r in cov.ROUTES}
    narration = set(cov.route_subjects(routes["composition"]))
    assert narration == set(Subject) - set(ai_service.NARRATION_UNSCORED_SUBJECTS)
    for faith in (Subject.morning_time, Subject.scripture, Subject.saints):
        assert faith not in narration
        assert faith not in cov.subjects_with_route(include_any_subject=True) or any(
            faith in cov.route_subjects(r) for r in cov.ROUTES if not r.any_subject
        )


def test_the_two_inline_gates_are_still_where_the_registry_says(cov):
    """Mathematics and phonics are gated by an `if` rather than a constant,
    so the registry names the subject; check the `if` still says it."""
    from services import ai_service
    assert "subject != Subject.mathematics" in inspect.getsource(ai_service._record_skill_evidence)
    phonics_gate = inspect.getsource(ai_service._record_phonics_evidence)
    assert "subject != Subject.language_arts" in phonics_gate
    assert "GradeStage.foundations" in phonics_gate


def test_grades_follow_the_engines(cov, monkeypatch):
    from core.config import settings
    routes = {r.key: r for r in cov.ROUTES}
    k8 = [g for g in VALID_GRADES if g not in ("9", "10", "11", "12")]
    assert cov.route_grades(routes["phonics"]) == ("K", "1", "2")
    assert cov.route_grades(routes["mathematics"]) == tuple(VALID_GRADES)
    # Picture study and music's 9-12 band sit behind
    # NEW_EVIDENCE_ENGINES_ENABLED (on by default; a family can switch it
    # off), and coverage reports what actually records: off, music is K-8 and picture study nothing;
    # on, both record K-12 (each 9-12 grade's fine arts course teaches at
    # least one high-school domain).
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert cov.route_grades(routes["music_knowledge"]) == tuple(k8)
    assert cov.route_grades(routes["picture_study"]) == ()
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    assert cov.route_grades(routes["music_knowledge"]) == tuple(VALID_GRADES)
    assert cov.route_grades(routes["picture_study"]) == tuple(VALID_GRADES)
    assert cov.route_grades(routes["language_exposure"]) == tuple(k8)
    # K-2 has its own band since 2026-12-08 (stories heard, spelling from
    # grade 1). Bede's judged check-in follows NEW_EVIDENCE_ENGINES_ENABLED;
    # marked quizzes are a teacher's marks and count either way.
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert cov.route_grades(routes["literacy"])[0] == "3"
    assert "literacy" not in cov.grid()["living_books"]["K-2"]
    assert "marked_quiz" in cov.grid()["language_arts"]["K-2"]
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    assert cov.route_grades(routes["literacy"])[0] == "K"
    assert "literacy" in cov.grid()["living_books"]["K-2"]
    assert "literacy" not in cov.grid()["morning_time"]["K-2"]
    assert cov.route_grades(routes["argument"])[0] == "6"
    assert cov.route_grades(routes["dibels"]) == tuple(k8)


def test_grid_reflects_per_subject_grades(cov):
    grid = cov.grid()
    assert grid["language_arts"]["K-2"].count("phonics") == 1
    assert "phonics" not in grid["language_arts"]["3-5"]
    # A marked reading or spelling quiz records nothing for 9-12; math does.
    assert "marked_quiz" not in grid["language_arts"]["9-12"]
    assert "marked_quiz" in grid["mathematics"]["9-12"]
    # Narration is ungated, so it is reported apart and never in a cell.
    assert all("composition" not in cell for row in grid.values() for cell in row.values())
    for subject in cov.NOT_YET_ASSESSED:
        assert all(not cell for cell in grid[subject.value].values())


def test_spelling_is_covered_at_every_grade_k_to_8_and_intentionally_not_at_9_to_12(cov, monkeypatch):
    from core.config import settings
    from services.diagnostic import literacy
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    spelling = cov.spelling_coverage()
    assert list(spelling) == list(VALID_GRADES)
    for grade in ("K", "1", "2"):
        # A code-checked round, Bede's judged check-in and marked quizzes.
        assert spelling[grade]["routes"] == ["round", "check_in", "marked_quiz"], grade
        assert literacy.EARLY_SPELLING_DOMAIN in literacy.recordable_domains(grade)
    for grade in ("3", "4", "5", "6", "7", "8"):
        # Evidence through lessons (and a teacher's marks) only: no round.
        assert spelling[grade]["routes"] == ["check_in", "marked_quiz"], grade
        assert {"spelling_patterns", "spelling_homophones"} <= set(literacy.recordable_domains(grade))
    for grade in ("9", "10", "11", "12"):
        assert spelling[grade]["routes"] == [] and spelling[grade]["status"] == "intentionally not assessed"
        assert "teach no spelling" in spelling[grade]["reason"]
    assert all(row["status"] != "NOT COVERED" for row in spelling.values())
    text = cov.render_text(cov.compute())
    assert "Spelling by grade" in text and "K: round, check_in, marked_quiz" in text


def test_only_math_music_and_picture_study_reach_the_prompt_today(cov):
    data = cov.compute()
    assert sorted(data["engines_reaching_prompt"]) == ["mathematics", "music_knowledge", "picture_study"]
    assert data["engines_reaching_prompt_count"] <= data["engines_total"]


def test_text_report_always_prints_denominators(cov):
    text = cov.render_text(cov.compute())
    n = len(Subject)
    assert f"of {n}" in text
    assert re.search(rf"reaches the lesson prompt: \d+ of {len(cov.estimate_engines())}", text)
    assert cov.main(["--json"]) == 0
