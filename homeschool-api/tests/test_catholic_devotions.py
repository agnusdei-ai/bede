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


def _config(tradition, subject=Subject.morning_time, track=True, **kw):
    """track=True puts Saints & Catechism in the saved plan (the Catholic track)."""
    subjects = [subject] + ([Subject.saints] if track and subject != Subject.saints else [])
    return SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                         subjects=subjects, faith_tradition=tradition, **kw)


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
    for m in ("Baptism in the Jordan", "wedding at Cana", "Transfiguration", "institution of the Eucharist"):
        assert m in dc.ROSARY_GUIDE  # Luminous: guidance in our own words, Rosarium Virginis Mariae 21
    assert "own words only" in dc.ROSARY_GUIDE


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
    # The unasked invitation is Morning Time and Saints only. Scripture also carries
    # the verified words for a request (<prayers_on_request>, owner 2026-12-13),
    # so it is read without that block.
    out = (await _prompt("Catholic", subject, local_hour=12, local_date=DEC_20)).split("<prayers_on_request>")[0]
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

async def _system_for(tradition, track=True, **kw) -> str:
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
            config=_config(tradition, track=track), subject=Subject.morning_time, history=[], child_message="[START]", **kw,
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


# ── Litanies (Lings 1899, mechanically copied) ──────────────────────────────

def test_the_litanies_are_the_books_text_and_filed_in_the_books_months():
    from services.devotions_litanies import LITANIES
    assert set(LITANIES) == set(dc.LITANY_MONTHS.values()) == set(dc.LITANY_TITLES)
    assert dc.LITANY_MONTHS == {1: "holy_name", 5: "loreto", 6: "sacred_heart"}
    for key, phrases in {
        "loreto": ("Holy Virgin of virgins, Pray for us.", "Queen of the most holy Rosary, Pray for us.", "Through the same Christ Our Lord. Amen."),
        "holy_name": ("Jesus, king of glory, Have mercy on us.", "Through Thy nativity, Deliver us, O Jesus.", "Christ, Our Lord. Amen."),
        "sacred_heart": ("Heart of Jesus, hypostatically united with the Word of God", "Holy Ghost. Amen."),
    }.items():
        for p in phrases:
            assert p in LITANIES[key], (key, p)
        assert "_" not in LITANIES[key] and "\u2010" not in LITANIES[key]


@pytest.mark.parametrize("month,key", [(1, "holy_name"), (5, "loreto"), (6, "sacred_heart")])
def test_a_litany_appears_only_in_its_month_and_only_in_english(month, key):
    from services.devotions_litanies import LITANIES
    d = date(2026, month, 10)
    assert LITANIES[key] in dc.devotions_note("Catholic", "en", None, None, d)
    assert LITANIES[key].split("\n")[9] not in dc.devotions_note("Catholic", "es", None, None, d)
    for other in (2, 3, 4, 7, 8, 9, 10, 11):
        assert LITANIES[key] not in dc.devotions_note("Catholic", "en", None, None, date(2026, other, 10))
    assert dc.devotions_note("Baptist", "en", 12, "afternoon", d) == ""


# ── Opening and closing prayer follow the child's hour (Catholic only) ──────

def _pos(tradition, subject, hour, locale="en", subjects=None):
    cfg = SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                        subjects=subjects or [Subject.morning_time, Subject.mathematics, Subject.saints],
                        faith_tradition=tradition)
    return _session_position_note(cfg, subject, locale=locale, today=DEC_20, local_hour=hour)


@pytest.mark.parametrize("tradition", [None, "", "Baptist", "Orthodox", "Non-Catholic"])
def test_other_families_get_the_existing_prayer_byte_for_byte(tradition):
    for subject in (Subject.morning_time, Subject.saints):
        assert _pos(tradition, subject, 12) == _pos(tradition, subject, None)
        assert "handmaid of the Lord" not in _pos(tradition, subject, 12)


