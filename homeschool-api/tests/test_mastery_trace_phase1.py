"""Phase 1 of the mastery trace (docs/DECISIONS.md entry 56).

The session reference, recitation observations (Orator's Studio and
Shakespeare practice), the grown-ups' per-session summary, the Morning Time
hand-off, and that every one of them is off unless MASTERY_TRACE_ENABLED is
on. Sample learners only. Every guard here was verified by breaking the code
it guards (see the pull request's test plan)."""
import re

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import session_ref as refs
from core import student_keys
from core.config import settings
from core.database import Base, RecitationObservation, SkillActivityLog, StudentConfig
from core.encryption import decrypt_json, encrypt_json, student_aad
from models.schemas import SessionConfig, Subject
from routers import diagnostic as diag_routes
from routers import orators_studio as orator_routes
from routers import recitation as recitation_routes
from routers.pod import _config_aad
from services import recitation_observations as obs
from services import session_summary
from services.ai_service import _build_subject_prompt, _morning_handoff_target
from services.diagnostic.activity import record_activity

PARENT = {"sub": "parent", "role": "parent", "iat": 1, "exp": 2}
CHILD = {"sub": "child", "role": "child", "learner": "Ada", "iat": 3, "exp": 4}
SENTINEL = "zebracornflake"   # never a word of any passage


@pytest.fixture(autouse=True)
def _no_household_choice():
    from core import trace_state
    trace_state.reset_cache_for_tests()
    yield
    trace_state.reset_cache_for_tests()


@pytest.fixture
def trace_on(monkeypatch):
    monkeypatch.setattr(settings, "mastery_trace_enabled", True)
    monkeypatch.setattr(settings, "retain_mastery_profiles", True)


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        for name, grade, stage, subjects, extra in (
            ("Ada", "7", "6-8", ["morning_time", "language_arts", "art_music"],
             {"recitation_passage": "puck_epilogue",
              "orator_passages": [{"title": "Creed", "text": "I believe", "kind": "prayer_or_scripture"}]}),
        ):
            key = await student_keys.get_or_create(session, name)
            config = SessionConfig(student_name=name, grade=grade, grade_stage=stage, subjects=subjects, **extra)
            session.add(StudentConfig(student_name=name, config_enc=encrypt_json(
                config.model_dump(), _config_aad(name), key)))
        await session.commit()
        orator_routes._recorded.clear()
        orator_routes._seen_rehearsals.clear()
        orator_routes._held.clear()
        recitation_routes._recorded.clear()
        yield session
    await engine.dispose()


def _compare(**kw):
    base = dict(passage_id="scene.witches", turn=0, text=f"When shall we {SENTINEL} meet again",
                aid="hidden", lines_shown=0, mode="spoken", rehearsal_id="rehearsal-0001")
    base.update(kw)
    return orator_routes.CompareRequest(**base)


async def _rehearse(db, auth=PARENT, **kw):
    body = _compare(**kw)
    await orator_routes.compare("Ada", body, auth=auth, db=db)
    return await orator_routes.finish(
        "Ada", orator_routes.RehearsalDone(passage_id=body.passage_id, rehearsal_id=body.rehearsal_id),
        auth=auth, db=db)


async def _observation_rows(db, name="Ada"):
    return (await db.execute(select(RecitationObservation).where(
        RecitationObservation.student_name == name))).scalars().all()


async def _ledger(db, name="Ada"):
    rows = (await db.execute(select(SkillActivityLog).where(SkillActivityLog.student_name == name))).scalars().all()
    key = await student_keys.get_existing(db, name)
    return [decrypt_json(r.detail_enc, student_aad(
        "skill_activity_log", "detail_enc", name, r.subject_area, r.skill_id), key) for r in rows]


# ── The session reference ──────────────────────────────────────────────────

def test_the_reference_is_keyed_and_never_the_token():
    ref = refs.session_ref(CHILD)
    assert refs.REF_PATTERN.match(ref)
    assert ref == refs.session_ref(dict(CHILD))                    # stable across a reload
    assert ref != refs.session_ref({**CHILD, "iat": 5})            # a new sign-in
    plain = __import__("hashlib").sha256("|".join(
        str(CHILD.get(k, "")) for k in ("role", "sub", "learner", "device_id", "iat", "exp")).encode()).hexdigest()
    assert plain[:24] != ref                                       # keyed, not a bare digest


