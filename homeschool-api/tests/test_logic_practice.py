"""Logic practice round, grades 3-12: the checker and the questions
(services/logic_practice.py), the routes over real HTTP
(routers/logic_practice.py), and Bede's invitation through the real prompt
builder and the real dispatch loop.

Every answer is worked out in code and every question is the catalog's own;
nothing calls a model. A "Your turn" answer records at the owner's practice
weights (0.5 first try, 0.25 after a hint, nothing when the answer is
shown), one recorded round per sign-in, ledger source "practice_round".
K-2 is refused at every step.
"""
import asyncio
import inspect
import itertools
import json as _json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from turn_fallback import without_fallback
from core import consent, student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, get_db
from core.encryption import decrypt_json, student_aad
from core.security import create_access_token
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from routers import k2_practice
from routers import logic_practice as routes
from services import ai_service, logic_catalog, logic_practice as practice, tool_registry
from services.action_governance import LONG_FORM_TOOLS, MIN_SECONDS_FOR_LONG_FORM_TASK
from services.diagnostic import logic as logic_record
from tests.test_agentic_tool_loop import _multi_round_stream, _tool_use_events

ALL_ARGUMENTS = logic_catalog._SYLLOGISMS + logic_catalog._PRACTICE_ARGUMENTS


# ── The checker: validity is computed from the form, never read off a label ──

def _truth_table_by_hand(minor, conclusion):
    """A second, independent reading of the four conditional forms."""
    return {("p", "q"): True, ("not_q", "not_p"): True,
            ("q", "p"): False, ("not_p", "not_q"): False}[(minor, conclusion)]


@pytest.mark.parametrize("argument", ALL_ARGUMENTS, ids=lambda a: a["syllogism_id"])
def test_every_stated_verdict_is_what_the_checker_computes(argument):
    valid = practice.argument_is_valid(argument)
    assert argument["verdict"].startswith("valid") == valid
    assert (argument["verdict"] == "valid form, false premise") == (valid and not argument["premises_true"])
    if argument["form"]["kind"] == "conditional":
        assert valid == _truth_table_by_hand(argument["form"]["minor"], argument["form"]["conclusion"])


def test_the_categorical_checker_finds_the_counterexample_a_label_would_hide():
    # Undistributed middle: a model where Rex is an animal and not a cat.
    assert not practice.categorical_is_valid(
        [("all", "cat", "animal"), ("is", "rex", "animal")], ("is", "rex", "cat"))
    # Barbara and Celarent hold in every model.
    assert practice.categorical_is_valid([("all", "a", "b"), ("is", "s", "a")], ("is", "s", "b"))
    assert practice.categorical_is_valid([("no", "a", "b"), ("is", "s", "a")], ("is_not", "s", "b"))
    # "No A is B; s is B; so s is A" is invalid.
    assert not practice.categorical_is_valid([("no", "a", "b"), ("is", "s", "b")], ("is", "s", "a"))


def test_every_conditional_form_is_checked_exhaustively():
    literals = ("p", "not_p", "q", "not_q")
    for minor, conclusion in itertools.product(literals, literals):
        expected = all(
            not (((not p) or q) and {"p": p, "not_p": not p, "q": q, "not_q": not q}[minor])
            or {"p": p, "not_p": not p, "q": q, "not_q": not q}[conclusion]
            for p, q in itertools.product((True, False), repeat=2))
        assert practice.conditional_is_valid(minor, conclusion) == expected


# ── The questions ────────────────────────────────────────────────────────

def _every_task(locale="en"):
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            for seed in range(40):
                for phase, count in (("watch", 1), ("together", 1), ("your_turn", practice.YOUR_TURN_TASKS)):
                    for index in range(count):
                        yield level, focus, seed, phase, index, practice.build_task(
                            level, focus, seed, phase, index, locale)


def test_every_question_has_exactly_one_right_choice_among_its_own():
    for where in _every_task():
        task = where[-1]
        assert len(set(task.choices)) == len(task.choices) >= 2, where[:5]
        assert [c for c in task.choices if task.is_right(c)] == [task.answer], where[:5]