def test_a_catholic_morning_time_opening_follows_the_hour_and_the_closing_is_the_evening_prayer():
    assert "Behold the handmaid of the Lord" in _pos("Catholic", Subject.morning_time, 12)
    assert "We fly to thy patronage" in _pos("Catholic", Subject.morning_time, 8)
    assert "Remember, O most gracious Virgin Mary" in _pos("Catholic", Subject.morning_time, 15)
    last = _pos("Catholic", Subject.saints, 8)
    assert "Hail, holy Queen" in last and "closing" in last and "Hail, holy Queen" not in _pos("Catholic", Subject.morning_time, 8)


def test_with_no_hour_a_catholic_family_keeps_exactly_the_existing_prayer():
    for subject in (Subject.morning_time, Subject.saints):
        assert _pos("Catholic", subject, None) == _pos("Baptist", subject, None)


def test_no_other_subject_changes_even_for_a_catholic():
    cfg_subjects = [Subject.mathematics, Subject.scripture, Subject.latin, Subject.saints]
    for subject in cfg_subjects[:3]:
        assert _pos("Catholic", subject, 12, subjects=cfg_subjects) == _pos("Baptist", subject, 12, subjects=cfg_subjects)


def test_a_spanish_session_never_receives_english_prayer_text():
    from services import prayer_catalog
    english = [d["text_en"] for d in dc.DEVOTIONS.values()] + [
        e["text_en"] for e in prayer_catalog._COLLECTION if e["title"] in ("Hail Mary", "The Memorare")]
    for hour in (6, 8, 12, 15, 18, 22):
        for subject in (Subject.morning_time, Subject.saints):
            for note in (_pos("Catholic", subject, hour, "es"),
                         dc.devotions_note("Catholic", "es", hour, None, DEC_20)):
                for e in english:
                    assert e[:60] not in note
    assert "Dios te salve, María" in _pos("Catholic", Subject.morning_time, 12, "es")


def test_when_the_prayer_is_already_the_opening_it_is_not_offered_twice():
    cfg = SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                        subjects=[Subject.morning_time, Subject.mathematics, Subject.saints], faith_tradition="Catholic")
    import asyncio
    full = asyncio.run(_build_subject_prompt(cfg, Subject.morning_time, local_hour=12, local_date=DEC_20))
    assert full.count("Behold the handmaid of the Lord") == 1
    assert "Novena in Preparation for Christmas" in full


@pytest.mark.asyncio
async def test_a_real_first_turn_opens_with_the_hours_prayer_for_a_catholic_only():
    kw = dict(local_hour=12, time_of_day="afternoon", local_date=DEC_20)
    assert "Today's opening prayer is the \\\"The Angelus Domini" in await _system_for("Catholic", **kw)
    assert "The Angelus Domini" not in await _system_for("Baptist", **kw)


# ── Reference-only sources: listed, never bundled ───────────────────────────

def test_reference_sources_are_links_only_with_a_stated_reuse_status():
    assert dc.REFERENCES and dc.REFERENCE_STATUSES == ("established basis", "permission required", "unresolved")
    for r in dc.REFERENCES:
        assert set(r) - {"blocker"} == {"prayer", "language", "title", "publisher", "url", "reuse"}
        assert r["reuse"] in dc.REFERENCE_STATUSES and r["url"].startswith("https://")
        assert r["language"] in ("en", "es")
    # a reference with an established basis that is still not bundled must say why
    for r in dc.REFERENCES:
        assert r["reuse"] != "established basis" or r.get("blocker")


@pytest.mark.parametrize("locale", ["en", "es"])
def test_no_reference_source_wording_or_link_reaches_a_prompt(locale):
    for month in (1, 5, 6, 12):
        for hour in (6, 9, 12, 15, 18, 22):
            note = dc.devotions_note("Catholic", locale, hour, None, date(2026, month, 18))
            note += dc.daily_prayer_override("Catholic", locale, hour, "opening")
            for r in dc.REFERENCES:
                assert r["url"] not in note and r["publisher"] not in note
            for phrase in ("Bajo tu amparo", "Dios te salve, Reina", "Sacred Heart of Jesus, I place all my trust",
                           "Jesus most merciful, in early infancy"):
                assert phrase not in note


# ── Both conditions: the track is Catholic AND the selection is Catholic ────
#
# track = Saints & Catechism is in the saved plan; selection = faith_tradition.
# Every case is compared with a baseline built with the devotions feature
# absent (both entry points patched to return nothing), not just "no marker".

