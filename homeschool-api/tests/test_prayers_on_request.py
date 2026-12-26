"""The verified words for the Chaplet of the Divine Mercy and the Rosary are in the
faith subjects for every family, whatever its tradition (owner, 2026-12-13, after a
demo session in Scripture & Bible Study answered "I can't pray alongside you" for
lack of any text). How Bede responds is its own judgement under the constitution:
no behaviour is scripted, in this block or in the static prompt. Driven through the
real prompt builders."""
from __future__ import annotations

from datetime import date

import pytest

from models.schemas import GradeStage, SessionConfig, Subject
from services import ai_service
from services import devotions_catalog as dc
from services.ai_service import _build_static_prompt, _build_subject_prompt

CHAPLET_LINE = "Through the most sorrowful passion of Jesus, have mercy on us and on the whole world."
CHAPLET_LINE_ES = "Por su dolorosaísima pasión, ten misericordia de nosotros y del mundo entero."
HAIL_MARY_EN = "Hail Mary, full of grace"
ORDINARY_DAY = date(2026, 8, 12)  # outside every novena window


def _cfg(tradition, subjects):
    return SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                         subjects=subjects, faith_tradition=tradition)


@pytest.mark.parametrize("tradition", [None, "Baptist", "Non-denominational Christian", "Orthodox", "Catholic"])
@pytest.mark.parametrize("subject", list(ai_service._PRAYER_REQUEST_SUBJECTS))
@pytest.mark.asyncio
async def test_any_tradition_gets_the_texts_in_the_faith_subjects(subject, tradition):
    # No Saints in the plan and no Catholic selection is the demo screenshot's case.
    prompt = await _build_subject_prompt(_cfg(tradition, [subject]), subject, local_date=ORDINARY_DAY)
    assert "<prayers_on_request>" in prompt
    assert "your own judgement under your constitution" in prompt
    assert CHAPLET_LINE in prompt and HAIL_MARY_EN in prompt
    assert "Joyful: the Annunciation" in prompt


@pytest.mark.parametrize("subject", [Subject.mathematics, Subject.history, Subject.latin, Subject.living_books])
@pytest.mark.asyncio
async def test_other_subjects_carry_no_prayer_texts(subject):
    prompt = await _build_subject_prompt(_cfg(None, [subject]), subject, local_date=ORDINARY_DAY)
    assert "<prayers_on_request>" not in prompt and CHAPLET_LINE not in prompt


@pytest.mark.asyncio
async def test_a_spanish_session_gets_spanish_words_only():
    prompt = await _build_subject_prompt(_cfg(None, [Subject.scripture]), Subject.scripture,
                                         locale="es", local_date=ORDINARY_DAY)
    assert CHAPLET_LINE_ES in prompt and "Dios te salve, María" in prompt
    assert CHAPLET_LINE not in prompt and HAIL_MARY_EN not in prompt


def test_the_note_is_led_from_catalog_text_only():
    for locale in ("en", "es"):
        note = dc.prayers_on_request_note(locale)
        for title in dc._ROSARY_PRAYERS:
            assert dc._catalog_text(title, locale) in note
        assert "exactly as written here" in note
        assert "Apostles' Creed" in note  # named as not held


def test_no_chaplet_record_means_no_chaplet_text(monkeypatch):
    monkeypatch.setattr(dc, "DIVINE_MERCY", {})
    monkeypatch.setattr(dc, "DIVINE_MERCY_ES", {})
    for locale in ("en", "es"):
        note = dc.prayers_on_request_note(locale)
        assert CHAPLET_LINE not in note and CHAPLET_LINE_ES not in note
        assert "<prayers_on_request>" in note  # the Rosary prayers remain


@pytest.mark.parametrize("subject", [Subject.mathematics, Subject.scripture])
def test_nothing_about_prayer_requests_is_scripted_in_the_static_prompt(subject):
    static = _build_static_prompt(_cfg(None, [subject]))
    assert "<prayer_requests>" not in static and "prayers_on_request" not in static


def test_the_block_scripts_no_behaviour():
    note = dc.prayers_on_request_note("en").split("About the Rosary:")[0].lower()
    for scripted in ("never refuse", "lead it", "line at a time", "do it gladly", "you must"):
        assert scripted not in note, scripted


@pytest.mark.asyncio
async def test_the_novena_intentions_are_there_outside_its_window_too():
    en = await _build_subject_prompt(_cfg("Catholic", [Subject.scripture]), Subject.scripture, local_date=ORDINARY_DAY)
    assert "Day 9: for " in en and en.count(CHAPLET_LINE) == 1  # the Chaplet once, not nine times
    es = await _build_subject_prompt(_cfg(None, [Subject.scripture]), Subject.scripture,
                                     locale="es", local_date=ORDINARY_DAY)
    assert "Día 9: por " in es and "Day 9" not in es