def test_fallacy_and_summa_answers_are_the_catalogs_own():
    ids = [f["fallacy_id"] for f in logic_catalog._FALLACIES]
    parts = [p for p, _ in logic_catalog._SUMMA_ARTICLES[0]["parts"]]
    assert practice.EN_PARTS == parts
    for item in practice.items_for("formal"):
        if item.kind == "fallacy":
            assert practice.answer_for(item) == item.source_id and item.source_id in ids
        if item.kind == "summa_order":
            asked = int(item.source_id.split("_")[1])
            assert practice.answer_for(item) == f"part_{asked + 1}"


def test_a_lesson_is_stable_by_seed_and_never_repeats_a_catalog_entry():
    a = practice.build_lesson("formal", "conditional_arguments", 5)
    assert a == practice.build_lesson("formal", "conditional_arguments", 5)
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            for seed in range(30):
                items = practice._lesson_items(level, focus, seed)
                flat = items["watch"] + items["together"] + items["your_turn"]
                assert len({i.source_id for i in flat}) == len(flat) == 5
                # The focus domain leads "Your turn".
                assert items["your_turn"][0].domain == focus


def test_only_watch_carries_its_answer_and_reason():
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            lesson = practice.build_lesson(level, focus, 3)
            assert "answer" in lesson["watch"] and "why" in lesson["watch"]
            for item in lesson["together"] + lesson["your_turn"]:
                assert "answer" not in item and "why" not in item


def test_3_to_5_never_meets_formal_material_and_6_to_12_never_the_moves():
    for item in practice.items_for("informal"):
        assert item.domain in logic_record.INFORMAL_DOMAINS and item.kind == "move"
    for item in practice.items_for("formal"):
        assert item.domain in logic_record.FORMAL_DOMAINS and item.kind != "move"
    assert {i.domain for i in practice.items_for("informal")} == set(logic_record.INFORMAL_DOMAINS)
    assert {i.domain for i in practice.items_for("formal")} == set(logic_record.FORMAL_DOMAINS)


@pytest.mark.parametrize("grade,level", [
    ("K", None), ("1", None), ("2", None), ("", None), ("Pre-K", None),
    ("3", "informal"), ("5", "informal"), ("6", "formal"), ("12", "formal"),
])
def test_the_level_comes_from_the_grade_and_k2_has_none(grade, level):
    assert practice.level_for_grade(grade) == level


def test_every_question_is_written_in_spanish_too():
    for _l, _f, _s, _p, _i, _task in _every_task("es"):
        pass
    for level in practice.LEVELS:
        lesson = practice.build_lesson(level, practice.domains_for(level)[0], 1, "es")
        for item in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]:
            for word in ("Therefore", "Which", "Does the", "Pick the"):
                assert word not in _json.dumps(item, ensure_ascii=False)
    assert set(practice.ES_ARGUMENTS) == {a["syllogism_id"] for a in ALL_ARGUMENTS}
    assert set(practice.ES_FALLACIES) == {f["fallacy_id"] for f in logic_catalog._FALLACIES}
    assert set(practice.ES_CHECKS) == {c["check_id"] for c in logic_catalog._MOVE_CHECKS}
    assert len(practice.ES_PARTS) == len(practice.EN_PARTS)
    for check in logic_catalog._MOVE_CHECKS:
        for cid, _w in check["choices"]:
            assert cid in practice.ES_CHOICES


# ── The charity guardrails, held to the practice content ─────────────────

#: Material the Logic subject must never use as a practice example: a
#: child's parents or family authority, politics, and contested religious or
#: moral disputes. The Summa article is the one religious item and appears
#: only as questions about the ORDER of its parts.
_CHARGED = {
    "en": ("mom", "mother", "dad", "father", "parent", "grandma", "grandpa", "your family",
           "obey", "rules at home", "bedtime rule",
           "politic", "president", "election", "vote for", "democrat", "republican", "government",
           "abortion", "war", "gun", "immigra", "god", "jesus", "church", "pray", "bible",
           "heaven", "hell", "sin", "religion", "atheis"),
    "es": ("mamá", "madre", "papá", "padre", "abuel", "tu familia", "obedec",
           "polític", "presidente", "elecci", "votar", "gobierno",
           "aborto", "guerra", "arma", "inmigra", "dios", "jesús", "iglesia", "reza", "biblia",
           "infierno", "pecado", "religi", "ateo"),
}
#: The round never asks a student whether they agree or are convinced.
_AGREEMENT = ("do you agree", "are you convinced", "do you believe", "is it true that god",
              "estás de acuerdo", "crees que", "te convence")