ALL = [Subject.morning_time, Subject.mathematics, Subject.saints, Subject.scripture, Subject.latin, Subject.greek]
NO_SAINTS = [s for s in ALL if s != Subject.saints]


def _cfg(tradition, subjects):
    return SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                         subjects=subjects, faith_tradition=tradition)


async def _both(tradition, subjects, subject, locale="en"):
    """(real prompt, baseline prompt with the feature absent), same inputs."""
    kw = dict(local_hour=12, time_of_day="afternoon", local_date=DEC_20, locale=locale)
    real = await _build_subject_prompt(_cfg(tradition, subjects), subject, **kw)
    with patch.object(ai_service, "_devotions_note", lambda *a, **k: ""), \
            patch.object(ai_service, "_daily_prayer_override", lambda *a, **k: ""):
        base = await _build_subject_prompt(_cfg(tradition, subjects), subject, **kw)
    return real, base


@pytest.mark.parametrize("subject", [Subject.morning_time, Subject.saints])
@pytest.mark.asyncio
async def test_case_1_track_yes_selection_yes_devotions_appear(subject):
    real, base = await _both("Catholic", ALL, subject)
    assert real != base and "<catholic_devotions>" in real


@pytest.mark.parametrize("tradition", ["Baptist", "Orthodox", "Protestant", "Non-denominational Christian",
                                       "Non-Catholic", "former Catholic", "", None])
@pytest.mark.parametrize("subject", [Subject.morning_time, Subject.saints])
@pytest.mark.asyncio
async def test_case_2_track_yes_selection_no_is_byte_for_byte_the_baseline(tradition, subject):
    real, base = await _both(tradition, ALL, subject)
    assert real == base


@pytest.mark.parametrize("tradition", ["Catholic", "Roman Catholic"])
@pytest.mark.parametrize("subject", [Subject.morning_time, Subject.mathematics, Subject.scripture])
@pytest.mark.asyncio
async def test_case_3_a_catholic_selection_alone_enables_nothing(tradition, subject):
    real, base = await _both(tradition, NO_SAINTS, subject)
    assert real == base and "catholic_devotions" not in real


@pytest.mark.parametrize("subjects", [NO_SAINTS, [Subject.morning_time]])
@pytest.mark.asyncio
async def test_case_4_neither_is_byte_for_byte_the_baseline(subjects):
    for tradition in (None, "Baptist"):
        real, base = await _both(tradition, subjects, Subject.morning_time)
        assert real == base


@pytest.mark.asyncio
async def test_the_opening_and_closing_prayer_need_both_too():
    for tradition, subjects in (("Catholic", NO_SAINTS), ("Baptist", ALL), (None, NO_SAINTS)):
        cfg = _cfg(tradition, subjects)
        real = _session_position_note(cfg, Subject.morning_time, today=DEC_20, local_hour=12)
        assert real == _session_position_note(cfg, Subject.morning_time, today=DEC_20, local_hour=None)
        assert "handmaid of the Lord" not in real
    on = _cfg("Catholic", [Subject.saints])  # saints first and last: both prayers by the hour
    note = ai_service._time_of_day_prayer(on, Subject.saints, "en", 12, "opening")
    assert "Behold the handmaid of the Lord" in note
    assert ai_service._time_of_day_prayer(_cfg("Catholic", NO_SAINTS), Subject.morning_time, "en", 12, "opening") == ""


@pytest.mark.asyncio
async def test_a_real_turn_needs_both():
    kw = dict(local_hour=12, time_of_day="afternoon", local_date=DEC_20)
    assert "Behold the handmaid" in await _system_for("Catholic", **kw)
    assert "Behold the handmaid" not in await _system_for("Catholic", track=False, **kw)
    assert "Behold the handmaid" not in await _system_for("Baptist", **kw)


