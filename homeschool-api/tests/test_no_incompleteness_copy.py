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