def test_the_reference_is_none_while_the_trace_is_off(monkeypatch):
    monkeypatch.setattr(settings, "mastery_trace_enabled", False)
    assert refs.trace_ref(CHILD) is None


# ── Observations: the pure rules ────────────────────────────────────────────

def test_marks_never_keep_a_word_the_child_said():
    result = {"lines": [[{"word": "When", "status": "said"},
                         {"word": "shall", "status": "swapped", "heard": SENTINEL},
                         {"word": SENTINEL, "status": "added"},
                         {"word": "again", "status": "missed"}]]}
    marks = obs.marks_from_compare(result)
    assert SENTINEL not in repr(marks)
    assert marks == [[{"w": "When", "s": "said"}, {"w": "shall", "s": "swapped"}, {"s": "added"},
                      {"w": "again", "s": "missed"}]]
    assert obs.counts(marks) == {"said": 1, "missed": 1, "swapped": 1, "added": 1, "total": 3}


@pytest.mark.parametrize("aid,shown,said,missed,want", [
    ("full", 0, 20, 0, "beginning"),
    ("first_letters", 0, 20, 0, "beginning"),
    ("blanks", 0, 20, 0, "developing"),
    ("hidden", 0, 20, 0, "secure_today"),
    ("hidden", 1, 20, 0, "developing"),          # a line was shown
    ("hidden", 0, 18, 2, "developing"),          # more than the allowance
    ("hidden", 0, 4, 16, "beginning"),           # under half
])
def test_the_proposed_level(aid, shown, said, missed, want):
    tally = {"said": said, "missed": missed, "swapped": 0, "added": 0, "total": said + missed}
    assert obs.proposed_level(tally, aid, shown) == want


def test_held_needs_secure_on_an_earlier_day_and_retention_needs_no_aids():
    from datetime import date
    def row(day, level, aid="hidden"):
        return {"area": "orators_studio", "passage_id": "p", "on": date(2026, 12, day), "proposed_level": level,
                "aid": aid, "lines_shown": 0, "counts": {"said": 9, "total": 10}}
    out = obs.with_retention([row(1, "secure_today"), row(1, "secure_today"), row(3, "secure_today"), row(4, "developing", "blanks")])
    by_day = {(r["on"].day, i): r for i, r in enumerate(reversed(out))}
    levels = [r["proposed_level"] for r in reversed(out)]
    assert levels == ["secure_today", "secure_today", "held", "developing"]   # same day is not held
    assert [r["retention"] is not None for r in reversed(out)] == [False, False, True, False]  # blanks: aided
    assert by_day[(3, 2)]["next_step"] == "new_passage"


def test_no_field_level_or_next_step_names_time_speed_delivery_or_talent():
    detail = obs.Observation("orators_studio", "p", "T", 0, [[{"w": "a", "s": "said"}]], "hidden", 0, "typed", True).detail()
    names = set(detail) | set(detail["counts"]) | set(obs.LEVELS) | set(obs.NEXT_STEPS.values()) | {"retention", "since", "next_step"}
    for name in names:
        for bad in obs.FORBIDDEN_FIELD_SUBSTRINGS:
            assert bad not in name, (name, bad)


def test_the_forbidden_list_catches_the_obvious_synonyms():
    for word in ("time_taken", "speed", "words_per_minute", "pace", "delivery_score", "expression", "enjoyment", "talented"):
        assert any(bad in word for bad in obs.FORBIDDEN_FIELD_SUBSTRINGS), word


# ── Orator's Studio, through the real routes ────────────────────────────────

@pytest.mark.asyncio
async def test_nothing_is_written_while_the_trace_is_off(db, monkeypatch):
    monkeypatch.setattr(settings, "mastery_trace_enabled", False)
    assert (await _rehearse(db))["recorded"] is True
    assert await _observation_rows(db) == []
    assert all("session_ref" not in d for d in await _ledger(db))
    assert (await diag_routes.get_recitation_observations("Ada", auth=PARENT, db=db)) == {"collecting": False, "observations": []}
    assert (await diag_routes.get_student_sessions("Ada", auth=PARENT, db=db)) == {
        "collecting": False, "sessions": [], "essay_decisions": []}