@pytest.mark.asyncio
async def test_the_demo_has_every_subject_so_the_selection_decides():
    import routers.tutor as tutor_module
    demo = await tutor_module._demo_session_config()  # the real demo plan
    assert Subject.saints in demo.subjects
    kw = dict(local_hour=12, time_of_day="afternoon", local_date=DEC_20)

    async def both(tradition):
        cfg = demo.model_copy(update={"faith_tradition": tradition})
        real = await _build_subject_prompt(cfg, Subject.morning_time, **kw)
        with patch.object(ai_service, "_devotions_note", lambda *a, **k: ""), \
                patch.object(ai_service, "_daily_prayer_override", lambda *a, **k: ""):
            return real, await _build_subject_prompt(cfg, Subject.morning_time, **kw)

    cath, base = await both("Catholic")
    assert cath != base and "<catholic_devotions>" in cath
    for tradition in (None, "Baptist", "Non-Catholic", "Orthodox"):
        real, base = await both(tradition)
        assert real == base


# ── Spanish text only ever arrives with its record ──────────────────────────

def test_no_spanish_text_is_bundled_without_a_complete_record():
    assert dc.SPANISH_DEVOTIONS == {}, "nothing Spanish is bundled yet"
    for key, entry in dc.SPANISH_DEVOTIONS.items():
        assert key in dc.DEVOTIONS and dc._spanish_entry_complete(entry)
    assert "text_es" not in {k for d in dc.DEVOTIONS.values() for k in d}


def test_a_spanish_entry_is_served_only_with_all_record_fields(monkeypatch):
    rec = dict(translator="T", credentials="C", reviewer="R", date="2027-01-01", rights="assignment")
    monkeypatch.setitem(dc.SPANISH_DEVOTIONS, "salve_regina", {"text": "texto revisado"})
    assert dc._resolve("salve_regina", "es") is None
    monkeypatch.setitem(dc.SPANISH_DEVOTIONS, "salve_regina", {"text": "texto revisado", "record": {**rec, "rights": ""}})
    assert dc._resolve("salve_regina", "es") is None
    monkeypatch.setitem(dc.SPANISH_DEVOTIONS, "salve_regina", {"text": "texto revisado", "record": rec})
    assert dc._resolve("salve_regina", "es")[2] == "texto revisado"
    assert dc._resolve("salve_regina", "en")[2] == dc.DEVOTIONS["salve_regina"]["text_en"]


# ── Divine Mercy: bundled only with a complete basis or permission record ───

def test_every_bundled_divine_mercy_entry_carries_a_complete_record():
    for entry in dc.DIVINE_MERCY.values():
        assert dc._permitted(entry) or dc._has_basis(entry)


def test_a_divine_mercy_entry_is_served_only_with_all_four_permission_fields(monkeypatch):
    perm = dict(grantor="Marian Fathers", date="2027-01-01", scope="app, English", reference="REQ-1")
    args = ("Catholic", "en", 12, None, DEC_20)
    monkeypatch.setattr(dc, "DIVINE_MERCY", {})
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_chaplet", {"text": "CHAPLET TEXT"})
    assert "CHAPLET TEXT" not in dc.devotions_note(*args)
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_chaplet", {"text": "CHAPLET TEXT", "permission": {**perm, "scope": ""}})
    assert "CHAPLET TEXT" not in dc.devotions_note(*args)
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_chaplet", {"text": "CHAPLET TEXT", "permission": perm})
    assert "CHAPLET TEXT" in dc.devotions_note(*args)
    assert "CHAPLET TEXT" not in dc.devotions_note("Catholic", "es", 12, None, DEC_20)
    assert "CHAPLET TEXT" not in dc.devotions_note("Baptist", "en", 12, None, DEC_20)


# ── Sacred Heart and Holy Name novenas (Lasance 1904, two scans) ────────────

def test_the_novenas_are_the_books_cleaned_text_and_carry_no_ocr_artefacts():
    from services.devotions_litanies import NOVENAS
    assert set(NOVENAS) == set(dc.NOVENA_TITLES)
    sh, hn = NOVENAS["sacred_heart_novena"], NOVENAS["holy_name_novena"]
    for p in ("Divine Jesus, Who hast said:", "an inexhaustible source of all graces and merits",
              "through which God communicates Himself", "[here mention the request]", "a look of mercy",
              "a pressing motive for granting my petition", "for ever and ever. Amen."):
        assert p in sh, p
    for p in ("O MERCIFUL Jesus! Who didst in Thy early infancy", "the joy of heaven, the terror of hell",
              "mercifully grant us all the petitions of this novena.", "O Mary ever Virgin", "at the hour of death. Amen."):
        assert p in hn, p
    for text in (sh, hn):
        for bad in ("loo)", "Hea;", "rnoti", "ani mated", "communi ", "wTith", " * ", "..", "fcr ", "mdy ", "Thoit", "-we"):
            assert bad not in text, bad