def _practice_texts():
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            for seed in range(25):
                for locale in ("en", "es"):
                    lesson = practice.build_lesson(level, focus, seed, locale)
                    for item in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]:
                        yield locale, item


def test_no_practice_example_is_about_parents_politics_or_religion_except_the_summa_form():
    import re
    for locale, item in _practice_texts():
        if item["kind"] == "summa_order":
            assert item["lines"] == []
            continue
        text = " ".join(item["lines"] + [item["question"]] + [c["words"] for c in item["choices"]]).lower()
        for word in _CHARGED[locale]:
            assert not re.search(rf"\b{re.escape(word)}", text), (word, text)


def test_no_question_asks_what_the_student_believes_or_agrees_with():
    for _locale, item in _practice_texts():
        text = (item["question"] + " " + " ".join(c["words"] for c in item["choices"])).lower()
        for phrase in _AGREEMENT:
            assert phrase not in text


def test_the_summa_questions_ask_only_about_the_order_of_the_parts():
    for item in practice.items_for("formal"):
        if item.kind == "summa_order":
            task = practice.build_task("formal", "disputed_question_form", 0, "your_turn", 0)
            assert all(c.startswith("part_") for c in task.choices)


def test_nothing_here_calls_a_model():
    source = Path(practice.__file__).read_text() + inspect.getsource(routes)
    for forbidden in ("ai_service", "adapters", "_client", "messages.create", "anthropic", "openai"):
        assert forbidden not in source, forbidden


# ── The routes, over real HTTP ───────────────────────────────────────────

AVA, BEN, CAL, DOT, EVE = "Ava", "Ben", "Cal", "Dot", "Eve"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/logic_practice.sqlite"

    async def _create():
        eng = create_async_engine(url, poolclass=NullPool)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await eng.dispose()

    asyncio.run(_create())
    engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database_module, "AsyncSessionLocal", factory)
    monkeypatch.setattr(database_module, "engine", engine)
    if encryption_module._DATA_KEY is None:
        from Crypto.Random import get_random_bytes
        monkeypatch.setattr(encryption_module, "_DATA_KEY", get_random_bytes(32))
    student_keys.clear_cache()
    k2_practice._rounds.clear()
    k2_practice._progress.clear()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        parent = {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}
        configs = [
            dict(student_name=AVA, grade="4", grade_stage="3-5", subjects=["logic", "mathematics"]),
            dict(student_name=BEN, grade="7", grade_stage="6-8", subjects=["logic"]),
            dict(student_name=CAL, grade="2", grade_stage="K-2", subjects=["logic", "mathematics"]),
            dict(student_name=DOT, grade="5", grade_stage="3-5", subjects=["mathematics"]),
            dict(student_name=EVE, grade="11", grade_stage="6-8", subjects=["logic"]),
        ]
        r = c.post("/pod/configs", headers=parent,
                   json={"configs": configs, "consent_notice_hash": consent.notice_hash()})
        assert r.status_code == 204, r.text

        def query(fn):
            async def _q():
                async with factory() as s:
                    return await fn(s)
            return c.portal.call(_q)

        yield c, parent, query
        main.app.dependency_overrides.pop(get_db, None)
    student_keys.clear_cache()


def _lesson(c, headers, name):
    return c.get(f"/logic-practice/{name}/lesson", headers=headers)


def _answer(c, headers, name, lesson_id, phase, index, choice):
    return c.post(f"/logic-practice/{name}/lessons/{lesson_id}/answers", headers=headers,
                  json={"phase": phase, "index": index, "choice": choice})


def _task(name, lesson, phase, index):
    level, focus, seed = routes.read_lesson_id(name, lesson["lesson_id"])
    return practice.build_task(level, focus, seed, phase, index)


def _wrong(task):
    return next(c for c in task.choices if c != task.answer)


async def _ledger(s, name):
    rows = (await s.execute(select(SkillActivityLog).where(SkillActivityLog.student_name == name))).scalars().all()
    out = []
    for row in rows:
        key = await student_keys.get_existing(s, name)
        out.append((row.subject_area, row.skill_id, decrypt_json(row.detail_enc, student_aad(
            "skill_activity_log", "detail_enc", name, row.subject_area, row.skill_id), key)))
    return out


