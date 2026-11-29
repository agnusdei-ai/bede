"""Shakespeare recitation in Art & Music: the catalog, the word-recall count, the routes,
the setting and the prompt. Each guard here was verified by breaking it."""
import inspect
import re

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import student_keys
from core.config import settings
from core.database import Base, SkillActivityLog, StudentConfig
from core.encryption import decrypt_json, encrypt_json, student_aad
from models.schemas import VALID_GRADES, SessionConfig, Subject, grade_to_stage
from routers import recitation as routes
from routers.pod import _config_aad
from services import recitation, shakespeare_catalog as cat
from services.ai_service import _build_subject_prompt

PARENT = {"role": "parent"}


# ── The catalog ────────────────────────────────────────────────────────────

def test_every_passage_is_sourced_and_offered_from_a_real_grade():
    assert len(cat.SOURCES) >= 2
    ids = [p.id for p in cat.PASSAGES]
    assert len(ids) == len(set(ids))
    for p in cat.PASSAGES:
        assert p.min_grade in VALID_GRADES
        assert p.lines and all(l.strip() == l and l for l in p.lines)
        assert p.last_line >= p.first_line
        for idx in p.variants:
            assert 0 <= idx < len(p.lines)


def test_every_grade_has_a_passage_and_k2_gets_a_song():
    for g in VALID_GRADES:
        assert cat.passages_for_grade(g)
        assert cat.default_for_grade(g) in cat.passages_for_grade(g)
    assert cat.default_for_grade("K").id == "over_hill"
    assert cat.default_for_grade("4").min_grade == "3"
    assert cat.default_for_grade("12").min_grade == "9"


def test_a_harder_passage_is_never_offered_to_a_younger_grade():
    assert "crispin" not in [p.id for p in cat.passages_for_grade("8")]
    assert "over_hill" in [p.id for p in cat.passages_for_grade("10")]


def test_the_two_excluded_speeches_stay_out():
    text = " ".join(l for p in cat.PASSAGES for l in p.lines).lower()
    assert "hold hard the breath" not in text       # would ask the child to hold their breath
    assert "to be, or not to be" not in text
    mercy = cat.get("mercy").lines
    assert mercy[-1] == "When mercy seasons justice." and "Jew" not in " ".join(mercy)


# ── The count ──────────────────────────────────────────────────────────────

def test_the_whole_passage_said_back_counts_every_word():
    for p in cat.PASSAGES:
        r = recitation.recall(p.lines, p.variants, " ".join(p.lines))
        assert r["recalled"] == r["total"] > 0, p.id


def test_the_other_editions_reading_is_never_a_forgotten_word():
    p = cat.get("crispin")
    other = " ".join(p.lines).replace("when the day is named", "when this day is nam'd") \
        .replace("Crispin's day.'", "Crispian's day.'")
    r = recitation.recall(p.lines, p.variants, other)
    assert r["recalled"] == r["total"]
    seven = cat.get("seven_ages")
    r = recitation.recall(seven.lines, seven.variants,
                          " ".join(seven.lines).replace("And then the whining", "Then the whining"))
    assert r["recalled"] == r["total"]


def test_spelling_and_split_words_are_the_same_word():
    p = cat.get("friends_romans")
    assert recitation.recall(p.lines, {}, " ".join(p.lines).replace("honourable", "honorable"))["recalled"] \
        == len(recitation.words(" ".join(p.lines)))
    hill = cat.get("over_hill")
    r = recitation.recall(hill.lines, {}, "I do wander every where")
    assert all(r["lines"][4])


def test_a_partial_attempt_counts_what_was_said_in_order():
    p = cat.get("where_the_bee")
    r = recitation.recall(p.lines, {}, "Where the bee sucks there suck I in a cowslip's bell I lie")
    assert r["recalled"] == 13 and r["total"] == 44
    assert all(r["lines"][0]) and all(r["lines"][1]) and not any(r["lines"][2])
    # Saying a line twice counts it once.
    assert recitation.recall(p.lines, {}, "In a cowslip's bell, in a cowslip's bell")["recalled"] == 4
    assert recitation.recall(p.lines, {}, "")["recalled"] == 0


def test_a_different_short_word_is_not_close_enough():
    assert recitation._close("honourable", "honorable")
    assert not recitation._close("the", "this")
    assert not recitation._close("bee", "see")


# ── The subject and the setting ────────────────────────────────────────────

def test_the_passage_setting_is_cleaned_never_rejected():
    def cfg(pid, grade):
        return SessionConfig(student_name="Ada", grade=grade, grade_stage=grade_to_stage(grade), subjects=["art_music"],
                             recitation_passage=pid).recitation_passage
    assert cfg("greenwood", "4") == "greenwood"
    assert cfg("over_hill", "4") == "over_hill"          # an easier passage is fine
    assert cfg("crispin", "4") is None                    # not offered below grade 9
    assert cfg("nonsense", "4") is None