@pytest.mark.asyncio
async def test_a_finished_rehearsal_keeps_one_observation_and_never_the_attempt(db, trace_on):
    assert (await _rehearse(db))["recorded"] is True
    rows = await _observation_rows(db)
    assert len(rows) == 1 and rows[0].area == "orators_studio" and rows[0].passage_id == "scene.witches"
    assert SENTINEL.encode() not in rows[0].detail_enc
    got = (await diag_routes.get_recitation_observations("Ada", auth=PARENT, db=db))["observations"]
    assert len(got) == 1
    o = got[0]
    assert SENTINEL not in repr(o)
    assert o["aid"] == "hidden" and o["mode"] == "spoken" and o["lines_shown"] == 0
    # "three" was said as the sentinel: kept as the passage's word, marked swapped.
    assert o["counts"]["swapped"] == 1 and o["counts"]["said"] >= 4
    assert {"w": "three", "s": "swapped"} in o["lines"][0]
    assert o["proposed_level"] in obs.LEVELS and "session_ref" not in o
    ledger = await _ledger(db)
    assert ledger[0]["session_ref"] == refs.session_ref(PARENT)


@pytest.mark.asyncio
async def test_a_retried_finish_keeps_nothing_twice(db, trace_on):
    await _rehearse(db)
    await orator_routes.finish("Ada", orator_routes.RehearsalDone(
        passage_id="scene.witches", rehearsal_id="rehearsal-0001"), auth=PARENT, db=db)
    assert len(await _observation_rows(db)) == 1


@pytest.mark.asyncio
async def test_the_client_cannot_send_counts(db, trace_on):
    with pytest.raises(Exception):
        orator_routes.CompareRequest(passage_id="scene.witches", turn=0, text="x", counts={"said": 99})
    with pytest.raises(Exception):
        orator_routes.CompareRequest(passage_id="scene.witches", turn=0, text="x", aid="cheat")


@pytest.mark.asyncio
async def test_a_finish_with_no_check_keeps_nothing(db, trace_on):
    await orator_routes.finish("Ada", orator_routes.RehearsalDone(
        passage_id="scene.witches", rehearsal_id="rehearsal-0009"), auth=PARENT, db=db)
    assert await _observation_rows(db) == []


@pytest.mark.asyncio
async def test_prayer_and_scripture_never_produce_an_observation(db, trace_on):
    passages = (await orator_routes.passages("Ada", auth=PARENT, db=db))["passages"]
    creed = next(p["id"] for p in passages if p["title"] == "Creed")
    with pytest.raises(HTTPException):
        await orator_routes.compare("Ada", _compare(passage_id=creed), auth=PARENT, db=db)
    await orator_routes.finish("Ada", orator_routes.RehearsalDone(
        passage_id=creed, rehearsal_id="rehearsal-0001"), auth=PARENT, db=db)
    assert await _observation_rows(db) == []


@pytest.mark.asyncio
async def test_with_profiles_not_retained_nothing_is_written(db, trace_on, monkeypatch):
    monkeypatch.setattr(settings, "retain_mastery_profiles", False)
    obs._SESSION_ONLY.clear()
    await _rehearse(db)
    assert await _observation_rows(db) == []
    assert len((await diag_routes.get_recitation_observations("Ada", auth=PARENT, db=db))["observations"]) == 1
    obs._SESSION_ONLY.clear()


# ── Shakespeare practice ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_recorded_your_turn_keeps_an_observation_in_its_own_area(db, trace_on):
    said = f"If we shadows have offended, think but this, and all is mended {SENTINEL}"
    result = await recitation_routes.check_attempt(
        "Ada", recitation_routes.Attempt(passage_id="puck_epilogue", phase="your_turn", text=said), auth=PARENT, db=db)
    assert result["recorded"] is True
    rows = await _observation_rows(db)
    assert [r.area for r in rows] == ["shakespeare_recitation"]
    assert SENTINEL.encode() not in rows[0].detail_enc
    got = (await diag_routes.get_recitation_observations("Ada", auth=PARENT, db=db))["observations"][0]
    assert got["counts"]["said"] == result["recalled"] and got["counts"]["total"] == result["total"]
    assert got["aid"] == "hidden" and got["mode"] == "typed" and SENTINEL not in repr(got)


@pytest.mark.asyncio
async def test_the_two_recitation_areas_stay_apart(db, trace_on):
    await _rehearse(db)
    await recitation_routes.check_attempt("Ada", recitation_routes.Attempt(
        passage_id="puck_epilogue", phase="your_turn", text="If we shadows have offended"), auth=PARENT, db=db)
    got = (await diag_routes.get_recitation_observations("Ada", auth=PARENT, db=db))["observations"]
    assert sorted(o["area"] for o in got) == ["orators_studio", "shakespeare_recitation"]
    assert {o["passage_id"] for o in got} == {"scene.witches", "puck_epilogue"}