async def _vector(s, name):
    row = (await s.execute(select(MasteryProfile).where(
        MasteryProfile.student_name == name, MasteryProfile.subject_area == "logic"))).scalar_one_or_none()
    if row is None:
        return None, None
    return decrypt_json(row.profile_enc, student_aad("mastery_profiles", "profile_enc", name, "logic"),
                        await student_keys.get_existing(s, name)), row.evidence_count


def test_the_level_and_focus_come_from_the_saved_plan_and_k2_is_refused(ctx):
    c, parent, _q = ctx
    ava = _lesson(c, parent, AVA).json()
    ben = _lesson(c, parent, BEN).json()
    eve = _lesson(c, parent, EVE).json()
    assert (ava["level"], ava["focus"]) == ("informal", "reasons_and_claims")
    assert (ben["level"], ben["focus"]) == ("formal", "categorical_syllogisms")
    assert eve["level"] == "formal"
    assert set(inspect.signature(routes.new_lesson).parameters) == {"student_name", "auth", "db"}
    # K-2 (Cal) and a plan without Logic (Dot) are refused, as is an unknown learner.
    for name in (CAL, DOT, "Nobody"):
        assert _lesson(c, parent, name).status_code == 404, name


def test_watch_carries_the_answer_and_nothing_else_does_over_the_wire(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, BEN).json()
    assert lesson["watch"]["answer"] and lesson["watch"]["why"]
    for item in lesson["together"] + lesson["your_turn"]:
        assert "answer" not in item and "why" not in item


def test_together_shows_the_answer_and_why_on_a_miss_and_records_nothing(ctx):
    c, parent, query = ctx
    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "together", 0)
    miss = _answer(c, parent, AVA, lesson["lesson_id"], "together", 0, _wrong(task)).json()
    assert miss == {"understood": True, "correct": False, "reveal": {"choice": task.answer, "why": task.why}}
    assert _answer(c, parent, AVA, lesson["lesson_id"], "together", 0, task.answer).json()["correct"] is True
    assert query(lambda s: _ledger(s, AVA)) == [] and query(lambda s: _vector(s, AVA)) == (None, None)


@pytest.mark.parametrize("misses,weight,assistance", [(0, 0.5, "unaided"), (1, 0.25, "with_a_hint")])
def test_a_right_answer_records_one_ledger_row_and_one_weighted_observation(ctx, misses, weight, assistance):
    c, parent, query = ctx
    seen = []
    real = logic_record.process_evidence

    async def _spy(db_, name, domain, outcome, grade, **kw):
        seen.append((name, domain, outcome, grade, kw))
        return await real(db_, name, domain, outcome, grade, **kw)

    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "your_turn", 0)
    with patch.object(routes.logic_record, "process_evidence", _spy):
        for _ in range(misses):
            assert _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, _wrong(task)).json()["tries_left"] == 1
        result = _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, task.answer).json()
    assert result == {"understood": True, "correct": True, "recorded": True}
    domain = task.item.domain
    assert seen == [(AVA, domain, "correct", "4",
                     {"weight": weight, "skip_calibration_boost": True, "count_toward_calibration": False})]
    [(area, skill, detail)] = query(lambda s: _ledger(s, AVA))
    assert (area, skill, detail["assistance"], detail["source"]) == ("logic", domain, assistance, "practice_round")
    vector, count = query(lambda s: _vector(s, AVA))
    assert vector[domain] == pytest.approx(0.5 + weight * 0.5)   # its weight alone, no boost
    assert count == 0                                            # kept out of the early-evidence count


def test_when_the_answer_is_shown_nothing_is_recorded(ctx):
    c, parent, query = ctx
    lesson = _lesson(c, parent, BEN).json()
    task = _task(BEN, lesson, "your_turn", 0)
    _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, _wrong(task))
    shown = _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, _wrong(task)).json()
    assert shown["tries_left"] == 0 and shown["reveal"]["choice"] == task.answer
    again = _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, task.answer).json()
    assert again.get("recorded") is False
    assert query(lambda s: _ledger(s, BEN)) == [] and query(lambda s: _vector(s, BEN)) == (None, None)


@pytest.mark.parametrize("flag", [False, True])
def test_the_round_records_whatever_the_check_in_flag_says(ctx, monkeypatch, flag):
    """The code-checked round records whatever the check-in's off-switch
    (NEW_EVIDENCE_ENGINES_ENABLED) says."""
    c, parent, query = ctx
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", flag)
    lesson = _lesson(c, parent, BEN).json()
    task = _task(BEN, lesson, "your_turn", 0)
    assert _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, task.answer).json()["recorded"] is True
    vector, _count = query(lambda s: _vector(s, BEN))
    assert vector[task.item.domain] == pytest.approx(0.75)


