"""
Catholic devotions (services/devotions_catalog.py): Marian prayers and a
Christmas novena, quoted verbatim from two public-domain books, only for a
family that named a Catholic tradition, chosen by the CHILD's own clock.

Owner request 2026-12-13. Like this repo's other prompt tests these guard the
prompt text and its wiring, not live model behaviour. Each guard was verified
by breaking it (see the PR).
"""
from __future__ import annotations

import inspect
import re
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest
from services import ai_service, devotions_catalog as dc
from services.ai_service import _build_subject_prompt, _session_position_note

API = Path(__file__).resolve().parents[1]
DEC_20 = date(2026, 12, 20)


def _config(tradition, subject=Subject.morning_time, **kw):
    return SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                         subjects=[subject], faith_tradition=tradition, **kw)


async def _prompt(tradition, subject=Subject.morning_time, locale="en", **kw):
    return await _build_subject_prompt(_config(tradition, subject), subject, locale=locale, **kw)


# ── The texts are the books' texts ──────────────────────────────────────────

def test_every_text_is_sourced_and_matches_its_book():
    expect = {
        "salve_regina": ("Hail, holy Queen, Mother of mercy", "poor banished children of Eve",
                         "O clement, O pious, O sweet Virgin Mary."),
        "sub_tuum": ("We fly to thy patronage, O holy Mother of God!",
                     "deliver us from all dangers, O ever glorious and Blessed Virgin."),
        "angelus": ("The Angel of the Lord declared unto Mary: and she conceived of the Holy Ghost.",
                    "Behold the handmaid of the Lord: May it be done unto me according to thy word.",
                    "And the word was made Flesh: And dwelt among us."),
        "christmas_novena": ("Eternal Father, I offer to Thy honor and glory", "the hard straw which served Him for a bed",
                             "O God, Whose only-begotten Son was made manifest to us"),
    }
    assert set(expect) == set(dc.DEVOTIONS)
    for key, phrases in expect.items():
        d = dc.DEVOTIONS[key]
        assert "Project Gutenberg #" in d["source"]
        assert "text_es" not in d, "no Spanish wording may be added without an opened source"
        for p in phrases:
            assert p in d["text_en"]


def test_hail_mary_and_memorare_come_from_the_existing_catalog_in_both_languages():
    for locale in ("en", "es"):
        for key, title in (("hail_mary", "Hail Mary"), ("memorare", "The Memorare")):
            entry = next(e for e in dc.prayer_catalog._COLLECTION if e["title"] == title)
            assert dc._resolve(key, locale)[2] == entry["text_es" if locale == "es" else "text_en"]


def test_rosary_guide_names_fifteen_mysteries_and_no_unsourced_set():
    for m in ("Annunciation", "Visitation", "Scourging", "Crowning with Thorns", "Assumption", "Coronation"):
        assert m in dc.ROSARY_GUIDE
    assert "no verified wording for the Luminous" in dc.ROSARY_GUIDE


# ── Catholic only, and everyone else sees no change ─────────────────────────

@pytest.mark.parametrize("tradition", [None, "", "Baptist", "Orthodox", "Protestant",
                                       "Non-denominational Christian", "Non-Catholic", "former Catholic"])
@pytest.mark.asyncio
async def test_no_other_tradition_sees_anything(tradition):
    base = await _prompt(tradition)
    with_clock = await _prompt(tradition, local_hour=12, time_of_day="afternoon", local_date=DEC_20)
    assert "<catholic_devotions>" not in with_clock and "Angelus" not in with_clock
    # byte for byte what the same session produced before the hour was sent
    assert with_clock == await _prompt(tradition, time_of_day="afternoon", local_date=DEC_20)
    assert "<catholic_devotions>" not in base


@pytest.mark.parametrize("tradition", ["Catholic", "Roman Catholic", "catholic "])
@pytest.mark.asyncio
async def test_catholic_gets_the_block_in_morning_time_and_saints(tradition):
    for subject in (Subject.morning_time, Subject.saints):
        out = await _prompt(tradition, subject, local_hour=12, local_date=DEC_20)
        assert "<catholic_devotions>" in out and dc.DEVOTIONS["angelus"]["text_en"] in out


@pytest.mark.parametrize("subject", [Subject.scripture, Subject.latin, Subject.greek, Subject.mathematics,
                                     Subject.history, Subject.art_music, Subject.language_arts])
@pytest.mark.asyncio
async def test_no_other_subject_picks_up_marian_or_novena_content(subject):
    out = await _prompt("Catholic", subject, local_hour=12, local_date=DEC_20)
    assert "<catholic_devotions>" not in out and "Salve Regina" not in out
    assert "Novena in Preparation for Christmas" not in out and "patronage" not in out


@pytest.mark.asyncio
async def test_the_position_note_is_untouched():
    cfg = _config("Catholic")
    assert "catholic_devotions" not in _session_position_note(cfg, Subject.morning_time, today=DEC_20)


# ── Time of day comes only from what the client sent ────────────────────────

@pytest.mark.parametrize("hour,slot,phrase", [
    (6, "angelus", "The Angel of the Lord declared"), (12, "angelus", "The Angel of the Lord declared"),
    (18, "angelus", "The Angel of the Lord declared"), (5, "morning", "We fly to thy patronage"),
    (9, "morning", "We fly to thy patronage"), (11, "morning", "We fly to thy patronage"),
    (13, "afternoon", "Remember, O most gracious Virgin Mary"), (17, "afternoon", "Remember, O most gracious"),
    (19, "evening", "Hail, holy Queen"), (23, "evening", "Hail, holy Queen"), (2, "evening", "Hail, holy Queen"),
])
def test_the_hour_the_client_sent_picks_the_prayer(hour, slot, phrase):
    assert dc.slot_for(hour, None) == slot
    assert phrase in dc.devotions_note("Catholic", "en", hour, None, None)


