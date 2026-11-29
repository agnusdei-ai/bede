"""The homeschool page's Essay Studio section, checked against the code.

Each claim is a fact the product enforces, so the copy cannot drift from
it unnoticed (the curriculum-grid and K-2 practice guards are the pattern).
"""
import html
import re
from pathlib import Path

from models.schemas import GradeStage, SessionConfig
from services import essay_studio as es

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "site/homeschool/index.html").read_text()


def _section() -> str:
    m = re.search(r'<section[^>]*aria-labelledby="essay-studio-title".*?</section>', PAGE, re.S)
    assert m, "the homeschool page has no Essay Studio section"
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(0))))


def test_it_says_built_on_classical_writing_practice_and_never_just_classical():
    text = _section()
    assert "built on classical writing practice" in text
    # "classical" alone waits for the educator review (CLAUDE.md, Essay Studio).
    assert text.count("classical") == 1


def test_the_grade_range_matches_the_code():
    assert "grades 3–12" in _section()
    for grade, served in (("2", False), ("3", True), ("5", True), ("6", True), ("12", True)):
        stage = GradeStage.foundations if grade == "2" else (
            GradeStage.core_mastery if grade in {"3", "5"} else GradeStage.independent)
        cfg = SessionConfig(student_name="A", grade=grade, grade_stage=stage,
                            subjects=["language_arts"], essay_ready_to_write=True)
        assert (es.band_for(cfg) is not None) is served, grade


def test_grades_three_to_five_need_the_parents_ready_tick():
    assert "once you mark them ready to write" in _section()
    cfg = SessionConfig(student_name="A", grade="4", grade_stage=GradeStage.core_mastery,
                        subjects=["language_arts"])
    assert es.band_for(cfg) is None
    assert es.band_for(cfg.model_copy(update={"essay_ready_to_write": True})) == "grammar"


def test_the_named_exercises_are_the_built_ones():
    text = _section()
    for word in ("fable", "story", "description"):
        assert word in text
    assert set(es.GRAMMAR_EXERCISES) == {"fable", "narrative", "description"}
    assert set(es.EXERCISES) == {"narrative", "refutation", "thesis"}
    # The grade 6-12 exercises in the same plain words the student sees.
    for ex in es.EXERCISES:
        plain = es._EXERCISE_LABELS[ex][0].split(" (")[0].lower()
        assert plain.replace("show why", "showing why").replace("tell what", "telling what") \
            .replace("answer a", "answering a") in text.lower(), ex


def test_the_never_writes_promise_is_the_one_the_code_enforces():
    assert "never writes the learner's words" in _section()
    assert callable(es.clean_coaching) and callable(es.hands_over_wording)


def test_the_parent_decides_what_counts():
    """Only a parent can accept, edit or reject Bede's reading of a piece."""
    import inspect

    from core.deps import require_parent
    from routers.essay_studio import decide_proposal

    assert "you decide whether it counts" in _section()
    default = inspect.signature(decide_proposal).parameters["auth"].default
    assert getattr(default, "dependency", None) is require_parent


def test_the_change_filter_runs_this_guard_for_a_homeschool_page_edit():
    """Without it a site-only edit computes relevant=false and skips the guard."""
    workflow = (ROOT / ".github/workflows/test.yml").read_text()
    line = next(l for l in workflow.splitlines() if "grep -qE" in l)
    alternatives = line.split("'")[1].strip("^()").split("|")
    assert "site/homeschool/" in alternatives