def test_one_recorded_round_per_sign_in_and_each_question_records_once(ctx):
    c, parent, query = ctx
    first = _lesson(c, parent, BEN).json()
    for index in range(practice.YOUR_TURN_TASKS):
        task = _task(BEN, first, "your_turn", index)
        assert _answer(c, parent, BEN, first["lesson_id"], "your_turn", index, task.answer).json()["recorded"] is True
        assert _answer(c, parent, BEN, first["lesson_id"], "your_turn", index, task.answer).json()["recorded"] is False
    another = _lesson(c, parent, BEN).json()
    task = _task(BEN, another, "your_turn", 0)
    assert _answer(c, parent, BEN, another["lesson_id"], "your_turn", 0, task.answer).json()["practice_only"] is True
    assert len(query(lambda s: _ledger(s, BEN))) == practice.YOUR_TURN_TASKS


def test_a_forged_other_learners_or_other_practices_lesson_id_is_404(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, BEN).json()
    lid = lesson["lesson_id"]
    forged = lid[:-1] + ("0" if lid[-1] != "0" else "1")
    assert _answer(c, parent, BEN, forged, "your_turn", 0, "valid").status_code == 404
    # Ben's id is a forgery for Eve, and a K-2 phonics id is a forgery here.
    assert _answer(c, parent, EVE, lid, "your_turn", 0, "valid").status_code == 404
    phonics_id = k2_practice.mint_lesson_id(BEN, "1", "cvc_blending", 4)
    assert _answer(c, parent, BEN, phonics_id, "your_turn", 0, "valid").status_code == 404
    # A real id minted for a K-2 learner cannot be answered either.
    k2_id = routes.mint_lesson_id(CAL, "informal", "reasons_and_claims", 4)
    assert _answer(c, parent, CAL, k2_id, "your_turn", 0, "says_it_again").status_code == 404


def test_an_answer_off_the_choices_or_with_free_text_is_refused(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, BEN).json()
    assert _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, "maybe").status_code == 422
    r = c.post(f"/logic-practice/{BEN}/lessons/{lesson['lesson_id']}/answers", headers=parent,
               json={"phase": "your_turn", "index": 0, "choice": "valid", "note": "I think so"})
    assert r.status_code == 422
    assert _answer(c, parent, BEN, lesson["lesson_id"], "watch", 0, "valid").status_code == 422


def test_without_a_token_or_consent_nothing_is_served(ctx, monkeypatch):
    c, parent, _q = ctx
    assert c.get(f"/logic-practice/{AVA}/lesson").status_code == 401

    async def _refuse(_db, _name):
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail="consent")

    monkeypatch.setattr(routes.consent, "require_collection", _refuse)
    assert _lesson(c, parent, AVA).status_code == 403


def test_the_summary_counts_practice_answers_apart_from_check_ins(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "your_turn", 0)
    _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, task.answer)
    summary = c.get(f"/diagnostic/{AVA}/summary?subject_area=logic", headers=parent).json()
    assert summary["subject_area"] == "logic"
    assert summary["practice_answers"] == 1 and summary["evidence_count"] == 0 and summary["calibration"] is True


# ── Bede's invitation: the real prompt builder and the real dispatch loop ──

SESSION = "logic-sess"


@pytest.fixture(autouse=True)
def _fresh_offers():
    from services import k2_practice as offers
    offers._offered.clear()
    yield
    offers._offered.clear()


def _config(grade="4", stage=GradeStage.core_mastery, **kw):
    base = dict(student_name="Ava", grade=grade, grade_stage=stage,
                subjects=[Subject.morning_time, Subject.logic, Subject.mathematics])
    base.update(kw)
    return SessionConfig(**base)


