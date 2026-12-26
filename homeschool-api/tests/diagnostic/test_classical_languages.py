"""Latin and Greek mastery (services/diagnostic/classical_languages.py), its
silent check-in (record_classical_language_evidence), and the visible ends:
summaries, labels, the curation gate.

The engine, the gates, the refusals (never anything about faith) and the
invocation through the REAL stream_tutor_response at kindergarten, grade 5
and grade 10 for each language. Each guard was verified by breaking it; see
the PR for the list.
"""
import json as _json
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from anthropic.types import (
    RawContentBlockDeltaEvent, RawContentBlockStartEvent, RawContentBlockStopEvent,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog
from core.encryption import decrypt_json, student_aad
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject, grade_to_stage
from services import ai_service
from services.diagnostic import classical_languages as cl

LANGS = ("latin", "greek")
SUBJECT = {"latin": Subject.latin, "greek": Subject.greek}


def _config(grade="5", subjects=None, **kw):
    return SessionConfig(
        student_name="Sam", grade=grade, grade_stage=grade_to_stage(grade),
        subjects=subjects or [Subject.latin, Subject.greek, Subject.history], **kw,
    )


@pytest.fixture(autouse=True)
def _engines_on(request, monkeypatch):
    """The judged check-ins are on by default (NEW_EVIDENCE_ENGINES_ENABLED,
    owner ruling 2026-12-10); an installation may turn them off. Tests named
    `flag_off` run with it off, every other test with it on, whatever the
    environment says."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", "flag_off" not in request.node.name)


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    await engine.dispose()


async def _vector(db, language, name="Sam"):
    row = (await db.execute(select(MasteryProfile).where(
        MasteryProfile.student_name == name, MasteryProfile.subject_area == language))).scalar_one_or_none()
    if row is None:
        return None, None
    return row, decrypt_json(row.profile_enc, student_aad("mastery_profiles", "profile_enc", name, language),
                             await student_keys.get_existing(db, name))


async def _ledger(db, name="Sam"):
    return (await db.execute(select(SkillActivityLog).where(SkillActivityLog.student_name == name))).scalars().all()


# ── The engine ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("grade,band", [
    ("K", "K-2"), ("1", "K-2"), ("2", "K-2"), ("3", "3-5"), ("5", "3-5"), ("6", "6-8"), ("8", "6-8"),
    ("9", "9-12"), ("10", "9-12"), ("12", "9-12"), ("", None), ("Pre-K", None),
])
def test_the_band_comes_from_the_grade_and_9_12_is_its_own(grade, band):
    assert cl.band_for_grade(grade) == band


@pytest.mark.parametrize("language,grade,expected", [
    ("latin", "K", ("pronunciation", "vocabulary", "foundational_terms")),
    ("latin", "5", ("pronunciation", "vocabulary", "foundational_terms", "derivatives", "grammar_forms")),
    ("latin", "7", ("pronunciation", "vocabulary", "foundational_terms", "derivatives", "grammar_forms",
                    "translation")),
    ("latin", "10", cl.DOMAINS["latin"]),
    ("greek", "K", ("alphabet", "pronunciation", "vocabulary", "foundational_terms")),
    ("greek", "5", ("alphabet", "pronunciation", "vocabulary", "foundational_terms", "transliteration",
                    "derivatives")),
    ("greek", "7", ("alphabet", "pronunciation", "vocabulary", "foundational_terms", "transliteration",
                    "derivatives", "grammar_forms", "translation")),
    ("greek", "10", cl.DOMAINS["greek"]),
])
def test_each_band_records_exactly_what_its_catalog_stage_teaches(language, grade, expected):
    assert cl.recordable_domains(language, grade) == expected


def test_the_domains_walk_in_developmental_order_and_every_one_has_a_band_label_and_hint():
    for language in LANGS:
        bands = [cl.BANDS.index(cl.DOMAIN_MIN_BAND[language][d]) for d in cl.DOMAINS[language]]
        assert bands == sorted(bands), language
        assert set(cl.DOMAIN_MIN_BAND[language]) == set(cl.DOMAINS[language])
        for d in cl.DOMAINS[language]:
            assert d in cl.DOMAIN_LABELS and d in cl.DOMAIN_CHECKIN_HINTS
    assert all(d.startswith("hs_") == (cl.DOMAIN_MIN_BAND["latin"].get(d, cl.DOMAIN_MIN_BAND["greek"].get(d)) == "9-12")
               for d in cl.ALL_DOMAINS)


def test_an_unknown_language_domain_or_outcome_is_a_true_no_op():
    v = cl.new_vector("latin", "5")
    for args in (("spanish", "vocabulary", "correct"), ("latin", "alphabet", "correct"),
                 ("latin", "vocabulary", "brilliant")):
        assert cl.apply_evidence(v, *args) == (v, [])


def test_next_steps_walk_the_order_not_the_probability():
    v = {d: 0.5 for d in cl.recordable_domains("greek", "10")}
    v["hs_translation_comparison"] = 0.0
    view = cl.build_summary_view(v, "greek", "Sam", 5, "2026-12-08T00:00:00")
    assert [s["skill_id"] for s in view["next_steps"]] == ["greek.alphabet", "greek.pronunciation", "greek.vocabulary"]
    assert view["subject_area"] == "greek" and view["calibration"] is False
    assert [d["skills"][0]["skill_id"] for d in view["domains"]] == [f"greek.{d}" for d in cl.DOMAINS["greek"]]


def test_a_k_8_summary_never_shows_a_high_school_row():
    view = cl.build_summary_view(cl.new_vector("latin", "7"), "latin", "Sam", 0, "x")
    assert not any(d["skills"][0]["skill_id"].startswith("latin.hs_") for d in view["domains"])


# ── Never faith: the refusal in code ─────────────────────────────────────

def _tool(name):
    return next(t for t in ai_service.TUTOR_TOOLS if t["name"] == name)


def test_no_domain_label_hint_schema_field_or_summary_measures_faith():
    tool = _tool("record_classical_language_evidence")
    payloads = [
        " ".join(cl.ALL_DOMAINS), " ".join(cl.DOMAIN_LABELS.values()), " ".join(cl.DOMAIN_CHECKIN_HINTS.values()),
        " ".join(tool["input_schema"]["properties"]),
        _json.dumps(tool["input_schema"]["properties"]["domain"]),
        _json.dumps(cl.build_summary_view(cl.new_vector("greek", "10"), "greek", "Sam", 1, "x")),
    ]
    for text in payloads:
        low = text.lower()
        for word in cl.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert word not in low, (word, text[:120])


@pytest.mark.parametrize("word", [
    "faith_engagement", "belief_strength", "devotion", "piety", "prayerfulness", "worship_depth",
    "spiritual_growth", "reverence", "love_of_scripture", "enjoyment", "conscience",
])
def test_the_forbidden_list_is_wide_enough_to_catch_the_synonyms(word):
    assert any(f in word for f in cl.FORBIDDEN_DOMAIN_SUBSTRINGS), word


def test_the_tool_and_the_note_tell_the_model_never_to_record_faith():
    desc = _tool("record_classical_language_evidence")["description"]
    assert "NEVER record" in desc and "faith" in desc
    note = ai_service._classical_checkin_note(_config(), Subject.latin)
    assert "never anything about the student's faith" in note


# ── process_evidence against a real database ─────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGS)
async def test_process_evidence_persists_under_its_own_subject_area(db_session, language):
    v = await cl.process_evidence(db_session, "Sam", language, "vocabulary", "correct", "5")
    assert v["vocabulary"] > 0.5
    row, stored = await _vector(db_session, language)
    assert row.evidence_count == 1 and stored["vocabulary"] > 0.5
    other = "greek" if language == "latin" else "latin"
    assert (await _vector(db_session, other))[0] is None


@pytest.mark.asyncio
async def test_a_domain_the_grade_does_not_reach_is_refused_before_anything_is_written(db_session):
    assert await cl.process_evidence(db_session, "Sam", "latin", "translation", "correct", "K") is None
    assert await cl.process_evidence(db_session, "Sam", "greek", "grammar_forms", "correct", "4") is None
    assert (await _vector(db_session, "latin"))[0] is None and (await _vector(db_session, "greek"))[0] is None


@pytest.mark.asyncio
async def test_a_promoted_learner_keeps_every_value_and_gains_the_new_band(db_session):
    await cl.process_evidence(db_session, "Sam", "latin", "vocabulary", "correct", "2")
    _, before = await _vector(db_session, "latin")
    assert "derivatives" not in before
    await cl.process_evidence(db_session, "Sam", "latin", "derivatives", "partial", "3")
    _, after = await _vector(db_session, "latin")
    assert after["vocabulary"] == before["vocabulary"] and "grammar_forms" in after


@pytest.mark.asyncio
async def test_practice_weight_skips_the_boost_and_stays_out_of_the_count(db_session):
    v = await cl.process_evidence(db_session, "Sam", "greek", "alphabet", "correct", "1",
                                  weight=0.5, skip_calibration_boost=True, count_toward_calibration=False)
    assert v["alphabet"] == pytest.approx(0.75)
    row, _ = await _vector(db_session, "greek")
    assert row.evidence_count == 0
    assert await cl.process_evidence(db_session, "Sam", "greek", "alphabet", "correct", "1", weight=1.5) is None


@pytest.mark.asyncio
async def test_the_summary_route_builders_serve_both_languages(db_session):
    from routers.diagnostic import _SUMMARY_BUILDERS
    await cl.process_evidence(db_session, "Sam", "latin", "vocabulary", "correct", "5")
    latin = await _SUMMARY_BUILDERS["latin"](db_session, "Sam")
    assert latin["subject_area"] == "latin" and latin["evidence_count"] == 1
    assert await _SUMMARY_BUILDERS["greek"](db_session, "Sam") is None


def test_work_labels_and_the_curation_gate_know_both_languages():
    from services.content_curation import known_skill_ids
    for language in LANGS:
        for d in cl.DOMAINS[language]:
            assert ai_service._work_label(language, d) == cl.DOMAIN_LABELS[d]
            assert f"{language}.{d}" in known_skill_ids()


# ── The recorder's gates ─────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("subject,tool_input,ok", [
    (Subject.latin, {"language": "latin", "domain": "vocabulary", "outcome": "correct"}, True),
    (Subject.latin, {"language": "greek", "domain": "vocabulary", "outcome": "correct"}, False),
    (Subject.greek, {"language": "latin", "domain": "vocabulary", "outcome": "correct"}, False),
    (Subject.history, {"language": "latin", "domain": "vocabulary", "outcome": "correct"}, False),
    (Subject.latin, {"language": "latin", "domain": "hs_parsing", "outcome": "correct"}, False),
    (Subject.latin, {"language": "latin", "domain": "alphabet", "outcome": "correct"}, False),
])
async def test_the_recorder_takes_only_its_lessons_own_language_and_the_grades_domains(db_session, subject, tool_input, ok):
    assert await ai_service._record_classical_language_evidence(
        db_session, None, _config("5"), subject, tool_input) is ok
    assert bool(await _ledger(db_session)) is ok


@pytest.mark.asyncio
async def test_the_demo_writes_the_ledger_only_and_declines_9_12(monkeypatch):
    seen = []

    async def _demo(code, area, skill, outcome, ev=None):
        seen.append((code, area, skill))
    monkeypatch.setattr(ai_service, "_record_work_done_demo", _demo)
    tool_input = {"language": "greek", "domain": "alphabet", "outcome": "correct"}
    assert await ai_service._record_classical_language_evidence(None, "D1", _config("1"), Subject.greek, tool_input)
    assert seen == [("D1", "greek", "alphabet")]
    assert not await ai_service._record_classical_language_evidence(None, "D1", _config("10"), Subject.greek, tool_input)


@pytest.mark.asyncio
async def test_language_exposure_still_records_its_opportunistic_moments(db_session):
    """The new engine replaces nothing in History, Saints or Art & Music."""
    assert await ai_service._record_language_evidence(
        db_session, None, _config("5"), Subject.history, {"language": "latin", "outcome": "correct"})
    row = (await db_session.execute(select(MasteryProfile).where(
        MasteryProfile.subject_area == "language_exposure"))).scalar_one()
    assert row.evidence_count == 1


# ── The prompt ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("language", LANGS)
@pytest.mark.parametrize("grade", ["K", "5", "10"])
def test_the_note_lists_exactly_the_grades_domains(language, grade):
    note = ai_service._classical_checkin_note(_config(grade), SUBJECT[language])
    listed = [line[2:].split(" ", 1)[0] for line in note.splitlines() if line.startswith("- ")]
    assert tuple(listed) == cl.recordable_domains(language, grade)
    assert f"language\n`{language}`" in note or f"`{language}`" in note


def test_the_note_is_only_in_latin_and_greek_and_the_demo_skips_9_12():
    assert ai_service._classical_checkin_note(_config(), Subject.history) == ""
    assert ai_service._classical_checkin_note(_config("10"), Subject.latin, "D1") == ""
    assert ai_service._classical_checkin_note(_config("5"), Subject.latin, "D1") != ""


def test_the_catalogs_point_at_the_new_note_not_the_exposure_tool():
    from services import greek_catalog, latin_catalog
    for note in (latin_catalog.latin_note("5", GradeStage.core_mastery),
                 greek_catalog.greek_note("5", GradeStage.core_mastery)):
        assert "<classical_language_record>" in note and "record_language_evidence" not in note


# ── The invocation: the real turn, end to end, K, 5 and 10 ───────────────

def _tool_use_events(block_id, tool_name, tool_input):
    yield RawContentBlockStartEvent.model_validate({
        "type": "content_block_start", "index": 0,
        "content_block": {"type": "tool_use", "id": block_id, "name": tool_name, "input": {}},
    })
    yield RawContentBlockDeltaEvent.model_validate({
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "input_json_delta", "partial_json": _json.dumps(tool_input)},
    })
    yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": 0})


async def _turn(db, config, subject, tool_name, tool_input):
    captured = {}
    events = list(_tool_use_events("t0", tool_name, tool_input))

    @asynccontextmanager
    async def _fake(**kwargs):
        captured.update(kwargs)

        class _S:
            def __aiter__(self):
                return self._it()

            async def _it(self):
                for ev in events:
                    yield ev

            async def get_final_message(self):
                msg = MagicMock()
                msg.stop_reason = "tool_use"
                msg.content = []
                msg.usage = MagicMock(input_tokens=1, output_tokens=1,
                                      cache_creation_input_tokens=0, cache_read_input_tokens=0)
                return msg

        yield _S()

    chunks = []
    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for c in ai_service.stream_tutor_response(
            config=config, subject=subject, history=[], child_message="ready", db=db, session_id="s1",
        ):
            chunks.append(_json.loads(c))
    return _json.dumps(captured.get("system", [])), chunks


TOP = {"latin": {"K": "foundational_terms", "5": "grammar_forms", "10": "hs_parsing"},
       "greek": {"K": "alphabet", "5": "transliteration", "10": "hs_translation_comparison"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGS)
@pytest.mark.parametrize("grade", ["K", "5", "10"])
async def test_a_real_turn_carries_the_note_and_records_the_grades_own_domain(db_session, language, grade):
    domain = TOP[language][grade]
    system, _ = await _turn(db_session, _config(grade), SUBJECT[language], "record_classical_language_evidence",
                            {"language": language, "domain": domain, "outcome": "correct"})
    assert "call `record_classical_language_evidence` once" in system and domain in system
    row, vector = await _vector(db_session, language)
    assert row is not None and row.evidence_count == 1 and vector[domain] > 0.5, "the call never reached the engine"
    ledger = await _ledger(db_session)
    assert [(r.subject_area, r.skill_id) for r in ledger] == [(language, domain)]


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGS)
async def test_a_real_kindergarten_turn_drops_a_domain_its_band_does_not_reach(db_session, language):
    await _turn(db_session, _config("K"), SUBJECT[language], "record_classical_language_evidence",
                {"language": language, "domain": "translation", "outcome": "correct"})
    assert (await _vector(db_session, language))[0] is None and await _ledger(db_session) == []


# ── The practice invitation ──────────────────────────────────────────────

@pytest.fixture
def _fresh(monkeypatch):
    from services import k2_practice
    k2_practice._offered.clear()
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    yield
    k2_practice._offered.clear()


def test_the_invitation_tool_takes_no_input_and_is_long_form():
    from services import tool_registry
    from services.action_governance import LONG_FORM_TOOLS
    assert _tool("invite_classical_practice")["input_schema"] == {"type": "object", "properties": {}}
    assert tool_registry.is_dispatchable_by_tutor("invite_classical_practice")
    assert "invite_classical_practice" in LONG_FORM_TOOLS


def test_the_gate(_fresh):
    from services import k2_practice
    from services.action_governance import MIN_SECONDS_FOR_LONG_FORM_TASK
    allowed = ai_service._classical_practice_allowed
    ok = _config("K")
    assert allowed(ok, Subject.latin, None, [], session_id="s")
    assert allowed(_config("10"), Subject.greek, None, [], session_id="s")
    assert not allowed(ok, Subject.history, None, [], session_id="s")
    assert not allowed(_config(subjects=[Subject.greek]), Subject.latin, None, [], session_id="s")
    # The public demo is offered it too (owner ruling 2026-12-10).
    assert allowed(ok, Subject.latin, "D1", [], session_id="s-demo")
    for offers in ("off", "approved_only"):
        assert not allowed(_config(practice_offers=offers), Subject.latin, None, [], session_id="s")
    assert not allowed(ok, Subject.latin, None, [], time_remaining_seconds=MIN_SECONDS_FOR_LONG_FORM_TASK - 1)
    latin_card = ChatMessage(role="assistant", content=ai_service.CLASSICAL_PRACTICE_CARD_PREFIX["latin"] + "*x*")
    assert not allowed(ok, Subject.latin, None, [latin_card], session_id="s")
    assert allowed(ok, Subject.greek, None, [latin_card], session_id="s")
    k2_practice.mark_offered("Sam", "s", "classical_greek")
    assert not allowed(ok, Subject.greek, None, [], session_id="s")
    assert allowed(ok, Subject.latin, None, [], session_id="s")


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGS)
@pytest.mark.parametrize("locale,title", [("en", None), ("es", None)])
async def test_a_real_turn_shows_the_server_composed_card_once_a_session(_fresh, language, locale, title):
    config = _config("5")
    events = list(_tool_use_events("t0", "invite_classical_practice", {}))

    @asynccontextmanager
    async def _fake(**kwargs):
        class _S:
            def __aiter__(self):
                return self._it()

            async def _it(self):
                for ev in events:
                    yield ev

            async def get_final_message(self):
                msg = MagicMock()
                msg.stop_reason = "end_turn"
                msg.content = []
                msg.usage = MagicMock(input_tokens=1, output_tokens=1,
                                      cache_creation_input_tokens=0, cache_read_input_tokens=0)
                return msg
        yield _S()

    async def run():
        out = []
        with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
            async for c in ai_service.stream_tutor_response(
                config=config, subject=SUBJECT[language], history=[], child_message="hi",
                session_id="s2", locale=locale,
            ):
                out.append(_json.loads(c))
        return [c for c in out if c["type"] == "tool"]

    tools = await run()
    assert len(tools) == 1 and tools[0]["language"] == language
    phrases = ai_service.card_phrases(locale)
    assert tools[0]["content"] == (f"{ai_service.CLASSICAL_PRACTICE_CARD_PREFIX[language]}"
                                   f"*{phrases[f'classical_{language}_title']}* — {phrases[f'classical_{language}_body']}")
    assert await run() == []


def test_the_judged_check_ins_ship_on():
    """Owner ruling 2026-12-10: on by default, turned off per installation."""
    from core.config import Settings
    assert Settings.model_fields["new_evidence_engines_enabled"].default is True


# ── Turned off: an installation that sets NEW_EVIDENCE_ENGINES_ENABLED=false ──


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGS)
async def test_flag_off_a_real_turn_has_no_note_and_the_tool_is_refused(db_session, language):
    system, _ = await _turn(db_session, _config("5"), SUBJECT[language], "record_classical_language_evidence",
                            {"language": language, "domain": "vocabulary", "outcome": "correct"})
    assert "\n<classical_language_record>\n" not in system.replace("\\n", "\n")
    assert "record_classical_language_evidence" not in system
    assert (await _vector(db_session, language))[0] is None and await _ledger(db_session) == []


@pytest.mark.asyncio
async def test_flag_off_language_exposure_still_works(db_session):
    assert await ai_service._record_language_evidence(
        db_session, None, _config("5"), Subject.history, {"language": "latin", "outcome": "correct"})
    assert not await ai_service._record_classical_language_evidence(
        db_session, None, _config("5"), Subject.latin,
        {"language": "latin", "domain": "vocabulary", "outcome": "correct"})


def test_flag_off_the_practice_invitation_is_still_offered():
    assert ai_service._classical_practice_allowed(_config("5"), Subject.latin, None, [], session_id="off")
