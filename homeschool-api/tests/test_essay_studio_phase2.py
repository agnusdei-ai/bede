"""Essay Studio phase 2 (docs/ESSAY_STUDIO.md): grades 3-5, support tuned to
the student's own work, the classical contract, and Archive before Delete.

Sample learners only. Each guard here was verified by breaking the code it
guards (see the PR's test plan)."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import student_keys
from core.config import settings
from core.database import Base, EssayDraft, MasteryProfile, StudentConfig
from core.encryption import decrypt_json, encrypt_json, student_aad
from models.schemas import ChatMessage, SessionConfig, Subject, grade_to_stage
from routers import essay_studio as routes
from routers.pod import _config_aad
from services import ai_service, essay_studio as es

PARENT = {"role": "parent"}
LA = Subject.language_arts
SUPPORT_VALUES = ("modeled", "guided", "independent", "narration_first")
BAND_WORDS = ("modeled", "guided", "independent", "grammar", "rhetoric", "logic", "level", "placement")


def _cfg(name="Gil", grade="4", **kw):
    base = dict(student_name=name, grade=grade, grade_stage=grade_to_stage(grade),
                subjects=[Subject.morning_time, LA, Subject.living_books])
    base.update(kw)
    return SessionConfig(**base)


@pytest_asyncio.fixture
async def db(monkeypatch):
    monkeypatch.setattr(settings, "essay_studio_save_drafts", True)
    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    routes._session_drafts.clear()
    routes._coach_locks.clear()
    routes._decision_locks.clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        for config in (_cfg("Gil", "4", essay_ready_to_write=True), _cfg("Hal", "5", essay_ready_to_write=True),
                       _cfg("Cal", "4"), _cfg("Ada", "7"), _cfg("Ben", "10")):
            key = await student_keys.get_or_create(session, config.student_name)
            session.add(StudentConfig(student_name=config.student_name, config_enc=encrypt_json(
                config.model_dump(), _config_aad(config.student_name), key)))
        await session.commit()
        yield session
    await engine.dispose()


async def _code(coro):
    with pytest.raises(HTTPException) as exc:
        await coro
    return exc.value.status_code, exc.value.detail


async def _start(db, name="Gil", **kw):
    body = routes.StartRequest(**{"subject": LA, "exercise": "fable", "prompt": "The fox and the crow.",
                                  **kw})
    return await routes.start(name, body, auth=PARENT, db=db)


async def _save(db, name, draft, **kw):
    return await routes.save(name, draft["id"], routes.SaveRequest(version=draft["version"], **kw),
                             auth=PARENT, db=db)


PARAGRAPH = "The river rose in the night. We woke to the bell. Everyone carried sandbags to the wall."
STORY = ("A fox wanted the grapes on the high vine. He jumped and jumped but could not reach them.\n\n"
         "He sat down under the vine, cross and tired. A crow laughed at him from a branch.\n\n"
         "At last the fox walked off and said the grapes were sour anyway. The lesson is that people pretend "
         "they never wanted what they cannot get.")

GOOD = {"parts": [{"part": "beginning", "quote": "He jumped and jumped", "observation": "The fox tries hard."},
                  {"part": "end", "quote": "the grapes were sour anyway", "observation": "The ending gives the lesson."}],
        "ratings": {"completeness": "secure", "sequence": "secure", "detail": "developing",
                    "language_quality": "secure"},
        "secure": True, "support": "guided"}


class _Model:
    """The routed client, replaced: answers with `reply` and records calls."""
    def __init__(self):
        self.reply = GOOD
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.reply, Exception):
            raise self.reply
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


@pytest.fixture
def model(monkeypatch):
    m = _Model()
    monkeypatch.setattr(ai_service._client.messages, "create", m.create)
    return m


async def _finish(db, name="Gil", exercise="fable", text=STORY, *, opposing="", replace=True):
    d = await _start(db, name, exercise=exercise, replace=replace)
    v = d["version"]
    if opposing:
        v = (await _save(db, name, {**d, "version": v}, opposing_view=opposing))["version"]
    tell = {"model_observation": "A fox could not reach grapes and said they were sour."} if exercise == "fable" else {}
    await _save(db, name, {**d, "version": v}, model_read=True, text=text, **tell)
    await routes.complete(name, d["id"], auth=PARENT, db=db)
    return d


async def _pending(db, name="Gil"):
    return [p for p in (await routes.list_proposals(name, auth=PARENT, db=db))["proposals"]
            if p["status"] == "pending"]


async def _decide(db, pid, name="Gil", **kw):
    return await routes.decide_proposal(name, pid, routes.DecisionRequest(**kw), auth=PARENT, db=db)


async def _vector(db, name, area):
    row = (await db.execute(select(MasteryProfile).where(MasteryProfile.student_name == name,
                                                         MasteryProfile.subject_area == area))).scalar_one_or_none()
    if row is None:
        return None, 0
    return decrypt_json(row.profile_enc, student_aad("mastery_profiles", "profile_enc", name, area),
                        await student_keys.get_existing(db, name)), row.evidence_count


def _dec(band, exercise, secure, day, support="guided", status="approved"):
    return {"status": status, "band": band, "exercise": exercise, "secure": secure, "support": support,
            "day": day, "decided_at": day + "T12:00:00"}


# ── T1: exercises and eligibility ────────────────────────────────────────────

def test_grades_3_to_5_need_the_readiness_confirmation():
    assert es.band_for(_cfg("x", "4", essay_ready_to_write=True)) == "grammar"
    assert es.band_for(_cfg("x", "3", essay_ready_to_write=True)) == "grammar"
    assert es.band_for(_cfg("x", "4")) is None
    assert es.band_for(_cfg("x", "2", essay_ready_to_write=True)) is None
    assert es.band_for(_cfg("x", "7")) == "logic" and es.band_for(_cfg("x", "10")) == "rhetoric"


def test_the_exercises_and_the_ladder():
    assert es.GRAMMAR_EXERCISES == ("fable", "narrative", "description")
    assert "narration" not in es.ALL_EXERCISES      # narration stays in the ordinary lessons
    assert es.LADDER == (("grammar", "fable"), ("grammar", "narrative"), ("grammar", "description"),
                         ("logic", "narrative"), ("logic", "refutation"),
                         ("rhetoric", "refutation"), ("rhetoric", "thesis"))
    assert es.exercise_label("fable", "en", "grammar") == "Write your own fable (fable)"
    assert es.exercise_label("narrative", "en", "grammar") == "Write a story (narrative)"
    assert es.exercise_label("description", "en", "grammar") == "Describe something (description)"


@pytest.mark.asyncio
async def test_a_new_grade_4_writer_starts_on_the_first_rung(db):
    status = await routes.status("Gil", subject=LA, auth=PARENT, db=db)
    assert [e["id"] for e in status["exercises"]] == ["fable"] and status["suggested"] == "fable"
    assert (await _code(_start(db, exercise="narrative")))[0] == 422
    assert (await _code(_start(db, exercise="thesis")))[0] == 422


@pytest.mark.asyncio
async def test_not_yet_ready_means_narration_in_the_lessons(db):
    status = await routes.status("Cal", subject=LA, auth=PARENT, db=db)
    assert status["reason"] == "grade" and status["narration_first"] is True and status["exercises"] == []
    assert (await routes.status("Ada", subject=LA, auth=PARENT, db=db))["narration_first"] is False
    assert (await _code(_start(db, "Cal")))[0] == 404


@pytest.mark.asyncio
async def test_the_wrong_stage_subject_or_role_is_refused(db):
    assert (await _code(_start(db, "Ada", exercise="fable")))[0] == 422
    assert (await _code(_start(db, "Gil", subject=Subject.history)))[0] == 404
    for other in ({"role": "educator"}, {"role": "demo_code"}):
        assert (await _code(routes.status("Gil", subject=LA, auth=other, db=db)))[0] == 404


def test_the_tutor_gate_and_its_tool_follow_the_readiness_gate():
    allowed = ai_service._essay_studio_allowed
    gil = _cfg("Gil", "4", essay_ready_to_write=True)
    assert allowed(gil, LA, None, [], session_id="p2-a")
    assert not allowed(_cfg("Cal", "4"), LA, None, [], session_id="p2-b")
    assert set(ai_service._essay_exercises(gil)) == {"fable", "narrative", "description"}
    note = ai_service._essay_studio_note(gil, LA, None, [], session_id="p2-c")
    assert "never\nsuggest a plot, a character or a setting" in note and "family details" in note
    tool = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_essay_studio")
    assert tool["input_schema"]["properties"]["exercise"]["enum"] == list(es.ALL_EXERCISES)


# ── T2: the grades 3-5 flow ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_fable_reads_a_model_tells_it_back_plans_and_reads_it_again(db):
    d = await _start(db)
    assert d["grammar_stage"] and d["tell_back_prompt"] == es.TELL_BACK["en"]
    assert d["read_aloud_prompt"] == es.READ_ALOUD["en"]
    assert d["reflect_questions"] == list(es._GRAMMAR_CHECKS["en"]["fable"]) and 2 <= len(d["reflect_questions"]) <= 3
    assert d["structure_labels"] == list(es.STRUCTURE_LABELS["en"]["fable"])
    assert d["starting_ideas"] == list(es.STARTING_IDEAS["en"]["fable"])
    assert {c["id"] for c in d["criteria"]} == {"sequence", "completeness", "detail", "language_quality"}


def test_the_story_reflection_is_optional_and_nothing_asks_for_names():
    assert es.OPTIONAL_FOLLOW_UP["narrative"]["en"] == ("If you like: how will doing something different "
                                                        "change how you feel?")
    for lang in ("en", "es"):
        texts = [q for ex in es.GRAMMAR_EXERCISES for q in es._GRAMMAR_CHECKS[lang][ex]
                 + es.STRUCTURE_LABELS[lang][ex] + es.STARTING_IDEAS[lang][ex]]
        for q in texts + [es.TELL_BACK[lang], es.READ_ALOUD[lang]]:
            for word in ("name", "your family", "where do you live", "nombre", "tu familia"):
                assert word not in q.lower(), q


def test_starting_ideas_are_kinds_of_idea_never_a_named_character():
    for lang in ("en", "es"):
        for ideas in es.STARTING_IDEAS[lang].values():
            for idea in ideas:
                assert not any(w[:1].isupper() for w in idea.split()[1:]), idea


@pytest.mark.asyncio
async def test_more_help_and_try_it_myself_change_only_the_fixed_prompts(db):
    d = await _start(db)
    step = lambda direction: routes.support_step("Gil", d["id"], routes.SupportStepRequest(direction=direction),
                                                 auth=PARENT, db=db)
    assert (await step("try_myself"))["structure_labels"]
    out = await step("try_myself")
    assert out == {"structure_labels": [], "starting_ideas": []}
    assert (await step("more_help"))["structure_labels"]


# ── T3/T4: the pending proposal and the approver ────────────────────────────

@pytest.mark.asyncio
async def test_finishing_makes_one_pending_proposal_with_parts_beside_the_students_words(db, model):
    d = await _finish(db)
    [p] = await _pending(db)
    assert p["draft_id"] == d["id"] and p["text"] == STORY and p["decision"] is None
    assert {x["part"] for x in p["proposal"]["parts"]} == {"beginning", "end"}
    assert all(x["quote"] in STORY for x in p["proposal"]["parts"])
    assert "synthesis" not in p["proposal"]["ratings"]
    # The model was asked through the routed client, at temperature 0.
    assert model.calls and model.calls[-1]["temperature"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    {**GOOD, "parts": [{"part": "beginning", "quote": "a sly old wolf", "observation": "x"}]},   # invented words
    {**GOOD, "ratings": {**GOOD["ratings"], "detail": 4}},          # a number, never accepted
    {**GOOD, "ratings": {**GOOD["ratings"], "detail": "great"}},
    {**GOOD, "ratings": {k: v for k, v in GOOD["ratings"].items() if k != "detail"}},
    {**GOOD, "secure": "yes"},
    {**GOOD, "support": "expert"},
    "not json",
])
async def test_an_unusable_reading_makes_no_proposal(db, model, bad):
    model.reply = bad
    await _finish(db)
    assert await _pending(db) == []


@pytest.mark.asyncio
async def test_finishing_never_fails_when_the_reading_does(db, model):
    model.reply = RuntimeError("model down")
    d = await _finish(db)
    assert (await routes.get_draft("Gil", d["id"], auth=PARENT, db=db))["status"] == "finished"
    model.reply = GOOD
    await routes.request_proposal("Gil", d["id"], auth=PARENT, db=db)
    assert len(await _pending(db)) == 1
    assert (await _code(routes.request_proposal("Gil", d["id"], auth=PARENT, db=db)))[1] == {"code": "proposal_pending"}


@pytest.mark.asyncio
async def test_nothing_reaches_mastery_until_a_parent_approves(db, model):
    await _finish(db)
    assert await _vector(db, "Gil", "composition") == (None, 0)
    # Placement and support ignore a pending proposal.
    support = await routes.get_support("Gil", auth=PARENT, db=db)
    assert support["support"] == "modeled" and support["rung"] == 0


@pytest.mark.asyncio
async def test_accept_applies_the_four_domains_and_leaves_synthesis_untouched(db, model):
    await _finish(db)
    [p] = await _pending(db)
    out = await _decide(db, p["id"], action="accept")
    assert out["status"] == "approved" and out["decision"]["applied"]["composition"] is True
    vector, count = await _vector(db, "Gil", "composition")
    assert count == 1 and vector["synthesis"] == 0.5
    assert vector["completeness"] > 0.5 and set(vector) == set(es.COMPOSITION_DOMAINS)


@pytest.mark.asyncio
async def test_an_edit_applies_the_edited_values_and_records_each_edit(db, model):
    await _finish(db)
    [p] = await _pending(db)
    out = await _decide(db, p["id"], action="edit", ratings={"detail": "not_yet"}, secure=False)
    assert out["status"] == "edited"
    assert out["decision"]["edits"] == {"ratings.detail": {"proposed": "developing", "chosen": "not_yet"},
                                        "secure": {"proposed": True, "chosen": False}}
    vector, _ = await _vector(db, "Gil", "composition")
    assert vector["detail"] < 0.5     # the edited "not yet", not the proposed "developing"
    assert out["decision"]["by_role"] == "parent" and out["decision"]["decided_at"]


@pytest.mark.asyncio
async def test_a_rejection_applies_nothing_and_a_decision_is_final(db, model):
    await _finish(db)
    [p] = await _pending(db)
    out = await _decide(db, p["id"], action="reject")
    assert out["status"] == "rejected" and out["decision"]["final"] is None
    assert await _vector(db, "Gil", "composition") == (None, 0)
    assert (await _code(_decide(db, p["id"], action="accept")))[1] == {"code": "already_decided"}


@pytest.mark.asyncio
async def test_an_edit_may_not_add_a_domain_or_use_a_number(db, model):
    await _finish(db)
    [p] = await _pending(db)
    assert (await _code(_decide(db, p["id"], action="edit", ratings={"synthesis": "secure"})))[0] == 422
    with pytest.raises(Exception):
        routes.DecisionRequest(action="edit", ratings={"detail": 3})


@pytest.mark.asyncio
async def test_only_one_approved_essay_a_day_counts(db, model):
    await _finish(db)
    await _decide(db, (await _pending(db))[0]["id"], action="accept")
    await _finish(db)
    second = await _decide(db, (await _pending(db))[0]["id"], action="accept")
    assert second["decision"]["counted"] is False
    assert (await _vector(db, "Gil", "composition"))[1] == 1


@pytest.mark.asyncio
async def test_the_once_a_day_count_reads_decisions_the_session_already_holds(db, model):
    """The decision is written by UPDATEs that bypass the session's identity
    map. A proposal row still held in that map (here, deliberately) must be
    re-read, or the first decision looks pending and a second essay counts
    the same day. CI hit this; CPython freeing the rows hid it locally."""
    from core.database import EssayProposal

    await _finish(db)
    held = (await db.execute(select(EssayProposal))).scalars().all()
    await _decide(db, (await _pending(db))[0]["id"], action="accept")
    await _finish(db)
    held += (await db.execute(select(EssayProposal))).scalars().all()
    second = await _decide(db, (await _pending(db))[0]["id"], action="accept")
    assert held and second["decision"]["counted"] is False
    assert (await _vector(db, "Gil", "composition"))[1] == 1


@pytest.mark.asyncio
async def test_only_domain_ratings_reach_mastery_never_the_parts(db, model):
    await _finish(db)
    await _decide(db, (await _pending(db))[0]["id"], action="accept")
    vector, _ = await _vector(db, "Gil", "composition")
    blob = json.dumps(vector)
    assert "fox" not in blob and "grapes" not in blob and set(vector) == set(es.COMPOSITION_DOMAINS)
    from core.database import DiagnosticEvidenceLog
    assert (await db.execute(select(func.count()).select_from(DiagnosticEvidenceLog))).scalar_one() == 0


@pytest.mark.asyncio
async def test_argument_ratings_go_to_their_own_row(db, model):
    model.reply = {"parts": [{"part": "claim", "quote": "It was not fair", "observation": "States the claim."}],
                   "ratings": {"completeness": "developing", "sequence": "developing", "detail": "developing",
                               "language_quality": "developing", "synthesis": "developing", "position": "secure",
                               "opposing_view": "secure"},
                   "secure": False, "support": "guided"}
    await _finish(db, "Ada", "refutation", "It was not fair to anyone.", opposing="Its makers said it kept order.")
    await _decide(db, (await _pending(db, "Ada"))[0]["id"], "Ada", action="accept")
    composition, _ = await _vector(db, "Ada", "composition")
    argument, count = await _vector(db, "Ada", "argument")
    assert set(composition) == set(es.COMPOSITION_DOMAINS) and "position" not in composition
    assert count == 1 and argument["position"] > argument["audience"] == 0.5


def test_the_argument_blend_mirrors_the_composition_blend():
    from services.diagnostic.composition import CALIBRATION_THRESHOLD, apply_assessment
    from services.diagnostic.mastery import calibration_weight_for
    assert es.ARGUMENT_CALIBRATION_THRESHOLD == CALIBRATION_THRESHOLD
    for n in range(4):
        assert es.argument_weight(n) == calibration_weight_for(n, CALIBRATION_THRESHOLD)
        mine = es.blend_argument({"position": 0.5}, {"position": 5}, n)["position"]   # numbers only inside
        theirs = apply_assessment({"sequence": 0.5}, {"sequence": 5}, calibration_weight_for(n, CALIBRATION_THRESHOLD))[0]["sequence"]
        assert mine == theirs


@pytest.mark.asyncio
async def test_nothing_is_applied_when_mastery_profiles_are_not_retained(db, model, monkeypatch):
    monkeypatch.setattr(settings, "retain_mastery_profiles", False)
    await _finish(db)
    out = await _decide(db, (await _pending(db))[0]["id"], action="accept")
    assert out["decision"]["applied"] == {"composition": False, "argument": False}
    assert (await db.execute(select(func.count()).select_from(MasteryProfile))).scalar_one() == 0


@pytest.mark.asyncio
async def test_with_drafts_kept_in_memory_there_are_no_proposals(db, model, monkeypatch):
    monkeypatch.setattr(settings, "essay_studio_save_drafts", False)
    await _finish(db)
    assert (await routes.list_proposals("Gil", auth=PARENT, db=db))["proposals"] == []
    assert model.calls == []


@pytest.mark.asyncio
async def test_the_student_never_sees_a_rating_level_or_proposal(db, model):
    d = await _finish(db)
    full = await routes.get_draft("Gil", d["id"], auth=PARENT, db=db)
    status = await routes.status("Gil", subject=LA, auth=PARENT, db=db)
    blob = json.dumps([full, status]).lower()
    for word in ('"ratings"', '"secure"', '"support"', '"proposal"', '"modeled"', '"guided"', '"independent"',
                 '"rung"', '"score"'):
        assert word not in blob, word


def test_only_a_parent_reaches_proposals_support_archive_and_delete():
    from core.deps import require_parent
    guarded = (routes.list_proposals, routes.request_proposal, routes.decide_proposal, routes.get_support,
               routes.set_support, routes.archive_draft, routes.restore_draft, routes.delete_draft, routes.list_drafts)
    for route in routes.router.routes:
        if route.endpoint in guarded:
            assert any(d.call is require_parent for d in route.dependant.dependencies), route.path


@pytest.mark.asyncio
async def test_a_decision_is_audited_without_any_writing(db, model):
    await _finish(db)
    [p] = await _pending(db)
    with patch.object(routes, "log_event", AsyncMock()) as log:
        await _decide(db, p["id"], action="edit", ratings={"detail": "not_yet"})
    kw = log.await_args.kwargs
    assert kw["detail"].startswith(f"draft={p['draft_id']} proposal={p['id']} decision=edited edited=ratings.detail")
    assert "fox" not in kw["detail"]


@pytest.mark.asyncio
async def test_another_students_proposal_cannot_be_decided(db, model):
    await _finish(db)
    [p] = await _pending(db)
    assert (await _code(_decide(db, p["id"], "Hal", action="accept")))[0] == 404


# ── T6: ladder placement and support, from approved evidence only ────────────

def test_a_rung_is_secure_only_on_two_different_days():
    one_day = [_dec("grammar", "fable", True, "2026-11-01"), _dec("grammar", "fable", True, "2026-11-01")]
    assert not es.rung_secure(("grammar", "fable"), one_day)
    assert es.placement("grammar", one_day) == 0
    two_days = one_day + [_dec("grammar", "fable", True, "2026-11-02")]
    assert es.rung_secure(("grammar", "fable"), two_days) and es.placement("grammar", two_days) == 1


def test_pending_and_rejected_evidence_carries_no_weight():
    ds = [_dec("grammar", "fable", True, "2026-11-01", status="pending"),
          _dec("grammar", "fable", True, "2026-11-02", status="rejected")]
    assert es.placement("grammar", ds) == 0 and es.support_level("grammar", ds) == "modeled"


def test_two_unsecure_pieces_step_down_one_rung_but_never_below_two_secure_rungs():
    down = [_dec("logic", "narrative", False, "2026-11-01"), _dec("logic", "narrative", False, "2026-11-02")]
    assert es.placement("logic", down) == 2                       # one rung down, to description
    # One secure rung below does not stop the descent (owner decision 13).
    one = [_dec("grammar", "description", True, d) for d in ("2026-10-03", "2026-10-04")] + down
    assert es.placement("logic", one) == 2
    # Two consecutive secure rungs do: never below the upper one.
    pair = [_dec("grammar", "narrative", True, d) for d in ("2026-10-01", "2026-10-02")] + one
    refut = [_dec("logic", "refutation", False, d) for d in ("2026-11-05", "2026-11-06")]
    two_secure_then_struggle = (pair + [_dec("logic", "narrative", True, d) for d in ("2026-11-03", "2026-11-04")]
                                + refut)
    assert es.placement("logic", two_secure_then_struggle) == 3   # stops at the upper rung of a secure pair


def test_the_grade_sets_only_the_starting_rung():
    assert [es.placement(b, []) for b in ("grammar", "logic", "rhetoric")] == [0, 3, 5]


def test_support_follows_the_latest_approved_decision_and_the_override_wins():
    ds = [_dec("grammar", "fable", True, "2026-11-01", support="guided")]
    assert es.support_level("grammar", ds) == "guided"
    assert es.support_level("grammar", ds, "independent") == "independent"
    assert es.placement("grammar", [], 4) == 4


@pytest.mark.asyncio
async def test_the_parent_override_beats_the_inferred_level_and_is_stored_encrypted(db):
    out = await routes.set_support("Gil", routes.SupportOverrideRequest(support="independent", rung=1),
                                   auth=PARENT, db=db)
    assert out["support"] == "independent" and out["inferred_support"] == "modeled"
    assert out["rung"] == 1 and out["inferred_rung"] == 0
    status = await routes.status("Gil", subject=LA, auth=PARENT, db=db)
    assert [e["id"] for e in status["exercises"]] == ["fable", "narrative"]
    from core.database import EssaySupportSetting
    row = await db.get(EssaySupportSetting, "Gil")
    assert b"independent" not in row.setting_enc
    out = await routes.set_support("Gil", routes.SupportOverrideRequest(), auth=PARENT, db=db)
    assert out["override"] is None and await db.get(EssaySupportSetting, "Gil") is None


@pytest.mark.asyncio
async def test_approved_secure_pieces_advance_the_student_through_the_route(db, model, monkeypatch):
    for day in ("2026-11-01", "2026-11-02"):
        monkeypatch.setattr(routes, "datetime", _FrozenDatetime(day))
        await _finish(db)
        await _decide(db, (await _pending(db))[0]["id"], action="accept")
    status = await routes.status("Gil", subject=LA, auth=PARENT, db=db)
    assert [e["id"] for e in status["exercises"]] == ["fable", "narrative"] and status["suggested"] == "narrative"


class _FrozenDatetime:
    """`routers.essay_studio.datetime` with `now` fixed to a day."""
    def __init__(self, day):
        from datetime import datetime as real, timezone as tz
        self._now = real.fromisoformat(day + "T12:00:00").replace(tzinfo=tz.utc)
        self._real = real

    def now(self, tz=None):
        return self._now

    def __getattr__(self, name):
        return getattr(self._real, name)


# ── T7: the prompts ──────────────────────────────────────────────────────────

def test_the_two_this_not_that_lines_are_replaced():
    for exercise, band in (("narrative", "logic"), ("refutation", "logic"), ("thesis", "rhetoric"),
                           ("fable", "grammar")):
        p = es.coaching_system_prompt(exercise, "draft", band)
        assert "You are a guide, not the teacher, and not a grader." not in p
        assert "Ask a question that helps them write it themselves." not in p
        assert "You are a guide who helps the student decide what to work on next." in p
        assert "Ask a question that leads the student to write the next part in their own words." in p
        for rule in ("Never write any part of their essay", "Never invent a quotation", "Never give a grade",
                     "Never offer wording to use", "No dashes"):
            assert rule in p


def test_each_criterion_code_carries_its_plain_name():
    p = es.coaching_system_prompt("refutation", "draft", "logic")
    assert "sequence (the order of your ideas)" in p and "opposing_view (the other side)" in p
    assert '"criterion": one allowed criterion id' in p


def test_the_grade_3_to_5_prompt_is_short_plain_form_only_and_never_supplies_ideas():
    p = es.coaching_system_prompt("fable", "draft", "grammar", support="modeled")
    assert "grades 3 to 5" in p and "Keep every sentence short, with one idea in it." in p
    assert "Never ask for names, places or family details." in p
    assert "Never supply a plot, a character, a setting or an idea" in p
    assert "form: sequence" in p and "completeness" in p and "reasoning:" not in p and "synthesis" not in p
    assert "Never supply a plot" not in es.coaching_system_prompt("narrative", "draft", "logic")


def test_the_proposal_prompt_reads_parts_and_never_judges_against_a_source():
    p = es.proposal_system_prompt("fable", "grammar")
    assert "beginning, middle, end" in p and "synthesis" not in p
    assert "Never judge the piece against a source text." in p and "never shown to the student" in p
    assert "claim, test, reply" in es.proposal_system_prompt("refutation", "logic")


# ── T8: Archive and Delete ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_archive_is_the_usual_action_and_restore_undoes_it(db, model):
    d = await _finish(db, "Ada", "narrative", PARAGRAPH)
    assert (await routes.archive_draft("Ada", d["id"], auth=PARENT, db=db))["status"] == "archived"
    assert (await db.execute(select(func.count()).select_from(EssayDraft))).scalar_one() == 1
    assert (await routes.restore_draft("Ada", d["id"], auth=PARENT, db=db))["status"] == "finished"


@pytest.mark.asyncio
async def test_an_unfinished_essay_restored_beside_a_new_one_comes_back_set_aside(db):
    first = await routes.start("Ada", routes.StartRequest(subject=LA, exercise="narrative", prompt="One"),
                               auth=PARENT, db=db)
    await routes.archive_draft("Ada", first["id"], auth=PARENT, db=db)
    second = await routes.start("Ada", routes.StartRequest(subject=LA, exercise="narrative", prompt="Two"),
                                auth=PARENT, db=db)
    assert (await routes.restore_draft("Ada", first["id"], auth=PARENT, db=db))["status"] == "set_aside"
    assert (await routes.active_draft("Ada", auth=PARENT, db=db))["id"] == second["id"]


@pytest.mark.asyncio
async def test_a_child_never_sees_an_archived_essay(db, model, monkeypatch):
    d = await _finish(db, "Ada", "narrative", PARAGRAPH)
    await routes.archive_draft("Ada", d["id"], auth=PARENT, db=db)
    ada = {"role": "child", "learner": "Ada", "learner_pin_nonce": "n"}
    monkeypatch.setattr("core.child_pin.token_is_live", AsyncMock(return_value=True))
    assert (await _code(routes.get_draft("Ada", d["id"], auth=ada, db=db)))[0] == 404


@pytest.mark.asyncio
async def test_delete_removes_the_draft_and_its_proposal(db, model):
    from core.database import EssayProposal
    d = await _finish(db)
    await routes.delete_draft("Gil", d["id"], auth=PARENT, db=db)
    assert (await db.execute(select(func.count()).select_from(EssayProposal))).scalar_one() == 0


@pytest.mark.asyncio
async def test_student_deletion_removes_drafts_proposals_settings_and_rows(db, model):
    from core.database import EssayProposal, EssaySupportSetting
    from services.student_deletion import delete_all_student_data
    d = await _finish(db)
    await routes.archive_draft("Gil", d["id"], auth=PARENT, db=db)
    await routes.set_support("Gil", routes.SupportOverrideRequest(support="guided"), auth=PARENT, db=db)
    await _decide(db, (await _pending(db))[0]["id"], action="accept")
    await delete_all_student_data(db, "Gil")
    for model_ in (EssayDraft, EssayProposal, EssaySupportSetting, MasteryProfile):
        assert (await db.execute(select(func.count()).select_from(model_)
                                 .where(model_.student_name == "Gil"))).scalar_one() == 0


@pytest.mark.asyncio
async def test_another_familys_learner_cannot_be_archived_by_draft_id(db, model):
    d = await _finish(db, "Ada", "narrative", PARAGRAPH)
    assert (await _code(routes.archive_draft("Ben", d["id"], auth=PARENT, db=db)))[0] == 404
    assert (await _code(routes.restore_draft("Ben", d["id"], auth=PARENT, db=db)))[0] == 404


# ── T9: the classical contract and the scope fence ──────────────────────────

@pytest.mark.asyncio
async def test_contract_a_model_is_read_before_the_student_writes(db):
    d = await _start(db)
    assert (await _code(_save(db, "Gil", d, text=STORY)))[1] == {"code": "model_first"}
    assert (await _code(_save(db, "Gil", d, model_read=True, text=STORY)))[1] == {"code": "tell_back_first"}
    ok = await _save(db, "Gil", d, model_read=True, model_observation="A fox wanted grapes.", text=STORY)
    assert ok["version"] == 2


@pytest.mark.parametrize("text", [
    "Begin your story with Once upon a time there lived a king.",
    "Start with The river rose in the night.",
    "Empieza tu cuento con Había una vez un rey.",
])
def test_contract_bede_never_hands_over_a_sentence_starter(text):
    draft = {"exercise": "fable", "band": "grammar", "text": "x"}
    with pytest.raises(es.CoachingUnusable):
        es.clean_coaching({"criterion": "sequence", "note": text, "question": "What came first?"},
                          draft=draft, stage="draft", draft_version=1)


@pytest.mark.parametrize("question", [
    "Can you start with who is in the story?",
    "Could you begin with the part where the river rose?",
    "¿Puedes empezar con quién está en el cuento?",
])
def test_pointing_at_a_part_is_still_allowed(question):
    draft = {"exercise": "fable", "band": "grammar", "text": "x"}
    assert es.clean_coaching({"criterion": "sequence", "note": "You tell the end first.", "question": question},
                             draft=draft, stage="draft", draft_version=1)


@pytest.mark.asyncio
async def test_contract_the_other_side_comes_before_any_reply(db):
    d = await routes.start("Ada", routes.StartRequest(subject=LA, exercise="refutation", prompt="Was it fair?"),
                           auth=PARENT, db=db)
    assert (await _code(_save(db, "Ada", d, text="It was not fair.")))[1] == {"code": "opposing_view_first"}
    ok = await _save(db, "Ada", d, opposing_view="Its makers said it kept order.", text="It was not fair.")
    assert ok["version"] == 2


@pytest.mark.asyncio
async def test_writing_already_saved_is_never_refused_so_no_draft_gets_stuck(db, monkeypatch):
    """A refutation written before the other-side rule keeps saving. Session
    mode, where _write stores the whole draft, plants the old writing."""
    monkeypatch.setattr(settings, "essay_studio_save_drafts", False)
    d = await routes.start("Ada", routes.StartRequest(subject=LA, exercise="refutation", prompt="Was it fair?"),
                           auth=PARENT, db=db)
    record = await routes._one(db, "Ada", PARENT, d["id"])
    record.detail["text"] = "Written before the rule."
    await routes._write(db, "Ada", PARENT, record)
    assert (await _save(db, "Ada", d, text="Written before the rule, and more."))["version"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("saved", [True, False])
async def test_a_refused_save_changes_nothing(db, monkeypatch, saved):
    monkeypatch.setattr(settings, "essay_studio_save_drafts", saved)
    d = await _start(db)
    await _code(_save(db, "Gil", d, position="kept?", text=STORY))
    again = await routes.get_draft("Gil", d["id"], auth=PARENT, db=db)
    assert again["text"] == "" and again["position"] == "" and again["version"] == 1


def test_contract_feedback_is_formative_and_has_no_score():
    ids = {c[0] for c in es.CRITERIA}
    assert not ids & {"grade", "score", "level", "rank", "percentile", "benchmark"}


def _source(path):
    import pathlib
    return (pathlib.Path(__file__).resolve().parents[1] / path).read_text()


def test_scope_fence_the_only_contact_with_the_diagnostic_package_is_the_composition_entry_point():
    import re as _re
    for path in ("routers/essay_studio.py", "services/essay_studio.py"):
        src = _source(path)
        imports = _re.findall(r"from services\.diagnostic[\w.]* import [\w, ]+", src)
        allowed = {"from services.diagnostic.composition import process_assessment"}
        assert set(imports) <= allowed, (path, imports)
        for name in ("assess_narration", "_save_assessment", "record_skill_evidence", "SkillActivityLog",
                     "DiagnosticEvidenceLog", "_record_work_done"):
            assert name not in src, (path, name)


def test_user_facing_copy_names_no_program_or_test_and_never_says_classical_alone():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    texts = [json.dumps(json.loads((root / f"homeschool-tutor/src/i18n/locales/{lang}.json").read_text())
                        .get("essayStudio", {}), ensure_ascii=False) for lang in ("en", "es")]
    for lang in ("en", "es"):
        for table in (es._GRAMMAR_CHECKS, es.STRUCTURE_LABELS, es.STARTING_IDEAS):
            texts.append(json.dumps(table[lang], ensure_ascii=False))
    for text in texts:
        low = text.lower()
        for name in ("classic learning test", "clt", "memoria press", "classical academic press",
                     "well-trained mind", "institute for excellence"):
            assert name not in low, name
        for i in [m.start() for m in __import__("re").finditer("classical", low)]:
            assert low[max(0, i - 30):i].endswith("built on ") or "writing practice" in low[i:i + 30], text[i-40:i+40]


# ── T10: the constructed reference set ───────────────────────────────────────

def test_the_reference_set_is_well_formed_and_says_it_is_constructed():
    from services import essay_reference
    ref = essay_reference.load()
    assert "NOT human-scored" in ref["_note"]
    ids = {p["id"] for p in ref["pieces"]}
    assert {p["band"] for p in ref["pieces"]} == {"grammar", "logic", "rhetoric"}
    for p in ref["pieces"]:
        assert p["exercise"] in es.STAGE_EXERCISES[p["band"]] and p["text"].strip() and p["trait"]
    for rel in ref["expect"]:
        assert rel["higher"] in ids and rel["lower"] in ids
        band = next(p["band"] for p in ref["pieces"] if p["id"] == rel["higher"])
        ex = next(p["exercise"] for p in ref["pieces"] if p["id"] == rel["higher"])
        assert rel["domain"] in es.proposal_domains(ex, band), rel


def test_the_consistency_check_reports_passes_failures_and_gaps():
    from services import essay_reference
    ref = {"expect": [{"higher": "a", "lower": "b", "domain": "detail"},
                      {"higher": "a", "lower": "c", "domain": "detail"}],
           "secure_expected": {"a": True, "b": False}}
    out = essay_reference.check({"a": {"ratings": {"detail": "secure"}, "secure": True},
                                 "b": {"ratings": {"detail": "secure"}, "secure": True}}, ref)
    assert essay_reference.check({"a": {"ratings": {"detail": "secure"}, "secure": True},
                                  "b": {"ratings": {"detail": "developing"}, "secure": False},
                                  "c": {"ratings": {"detail": "not_yet"}}}, ref)["failed"] == []
    assert out == {"passed": ["a secure=True"], "failed": ["a > b on detail", "b secure=False"],
                   "missing": ["a > c on detail"]}


@pytest.mark.asyncio
async def test_concurrent_decisions_apply_once(db, model):
    """Two decisions on one proposal at the same moment: one wins, the other
    is told it was already decided, and mastery moves once (review B1)."""
    await _finish(db)
    [p] = await _pending(db)
    results = await asyncio.gather(_decide(db, p["id"], action="accept"), _decide(db, p["id"], action="accept"),
                                   return_exceptions=True)
    wins = [r for r in results if isinstance(r, dict)]
    losses = [r for r in results if isinstance(r, HTTPException)]
    assert len(wins) == 1 and len(losses) == 1 and losses[0].detail == {"code": "already_decided"}
    assert (await _vector(db, "Gil", "composition"))[1] == 1


@pytest.mark.asyncio
async def test_a_decided_proposal_cannot_be_claimed_twice_even_without_the_lock(db, model, monkeypatch):
    """The guarded UPDATE holds on its own: with the per-student lock gone,
    a stale second decision still finds nothing pending."""
    await _finish(db)
    [p] = await _pending(db)
    await _decide(db, p["id"], action="accept")
    stale = [{**x, "status": "pending"} for x in await routes._proposals(db, "Gil")]
    monkeypatch.setattr(routes, "_proposals", AsyncMock(return_value=stale))
    assert (await _code(routes._decide_locked("Gil", p["id"], routes.DecisionRequest(action="accept"),
                                              None, PARENT, db)))[1] == {"code": "already_decided"}
    assert (await _vector(db, "Gil", "composition"))[1] == 1


@pytest.mark.asyncio
async def test_the_parent_override_wins_over_the_childs_buttons_for_coaching(db, model):
    await routes.set_support("Gil", routes.SupportOverrideRequest(support="modeled"), auth=PARENT, db=db)
    d = await _start(db)
    for _ in range(2):
        await routes.support_step("Gil", d["id"], routes.SupportStepRequest(direction="try_myself"), auth=PARENT, db=db)
    record = await routes._one(db, "Gil", PARENT, d["id"])
    config = await routes._config(db, "Gil")
    ctx = await routes._context(db, "Gil", PARENT, config)
    assert routes._draft_support(record, ctx, for_coaching=True) == "modeled"
    assert routes._draft_support(record, ctx) == "independent"     # the visible prompts still respond


def test_a_grade_7_student_on_a_grades_3_to_5_rung_is_spoken_to_as_grade_7():
    p = es.coaching_system_prompt("description", "draft", "grammar", student_band="logic")
    assert "grades 6 to 12" in p and "grades 3 to 5" not in p
    assert "form: sequence" in p and "Never supply a plot" in p


@pytest.mark.asyncio
async def test_the_child_path_never_carries_a_rating_level_or_proposal(db, model, monkeypatch):
    monkeypatch.setattr("core.child_pin.token_is_live", AsyncMock(return_value=True))
    gil = {"role": "child", "learner": "Gil", "learner_pin_nonce": "n"}
    d = await routes.start("Gil", routes.StartRequest(subject=LA, exercise="fable", prompt="The fox."), auth=gil, db=db)
    await routes.save("Gil", d["id"], routes.SaveRequest(version=1, model_read=True, model_observation="A fox.",
                                                         text=STORY), auth=gil, db=db)
    done = await routes.complete("Gil", d["id"], auth=gil, db=db)
    status = await routes.status("Gil", subject=LA, auth=gil, db=db)
    blob = json.dumps([d, done, status]).lower()
    for word in ('"ratings"', '"secure"', '"proposal"', '"modeled"', '"guided"', '"independent"', '"rung"'):
        assert word not in blob, word
    assert len(await _pending(db)) == 1      # the reading exists, for the parent only


def test_descent_stops_at_the_upper_rung_of_a_secure_pair_even_when_that_rung_struggles_later():
    ds = ([_dec("grammar", "description", True, d) for d in ("2026-10-01", "2026-10-02")]
          + [_dec("logic", "narrative", True, d) for d in ("2026-10-10", "2026-10-11")]
          + [_dec("logic", "narrative", False, d) for d in ("2026-10-20", "2026-10-21")]
          + [_dec("logic", "refutation", False, d) for d in ("2026-11-01", "2026-11-02")])
    assert es.placement("logic", ds) == 3



# ── Words, never numbers; the household's day ──────────────────────────────

def _numbers_in(value):
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [value]
    if isinstance(value, dict):
        return [n for v in value.values() for n in _numbers_in(v)]
    if isinstance(value, list):
        return [n for v in value for n in _numbers_in(v)]
    return []


@pytest.mark.asyncio
async def test_ratings_are_words_everywhere_a_person_sees_them(db, model):
    await _finish(db)
    [p] = await _pending(db)
    assert set(p["proposal"]["ratings"].values()) <= set(es.RATING_WORDS)
    out = await _decide(db, p["id"], action="edit", ratings={"detail": "secure"})
    assert _numbers_in(out["decision"]["final"]["ratings"]) == []
    assert _numbers_in(out["decision"]["edits"]) == []
    # The parent's export holds the same words.
    from services.student_export import export_student
    exported = await export_student(db, "Gil")
    readings = json.dumps({k: v for k, v in exported.get("tables", exported).items() if "essay_proposals" in k},
                          default=str)
    assert "essay_proposals" in json.dumps(exported, default=str)
    assert '"developing"' in readings or '"secure"' in readings
    # The existing mastery vector's probabilities are the engine's own record
    # (unchanged by this work); the readings themselves carry words only.
    for domain in ("completeness", "sequence", "detail", "language_quality"):
        for n in "12345":
            assert f'"{domain}": {n}' not in readings


def test_words_become_numbers_only_on_the_way_into_the_existing_update():
    assert es.rating_scores({"detail": "not_yet", "sequence": "developing", "completeness": "secure"}) == {
        "detail": 2, "sequence": 3, "completeness": 4}


def test_a_day_is_a_calendar_day_in_the_households_zone():
    from datetime import datetime, timezone
    late = datetime(2026, 11, 29, 3, 30, tzinfo=timezone.utc)       # still the 28th in Chicago
    assert routes.household_day(late, "America/Chicago") == ("2026-11-28", "America/Chicago")
    assert routes.household_day(late, None) == ("2026-11-29", "UTC")
    assert routes.household_day(late, "Not/AZone") == ("2026-11-29", "UTC")


@pytest.mark.asyncio
async def test_two_essays_on_one_household_evening_count_once(db, model, monkeypatch):
    """At 21:00 and 23:30 in Chicago the UTC date changes between them; in the
    household's zone it is one evening, so only one counts."""
    for stamp in ("2026-11-29T03:00:00", "2026-11-29T05:30:00"):
        monkeypatch.setattr(routes, "datetime", _FrozenAt(stamp))
        await _finish(db)
        out = await _decide(db, (await _pending(db))[0]["id"], action="accept", time_zone="America/Chicago")
        assert out["decision"]["day"] == "2026-11-28" and out["decision"]["time_zone"] == "America/Chicago"
    assert (await _vector(db, "Gil", "composition"))[1] == 1


