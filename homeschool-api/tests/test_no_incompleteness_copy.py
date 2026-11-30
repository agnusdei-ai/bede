"""No user-visible copy or model prompt describes Bede as incomplete.

Owner direction 2026-11-29: Bede is a complete shipping product. Gaps are
closed by adding things, never by explaining them, so nothing a parent or a
child can read, and nothing the model is told (and could repeat), may call
Bede, its curriculum or its years incomplete, unpublished, not active yet,
sample-only, or reviewed by AI rather than people. Engineering docs may still
record status; this guard reads only what reaches a user or a prompt.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# A closed list, matched case-insensitively. Each is a phrase that shipped in
# user-visible copy or a prompt before the 2026-11-29 sweep.
FORBIDDEN_PHRASES = (
    "not a complete",
    "authored-year",
    "not active yet",
    "not published yet",
    "aún no está activo",
    "no es una versión completa",
    "not human acceptance",
    "separate AI passes",
    "sample practice directions",
    "full-year courses",
    "cursos completos",
    "only area with a high-school",
    "install yet",
)

LOCALE_FILES = [
    ROOT / app / "src/i18n/locales" / f"{lang}.json"
    for app in ("homeschool-tutor", "demo")
    for lang in ("en", "es")
]

PROMPT_MODULES = [
    ROOT / "homeschool-api/services/demo_upper_school.py",
    ROOT / "homeschool-api/services/upper_curriculum_service.py",
    ROOT / "homeschool-api/services/grade8_curriculum_service.py",
    ROOT / "homeschool-api/services/ai_service.py",
]

_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_LINE_COMMENT = re.compile(r"(^|\s)//[^\n]*")
_PY_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')


def _source_files() -> list[Path]:
    files = []
    for app in ("demo/src", "homeschool-tutor/src"):
        for path in sorted((ROOT / app).rglob("*")):
            if path.suffix in (".ts", ".tsx") and ".test." not in path.name:
                files.append(path)
    return files


def _ts_visible_text(text: str) -> str:
    # Comments are engineering notes, which may still record status.
    return _LINE_COMMENT.sub(r"\1", _BLOCK_COMMENT.sub("", text))


def _py_string_literals(text: str) -> str:
    return "\n".join(_PY_STRING.findall(text))


def _hits(text: str) -> list[str]:
    low = text.lower()
    return [p for p in FORBIDDEN_PHRASES if p.lower() in low]


@pytest.mark.parametrize("path", LOCALE_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_locale_files_carry_no_incompleteness_copy(path):
    assert _hits(path.read_text(encoding="utf-8")) == []


def test_app_and_demo_sources_carry_no_incompleteness_copy():
    files = _source_files()
    assert len(files) > 100, "the scan found too few source files to be meaningful"
    found = {str(p.relative_to(ROOT)): h for p in files
             if (h := _hits(_ts_visible_text(p.read_text(encoding="utf-8"))))}
    assert found == {}


@pytest.mark.parametrize("path", PROMPT_MODULES, ids=lambda p: p.name)
def test_prompt_builders_tell_the_model_nothing_incomplete(path):
    assert _hits(_py_string_literals(path.read_text(encoding="utf-8"))) == []


def test_the_scan_catches_a_reintroduced_phrase():
    sample = "x ? 'This complete year is not active yet.' : null // fine"
    assert _hits(_ts_visible_text(sample)) == ["not active yet"]
    assert _hits(_ts_visible_text("// not active yet, a status note")) == []
    assert _hits(_py_string_literals('"These are sample practice directions."')) == [
        "sample practice directions"]


def test_the_frontend_sources_are_in_the_ci_change_filter():
    workflow = (ROOT / ".github/workflows/test.yml").read_text()
    pattern = next(ln for ln in workflow.splitlines() if "grep -qE" in ln)
    alternatives = pattern.split("'^(", 1)[1].rsplit(")'", 1)[0].split("|")
    for needed in ("demo/src/", "homeschool-tutor/src/"):
        assert needed in alternatives, f"{needed} missing from test.yml's change filter"


# Release-status wording carried in the pinned lesson data's source records.
# The data keeps it (its digests must not move); the model must never see it.
SOURCE_STATUS_PHRASES = ("separate AI review", "instructional draft", "not field evidence")


# Owner review of #954: Bede never claims a course is accredited or reviewed
# by a person. The rule is in every model-facing course context.
NO_ACCREDITATION_CLAIM_RULE = (
    "If asked, never claim this course is accredited, credit-bearing, or reviewed or approved by a person."
)


def _lesson_block(text: str, tag: str) -> str:
    start = text.index(f"<{tag}>")
    return text[start:text.index(f"</{tag}>", start)]


def _status_hits(block: str) -> list[str]:
    # The instructions before the lesson JSON are Bede's own words and get the
    # full phrase list; the lesson itself is teaching content (a history
    # source can rightly be "not a complete account" of something), so it is
    # held to the release-status wording only.
    split = block.index("\n{")
    prose, lesson = block[:split].lower(), block[split:].lower()
    return ([p for p in FORBIDDEN_PHRASES if p.lower() in prose]
            + [p for p in SOURCE_STATUS_PHRASES if p.lower() in lesson])


def test_the_raw_release_data_does_carry_the_status_wording():
    # Keeps the model-facing scans below from passing vacuously.
    from services import grade8_curriculum_service as g8
    from services import upper_curriculum_service as upper

    raw = str(upper.week_lessons("9", 1)) + str(g8.week_plan(1, "foundations")[1])
    assert all(p in raw for p in SOURCE_STATUS_PHRASES)


@pytest.mark.parametrize("grade,week", [("9", 1), ("10", 18), ("11", 27), ("12", 36)])
def test_the_upper_lesson_the_model_reads_has_no_status_wording(grade, week, monkeypatch):
    from core.config import settings
    from models.schemas import SessionConfig, Subject
    from services import upper_curriculum_service as upper

    monkeypatch.setattr(settings, "bede_upper_curriculum_enabled", True)
    subjects = sorted({x["subject"] for x in upper.week_lessons(grade, week)})
    assert subjects
    for name in subjects:
        subject = Subject(name)
        cfg = SessionConfig(student_name="Example learner", grade=grade, grade_stage="6-8",
                            subjects=[subject], upper_curriculum={"week": week})
        block = _lesson_block(upper.context(cfg, subject), "reviewed_upper_school_lesson")
        assert '"sources"' in block
        assert _status_hits(block) == []
        assert NO_ACCREDITATION_CLAIM_RULE in block


@pytest.mark.parametrize("week", [1, 18, 36])
@pytest.mark.parametrize("pathway", ["foundations", "algebra"])
def test_the_grade8_lesson_the_model_reads_has_no_status_wording(week, pathway, monkeypatch):
    from core.config import settings
    from models.schemas import SessionConfig, Subject
    from services import grade8_curriculum_service as g8

    monkeypatch.setattr(settings, "bede_grade8_curriculum_enabled", True)
    _, lessons = g8.week_plan(week, pathway)
    for name in sorted({g8.STRAND_SUBJECT[x["strand"]] for x in lessons}):
        subject = Subject(name)
        cfg = SessionConfig(student_name="Example learner", grade="8", grade_stage="6-8",
                            subjects=[subject], grade8_curriculum={"week": week, "pathway": pathway})
        block = _lesson_block(g8.context(cfg, subject), "accepted_grade8_lesson")
        assert '"sources"' in block
        assert _status_hits(block) == []
        assert NO_ACCREDITATION_CLAIM_RULE in block


def test_third_party_sources_reach_the_model_unchanged():
    from services.curriculum_delivery import model_facing_lesson

    lesson = {"id": "x", "sources": [
        {"url": "bede-original:x", "creator_editor_translator": "Bede; draft", "edition": "draft 1"},
        {"url": "https://example.org/book", "creator_editor_translator": "A. Author", "edition": "1891"},
    ]}
    out = model_facing_lesson(lesson)
    assert out["sources"][0]["creator_editor_translator"] == "Bede"
    assert out["sources"][1] == lesson["sources"][1]
    assert lesson["sources"][0]["edition"] == "draft 1", "the release data itself is never mutated"


@pytest.mark.parametrize("grade", ["9", "10", "11", "12"])
@pytest.mark.parametrize("selected", [True, False])
def test_upper_school_guidance_carries_the_no_accreditation_rule(grade, selected):
    from models.schemas import SessionConfig, Subject
    from services.demo_upper_school import upper_school_guidance

    cfg = SessionConfig(student_name="Example learner", grade=grade, grade_stage="6-8",
                        subjects=[Subject.mathematics],
                        upper_curriculum={"week": 1} if selected else None)
    assert NO_ACCREDITATION_CLAIM_RULE in upper_school_guidance(cfg)


@pytest.mark.asyncio
async def test_the_rule_reaches_the_real_9_12_tutor_prompt(monkeypatch):
    from core.config import settings
    from models.schemas import SessionConfig, Subject
    from services.ai_service import _build_subject_prompt

    monkeypatch.setattr(settings, "bede_upper_curriculum_enabled", True)
    cfg = SessionConfig(student_name="Example learner", grade="10", grade_stage="6-8",
                        subjects=[Subject.mathematics], upper_curriculum={"week": 18})
    prompt = await _build_subject_prompt(cfg, Subject.mathematics)
    # Once from the grade guidance, once from the selected lesson's context.
    assert prompt.count(NO_ACCREDITATION_CLAIM_RULE) == 2


# A claim, in user-visible copy, that a course is accredited or was reviewed or
# approved by a person. "Teacher-approved" on the pilot form is a teacher
# approving their own plan, and "aprobada por una persona adulta" is the
# parent approving practice: neither is a claim about Bede's course.
ACCREDITATION_CLAIM = re.compile(
    r"accredit|acredit|human[- ]review|human[- ]approv|human[- ]accept"
    r"|(reviewed|approved|checked|vetted|certified) by (a |an |our )?"
    r"(teacher|educator|person|people|human|expert|specialist)"
    r"|(revisad|aprobad|verificad)[oa]s? por (un |una |nuestr[oa]s? )?"
    r"(maestr|docente|educador|persona(?! adulta)|humano|experto|especialista)",
    re.I,
)


def _claim_hits(text: str) -> list[str]:
    return [m.group(0) for m in ACCREDITATION_CLAIM.finditer(text)]


@pytest.mark.parametrize("path", LOCALE_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_locale_files_claim_no_accreditation_or_human_review(path):
    assert _claim_hits(path.read_text(encoding="utf-8")) == []


def test_app_and_demo_sources_claim_no_accreditation_or_human_review():
    found = {str(p.relative_to(ROOT)): h for p in _source_files()
             if (h := _claim_hits(_ts_visible_text(p.read_text(encoding="utf-8"))))}
    assert found == {}


def test_the_claim_scan_catches_a_reintroduced_claim():
    assert _claim_hits("'An accredited course.'")
    assert _claim_hits("'Reviewed by teachers before release.'")
    assert _claim_hits("'Aprobado por educadores.'")
    assert _claim_hits("'Human-reviewed lessons.'")
    assert _claim_hits("'Bede’s own course, written with AI assistance and checked in "
                       "independent AI review passes.'") == []
