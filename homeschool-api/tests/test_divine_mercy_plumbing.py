"""Plumbing for the two Divine Mercy deliverables (the Chaplet and the complete
nine-day Novena), kept apart. The Chaplet entry is the 1958 edition recorded in
ATTRIBUTIONS; the Novena entry is EMPTY until a reuse basis is recorded. These tests use
sample placeholder text, clearly not a prayer, to prove the gates for both."""
from __future__ import annotations

import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from models.schemas import GradeStage, SessionConfig, Subject
from services import devotions_catalog as dc
from services.ai_service import _build_subject_prompt

API = Path(__file__).resolve().parents[1]
REPO = API.parent
SAMPLE_CHAPLET = "SAMPLE CHAPLET PLACEHOLDER (not a prayer)"
SAMPLE_NOVENA = "SAMPLE NOVENA PLACEHOLDER (not a prayer)"
PERMISSION = dict(grantor="Sample Grantor", date="2027-01-01", scope="sample scope", reference="SAMPLE-1")
BASIS = {f: f"sample {f}" for f in dc.ATTRIBUTION_FIELDS} | {"url": "https://example.invalid/sample"}


def _config(tradition="Catholic", subject=Subject.morning_time, track=True):
    subjects = [subject] + ([Subject.saints] if track and subject != Subject.saints else [])
    return SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery,
                         subjects=subjects, faith_tradition=tradition)


GOOD_FRIDAY_2026 = date(2026, 4, 3)  # Easter 2026 is April 5


async def _prompt(tradition="Catholic", subject=Subject.morning_time, locale="en", track=True, today=GOOD_FRIDAY_2026):
    return await _build_subject_prompt(_config(tradition, subject, track), subject, locale=locale, local_date=today)


@pytest.fixture
def samples(monkeypatch):
    """Both deliverables present as sample entries: the Chaplet by a permission record, the Novena by a basis record."""
    monkeypatch.setattr(dc, "DIVINE_MERCY", {
        "divine_mercy_chaplet": {"text": SAMPLE_CHAPLET, "permission": PERMISSION},
        "divine_mercy_novena": {"text": SAMPLE_NOVENA, "basis": BASIS},
    })


@pytest.fixture
def empty(monkeypatch):
    monkeypatch.setattr(dc, "DIVINE_MERCY", {})


def test_the_chaplet_is_the_recorded_1958_edition_and_the_novena_is_empty():
    assert dc.DIVINE_MERCY_KEYS == ("divine_mercy_chaplet", "divine_mercy_novena")
    assert set(dc.DIVINE_MERCY) == {"divine_mercy_chaplet"}
    entry = dc.DIVINE_MERCY["divine_mercy_chaplet"]
    assert dc._has_basis(entry) and entry["basis"] is dc.ATTRIBUTIONS["divine_mercy_chaplet"]
    assert "jesus-christ-king-of-mercy-1958" in entry["basis"]["url"] and "1958" in entry["basis"]["edition"]
    for line in ("Through the most sorrowful passion of Jesus, have mercy on us and on the whole world.",
                 "Holy God, Holy Omnipotent, Holy Immortal, have mercy on us and on the world.",
                 "Eternal Father, I offer Thee the Body and Blood, Soul and Divinity of Thy Most Beloved Son,"):
        assert line in entry["text"]
    assert "ond" not in entry["text"].split() and "(10 times)" in entry["text"]


def test_both_empty_offers_nothing_selected_displayed_spoken_or_injected(empty):
    assert dc._divine_mercy_offers("en", GOOD_FRIDAY_2026) == []                  # selected
    assert "ivine" not in dc.devotions_note("Catholic", "en", None, None, GOOD_FRIDAY_2026)  # displayed
    assert "ivine" not in dc.daily_prayer_override("Catholic", "en", 9, "opening")  # spoken path (daily prayer)
    assert dc.devotions_note("Catholic", "en", None, None, None) == ""            # no clock: block absent


@pytest.mark.asyncio
async def test_the_chaplet_is_offered_only_for_catholic_selection_and_saints_in_the_plan():
    for subject in (Subject.morning_time, Subject.saints):
        assert "Holy Omnipotent" in await _prompt("Catholic", subject), subject
    assert "Holy Omnipotent" not in await _prompt("Baptist")
    assert "Holy Omnipotent" not in await _prompt("Catholic", track=False)
    assert "Holy Omnipotent" not in await _prompt("Catholic", Subject.history)
    assert "Holy Omnipotent" not in await _prompt("Catholic", Subject.mathematics)
    assert "Holy Omnipotent" not in await _prompt("Catholic", locale="es")        # no English in Spanish


@pytest.mark.asyncio
async def test_a_cleared_sample_novena_is_offered_only_inside_its_window_and_the_same_gates(samples):
    for subject in (Subject.morning_time, Subject.saints):
        assert SAMPLE_NOVENA in await _prompt("Catholic", subject), subject
    assert SAMPLE_NOVENA not in await _prompt("Baptist")
    assert SAMPLE_NOVENA not in await _prompt("Catholic", track=False)
    assert SAMPLE_NOVENA not in await _prompt("Catholic", Subject.history)
    assert SAMPLE_NOVENA not in await _prompt("Catholic", locale="es")
    assert SAMPLE_NOVENA not in await _prompt("Catholic", today=date(2026, 4, 12))
    assert SAMPLE_NOVENA not in await _prompt("Catholic", today=date(2026, 4, 2))


def test_the_novena_window_is_good_friday_through_the_saturday_before_divine_mercy_sunday():
    easter = {2026: date(2026, 4, 5), 2027: date(2027, 3, 28), 2028: date(2028, 4, 16)}
    for year, e in easter.items():
        assert dc._easter(year) == e
        days = [dc.divine_mercy_novena_day(e + timedelta(days=d)) for d in range(-3, 9)]
        assert days == [None, 1, 2, 3, 4, 5, 6, 7, 8, 9, None, None], (year, days)
    assert dc.divine_mercy_novena_day(None) is None