class _FrozenAt:
    def __init__(self, stamp):
        from datetime import datetime as real, timezone as tz
        self._now = real.fromisoformat(stamp).replace(tzinfo=tz.utc)
        self._real = real

    def now(self, tz=None):
        return self._now

    def __getattr__(self, name):
        return getattr(self._real, name)


@pytest.mark.asyncio
async def test_two_readings_decided_at_once_count_one_essay_for_the_day(db, model):
    """Two DIFFERENT readings accepted at the same moment: the per-student
    lock means only one counts for the day (follow-up review, finding 1)."""
    await _finish(db)
    await _finish(db)
    pending = await _pending(db)
    assert len(pending) == 2
    outs = await asyncio.gather(*(_decide(db, p["id"], action="accept") for p in pending))
    assert sorted(o["decision"]["counted"] for o in outs) == [False, True]
    assert (await _vector(db, "Gil", "composition"))[1] == 1


def test_placement_never_leaves_a_secure_pair_at_the_top_of_the_ladder():
    ds = ([_dec("rhetoric", "refutation", True, d) for d in ("2026-10-01", "2026-10-02")]
          + [_dec("rhetoric", "thesis", True, d) for d in ("2026-10-03", "2026-10-04")]
          + [_dec("rhetoric", "thesis", False, d) for d in ("2026-11-01", "2026-11-02")])
    assert es.placement("rhetoric", ds) == 6