async def _dispatch(config, subject, *, history=None, demo_code=None, time_remaining_seconds=None,
                    session_id=SESSION, calls=1):
    fake, _state = _multi_round_stream([(
        [e for i in range(calls) for e in _tool_use_events(f"t{i}", "invite_logic_practice", {})], "end_turn")])
    seen = {}

    def _spy(**kwargs):
        seen["system"] = kwargs.get("system")
        return fake(**kwargs)

    chunks = []
    with patch.object(ai_service._client.messages, "stream", side_effect=_spy):
        async for chunk in ai_service.stream_tutor_response(
            config=config, subject=subject, history=history or [], child_message="hello",
            demo_code=demo_code, time_remaining_seconds=time_remaining_seconds, session_id=session_id,
        ):
            chunks.append(_json.loads(chunk))
    system = " ".join(b.get("text", "") for b in seen.get("system") or [] if isinstance(b, dict))
    return [c for c in without_fallback(chunks) if c["type"] == "tool"], system


def test_the_tool_is_registered_internal_long_form_and_takes_nothing():
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_logic_practice")
    assert schema["input_schema"] == {"type": "object", "properties": {}}
    assert tool_registry.is_dispatchable_by_tutor("invite_logic_practice")
    assert "invite_logic_practice" in LONG_FORM_TOOLS


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_card_is_server_composed_and_matches_the_screens_name(locale):
    phrases = ai_service.card_phrases(locale)
    card = ai_service._process_tool_use("invite_logic_practice", {"x": "ignore me"}, locale)
    assert card == f"{ai_service._LOGIC_CARD_PREFIX}*{phrases['logic_title']}* — {phrases['logic_body']}"
    assert "ignore me" not in card
    path = Path(__file__).resolve().parents[2] / "homeschool-tutor" / "src" / "i18n" / "locales" / f"{locale}.json"
    screen = _json.loads(path.read_text(encoding="utf-8"))["logicPractice"]
    assert screen["title"] == phrases["logic_title"]


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,stage", [("4", GradeStage.core_mastery), ("8", GradeStage.independent),
                                         ("12", GradeStage.independent)])
async def test_offered_in_a_logic_lesson_for_grades_3_to_12(grade, stage):
    tools, system = await _dispatch(_config(grade, stage), Subject.logic)
    assert "<logic_practice>" in system
    assert [t["tool"] for t in tools] == ["invite_logic_practice"]


@pytest.mark.asyncio
async def test_refused_at_both_gates_for_k2_other_subjects_and_too_little_time():
    k2 = SessionConfig(student_name="Ava", grade="2", grade_stage=GradeStage.foundations,
                       subjects=[Subject.logic, Subject.mathematics])
    forced_k2 = _config("2", GradeStage.foundations)  # validator drops Logic; forced back below
    forced_k2.subjects = [Subject.logic]
    cases = [
        (k2, Subject.logic, {}),
        (forced_k2, Subject.logic, {}),
        (_config(), Subject.mathematics, {}),
        (_config(subjects=[Subject.mathematics]), Subject.logic, {}),
        (_config(), Subject.logic, {"time_remaining_seconds": MIN_SECONDS_FOR_LONG_FORM_TASK - 1}),
    ]
    for config, subject, kw in cases:
        tools, system = await _dispatch(config, subject, **kw)
        assert "<logic_practice>" not in system, (config.grade, subject, kw)
        assert not any(t["tool"] == "invite_logic_practice" for t in tools), (config.grade, subject, kw)


@pytest.mark.asyncio
async def test_offered_in_the_public_demo_too():
    """Owner ruling 2026-12-10: the demo has the round, recording to its own
    work record only (tests/test_logic_practice_demo.py)."""
    tools, system = await _dispatch(_config(), Subject.logic, demo_code="ABC123")
    assert "<logic_practice>" in system
    assert [t["tool"] for t in tools] == ["invite_logic_practice"]


@pytest.mark.asyncio
async def test_once_per_session_and_once_per_turn():
    tools, _ = await _dispatch(_config(), Subject.logic, calls=2)
    assert [t["tool"] for t in tools] == ["invite_logic_practice"]
    # With no session id only the per-turn flag stops a second card in one turn.
    tools, _ = await _dispatch(_config(), Subject.logic, calls=2, session_id=None)
    assert [t["tool"] for t in tools] == ["invite_logic_practice"]
    tools, system = await _dispatch(_config(), Subject.logic)
    assert tools == [] and "<logic_practice>" not in system
    # An older client with no session id: the card in history is enough.
    card = ai_service._process_tool_use("invite_logic_practice", {}, "en")
    history = [ChatMessage(role="assistant", content=card)]
    tools, system = await _dispatch(_config(), Subject.logic, history=history, session_id=None)
    assert tools == [] and "<logic_practice>" not in system