def test_the_bucket_is_used_when_no_hour_was_sent_and_nothing_when_neither_was():
    assert "We fly to thy patronage" in dc.devotions_note("Catholic", "en", None, "morning", None)
    assert dc.devotions_note("Catholic", "en", None, None, None) == ""


def test_the_module_never_reads_the_servers_clock():
    src = (API / "services" / "devotions_catalog.py").read_text()
    code = re.sub(r'""".*?"""', "", src, flags=re.S)
    for banned in ("today()", "now(", "time.time", "datetime.", "timezone", "import time", "utcnow"):
        assert banned not in code, banned


def test_the_hour_is_bounded_and_older_clients_still_validate():
    base = dict(session_config=_config("Catholic"), current_subject=Subject.morning_time, child_message="hi")
    assert TutorRequest(**base).local_hour is None
    assert TutorRequest(**base, local_hour=0).local_hour == 0
    for bad in (-1, 24):
        with pytest.raises(ValidationError):
            TutorRequest(**base, local_hour=bad)


def test_the_router_passes_the_hour_through():
    assert "local_hour=req.local_hour" in (API / "routers" / "tutor.py").read_text()
    assert "local_hour" in inspect.signature(ai_service.stream_tutor_response).parameters


# ── The novena follows the calendar date the device sent, nothing else ──────

@pytest.mark.parametrize("d,day", [(date(2026, 12, 15), None), (date(2026, 12, 16), 1), (date(2026, 12, 20), 5),
                                   (date(2026, 12, 24), 9), (date(2026, 12, 25), None), (date(2026, 6, 20), None)])
def test_the_novena_window_is_the_sixteenth_to_the_twenty_fourth(d, day):
    assert dc.novena_day(d) == day
    note = dc.devotions_note("Catholic", "en", None, None, d)
    assert ("Novena in Preparation for Christmas" in note or "nine days before Christmas" in note) == (day is not None)


def test_no_date_means_no_novena_even_inside_the_window():
    assert dc.novena_day(None) is None
    assert "nine days before Christmas" not in dc.devotions_note("Catholic", "en", 12, None, None)


def test_a_spanish_session_gets_no_english_wording_and_the_verified_spanish_hail_mary():
    note = dc.devotions_note("Catholic", "es", 12, None, DEC_20)
    assert "Dios te salve, María" in note
    for english in ("The Angel of the Lord", "Hail, holy Queen", "We fly to thy patronage",
                    "Eternal Father, I offer"):
        assert english not in note
    assert "family's own prayer book" in note
    ev = dc.devotions_note("Catholic", "es", 20, None, None)
    assert "Dios te salve" in ev


# ── No tracking of any kind ─────────────────────────────────────────────────

def test_the_note_invites_and_never_pressures_or_tracks():
    note = dc.devotions_note("Catholic", "en", 12, None, DEC_20)
    for must in ("Invite, never pressure", "never told they must pray", "never promise that a prayer will bring any result",
                 "never count prayers or days", "priest or deacon", "not a spiritual advisor"):
        assert must in note


def test_there_is_no_tool_table_ledger_or_evidence_area_for_devotions():
    from core import database
    from routers import diagnostic
    words = ("novena", "devotion", "rosary", "angelus", "salve")
    assert not [t for t in ai_service.TUTOR_TOOLS if any(w in t["name"].lower() for w in words)]
    assert not [t for t in database.Base.metadata.tables if any(w in t for w in words)]
    assert not [a for a in diagnostic._SUMMARY_BUILDERS if any(w in a for w in words)]
    src = (API / "services" / "devotions_catalog.py").read_text()
    for banned in ("AsyncSession", "record_", "log_event", "mark_offered", "sessionStorage", "streak"):
        assert banned not in src


# ── The real stream path ────────────────────────────────────────────────────

async def _system_for(tradition, **kw) -> str:
    captured: dict = {}

    @asynccontextmanager
    async def _fake(**kwargs):
        captured.update(kwargs)

        class _S:
            def __aiter__(self):
                return self._it()

            async def _it(self):
                return
                yield

            async def get_final_message(self):
                m = MagicMock()
                m.stop_reason = "end_turn"
                m.content = []
                m.usage = MagicMock(input_tokens=1, output_tokens=1,
                                    cache_creation_input_tokens=0, cache_read_input_tokens=0)
                return m
        yield _S()

    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for _ in ai_service.stream_tutor_response(
            config=_config(tradition), subject=Subject.morning_time, history=[], child_message="[START]", **kw,
        ):
            pass
    import json
    return json.dumps(captured.get("system", []))


@pytest.mark.asyncio
async def test_a_real_turn_carries_the_angelus_and_novena_for_a_catholic_and_nothing_for_a_baptist():
    kw = dict(local_hour=12, time_of_day="afternoon", local_date=DEC_20)
    cath = await _system_for("Catholic", **kw)
    assert "Behold the handmaid of the Lord" in cath and "Novena in Preparation for Christmas" in cath
    bap = await _system_for("Baptist", **kw)
    assert "handmaid of the Lord" not in bap and "catholic_devotions" not in bap
    assert "catholic_devotions" not in await _system_for("Catholic")  # no clock sent: as before
