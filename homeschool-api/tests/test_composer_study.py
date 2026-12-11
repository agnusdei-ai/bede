"""Composer study follows the composer each year plan names.

Before 2026-12-04 every grade and term got Vivaldi while the same Art & Music
prompt's year plan named Mozart, Bach or Beethoven (docs/DECISIONS.md entry
33). These tests hold the composer map, the year plans and
data/composer_catalog.json together, and drive the real prompt builder.
"""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from models.schemas import SessionConfig, Subject, grade_to_stage
from services import ai_service
from services.ai_service import _YEAR_COMPOSERS, _get_composer_context

DATA = Path(__file__).resolve().parents[1] / "data"
WORKS = json.loads((DATA / "composer_catalog.json").read_text(encoding="utf-8"))["composer_works"]
MIN_WORKS_PER_COMPOSER = 3


def _plan_composer(year: int) -> str:
    plan = json.loads((DATA / "catalog" / f"year{year}.json").read_text(encoding="utf-8"))
    text = plan["subject_plans"]["art_music"]
    match = re.match(r"Composer: (.+?) —", text)
    assert match, f"year{year}.json's art_music plan no longer starts 'Composer: <name> —'"
    return match.group(1)


def _config(grade: str, **kw) -> SessionConfig:
    return SessionConfig(student_name="Ada", grade=grade, grade_stage=grade_to_stage(grade),
                         subjects=[Subject.art_music], **kw)


@pytest.mark.parametrize("year", range(1, 9))
def test_the_map_names_the_composer_each_year_plan_names(year):
    assert _YEAR_COMPOSERS[year] == _plan_composer(year)


@pytest.mark.parametrize("composer", sorted(set(_YEAR_COMPOSERS.values())))
def test_every_composer_has_enough_works_for_a_weekly_rotation(composer):
    works = [w for w in WORKS if w["composer"] == composer]
    assert len(works) >= MIN_WORKS_PER_COMPOSER, composer
    assert len({w["composer_dates"] for w in works}) == 1, composer


def test_no_catalog_composer_is_unreachable():
    assert {w["composer"] for w in WORKS} == set(_YEAR_COMPOSERS.values())


@pytest.mark.parametrize("grade,composer", [
    ("K", "Wolfgang Amadeus Mozart"), ("1", "Wolfgang Amadeus Mozart"), ("2", "Joseph Haydn"),
    ("3", "Antonio Vivaldi"), ("4", "Johann Sebastian Bach"), ("5", "Franz Schubert"),
    ("6", "Frédéric Chopin"), ("7", "Pyotr Ilyich Tchaikovsky"), ("8", "Ludwig van Beethoven"),
])
def test_the_prompt_names_the_years_composer_and_one_of_their_works(grade, composer):
    note = _get_composer_context(Subject.art_music, _config(grade), today=date(2026, 12, 7))
    assert f"This year's composer is {composer}" in note
    titles = [w["work_title"] for w in WORKS if w["composer"] == composer]
    assert any(t in note for t in titles)


def test_the_week_changes_the_work_but_not_the_composer():
    seen = {_get_composer_context(Subject.art_music, _config("4"), today=date(2026, 9, 7) + timedelta(weeks=k))
            for k in range(6)}
    assert all("This year's composer is Johann Sebastian Bach" in n for n in seen)
    titles = {w["work_title"] for w in WORKS if w["composer"] == "Johann Sebastian Bach"}
    assert len({t for t in titles for n in seen if t in n}) >= 2


def test_upper_school_rotates_composers_by_term():
    names = set()
    for term in (1, 2, 3):
        note = _get_composer_context(Subject.art_music, _config("10", current_term=term), today=date(2026, 12, 7))
        m = re.search(r"This (?:term|quarter)'s composer is (.+?) —", note)
        assert m, note[:200]
        names.add(m.group(1))
    assert len(names) == 3


@pytest.mark.asyncio
async def test_the_subject_prompt_no_longer_names_two_different_composers():
    config = _config("8")
    prompt = await ai_service._build_subject_prompt(config, Subject.art_music, local_date=date(2026, 12, 7))
    assert "Composer: Ludwig van Beethoven" in prompt
    assert "This year's composer is Ludwig van Beethoven" in prompt
    assert "Antonio Vivaldi" not in prompt


def test_other_subjects_get_no_composer_study():
    assert _get_composer_context(Subject.mathematics, _config("4")) == ""


def _all_text(w):
    return " ".join([w["listening_notes"], w["composer_bio"], *w["stage_notes"].values()])


def test_no_note_depends_on_which_year_the_child_is_in():
    # Grades 9-12 meet every composer, so a note that says "this year's history"
    # is false for them (the 1812 Overture note once did).
    for w in WORKS:
        for phrase in ("this year's", "this year", "last year", "next year"):
            assert phrase not in _all_text(w).lower(), (w["id"], phrase)


def test_claims_no_opened_page_confirmed_stay_out():
    # Removed or worded down on 2026-12-11 after the pages were opened
    # (docs/DECISIONS.md entry 33); each would come back with a plausible edit.
    banned = {
        "tchaikovsky_sugar_plum": ["celesta"],
        "beethoven_op27_2_i": ["lucerne"],
        "chopin_op28_15": ["george sand", "longest"],
        "bach_bwv1007_prelude": ["two hundred years"],
    }
    by_id = {w["id"]: w for w in WORKS}
    for work_id, words in banned.items():
        text = _all_text(by_id[work_id]).lower()
        for word in words:
            assert word not in text, (work_id, word)