# ── The session summary ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_summary_groups_by_session_and_says_who_decided(db, trace_on):
    ref = refs.session_ref(PARENT)
    other = refs.session_ref({**PARENT, "iat": 99})
    await record_activity(db, "Ada", "phonics", "cvc_blending", "Blending", "correct", source="practice_round", session_ref=ref)
    await record_activity(db, "Ada", "phonics", "cvc_blending", "Blending", "partial", source="practice_round", session_ref=ref)
    await record_activity(db, "Ada", "map_skills", "k.position", "Position words", "correct", session_ref=ref)
    await record_activity(db, "Ada", "handwriting", "letter_formation", "Letters", "correct", source="practice_round", session_ref=ref)
    await record_activity(db, "Ada", "mathematics", "oa.add_within_20", "Add within 20", "correct", session_ref=ref)
    await record_activity(db, "Ada", "mathematics", "oa.add_within_20", "Add within 20", "correct", session_ref=other)
    await record_activity(db, "Ada", "mathematics", "oa.add_within_20", "Add within 20", "correct")  # before phase 1
    await _rehearse(db)

    async def summary_for(area):
        return {"domains": [{"skills": [{"skill_id": "phonics.cvc_blending", "label": "Blending", "level": "developing"}]}],
                "next_steps": []} if area == "phonics" else None

    sessions = await session_summary.recent(db, "Ada", summary_for)
    assert len(sessions) == 2
    mine = next(s for s in sessions if s["session"] == ref)
    practice = {(i["subject_area"], i["skill_id"]): i for i in mine["practice"]["skills"]}
    assert mine["practice"]["decided_by"] == "code"
    assert practice[("phonics", "cvc_blending")]["first_try"] == 1 and practice[("phonics", "cvc_blending")]["after_hint"] == 1
    assert practice[("phonics", "cvc_blending")]["next_step"] == {"kind": "keep_practising", "label": "Blending"}
    assert ("map_skills", "k.position") in practice and ("handwriting", "letter_formation") not in practice
    assert mine["lesson_checkins"]["decided_by"] == "bede"
    assert [i["skill_id"] for i in mine["lesson_checkins"]["skills"]] == ["oa.add_within_20"]
    assert mine["recitation"]["proposals_only"] is True and len(mine["recitation"]["observations"]) == 1
    assert mine["essay"]["decided_by"] == "educator"


def test_the_summary_never_reports_time_percentages_or_a_score():
    bad = ("minute", "second", "duration", "percent", "score", "speed", "pace")
    def keys(v):
        if isinstance(v, dict):
            for k, x in v.items():
                yield k
                yield from keys(x)
        elif isinstance(v, list):
            for x in v:
                yield from keys(x)
    sample = {"session": "a" * 24, "on": "2026-12-07",
              "practice": {"decided_by": "code", "answers_shown_recorded": False,
                           "skills": [{"subject_area": "p", "skill_id": "s", "label": "L", "first_try": 1,
                                       "after_hint": 0, "with_help": 0, "not_recorded": 0, "next_step": None}]},
              "marked_quizzes": {"decided_by": "adult", "skills": []},
              "lesson_checkins": {"decided_by": "bede", "skills": []},
              "recitation": {"decided_by": "educator", "proposals_only": True, "method": "passage_comparison",
                             "observations": []},
              "essay": {"decided_by": "educator", "activity_only": True, "drafts_linked": [],
                        "drafts_matched_by_time": [], "links_incomplete": False, "readings_awaiting_you": 0},
              "not_assessed": []}
    for k in keys(sample):
        assert not any(b in k for b in bad), k
    src = open(session_summary.__file__).read()
    assert "percent" not in re.sub(r'"""[\s\S]*?"""', "", src)


def test_next_step_follows_the_engine():
    summary = {"domains": [{"skills": [{"skill_id": "phonics.letter_sounds", "label": "Letter sounds", "level": "secure"}]}],
               "next_steps": [{"skill_id": "phonics.cvc_blending", "label": "Blending"}]}
    assert session_summary.next_step(summary, "letter_sounds") == {"kind": "move_on", "label": "Blending"}
    assert session_summary.next_step(None, "x") is None
    assert session_summary.next_step(summary, "unknown") is None


