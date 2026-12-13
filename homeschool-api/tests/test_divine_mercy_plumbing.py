"""Plumbing for the two Divine Mercy deliverables (the Chaplet and the complete
nine-day Novena), kept apart. No Divine Mercy text ships: both catalog entries are
empty until a reuse basis is recorded. These tests use sample placeholder text,
clearly not a prayer, to prove the gates that will hold when real text lands."""
from __future__ import annotations

import subprocess
from datetime import date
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


async def _prompt(tradition="Catholic", subject=Subject.morning_time, locale="en", track=True):
    return await _build_subject_prompt(_config(tradition, subject, track), subject, locale=locale)


@pytest.fixture
def both_cleared(monkeypatch):
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_chaplet", {"text": SAMPLE_CHAPLET, "permission": PERMISSION})
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_novena", {"text": SAMPLE_NOVENA, "basis": BASIS})


def test_both_deliverables_ship_empty_and_nothing_is_offered():
    assert dc.DIVINE_MERCY == {}
    assert dc.DIVINE_MERCY_KEYS == ("divine_mercy_chaplet", "divine_mercy_novena")
    note = dc.devotions_note("Catholic", "en", None, None, None)
    assert note == "" and "ivine" not in note


@pytest.mark.asyncio
async def test_a_cleared_sample_is_offered_only_for_catholic_selection_and_saints_in_the_plan(both_cleared):
    for subject in (Subject.morning_time, Subject.saints):
        out = await _prompt("Catholic", subject)
        assert SAMPLE_CHAPLET in out and SAMPLE_NOVENA in out, subject
    assert SAMPLE_CHAPLET not in await _prompt("Baptist")             # selection gate
    assert SAMPLE_CHAPLET not in await _prompt("Catholic", track=False)  # Saints not in the plan
    assert SAMPLE_CHAPLET not in await _prompt("Catholic", Subject.history)  # eligible subjects only
    assert SAMPLE_CHAPLET not in await _prompt("Catholic", Subject.mathematics)


@pytest.mark.asyncio
async def test_no_english_text_in_a_spanish_session(both_cleared):
    out = await _prompt("Catholic", locale="es")
    assert SAMPLE_CHAPLET not in out and SAMPLE_NOVENA not in out


def test_it_is_an_invitation_and_never_asks_for_private_intentions(both_cleared):
    note = dc.devotions_note("Catholic", "en", None, None, date(2026, 6, 1))
    assert "may be offered once, as an invitation" in note
    assert "Never ask the child what they are praying for" in note
    for must in ("never promise that a prayer will bring any result", "never count prayers or days",
                 "never ask whether they prayed", "Invite, never pressure"):
        assert must.lower() in note.lower().replace("you never ask whether", "never ask whether"), must


@pytest.mark.parametrize("entry", [
    {"text": SAMPLE_CHAPLET},                                                            # no record
    {"text": SAMPLE_CHAPLET, "permission": {**PERMISSION, "scope": ""}},                 # permission missing a field
    {"text": SAMPLE_CHAPLET, "permission": {k: v for k, v in PERMISSION.items() if k != "reference"}},
    {"text": SAMPLE_CHAPLET, "basis": {**BASIS, "notice": ""}},                          # basis missing a field
    {"text": SAMPLE_CHAPLET, "basis": {k: v for k, v in BASIS.items() if k != "url"}},
    {"text": " ", "permission": PERMISSION},                                             # no text
    {"permission": PERMISSION},
])
def test_an_incomplete_record_is_never_served(monkeypatch, entry):
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_chaplet", entry)
    assert SAMPLE_CHAPLET not in dc.devotions_note("Catholic", "en", 12, None, date(2026, 6, 1))


def test_an_unknown_key_is_never_served(monkeypatch):
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_other", {"text": SAMPLE_CHAPLET, "permission": PERMISSION})
    assert SAMPLE_CHAPLET not in dc.devotions_note("Catholic", "en", 12, None, date(2026, 6, 1))


def test_the_chaplet_never_satisfies_the_novena_and_the_reverse(monkeypatch):
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_chaplet", {"text": SAMPLE_CHAPLET, "permission": PERMISSION})
    note = dc.devotions_note("Catholic", "en", None, None, date(2026, 6, 1))
    assert SAMPLE_CHAPLET in note and "divine mercy novena" not in note and SAMPLE_NOVENA not in note
    monkeypatch.delitem(dc.DIVINE_MERCY, "divine_mercy_chaplet")
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_novena", {"text": SAMPLE_NOVENA, "basis": BASIS})
    note = dc.devotions_note("Catholic", "en", None, None, date(2026, 6, 1))
    assert SAMPLE_NOVENA in note and "divine mercy chaplet" not in note and SAMPLE_CHAPLET not in note


def test_the_credit_names_its_basis_and_never_claims_a_grant_that_is_not_there(monkeypatch):
    monkeypatch.setitem(dc.DIVINE_MERCY, "divine_mercy_novena", {"text": SAMPLE_NOVENA, "basis": BASIS})
    note = dc.devotions_note("Catholic", "en", None, None, date(2026, 6, 1))
    assert "https://example.invalid/sample" in note and "used with permission" not in note


def test_no_unresolved_divine_mercy_wording_is_in_any_tracked_file():
    """Sources are cited, never quoted, until a basis is recorded. Fragments are built
    from pieces so this file does not contain them."""
    fragments = ["Holy " + "Mighty One", "Holy " + "Omnipotent", "dearly " + "beloved Son", "sorrowful " + "passion of Jesus",
                 "Most Compassionate " + "Heart", "most sorrowful " + "passion", "fount of " + "mercy for us"]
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