@pytest.mark.parametrize("d,day", [
    (date(2026, 6, 2), None), (date(2026, 6, 3), 1), (date(2026, 6, 11), 9), (date(2026, 6, 12), None),
    (date(2025, 6, 17), None), (date(2025, 6, 18), 1), (date(2025, 6, 26), 9), (date(2025, 6, 27), None),
    (date(2026, 12, 20), None)])
def test_the_sacred_heart_novena_is_the_nine_days_before_the_feast(d, day):
    assert dc.sacred_heart_novena_day(d) == day  # feast = Friday after the octave of Corpus Christi = Easter + 68


@pytest.mark.parametrize("d,day", [
    (date(2026, 12, 24), None), (date(2026, 12, 25), 1), (date(2026, 12, 31), 7), (date(2027, 1, 1), 8),
    (date(2027, 1, 2), 9), (date(2027, 1, 3), None), (date(2026, 6, 5), None)])
def test_the_holy_name_novena_is_december_25_to_january_2(d, day):
    assert dc.holy_name_novena_day(d) == day


def test_the_novenas_follow_the_device_date_only_and_never_reach_spanish_or_other_families():
    from services.devotions_litanies import NOVENAS
    june, dec = date(2026, 6, 5), date(2026, 12, 28)
    assert NOVENAS["sacred_heart_novena"] in dc.devotions_note("Catholic", "en", None, None, june)
    assert NOVENAS["holy_name_novena"] in dc.devotions_note("Catholic", "en", None, None, dec)
    assert dc.devotions_note("Catholic", "en", None, None, None) == ""
    for tradition, locale in (("Catholic", "es"), ("Baptist", "en"), (None, "en")):
        for d in (june, dec):
            note = dc.devotions_note(tradition, locale, 12, None, d)
            assert "Divine Jesus, Who hast said" not in note and "O MERCIFUL Jesus!" not in note
    assert "name their own intention silently" in dc.devotions_note("Catholic", "en", None, None, june)


@pytest.mark.asyncio
async def test_a_real_turn_carries_a_novena_only_for_catholic_plus_saints():
    # The unasked invitation only; the words for a request are for every family.
    kw = dict(local_hour=12, time_of_day="afternoon", local_date=date(2026, 6, 5))

    def offered(system):
        return "<catholic_devotions>" in system and "Divine Jesus, Who hast said" in \
            system.split("<catholic_devotions>")[1].split("</catholic_devotions>")[0]
    assert offered(await _system_for("Catholic", **kw))
    assert not offered(await _system_for("Catholic", track=False, **kw))
    assert not offered(await _system_for("Baptist", **kw))


# ── Attribution records ─────────────────────────────────────────────────────

def _bundled_keys():
    from services.devotions_litanies import LITANIES, NOVENAS
    return set(dc.DEVOTIONS) | set(LITANIES) | set(NOVENAS) | set(dc.DIVINE_MERCY) | set(dc.ON_REQUEST_ONLY)


def test_every_bundled_text_has_a_complete_attribution_record():
    assert set(dc.ATTRIBUTIONS) == _bundled_keys()
    for key, rec in dc.ATTRIBUTIONS.items():
        for field in dc.ATTRIBUTION_FIELDS:
            assert str(rec.get(field, "")).strip(), f"{key} lacks {field}"
        assert rec["url"].startswith("https://")
        assert any(w in rec["basis"].lower() for w in ("public domain", "bede's own words")), key
        assert "granted" not in rec["basis"].lower()


def test_the_notices_file_ships_and_lists_every_text():
    notices = (API / "third_party" / "CATHOLIC_DEVOTIONS_SOURCES.md").read_text()
    for key, rec in dc.ATTRIBUTIONS.items():
        assert rec["title"] in notices and rec["url"] in notices and f"`{key}`" in notices
    assert "third_party" not in (API / ".dockerignore").read_text(), "the notices file must reach the image"