@pytest.mark.asyncio
async def test_a_child_or_educator_cannot_read_the_summary_or_observations():
    from fastapi.testclient import TestClient

    import main
    from core.security import create_access_token
    c = TestClient(main.app)
    if True:
        for claims in ({"sub": "child", "role": "child", "learner": "Ada"},
                       {"sub": "educator", "role": "educator"},
                       {"sub": "demo", "role": "demo_code", "code": "123456"}):
            h = {"Authorization": "Bearer " + create_access_token(claims)}
            for path in ("/diagnostic/Ada/sessions", "/diagnostic/Ada/recitation-observations"):
                r = c.get(path, headers=h)
                assert r.status_code in (401, 403), (claims["role"], path, r.status_code)


@pytest.mark.asyncio
async def test_deleting_the_student_removes_the_observations(db, trace_on):
    from services.student_deletion import delete_all_student_data
    await _rehearse(db)
    assert len(await _observation_rows(db)) == 1
    counts = await delete_all_student_data(db, "Ada")
    assert counts.get("recitation_observations") == 1
    assert await _observation_rows(db) == []


# ── Morning Time hands off to mastery time ─────────────────────────────────

def test_the_target_is_the_first_planned_mastery_subject():
    def cfg(subjects):
        return SessionConfig(student_name="Ada", grade="3", grade_stage="3-5", subjects=subjects)
    assert _morning_handoff_target(cfg(["morning_time", "history", "mathematics", "science"])) == Subject.mathematics
    assert _morning_handoff_target(cfg(["morning_time", "history", "art_music"])) == Subject.history
    assert _morning_handoff_target(cfg(["morning_time"])) is None


@pytest.mark.asyncio
async def test_the_prompt_carries_the_hand_off_only_with_the_trace_on(monkeypatch):
    config = SessionConfig(student_name="Ada", grade="3", grade_stage="3-5",
                           subjects=["morning_time", "history", "mathematics"])
    monkeypatch.setattr(settings, "mastery_trace_enabled", False)
    off = await _build_subject_prompt(config, Subject.morning_time)
    assert "<morning_time_handoff>" not in off
    monkeypatch.setattr(settings, "mastery_trace_enabled", True)
    on = await _build_subject_prompt(config, Subject.morning_time)
    assert "<morning_time_handoff>" in on
    note = on[on.index("<morning_time_handoff>"):on.index("</morning_time_handoff>")]
    assert "Mathematics" in note and "next_subject `mathematics`" in note
    assert "Move only when the child says yes" in note and "never press" in note
    assert "Do not go into depth" in note
    for bad in ("score", "minutes", "saves time"):
        assert bad not in note.lower().replace("is\nscored", "")
    other = await _build_subject_prompt(config, Subject.mathematics)
    assert "<morning_time_handoff>" not in other


@pytest.mark.asyncio
async def test_the_poem_finish_line_asks_first_under_the_trace(monkeypatch):
    from datetime import date
    config = SessionConfig(student_name="Ada", grade="3", grade_stage="3-5", subjects=["morning_time", "mathematics"])
    monkeypatch.setattr(settings, "mastery_trace_enabled", True)
    on = await _build_subject_prompt(config, Subject.morning_time, local_date=date(2026, 12, 7))
    poem = on[on.index("<poetry_co_study>"):on.index("</poetry_co_study>")]
    assert "Only when the child says yes" in poem and "next_subject `mathematics`" in poem
    assert "then move on." not in poem
    monkeypatch.setattr(settings, "mastery_trace_enabled", False)
    off = await _build_subject_prompt(config, Subject.morning_time, local_date=date(2026, 12, 7))
    poem = off[off.index("<poetry_co_study>"):off.index("</poetry_co_study>")]
    assert "then move on." in poem and "next_subject `" not in poem


@pytest.mark.asyncio
async def test_storage_itself_refuses_while_the_trace_is_off(db, monkeypatch):
    # The routes check the setting first; storage checks again, so a future
    # caller that forgets cannot write.
    monkeypatch.setattr(settings, "mastery_trace_enabled", False)
    kept = await obs.store(db, "Ada", obs.Observation(
        "orators_studio", "scene.witches", "T", 0, [[{"w": "When", "s": "said"}]], "hidden", 0, "typed", True))
    assert kept is False and await _observation_rows(db) == []