@pytest.mark.asyncio
async def test_the_real_prompt_quotes_the_parents_passage_verbatim():
    config = SessionConfig(student_name="Ada", grade="7", grade_stage="6-8", subjects=["art_music"],
                           recitation_passage="seven_ages")
    prompt = await _build_subject_prompt(config, Subject.art_music)
    assert "<recitation_passage>" in prompt
    assert "\n".join(cat.get("seven_ages").lines) in prompt
    other = await _build_subject_prompt(config, Subject.history)
    assert "<recitation_passage>" not in other


@pytest.mark.asyncio
async def test_with_no_pick_the_prompt_uses_the_grades_default():
    config = SessionConfig(student_name="Ada", grade="1", grade_stage="K-2", subjects=["art_music"])
    prompt = await _build_subject_prompt(config, Subject.art_music)
    assert "Over hill, over dale," in prompt


# ── The routes ─────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        for name, grade, subjects, pid in (
            ("Ada", "4", ["art_music"], "puck_epilogue"),
        ):
            key = await student_keys.get_or_create(session, name)
            config = SessionConfig(student_name=name, grade=grade, grade_stage="3-5", subjects=subjects, recitation_passage=pid)
            session.add(StudentConfig(student_name=name, config_enc=encrypt_json(
                config.model_dump(), _config_aad(name), key)))
        await session.commit()
        routes._recorded.clear()
        yield session
    await engine.dispose()


async def _rows(db, name):
    return (await db.execute(select(SkillActivityLog).where(SkillActivityLog.student_name == name))).scalars().all()


def _attempt(text, phase="your_turn", pid="puck_epilogue"):
    return routes.Attempt(passage_id=pid, phase=phase, text=text)


@pytest.mark.asyncio
async def test_the_passage_is_the_parents_pick(db):
    got = await routes.get_passage("Ada", auth=PARENT, db=db)
    assert got["id"] == "puck_epilogue" and got["text"] == list(cat.get("puck_epilogue").lines)
    with pytest.raises(HTTPException) as exc:
        await routes.get_passage("Nobody", auth=PARENT, db=db)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_your_turn_records_the_word_count_and_never_the_words(db):
    said = "If we shadows have offended, think but this, and all is mended"
    result = await routes.check_attempt("Ada", _attempt(said), auth=PARENT, db=db)
    assert result["recorded"] is True and result["recalled"] == 12
    rows = await _rows(db, "Ada")
    assert len(rows) == 1 and rows[0].subject_area == "shakespeare_recitation"
    detail = decrypt_json(rows[0].detail_enc, student_aad(
        "skill_activity_log", "detail_enc", "Ada", rows[0].subject_area, rows[0].skill_id),
        await student_keys.get_existing(db, "Ada"))
    assert detail["words_recalled"] == 12 and detail["words_total"] == result["total"]
    assert detail["source"] == "recitation"
    assert "mended" not in str(detail).lower()   # the child's words are not kept (the title is "If we shadows...")
    hist = await routes.history("Ada", _auth=PARENT, db=db)
    assert hist["attempts"][0]["words_recalled"] == 12
    assert hist["attempts"][0]["title"] == "If we shadows have offended"


@pytest.mark.asyncio
async def test_together_and_empty_attempts_record_nothing(db):
    r = await routes.check_attempt("Ada", _attempt("If we shadows", phase="together"), auth=PARENT, db=db)
    assert r["recorded"] is False and r["recalled"] == 3
    r = await routes.check_attempt("Ada", _attempt("tomato sandwich umbrella"), auth=PARENT, db=db)
    assert r["recorded"] is False and r["recalled"] == 0
    assert await _rows(db, "Ada") == []


@pytest.mark.asyncio
async def test_records_are_capped_per_sign_in(db):
    for i in range(routes.MAX_RECORDED_PER_SIGN_IN + 2):
        r = await routes.check_attempt("Ada", _attempt("If we shadows have offended"), auth=PARENT, db=db)
        assert r["recorded"] is (i < routes.MAX_RECORDED_PER_SIGN_IN)
    assert len(await _rows(db, "Ada")) == routes.MAX_RECORDED_PER_SIGN_IN


@pytest.mark.asyncio
async def test_a_stale_passage_id_is_refused_not_miscounted(db):
    with pytest.raises(HTTPException) as exc:
        await routes.check_attempt("Ada", _attempt("Over hill", pid="over_hill"), auth=PARENT, db=db)
    assert exc.value.status_code == 409
    assert await _rows(db, "Ada") == []


@pytest.mark.asyncio
async def test_the_passage_list_is_the_grades_offer(db):
    got = await routes.list_passages(grade="4", _auth=PARENT)
    assert got["default"] == "greenwood"
    assert {p["id"] for p in got["passages"]} == {p.id for p in cat.passages_for_grade("4")}
    assert all("text" not in p for p in got["passages"])
    with pytest.raises(HTTPException):
        await routes.list_passages(grade="13", _auth=PARENT)


def test_a_child_reaches_only_their_own_learner():
    src = inspect.getsource(routes)
    for fn in ("get_passage", "check_attempt"):
        body = inspect.getsource(getattr(routes, fn))
        assert "require_learner_access(auth, student_name, db)" in body
    assert "consent.require_collection" in inspect.getsource(routes.check_attempt)
    assert not re.search(r"\bai_service\b|_client\b|openai|anthropic", src)