def test_a_childs_related_question_is_not_a_reason_to_leave_the_subject():
    # Owner report 2026-12-13: asked about the novena in Scripture & Bible Study, Bede
    # moved on to Living Books. The tool no longer invites leaving because the talk
    # "belongs" elsewhere, and a requested subject is always named.
    tool = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "suggest_next_subject")
    text = tool["description"] + tool["input_schema"]["properties"]["next_subject"]["description"]
    assert "plainly belongs" not in text
    assert "is not a reason to leave" in tool["description"]
    assert "always name it when the child asked" in text


@pytest.mark.parametrize("tradition", [None, "Baptist", "Catholic"])
@pytest.mark.asyncio
async def test_every_bundled_novena_and_the_hail_holy_queen_are_there_on_any_day(tradition):
    # A child who asks for the Christmas, Sacred Heart or Holy Name novena outside
    # its nine days, or in Scripture, used to get nothing to pray from: those texts
    # lived only in the Catholic, in-window invitation.
    prompt = await _build_subject_prompt(_cfg(tradition, [Subject.scripture]), Subject.scripture,
                                         local_date=ORDINARY_DAY)
    block = prompt.split("<prayers_on_request>")[1]
    assert dc.DEVOTIONS["christmas_novena"]["text_en"] in block
    assert dc.NOVENAS["sacred_heart_novena"] in block and dc.NOVENAS["holy_name_novena"] in block
    assert dc.DEVOTIONS["salve_regina"]["text_en"] in block
    assert "no verified wording for the Apostles' Creed" in block


@pytest.mark.asyncio
async def test_a_spanish_session_gets_no_english_novena_text():
    prompt = await _build_subject_prompt(_cfg(None, [Subject.scripture]), Subject.scripture,
                                         locale="es", local_date=ORDINARY_DAY)
    for text in (dc.DEVOTIONS["christmas_novena"]["text_en"], dc.NOVENAS["sacred_heart_novena"],
                 dc.NOVENAS["holy_name_novena"], dc.DEVOTIONS["salve_regina"]["text_en"]):
        assert text not in prompt


def test_the_novena_structure_and_the_never_invent_rule_are_given():
    note = dc.prayers_on_request_note("en")
    assert dc.NOVENA_STRUCTURE in note
    for must in ("Sign of the Cross", "then that day's part", "not as a lesson",
                 "when they are ready", "begin with Day 1"):
        assert must in dc.NOVENA_STRUCTURE, must
    assert "never name, announce or begin one that is not given here" in note
    assert "never say a novena is being prayed this week" in note
    assert "You can pray these with the person" in note


@pytest.mark.asyncio
async def test_an_in_window_novena_is_given_once_not_twice():
    cfg = _cfg("Catholic", [Subject.morning_time, Subject.saints])
    prompt = await _build_subject_prompt(cfg, Subject.morning_time, local_date=date(2026, 12, 20), local_hour=12)
    assert prompt.count(dc.DEVOTIONS["christmas_novena"]["text_en"]) == 1
    # Outside its window it is still there, on request.
    later = await _build_subject_prompt(cfg, Subject.morning_time, local_date=ORDINARY_DAY, local_hour=12)
    assert later.count(dc.DEVOTIONS["christmas_novena"]["text_en"]) == 1


@pytest.mark.parametrize("tradition", [None, "Catholic"])
@pytest.mark.asyncio
async def test_the_holy_face_novena_is_there_with_its_structure_and_record(tradition):
    from services import devotions_holy_face as hf
    prompt = await _build_subject_prompt(_cfg(tradition, [Subject.morning_time]), Subject.morning_time,
                                         local_date=ORDINARY_DAY)
    block = prompt.split("<prayers_on_request>")[1]
    assert "Novena to the Holy Face" in block and "1887" in block
    assert hf.HOLY_FACE_OPENING in block and hf.HOLY_FACE_CLOSING in block
    assert hf.HOLY_FACE_CLOSING_DAY9 in block and len(hf.HOLY_FACE_DAYS) == 9
    for n, day in enumerate(hf.HOLY_FACE_DAYS, 1):
        assert f"Day {n}: {day['title']}" in block
        for part in ("act", "virtue", "bouquet"):
            assert day[part] in block
    assert "never quoted as the book's" in block  # the meditation is summarised, never quoted
    rec = dc.ATTRIBUTIONS["holy_face_novena"]
    assert "1887" in rec["edition"] and "archive.org" in rec["url"] and "public domain" in rec["basis"].lower()


@pytest.mark.asyncio
async def test_no_holy_face_text_in_spanish_or_in_other_subjects():
    from services import devotions_holy_face as hf
    es = await _build_subject_prompt(_cfg(None, [Subject.scripture]), Subject.scripture, locale="es",
                                     local_date=ORDINARY_DAY)
    math = await _build_subject_prompt(_cfg("Catholic", [Subject.mathematics]), Subject.mathematics,
                                       local_date=ORDINARY_DAY)
    assert hf.HOLY_FACE_OPENING not in es and hf.HOLY_FACE_OPENING not in math
