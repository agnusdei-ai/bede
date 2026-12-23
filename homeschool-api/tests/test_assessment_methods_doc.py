"""
docs/ASSESSMENT_METHODS.md states, for every evidence engine and practice
round, the numbers it measures with. Those numbers live in the code, so this
file reads each one from the code (by import, never a second copy) and fails
when the document disagrees. It also fails when an engine in
routers/diagnostic._SUMMARY_BUILDERS, or a Route in
scripts/evidence_coverage.py, has no section, and when a section drops the
"provisional" status line.

Each guard was verified by breaking it (a threshold changed in the code, a
section deleted, the status line removed).
"""
from __future__ import annotations

import importlib.util
import inspect
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "ASSESSMENT_METHODS.md"
PROVISIONAL = "Provisional, not an established standard; not reviewed by an educator."

#: Every section answers these, in plain words.
REQUIRED_LABELS = (
    "What it measures", "Scale", "Where these rules come from", "Partial credit",
    "Help and hints", "What makes a result not count", "What an adult reviews", "Status",
)

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _sections() -> dict[str, dict[str, str]]:
    """heading -> {label: value}, from `- **Label:** value` bullets, with
    continuation lines joined."""
    out: dict[str, dict[str, str]] = {}
    current = None
    label = None
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current = out.setdefault(line[3:].strip(), {})
            label = None
            continue
        if current is None:
            continue
        m = re.match(r"^- \*\*(.+?):\*\* ?(.*)$", line)
        if m:
            label = m.group(1)
            current[label] = m.group(2).strip()
        elif label and line.startswith("  ") and line.strip():
            current[label] += " " + line.strip()
        elif not line.strip():
            label = None
    return out


SECTIONS = _sections()


def _by_route_key() -> dict[str, dict[str, str]]:
    out = {}
    for fields in SECTIONS.values():
        key = fields.get("Route key", "").strip("`")
        if key:
            out[key] = fields
    return out


ROUTE_SECTIONS = _by_route_key()


def _number(value: str) -> float:
    m = _NUMBER.search(value.replace(",", ""))
    assert m, f"no number in {value!r}"
    return float(m.group(0))


def _check(section: dict[str, str], expected: dict[str, float], where: str) -> None:
    for label, want in expected.items():
        assert label in section, f"{where}: the document has no '{label}' line"
        got = _number(section[label])
        assert got == pytest.approx(want), (
            f"{where}: the document says '{label}' is {got}, the code says {want}"
        )


