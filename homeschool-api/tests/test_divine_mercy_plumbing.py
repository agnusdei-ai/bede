"""Plumbing for the two Divine Mercy deliverables (the Chaplet and the complete
nine-day Novena), kept apart. The Chaplet entry is the 1958 edition recorded in
ATTRIBUTIONS; the Novena entry is the "Divine Mercy Novena \u2014 daily intentions with the
Chaplet" (nine intentions in Bede's words, then that Chaplet). These tests use sample
placeholder text, clearly not a prayer, to prove the gates for both."""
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


def test_the_chaplet_is_the_recorded_1958_edition():
    assert dc.DIVINE_MERCY_KEYS == ("divine_mercy_chaplet", "divine_mercy_novena")
    assert set(dc.DIVINE_MERCY) == {"divine_mercy_chaplet", "divine_mercy_novena"}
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
    # The unasked INVITATION is gated. Leading it when asked is for every family
    # (<prayers_on_request>, tests/test_prayers_on_request.py), so only the
    # invitation block is read here.
    def offered(prompt):
        return "Holy Omnipotent" in prompt.split("<catholic_devotions>")[1].split("</catholic_devotions>")[0] \
            if "<catholic_devotions>" in prompt else False
    for subject in (Subject.morning_time, Subject.saints):
        assert offered(await _prompt("Catholic", subject)), subject
    assert not offered(await _prompt("Baptist"))
    assert not offered(await _prompt("Catholic", track=False))
    assert "Holy Omnipotent" not in await _prompt("Catholic", Subject.history)
    assert "Holy Omnipotent" not in await _prompt("Catholic", Subject.mathematics)
    assert "Holy Omnipotent" not in await _prompt("Catholic", locale="es")        # no English in Spanish


@pytest.mark.asyncio
async def test_a_cleared_sample_novena_is_offered_only_inside_its_window_and_the_same_gates(samples):
    # The unasked invitation only; the words for a request are for every family
    # (<prayers_on_request>, tests/test_prayers_on_request.py).
    async def offered(*a, **k):
        p = await _prompt(*a, **k)
        return "<catholic_devotions>" in p and SAMPLE_NOVENA in p.split("<catholic_devotions>")[1].split("</catholic_devotions>")[0]
    for subject in (Subject.morning_time, Subject.saints):
        assert await offered("Catholic", subject), subject
    assert not await offered("Baptist")
    assert not await offered("Catholic", track=False)
    assert SAMPLE_NOVENA not in await _prompt("Catholic", Subject.history)
    assert SAMPLE_NOVENA not in await _prompt("Catholic", locale="es")
    assert not await offered("Catholic", today=date(2026, 4, 12))
    assert not await offered("Catholic", today=date(2026, 4, 2))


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
    assert SAMPLE_CHAPLET in note and "divine mercy novena" not in note.lower() and SAMPLE_NOVENA not in note
    monkeypatch.setattr(dc, "DIVINE_MERCY", {"divine_mercy_novena": {"text": SAMPLE_NOVENA, "basis": BASIS}})
    note = dc.devotions_note("Catholic", "en", None, None, GOOD_FRIDAY_2026)
    assert SAMPLE_NOVENA in note and "divine mercy chaplet" not in note.lower() and SAMPLE_CHAPLET not in note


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
    """That edition (the Diary's 1987 English wording) is not used. Sources are cited, never quoted. Fragments are built from pieces so this
    file does not contain them."""
    fragments = ["Holy " + "Mighty One", "dearly " + "beloved Son", "Most Compassionate " + "Heart",
                 "fount of " + "mercy for us", "the sake of His " + "sorrowful Passion", "ocean of My " + "mercy", "abode of Your " + "Most", "bring to " + "Me all mankind"]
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


def test_a_spanish_offer_never_carries_an_english_entry(samples):
    for _, entry, _ in dc._divine_mercy_offers("es", GOOD_FRIDAY_2026):
        assert SAMPLE_CHAPLET not in entry["body"] and SAMPLE_NOVENA not in entry["body"]
    assert dc._divine_mercy_offers("en", GOOD_FRIDAY_2026) != []


# ── The structured novena: nine intentions in Bede's words, then the 1958 Chaplet ──

EXPECTED_INTENTIONS = (
    "all mankind, especially sinners", "priests and religious", "devout and faithful souls",
    "those who do not believe in God and those who do not yet know Jesus",
    "those who have separated themselves from the Church", "the meek and humble, and little children",
    "those who especially honor and trust God's mercy", "the souls in purgatory", "souls who have grown lukewarm",
)


def test_the_novena_is_nine_intentions_in_bedes_words_and_says_it_is_not_the_diary():
    assert dc._NOVENA_INTENTIONS == EXPECTED_INTENTIONS
    rec = dc.ATTRIBUTIONS["divine_mercy_novena"]
    assert "the Diary's own daily prayers are not included" in rec["edition"]
    assert "NOT the Diary's novena wording" in rec["basis"]
    assert "thedivinemercy.org" in rec["section"] and "saint-faustina.org" in rec["section"] and "usccb.org" in rec["section"]
    assert dc._has_basis(dc.DIVINE_MERCY["divine_mercy_novena"])


def test_each_day_gives_that_days_intention_then_the_chaplet_and_only_that_day():
    easter = date(2026, 4, 5)
    for n in range(1, 10):
        today = easter - timedelta(days=2) + timedelta(days=n - 1)
        note = dc.devotions_note("Catholic", "en", None, None, today)
        assert f"Day {n}: for {EXPECTED_INTENTIONS[n - 1]}" in note, n
        assert note.count("Day ") == 1, n                                     # only today's part
        assert "Through the most sorrowful passion of Jesus" in note          # the Chaplet follows
        assert f"day {n} of nine" in note and "not the Diary's own daily prayers" in note