def test_it_is_an_invitation_and_never_asks_for_private_intentions(samples):
    note = dc.devotions_note("Catholic", "en", None, None, GOOD_FRIDAY_2026)
    assert "may be offered once, as an invitation" in note
    assert "Never ask the child what they are praying for" in note
    assert "it says day 1 of nine" in note
    flat = note.lower()
    for must in ("never promise that a prayer will bring any result", "never count prayers or days",
                 "never ask whether they prayed", "invite, never pressure"):
        assert must in flat.replace("you never ask whether", "never ask whether"), must


@pytest.mark.parametrize("key", ["divine_mercy_chaplet", "divine_mercy_novena"])
@pytest.mark.parametrize("entry", [
    {"text": SAMPLE_CHAPLET},
    {"text": SAMPLE_CHAPLET, "permission": {**PERMISSION, "scope": ""}},
    {"text": SAMPLE_CHAPLET, "permission": {k: v for k, v in PERMISSION.items() if k != "reference"}},
    {"text": SAMPLE_CHAPLET, "basis": {**BASIS, "notice": ""}},
    {"text": SAMPLE_CHAPLET, "basis": {k: v for k, v in BASIS.items() if k != "url"}},
    {"text": " ", "permission": PERMISSION},
    {"permission": PERMISSION},
])
@pytest.mark.asyncio
async def test_an_incomplete_record_is_never_selected_displayed_spoken_or_injected(monkeypatch, key, entry):
    monkeypatch.setattr(dc, "DIVINE_MERCY", {key: entry})
    assert dc._divine_mercy_offers("en", GOOD_FRIDAY_2026) == []                                  # selected
    assert SAMPLE_CHAPLET not in dc.devotions_note("Catholic", "en", 12, None, GOOD_FRIDAY_2026)  # displayed
    assert SAMPLE_CHAPLET not in await _prompt("Catholic")                                        # injected into the prompt
    assert SAMPLE_CHAPLET not in dc.daily_prayer_override("Catholic", "en", 9, "opening")         # spoken path (daily prayer)


def test_an_unknown_key_is_never_served(monkeypatch):
    monkeypatch.setattr(dc, "DIVINE_MERCY", {"divine_mercy_other": {"text": SAMPLE_CHAPLET, "permission": PERMISSION}})
    assert SAMPLE_CHAPLET not in dc.devotions_note("Catholic", "en", 12, None, GOOD_FRIDAY_2026)


def test_the_chaplet_never_satisfies_the_novena_and_the_reverse(monkeypatch):
    monkeypatch.setattr(dc, "DIVINE_MERCY", {"divine_mercy_chaplet": {"text": SAMPLE_CHAPLET, "permission": PERMISSION}})
    note = dc.devotions_note("Catholic", "en", None, None, GOOD_FRIDAY_2026)
    assert SAMPLE_CHAPLET in note and "divine mercy novena" not in note and SAMPLE_NOVENA not in note
    monkeypatch.setattr(dc, "DIVINE_MERCY", {"divine_mercy_novena": {"text": SAMPLE_NOVENA, "basis": BASIS}})
    note = dc.devotions_note("Catholic", "en", None, None, GOOD_FRIDAY_2026)
    assert SAMPLE_NOVENA in note and "divine mercy chaplet" not in note and SAMPLE_CHAPLET not in note


def test_the_credit_names_its_basis_and_never_claims_a_grant_that_is_not_there(monkeypatch):
    monkeypatch.setattr(dc, "DIVINE_MERCY", {"divine_mercy_novena": {"text": SAMPLE_NOVENA, "basis": BASIS}})
    note = dc.devotions_note("Catholic", "en", None, None, GOOD_FRIDAY_2026)
    assert "https://example.invalid/sample" in note and "used with permission" not in note


def test_the_voice_path_is_the_existing_one():
    """Spoken lines come from the model's reply through the existing /tutor/speak path in Bede's own voice;
    the devotions module adds no audio, speech or voice of its own."""
    src = (API / "services" / "devotions_catalog.py").read_text().lower()
    for banned in ("speechsynthesis", "tts", "synthesize", "/tutor/speak", "audio", "import requests", "httpx"):
        assert banned not in src, banned


def test_the_marian_1987_wording_is_in_no_tracked_file():
    """That edition is not cleared. Sources are cited, never quoted. Fragments are built from pieces so this
    file does not contain them."""
    fragments = ["Holy " + "Mighty One", "dearly " + "beloved Son", "Most Compassionate " + "Heart",
                 "fount of " + "mercy for us", "the sake of His " + "sorrowful Passion"]
    files = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\n")
    me = Path(__file__).relative_to(REPO).as_posix()
    hits = []
    for f in files:
        if not f.endswith((".py", ".md", ".json", ".ts", ".tsx", ".txt", ".html")) or f == me:
            continue
        try:
            text = (REPO / f).read_text(errors="ignore")
        except OSError:
            continue
        hits += [(f, frag) for frag in fragments if frag.lower() in text.lower()]
    assert not hits, hits


def test_without_a_clock_the_block_stays_absent_even_with_the_chaplet_bundled():
    assert dc.DIVINE_MERCY  # the Chaplet is bundled
    assert dc.devotions_note("Catholic", "en", None, None, None) == ""


def test_the_offer_list_itself_is_empty_in_spanish(samples):
    assert dc._divine_mercy_offers("es", GOOD_FRIDAY_2026) == []
    assert dc._divine_mercy_offers("en", GOOD_FRIDAY_2026) != []
