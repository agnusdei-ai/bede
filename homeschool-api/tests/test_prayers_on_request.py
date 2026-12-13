"""A child or parent who asks to pray, or to learn, the Chaplet of the Divine Mercy
or the Rosary is led from verified text, never refused, whatever their tradition
(owner ruling 2026-12-13, after a demo session in Scripture & Bible Study answered
"I can't pray alongside you"). Driven through the real prompt builders."""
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
    assert "never refuse, and never say you cannot pray with them" in prompt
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
        assert "Never compose, paraphrase or recall prayer wording yourself" in note
        assert "never count, track or comment on how anyone prays" in note
        assert "Apostles' Creed" in note  # named as not held, never recited


def test_no_chaplet_record_means_no_chaplet_text(monkeypatch):
    monkeypatch.setattr(dc, "DIVINE_MERCY", {})
    monkeypatch.setattr(dc, "DIVINE_MERCY_ES", {})
    for locale in ("en", "es"):
        note = dc.prayers_on_request_note(locale)
        assert CHAPLET_LINE not in note and CHAPLET_LINE_ES not in note
        assert "<prayers_on_request>" in note  # the rule and the Rosary prayers remain


@pytest.mark.parametrize("subject", [Subject.mathematics, Subject.scripture])
def test_every_subject_has_the_never_refuse_rule(subject):
    static = _build_static_prompt(_cfg(None, [subject]))
    assert "<prayer_requests>" in static
    assert "never refuse and never say you cannot pray with them" in static
    assert "suggest_next_subject" in static