def _coverage():
    path = REPO / "homeschool-api" / "scripts" / "evidence_coverage.py"
    spec = importlib.util.spec_from_file_location("evidence_coverage_for_doc", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _fresh_correct(module, threshold: int) -> float:
    """What one correct check-in does to a fresh (0.5) domain, through the
    engine's own blend and calibration weight."""
    from services.diagnostic.mastery import _blend, calibration_weight_for
    return _blend(0.5, module._OUTCOME_SCORES["correct"], calibration_weight_for(0, threshold))


# ── Every engine and route has a section ────────────────────────────────────

def test_every_summary_engine_has_a_section():
    from routers.diagnostic import _SUMMARY_BUILDERS
    recorded = {f.get("Recorded as", "").strip("`") for f in SECTIONS.values()}
    missing = sorted(set(_SUMMARY_BUILDERS) - recorded)
    assert not missing, (
        f"docs/ASSESSMENT_METHODS.md has no section recorded as {missing}. Add one with "
        f"'- **Recorded as:** `<subject_area>`' and the fields in REQUIRED_LABELS."
    )


def test_every_coverage_route_has_a_section():
    cov = _coverage()
    missing = sorted({r.key for r in cov.ROUTES} - set(ROUTE_SECTIONS))
    assert not missing, (
        f"docs/ASSESSMENT_METHODS.md has no section with '- **Route key:** `<key>`' for {missing}."
    )
    stale = sorted(set(ROUTE_SECTIONS) - {r.key for r in cov.ROUTES})
    assert not stale, f"Sections name route keys that no longer exist: {stale}"


@pytest.mark.parametrize("heading", sorted(SECTIONS))
def test_every_section_answers_the_questions(heading):
    fields = SECTIONS[heading]
    missing = [label for label in REQUIRED_LABELS if label not in fields]
    assert not missing, f"'{heading}' has no {missing} line"


@pytest.mark.parametrize("heading", sorted(SECTIONS))
def test_every_cut_point_is_marked_provisional(heading):
    status = SECTIONS[heading]["Status"]
    if SECTIONS[heading].get("Route key") == "`dibels`":
        # Bede sets no cut point for an entered result; it must say so.
        assert "computes no score" in status
    else:
        assert status == PROVISIONAL, f"'{heading}' status is {status!r}"


# ── The shared scoring ─────────────────────────────────────────────────────

def test_shared_outcomes_match_the_code():
    from services.diagnostic import mastery, qmatrix
    scores = qmatrix._OUTCOME_SCORES
    levels = dict(mastery._MASTERY_LEVELS)
    _check(SECTIONS["How a single check-in is scored"], {
        "Correct": scores["correct"],
        "Partly right": scores["partial"],
        "Right only after a lot of help": scores["hint_dependent"],
        "Wrong": scores["incorrect"],
        "Secure from": levels["secure"],
        "Developing from": levels["developing"],
        "Early-answer boost at a child's first check-in": mastery.calibration_weight_for(0),
    }, "shared scoring")


def test_every_engine_uses_the_shared_outcomes():
    """The doc states one outcome scale; an engine with its own would need
    its own lines."""
    from services.diagnostic import (
        classical_languages, course_engine, language_exposure, literacy, music, nature_study, phonics,
        qmatrix, science,
    )
    for module in (phonics, literacy, science, nature_study, music, language_exposure, classical_languages,
                   course_engine):
        assert module._OUTCOME_SCORES == qmatrix._OUTCOME_SCORES, module.__name__


def test_help_words_match_the_work_record():
    from services.diagnostic import activity
    text = SECTIONS["How a single check-in is scored"]["Help and hints"]
    for outcome, word in activity._OUTCOME_TO_ASSISTANCE.items():
        assert f"`{word}`" in text, f"the work record calls {outcome} `{word}`"
    assert "incorrect" not in activity._OUTCOME_TO_ASSISTANCE  # "A wrong answer writes no row"


# ── Per engine ───────────────────────────────────────────────────────────────

def test_mathematics():
    from services.diagnostic import kst, mastery, skill_map
    fringe = inspect.signature(kst.fringe).parameters
    _check(ROUTE_SECTIONS["mathematics"], {
        "Skills tracked": len(skill_map.all_skill_ids()),
        "Calibration threshold": mastery.CALIBRATION_THRESHOLD,
        "Slip (a child who knows it gets it wrong)": mastery.TUNED_PARAMS.slip,
        "Guess (a child who doesn't know it gets it right)": mastery.TUNED_PARAMS.guess,
        "Lowest an estimate can go": mastery.POSTERIOR_FLOOR,
        "Highest an estimate can go": mastery.POSTERIOR_CEILING,
        "Starting value for skills from earlier grades": mastery.UNEVIDENCED_BELOW_BAND_PRIOR,
        "Next steps are chosen from skills between": fringe["lo"].default,
        "…and": fringe["hi"].default,
        "Earlier skills count as solid ground from": fringe["prereq_hi"].default,
        "Next steps shown to a parent": mastery._MAX_NEXT_STEPS,
    }, "mathematics")


def test_phonics():
    from services.diagnostic import phonics
    _check(ROUTE_SECTIONS["phonics"], {
        "Domains tracked": len(phonics.DOMAINS),
        "Calibration threshold": phonics.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(phonics, phonics.CALIBRATION_THRESHOLD),
    }, "phonics")


def test_literacy():
    from services.diagnostic import literacy
    _check(ROUTE_SECTIONS["literacy"], {
        "Kindergarten to grade 2 domains": len(literacy.EARLY_DOMAINS),
        "Grades 3-8 domains": len(literacy.DOMAINS),
        "Grades 9-12 domains": len(literacy.UPPER_DOMAINS),
        "Calibration threshold": literacy.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(literacy, literacy.CALIBRATION_THRESHOLD),
    }, "literacy")


def test_composition():
    from services.diagnostic import composition
    from services.diagnostic.mastery import calibration_weight_for
    fresh, _ = composition.apply_assessment(
        composition.new_vector(), {d: 5 for d in composition.DOMAINS},
        calibration_weight_for(0, composition.CALIBRATION_THRESHOLD),
    )
    lowest, _ = composition.apply_assessment(composition.new_vector(), {d: 1 for d in composition.DOMAINS}, 1.0)
    assert set(lowest.values()) == {0.0}, "a 1 no longer reads as 0: update the Scale line"
    _check(ROUTE_SECTIONS["composition"], {
        "Domains tracked": len(composition.DOMAINS),
        "Calibration threshold": composition.CALIBRATION_THRESHOLD,
        "One top score on a fresh domain reads as": fresh["completeness"],
        "Lowest rubric score": 1,
        "Highest rubric score": 5,
    }, "composition")


def test_composition_names_every_subject_where_narration_is_unscored():
    from models.schemas import SUBJECT_LABELS
    from services import ai_service
    section = ROUTE_SECTIONS["composition"]
    _check(section, {
        "Subjects where narration is never scored": len(ai_service.NARRATION_UNSCORED_SUBJECTS),
    }, "composition")
    text = section["What makes a result not count"]
    for subject in ai_service.NARRATION_UNSCORED_SUBJECTS:
        assert SUBJECT_LABELS[subject] in text, f"{SUBJECT_LABELS[subject]} is not named"


def test_argument():
    from services import essay_studio as es
    _check(ROUTE_SECTIONS["argument"], {
        "Domains tracked": len(es.ARGUMENT_DOMAINS),
        "Not yet counts as": es.RATING_SCORE["not_yet"],
        "Developing counts as": es.RATING_SCORE["developing"],
        "Secure counts as": es.RATING_SCORE["secure"],
        "Calibration threshold": es.ARGUMENT_CALIBRATION_THRESHOLD,
        "Days a rung must be approved secure before moving up": es.SECURE_DAYS,
        "Rungs on the writing ladder": len(es.LADDER),
    }, "argument")
    assert f"becomes {(es.RATING_SCORE['secure'] - 1) / 4}" in ROUTE_SECTIONS["argument"]["Scale"]


@pytest.mark.parametrize("key,module_name", [
    ("science", "science"), ("nature_study", "nature_study"),
    # Music and picture study gained a grades 9-12 band (2026-12-08), so
    # they are checked here with the K-8 and 9-12 counts.
    ("music_knowledge", "music"), ("picture_study", "picture_study"),
])
def test_observational_engines(key, module_name):
    import importlib
    module = importlib.import_module(f"services.diagnostic.{module_name}")
    _check(ROUTE_SECTIONS[key], {
        "Grades K-8 domains": len(module.DOMAINS),
        "Grades 9-12 domains": len(module.UPPER_DOMAINS),
        "Calibration threshold": module.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(module, module.CALIBRATION_THRESHOLD),
    }, key)


@pytest.mark.parametrize("key", ["spanish_course", "computing", "health_literacy"])
def test_grade8_course_engines(key):
    import importlib
    from services.diagnostic import course_engine
    module = importlib.import_module(f"services.diagnostic.{key}")
    _check(ROUTE_SECTIONS[key], {
        "Domains tracked": len(module.DOMAINS),
        "Calibration threshold": module.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(course_engine, module.CALIBRATION_THRESHOLD),
    }, key)
    assert module.ENGINE.calibration_threshold == module.CALIBRATION_THRESHOLD


def test_language_exposure():
    from services.diagnostic import language_exposure as le
    _check(ROUTE_SECTIONS["language_exposure"], {
        "Languages tracked": len(le.LANGUAGES),
        "Calibration threshold": le.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(le, le.CALIBRATION_THRESHOLD),
    }, "language_exposure")


@pytest.mark.parametrize("language", ["latin", "greek"])
def test_latin_and_greek(language):
    from routers import k2_practice
    from services.diagnostic import classical_languages as cl
    _check(ROUTE_SECTIONS[language], {
        "Domains tracked": len(cl.DOMAINS[language]),
        "Calibration threshold": cl.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(cl, cl.CALIBRATION_THRESHOLD),
        "Practice round, right on the first try counts as": k2_practice.FIRST_TRY_WEIGHT,
        "Practice round, right on the second try counts as": k2_practice.SECOND_TRY_WEIGHT,
        "Recorded practice answers per sign-in": k2_practice.MAX_RECORDED_ANSWERS,
    }, language)
    assert ROUTE_SECTIONS[language]["Recorded as"] == f"`{language}`"


def test_k2_rounds():
    from routers import k2_practice
    from services.diagnostic import phonics
    from services.diagnostic.mastery import _blend, classify_level
    # A practice answer moves the estimate by its weight alone (no boost).
    p, answers = phonics.new_vector()[phonics.DOMAINS[0]], 0
    while classify_level(p) != "secure":
        p = _blend(p, 1.0, k2_practice.FIRST_TRY_WEIGHT)
        answers += 1
    _check(ROUTE_SECTIONS["k2_rounds"], {
        "Right on the first try counts as": k2_practice.FIRST_TRY_WEIGHT,
        "Right on the second try counts as": k2_practice.SECOND_TRY_WEIGHT,
        "Tries before the answer is shown": k2_practice.YOUR_TURN_TRIES,
        "Recorded answers per area per sign-in": k2_practice.MAX_RECORDED_ANSWERS,
        "Right first tries needed to reach secure from a fresh domain": answers,
    }, "k2_rounds")


def test_logic():
    from services.diagnostic import logic
    _check(ROUTE_SECTIONS["logic"], {
        "Domains tracked": len(logic.ALL_DOMAINS),
        "Grades 3-5 domains": len(logic.INFORMAL_DOMAINS),
        "Grades 6-12 domains": len(logic.FORMAL_DOMAINS),
        "Calibration threshold": logic.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(logic, logic.CALIBRATION_THRESHOLD),
    }, "logic")


def test_logic_practice():
    from routers import k2_practice, logic_practice
    from services.diagnostic import logic
    from services.diagnostic.mastery import _blend, classify_level
    p, answers = 0.5, 0
    while classify_level(p) != "secure":
        p = _blend(p, 1.0, logic_practice.FIRST_TRY_WEIGHT)
        answers += 1
    _check(ROUTE_SECTIONS["logic_practice"], {
        "Right on the first try counts as": logic_practice.FIRST_TRY_WEIGHT,
        "Right on the second try counts as": logic_practice.SECOND_TRY_WEIGHT,
        "Tries before the answer is shown": k2_practice.YOUR_TURN_TRIES,
        "Recorded answers per sign-in": k2_practice.MAX_RECORDED_ANSWERS,
        "Right first tries needed to reach secure from a fresh domain": answers,
    }, "logic_practice")
    assert logic.new_vector("4")[logic.INFORMAL_DOMAINS[0]] == 0.5


def test_music_practice():
    from routers import k2_practice, music_practice
    from services import music_practice as questions
    from services.diagnostic import music
    from services.diagnostic.mastery import _blend, classify_level
    p, answers = 0.5, 0
    while classify_level(p) != "secure":
        p = _blend(p, 1.0, music_practice.FIRST_TRY_WEIGHT)
        answers += 1
    _check(ROUTE_SECTIONS["music_practice"], {
        "Right on the first try counts as": music_practice.FIRST_TRY_WEIGHT,
        "Right on the second try counts as": music_practice.SECOND_TRY_WEIGHT,
        "Tries before the answer is shown": k2_practice.YOUR_TURN_TRIES,
        "Recorded answers per sign-in": k2_practice.MAX_RECORDED_ANSWERS,
        "Right first tries needed to reach secure from a fresh domain": answers,
    }, "music_practice")
    # The questions file only existing ids, and never the listening domain.
    asked = {d for domains in questions.LEVEL_DOMAINS.values() for d in domains}
    assert asked <= set(music.ALL_DOMAINS) and "hs_analytical_listening" not in asked
    assert "hs_analytical_listening" in ROUTE_SECTIONS["music_practice"]["What makes a result not count"]


def test_ear_training():
    from routers import ear_training as router
    from routers import k2_practice
    from services import ear_training
    _check(ROUTE_SECTIONS["ear_training"], {
        "Questions in Your turn": ear_training.YOUR_TURN_TASKS,
        "Tries before the answer is shown": k2_practice.YOUR_TURN_TRIES,
        "Recorded rounds per sign-in": 1,
        "Recorded answers per round": 0,
    }, "ear_training")
    # The refusal is in the code as well as the document: no estimate is read or written.
    assert router.AREA != router.DONE_AREA


def test_map_practice():
    from routers import map_practice as router
    from services import map_practice
    _check(ROUTE_SECTIONS["map_practice"], {
        "Questions in Your turn": map_practice.YOUR_TURN_TASKS,
        "Questions in Together": map_practice.TOGETHER_TASKS,
        "Tries before the answer is shown": router.YOUR_TURN_TRIES,
    }, "map_practice")


def test_geography():
    from routers import k2_practice
    from routers import map_practice as router
    from services.diagnostic import geography
    from services.diagnostic.mastery import _blend, classify_level
    p, answers = 0.5, 0
    while classify_level(p) != "secure":
        p = _blend(p, 1.0, k2_practice.FIRST_TRY_WEIGHT)
        answers += 1
    _check(ROUTE_SECTIONS["geography"], {
        "Skills tracked": len(geography.DOMAINS),
        "Right on the first try counts as": k2_practice.FIRST_TRY_WEIGHT,
        "Right on the second try counts as": k2_practice.SECOND_TRY_WEIGHT,
        "Tries before the answer is shown": router.YOUR_TURN_TRIES,
        "Recorded answers per sign-in": k2_practice.MAX_RECORDED_ANSWERS,
        "Right first tries needed to reach secure from a fresh skill": answers,
        "Calibration threshold": geography.CALIBRATION_THRESHOLD,
    }, "geography")


def test_history():
    from services.diagnostic import history
    _check(ROUTE_SECTIONS["history"], {
        "Grades K-8 domains": len(history.DOMAINS),
        "Grades 9-12 domains": len(history.UPPER_DOMAINS),
        "Calibration threshold": history.CALIBRATION_THRESHOLD,
        "One correct answer on a fresh domain reads as": _fresh_correct(history, history.CALIBRATION_THRESHOLD),
    }, "history")


def test_marked_quiz():
    from services.practice import evidence
    _check(ROUTE_SECTIONS["marked_quiz"], {
        "Each marked question counts as": evidence.QUIZ_EVIDENCE_WEIGHT,
    }, "marked_quiz")


def test_recitation():
    from routers import recitation as router
    from services import recitation
    # The spelling tolerance is written inline; check it by its behaviour.
    assert recitation._close("abcde", "abxyz") is False      # three letters apart
    assert recitation._close("abcde", "abcxy") is True       # two letters apart
    assert recitation._close("abcd", "abce") is False        # shorter than five letters
    _check(ROUTE_SECTIONS["recitation"], {
        "Recorded attempts per passage per sign-in": router.MAX_RECORDED_PER_SIGN_IN,
        "Longest attempt checked": recitation.MAX_ATTEMPT_CHARS,
        "Words count as the same from this many letters": 5,
        "…when they differ by at most this many letters": 2,
    }, "recitation")


def test_orators_studio():
    from routers import orators_studio as router
    from services import orators_studio
    _check(ROUTE_SECTIONS["orators_studio"], {
        "Recorded rehearsals per passage per sign-in": router.MAX_RECORDED_PER_SIGN_IN,
        "Most words compared in one turn": orators_studio.MAX_COMPARE_WORDS,
    }, "orators_studio")


def test_instrument_practice():
    from routers import k2_practice
    _check(ROUTE_SECTIONS["instrument_practice"], {
        "Tries before the answer is shown": k2_practice.YOUR_TURN_TRIES,
        "Recorded phrases per sign-in": k2_practice.MAX_RECORDED_ANSWERS,
    }, "instrument_practice")


def test_dibels():
    from services import assessment_interop as ai
    _check(ROUTE_SECTIONS["dibels"], {
        "Grades accepted": len(ai.DIBELS_GRADES),
        "Measures accepted": len(ai.DIBELS_MEASURES),
    }, "dibels")


def test_the_document_is_in_the_ci_change_filter():
    """Without it a doc-only edit computes relevant=false and skips this
    file. Reads the `grep -qE` pattern line, never a comment."""
    workflow = (REPO / ".github" / "workflows" / "test.yml").read_text()
    lines = [line for line in workflow.splitlines() if "grep -qE" in line and "^(" in line]
    assert lines, "could not find test.yml's change-filter line"
    assert any(r"docs/ASSESSMENT_METHODS\.md" in line for line in lines), (
        "docs/ASSESSMENT_METHODS.md is not in .github/workflows/test.yml's change filter"
    )