def test_the_structured_novena_needs_the_chaplet_cleared_too(monkeypatch):
    only_novena = {"divine_mercy_novena": dc.DIVINE_MERCY["divine_mercy_novena"]}
    monkeypatch.setattr(dc, "DIVINE_MERCY", only_novena)
    assert dc._divine_mercy_offers("en", date(2026, 4, 3)) == []


def test_the_structured_novena_is_absent_in_spanish_and_outside_its_window():
    assert "Day 1" not in dc.devotions_note("Catholic", "es", None, None, date(2026, 4, 3))
    assert "Day " not in dc.devotions_note("Catholic", "en", None, None, date(2026, 4, 12))


def test_the_novena_carries_its_exact_label_and_is_never_called_the_diary():
    label = "Divine Mercy Novena \u2014 daily intentions with the Chaplet"
    assert dc.DIVINE_MERCY_LABELS["divine_mercy_novena"] == label
    assert dc.ATTRIBUTIONS["divine_mercy_novena"]["title"] == label
    note = dc.devotions_note("Catholic", "en", None, None, GOOD_FRIDAY_2026)
    assert f'The "{label}" may be offered once' in note
    assert "not the Diary's own daily prayers" in note
    assert "Diary" not in dc.DIVINE_MERCY_LABELS["divine_mercy_novena"]


# ── Spanish: translated by an AI agent at the owner's direction; served only once a reviewer is recorded ──
import copy


@pytest.fixture
def es_reviewed(monkeypatch):
    """A private copy of the real Spanish entries, so a test can blank a field without touching the module."""
    es = copy.deepcopy(dc.DIVINE_MERCY_ES)
    monkeypatch.setattr(dc, "DIVINE_MERCY_ES", es)
    return es


def test_the_real_spanish_entries_are_reviewed_and_served_under_the_gates():
    assert set(dc.DIVINE_MERCY_ES) == {"divine_mercy_chaplet", "divine_mercy_novena"}
    for e in dc.DIVINE_MERCY_ES.values():
        assert "Owner review" in e["record"]["reviewer"] and "9903badd" in e["record"]["reviewer"]
        assert "AI translation" in e["record"]["translator"]
    assert dc._es_chaplet_entry() and dc._es_novena_entry()
    assert [k for k, _, _ in dc._divine_mercy_offers("es", GOOD_FRIDAY_2026)] == ["divine_mercy_chaplet", "divine_mercy_novena"]


def test_an_unreviewed_spanish_entry_is_not_served(es_reviewed):
    for e in es_reviewed.values():
        e["record"]["reviewer"] = ""
    assert dc._divine_mercy_offers("es", GOOD_FRIDAY_2026) == []


def test_the_spanish_label_and_nine_intentions():
    assert dc.DIVINE_MERCY_LABELS_ES["divine_mercy_novena"] == \
        "Novena de la Divina Misericordia — intenciones diarias con la Coronilla"
    assert len(dc.DIVINE_MERCY_ES["divine_mercy_novena"]["intentions"]) == 9


@pytest.mark.asyncio
async def test_reviewed_spanish_is_served_in_spanish_sessions_only(es_reviewed):
    es = await _prompt("Catholic", locale="es")
    assert "CORONILLA DE LA MISERICORDIA" in es and "Día 1: por toda la humanidad" in es
    assert "Holy Omnipotent" not in es                  # no English in Spanish
    en = await _prompt("Catholic", locale="en")
    assert "CORONILLA" not in en and "Santo Omnipotente" not in en
    # The unasked invitation stays Catholic; the on-request block serves every family.
    assert "<catholic_devotions>" not in await _prompt("Protestant", locale="es")
    assert "CORONILLA" not in await _prompt("Catholic", subject=Subject.mathematics, locale="es")
    assert "CORONILLA" in await _prompt("Catholic", subject=Subject.saints, locale="es")


def test_spanish_novena_needs_the_spanish_chaplet_nine_intentions_and_its_window(es_reviewed):
    keys = [k for k, _, _ in dc._divine_mercy_offers("es", GOOD_FRIDAY_2026)]
    assert keys == ["divine_mercy_chaplet", "divine_mercy_novena"]
    assert [k for k, _, _ in dc._divine_mercy_offers("es", date(2026, 6, 1))] == ["divine_mercy_chaplet"]
    es_reviewed["divine_mercy_chaplet"]["record"]["reviewer"] = ""
    assert dc._divine_mercy_offers("es", GOOD_FRIDAY_2026) == []
    es_reviewed["divine_mercy_chaplet"]["record"]["reviewer"] = "Owner review"
    es_reviewed["divine_mercy_novena"]["intentions"].pop()
    assert [k for k, _, _ in dc._divine_mercy_offers("es", GOOD_FRIDAY_2026)] == ["divine_mercy_chaplet"]


def test_a_spanish_record_missing_any_field_is_never_served(es_reviewed):
    for field in dc.SPANISH_RECORD_FIELDS:
        saved = es_reviewed["divine_mercy_chaplet"]["record"][field]
        es_reviewed["divine_mercy_chaplet"]["record"][field] = ""
        assert dc._divine_mercy_offers("es", GOOD_FRIDAY_2026) == [], field
        es_reviewed["divine_mercy_chaplet"]["record"][field] = saved
