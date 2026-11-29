"""The formation record: the routine's days and catalog items, never the child.

Covers services/formation_record.py, its invocation from the real
stream_tutor_response, the parent route, and the refusals CLAUDE.md
requires ("never measure, score, or quantify a child's spiritual engagement
or growth").
"""
import inspect
import json
import re
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from anthropic.types import (
    RawContentBlockDeltaEvent, RawContentBlockStartEvent, RawContentBlockStopEvent,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core.config import settings
from core.database import Base, FormationRecord
from core.deps import require_parent
from models.schemas import GradeStage, SessionConfig, Subject
from routers.diagnostic import get_formation_record
from services import ai_service
from services import formation_record as fr

HERE = Path(__file__).resolve().parent
API = HERE.parent
REPO = API.parent
LOCALES = REPO / "homeschool-tutor" / "src" / "i18n" / "locales"

# A school day outside St. Thomas Aquinas's feast week, and one inside it.
ORDINARY_DAY = date(2026, 11, 10)
FEAST_DAY = date(2027, 1, 28)


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    await engine.dispose()


class _FakeStream:
    def __aiter__(self):
        return self._events()

    async def _events(self):
        yield RawContentBlockStartEvent.model_validate({
            "type": "content_block_start", "index": 0,
            "content_block": {"type": "text", "text": ""},
        })
        yield RawContentBlockDeltaEvent.model_validate({
            "type": "content_block_delta", "index": 0,
            "delta": {"type": "text_delta", "text": "Shall we begin?"},
        })
        yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": 0})


def _capture(captured):
    @asynccontextmanager
    async def fake(**kwargs):
        captured["system"] = kwargs["system"]
        yield _FakeStream()
    return fake


def _config(subjects, name="Emma", grade="4"):
    return SessionConfig(
        student_name=name, grade=grade, grade_stage=GradeStage.core_mastery,
        subjects=subjects,
    )


async def _turn(db, config, subject, *, today=ORDINARY_DAY, role="child", demo_code=None, locale="en"):
    captured = {}
    with patch.object(ai_service._client.messages, "stream", side_effect=_capture(captured)):
        async for _ in ai_service.stream_tutor_response(
            config=config, subject=subject, history=[], child_message="[START]",
            db=db, demo_code=demo_code, local_date=today, role=role, locale=locale,
        ):
            pass
    return captured["system"][1]["text"]


async def _rows(db):
    return (await db.execute(select(FormationRecord))).scalars().all()


# ── Recording, through the real tutoring turn ────────────────────────────────

@pytest.mark.asyncio
async def test_a_real_turn_records_the_day_and_exactly_what_the_prompt_carried(db_session):
    config = _config([Subject.morning_time, Subject.mathematics])
    prompt = await _turn(db_session, config, Subject.morning_time)

    rows = await _rows(db_session)
    assert [(r.local_date, r.subject) for r in rows] == [("2026-11-10", "morning_time")]

    report = await fr.summarize(db_session, "Emma", since_days=90)
    kinds = {i["kind"] for i in report["items"]}
    # Morning Time is first: opening prayer, the week's prayer and poem.
    # Not last, so no closing prayer.
    assert kinds == {"opening_prayer", "weekly_prayer", "poem"}
    for item in report["items"]:
        # Every recorded title was literally in the prompt that was sent.
        assert item["title"].split(", by ")[0] in prompt
    assert report["subjects"][0]["days_held"] == 1


@pytest.mark.asyncio
async def test_once_per_subject_per_local_day(db_session):
    config = _config([Subject.morning_time])
    await _turn(db_session, config, Subject.morning_time)
    await _turn(db_session, config, Subject.morning_time)
    assert len(await _rows(db_session)) == 1
    await _turn(db_session, config, Subject.morning_time, today=date(2026, 11, 11))
    report = await fr.summarize(db_session, "Emma", since_days=90)
    assert report["subjects"][0]["days_held"] == 2
    assert report["subjects"][0]["dates"] == ["2026-11-11", "2026-11-10"]


@pytest.mark.asyncio
@pytest.mark.parametrize("role,demo_code", [("demo_code", "ABC123"), (None, None), ("educator", None)])
async def test_only_a_real_parent_or_child_lesson_records(db_session, role, demo_code):
    config = _config([Subject.morning_time])
    await _turn(db_session, config, Subject.morning_time, role=role, demo_code=demo_code)
    assert await _rows(db_session) == []


@pytest.mark.asyncio
async def test_a_parent_lesson_records_too(db_session):
    await _turn(db_session, _config([Subject.scripture]), Subject.scripture, role="parent")
    rows = await _rows(db_session)
    assert [r.subject for r in rows] == ["scripture"]


@pytest.mark.asyncio
async def test_an_ordinary_subject_mid_day_records_nothing(db_session):
    config = _config([Subject.morning_time, Subject.mathematics, Subject.history])
    await _turn(db_session, config, Subject.mathematics)
    assert await _rows(db_session) == []


@pytest.mark.asyncio
async def test_a_prayer_on_an_ordinary_subject_is_listed_but_not_a_held_formation_day(db_session):
    config = _config([Subject.mathematics, Subject.history])
    await _turn(db_session, config, Subject.mathematics)
    report = await fr.summarize(db_session, "Emma", since_days=90)
    assert report["subjects"] == []
    assert [i["kind"] for i in report["items"]] == ["opening_prayer"]
    assert report["items"][0]["subject"] == "mathematics"


@pytest.mark.asyncio
async def test_latin_and_greek_terms_are_recorded(db_session):
    config = _config([Subject.mathematics, Subject.latin, Subject.greek, Subject.history])
    latin_prompt = await _turn(db_session, config, Subject.latin)
    greek_prompt = await _turn(db_session, config, Subject.greek)
    report = await fr.summarize(db_session, "Emma", since_days=90)
    by_kind = {i["kind"]: i["title"] for i in report["items"]}
    assert set(by_kind) == {"latin_term", "greek_term"}
    assert by_kind["latin_term"].split(" (")[0] in latin_prompt
    assert by_kind["greek_term"].split(" (")[0] in greek_prompt


@pytest.mark.asyncio
async def test_aquinas_only_in_his_feast_week(db_session):
    config = _config([Subject.mathematics, Subject.saints, Subject.history])
    await _turn(db_session, config, Subject.saints, today=ORDINARY_DAY)
    await _turn(db_session, config, Subject.saints, today=FEAST_DAY)
    report = await fr.summarize(db_session, "Emma", since_days=3650)
    saints = [i for i in report["items"] if i["kind"] == "saint"]
    assert [(i["date"], i["title"]) for i in saints] == [("2027-01-28", "St. Thomas Aquinas")]
    # Held both days either way.
    assert report["subjects"][0]["days_held"] == 2


@pytest.mark.asyncio
async def test_a_spanish_session_records_no_english_poem_it_was_not_given(db_session):
    config = _config([Subject.morning_time])
    await _turn(db_session, config, Subject.morning_time, locale="es")
    report = await fr.summarize(db_session, "Emma", since_days=90)
    assert "poem" not in {i["kind"] for i in report["items"]}


def test_an_item_missing_from_the_prompt_is_never_recorded():
    config = _config([Subject.morning_time])
    assert fr.presented_items(config, Subject.morning_time, "", today=ORDINARY_DAY) == []


@pytest.mark.asyncio
async def test_items_are_encrypted_and_bound_to_their_row(db_session):
    config = _config([Subject.morning_time])
    await _turn(db_session, config, Subject.morning_time)
    row = (await _rows(db_session))[0]
    report = await fr.summarize(db_session, "Emma", since_days=90)
    assert report["items"][0]["title"].encode() not in row.items_enc
    from core import student_keys
    from core.encryption import decrypt_json
    key = await student_keys.get_existing(db_session, "Emma")
    with pytest.raises(Exception):
        decrypt_json(row.items_enc, fr._aad("Liam", row.local_date, row.subject), key)


@pytest.mark.asyncio
async def test_one_student_never_sees_another(db_session):
    await _turn(db_session, _config([Subject.morning_time], name="Emma"), Subject.morning_time)
    await _turn(db_session, _config([Subject.scripture], name="Liam"), Subject.scripture)
    emma = await fr.summarize(db_session, "Emma", since_days=90)
    assert [s["subject"] for s in emma["subjects"]] == ["morning_time"]
    assert "Liam" not in json.dumps(emma)


# ── Refusals ─────────────────────────────────────────────────────────────────

def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def _offending(text):
    low = text.lower()
    return [w for w in fr.FORBIDDEN_FIELD_SUBSTRINGS if w in low]


def test_the_forbidden_list_is_wide_enough_to_catch_synonyms():
    for word in ("engagement", "participated", "devotion", "piety", "faithfulness",
                 "attentiveness", "prayed", "streak", "goal", "ranking", "time_on_task",
                 "minutes_spent", "child_turns", "responded", "recited", "memorized",
                 "spiritual_growth", "consistency", "score"):
        assert _offending(word), f"{word!r} is not caught"


def test_no_column_name_carries_a_forbidden_word():
    for column in FormationRecord.__table__.columns:
        assert not _offending(column.name), column.name


@pytest.mark.asyncio
async def test_the_payload_has_no_forbidden_key_or_sentence(db_session):
    config = _config([Subject.morning_time, Subject.latin])
    await _turn(db_session, config, Subject.morning_time)
    await _turn(db_session, config, Subject.latin)
    report = await fr.summarize(db_session, "Emma", since_days=90)
    for key in set(_keys(report)):
        assert not _offending(key), key
    assert not _offending(report["note"])
    # Only these keys, ever: counts and dates, never a score or a rank.
    assert set(report) == {"since_days", "subjects", "items", "note"}
    assert set(report["subjects"][0]) == {"subject", "label", "days_held", "dates"}
    assert set(report["items"][0]) == {"date", "subject", "kind", "title"}


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_parent_card_copy_has_no_forbidden_word(locale):
    strings = json.loads((LOCALES / f"{locale}.json").read_text())["formation"]
    for key, text in strings.items():
        assert not _offending(key), key
        assert not _offending(text), (key, text)


# The card reports what Bede's lesson contained, never that anything was
# finished: "in the lesson", never "completed" or "done" (owner direction
# 2026-11-29). Words matched whole, in both locales.
CARD_COMPLETION_WORDS = (
    "complete", "completed", "done", "finished", "covered", "held",
    "completado", "completada", "terminado", "terminada", "hecho", "hecha",
    "cubrió", "cubierto", "hizo",
)


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_card_says_in_the_lesson_and_never_completed(locale):
    strings = json.loads((LOCALES / f"{locale}.json").read_text())["formation"]
    for key, text in strings.items():
        words = set(re.findall(r"[a-záéíóúñü]+", text.lower()))
        assert not words & set(CARD_COMPLETION_WORDS), (key, text)
    in_lesson = "in the lesson" if locale == "en" else "en la lección"
    assert in_lesson in strings["heldDays_one"] and in_lesson in strings["heldDays_other"]


def test_the_card_copy_exists_in_both_locales():
    en = json.loads((LOCALES / "en.json").read_text())["formation"]
    es = json.loads((LOCALES / "es.json").read_text())["formation"]
    assert set(en) == set(es)


def test_nothing_from_the_record_reaches_a_prompt():
    source = (API / "services" / "ai_service.py").read_text()
    imports = re.findall(r"from services\.formation_record import ([^\n]+)", source)
    assert imports == ["record_from_prompt"]
    for name in ("FormationRecord", "formation_records", "summarize(", "presented_items",
                 "to_payload", "items_enc"):
        assert name not in source.replace("from services.formation_record import record_from_prompt", ""), name


@pytest.mark.asyncio
async def test_a_stored_record_does_not_change_the_next_prompt(db_session):
    config = _config([Subject.morning_time])
    from core import student_keys
    from core.encryption import encrypt_json
    key = await student_keys.get_or_create(db_session, "Emma")
    db_session.add(FormationRecord(
        student_name="Emma", local_date="2026-11-09", subject="morning_time",
        items_enc=encrypt_json({"items": [{"kind": "poem", "title": "ZZSENTINEL"}]},
                               fr._aad("Emma", "2026-11-09", "morning_time"), key),
    ))
    await db_session.commit()
    prompt = await _turn(db_session, config, Subject.morning_time)
    assert "ZZSENTINEL" not in prompt


def test_the_route_is_parent_only():
    from fastapi.params import Depends
    default = inspect.signature(get_formation_record).parameters["auth"].default
    assert isinstance(default, Depends)
    assert default.dependency is require_parent
