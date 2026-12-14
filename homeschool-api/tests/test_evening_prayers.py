"""Evening prayers on request (owner, 2026-12-14): a Night Prayer, an evening
examination and the Guardian Angel prayer, word for word from public-domain books
(services/devotions_evening.py), in every subject at every grade, whatever the
family's tradition. Prayed, never taught; nothing counted; Spanish sessions get
only verified Spanish words. Driven through the real prompt builder."""
from __future__ import annotations

from datetime import date

import pytest

from models.schemas import GradeStage, SessionConfig, Subject
from services import devotions_catalog as dc
from services import devotions_evening as ev
from services import prayer_catalog
from services.ai_service import _build_subject_prompt

DAY = date(2026, 8, 12)
OUR_FATHER_EN = next(e for e in prayer_catalog._COLLECTION if e["title"] == "The Lord's Prayer (Our Father)")["text_en"]


def _cfg(subjects, grade="4", stage=GradeStage.core_mastery, tradition=None):
    return SessionConfig(student_name="Sam", grade=grade, grade_stage=stage, subjects=subjects,
                         faith_tradition=tradition)


# The three Grade 8 course subjects need an adult-selected curriculum to make a
# valid plan; they are built by the same function and its same last template.
_COURSES = {Subject.spanish, Subject.computing, Subject.movement_health}


@pytest.mark.parametrize("subject", [s for s in Subject if s not in _COURSES])
@pytest.mark.asyncio
async def test_every_subject_carries_the_evening_prayers(subject):
    grade, stage = ("4", GradeStage.core_mastery) if subject != Subject.logic else ("6", GradeStage.independent)
    prompt = await _build_subject_prompt(_cfg([subject], grade, stage), subject, local_date=DAY)
    assert "<evening_prayers_on_request>" in prompt
    for text in ev.ALL_TEXTS:
        assert text in prompt, text[:40]


@pytest.mark.parametrize("subject", [Subject.mathematics, Subject.history])
@pytest.mark.asyncio
async def test_grades_nine_to_twelve_carry_them_too(subject):
    prompt = await _build_subject_prompt(_cfg([subject], "10", GradeStage.independent), subject, local_date=DAY)
    assert ev.GUARDIAN_ANGEL in prompt and ev.NIGHT_HYMN in prompt


@pytest.mark.parametrize("tradition", [None, "Baptist", "Orthodox", "Catholic"])
@pytest.mark.asyncio
async def test_any_tradition(tradition):
    prompt = await _build_subject_prompt(_cfg([Subject.science], tradition=tradition), Subject.science,
                                         local_date=DAY)
    assert ev.NIGHT_REPOSE in prompt


@pytest.mark.asyncio
async def test_a_spanish_session_gets_no_english_evening_text():
    prompt = await _build_subject_prompt(_cfg([Subject.mathematics]), Subject.mathematics, locale="es",
                                         local_date=DAY)
    assert "<evening_prayers_on_request>" in prompt
    for text in ev.ALL_TEXTS:
        assert text not in prompt
    assert "Padre nuestro" in prompt or "Padre Nuestro" in prompt
    assert OUR_FATHER_EN not in prompt
    assert "never translate or compose one" in prompt


@pytest.mark.asyncio
async def test_an_everyday_prayer_already_in_the_prompt_is_not_repeated():
    prompt = await _build_subject_prompt(_cfg([Subject.scripture]), Subject.scripture, local_date=DAY)
    assert prompt.count(OUR_FATHER_EN) == 1


def test_it_is_prayed_never_measured_and_never_probed():
    note = ev.evening_prayers_note("en")
    assert "Pray it as prayer, not as a lesson" in note
    assert "Nothing about it is counted, scored or kept" in note
    assert "Never ask them to tell you what they did wrong" in note
    assert "never add to it or compose another" in note


def test_the_adult_and_divisive_parts_of_the_source_stay_out():
    note = ev.evening_prayers_note("en")
    for left_out in ("heretics", "imprecations", "contrary to purity", "Pause and examine",
                     "Have pity on me, O eternal Father"):
        assert left_out not in note


def test_every_evening_text_has_an_attribution_and_is_on_request_only():
    for key in ("night_prayer", "evening_examination", "guardian_angel"):
        assert key in dc.ON_REQUEST_ONLY and key in dc.ATTRIBUTIONS
    assert "Gahan" in dc.ATTRIBUTIONS["night_prayer"]["author"]
    assert dc.ATTRIBUTIONS["guardian_angel"]["author"] == "Albert A. Lings"
