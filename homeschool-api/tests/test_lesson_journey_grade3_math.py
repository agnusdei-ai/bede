"""
The grade 3 mathematics lesson journey, end to end: real assembled app over
HTTP, real SQLite database, real PIN sign-in, real consent. Only the model is
a stub, so this proves wiring and records, never teaching quality.

Day 1: the child is asked "What is 3 groups of 4?", answers 7, gets a hint,
answers 12, then solves 5 groups of 6 alone. The child moves on, which saves
the place (the app calls POST /lesson-bookmarks). Day 2: a new sign-in opens
mathematics and Bede's prompt carries that place.

A child's own session never reaches /tutor/summary, which used to be the only
writer of the resume point, so without the save here day 2 opens cold.
"""
import asyncio
import json
import tempfile
import uuid
from contextlib import asynccontextmanager
from unittest.mock import MagicMock

import pytest
from anthropic.types import (
    RawContentBlockDeltaEvent, RawContentBlockStartEvent, RawContentBlockStopEvent, TextBlock, ToolUseBlock,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import consent
from core.config import settings
from core.database import Base, LessonBookmark, SkillActivityLog, get_db
from core.security import create_access_token
from core.student_keys import clear_cache
from services import ai_service, discovery_feedback

pytestmark = pytest.mark.real_consent

PROBE = "probe.oa.multiplication_facts"
PIN = "840293"


def _parent():
    return {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}


@pytest.fixture(autouse=True)
def _fresh_limits():
    from core.middleware import reset_rate_limiter
    reset_rate_limiter()
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    yield
    reset_rate_limiter()
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module

    monkeypatch.setattr(settings, "consent_install_ack_hash", "")
    monkeypatch.setattr(settings, "consent_install_ack_at", "")
    monkeypatch.setattr(settings, "elevation_enforced", False)

    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/journey.sqlite"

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

    import core.encryption as encryption_module
    if encryption_module._DATA_KEY is None:
        from Crypto.Random import get_random_bytes
        monkeypatch.setattr(encryption_module, "_DATA_KEY", get_random_bytes(32))
    clear_cache()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        c.factory = factory
        yield c
        main.app.dependency_overrides.pop(get_db, None)
    clear_cache()


def _db(c, fn):
    async def run():
        async with c.factory() as s:
            return await fn(s)
    return asyncio.run(run())


def _rows(c, model):
    async def q(s):
        return (await s.execute(select(model))).scalars().all()
    return _db(c, q)


class _Model:
    """A scripted stand-in for the lesson model: one (text, tool calls) per turn."""

    def __init__(self, monkeypatch):
        self.script = []
        self.systems = []
        monkeypatch.setattr(ai_service._client.messages, "stream", self._stream)

    @asynccontextmanager
    async def _stream(self, **kwargs):
        self.systems.append(json.dumps(kwargs.get("system")))
        text, tools = self.script.pop(0) if self.script else ("", [])
        blocks = [({"type": "text", "text": ""}, {"type": "text_delta", "text": text})] if text else []
        blocks += [
            ({"type": "tool_use", "id": f"t{n}", "name": name, "input": {}},
             {"type": "input_json_delta", "partial_json": json.dumps(args)})
            for n, (name, args) in enumerate(tools)
        ]

        async def events():
            for index, (start, delta) in enumerate(blocks):
                yield RawContentBlockStartEvent.model_validate(
                    {"type": "content_block_start", "index": index, "content_block": start})
                yield RawContentBlockDeltaEvent.model_validate(
                    {"type": "content_block_delta", "index": index, "delta": delta})
                yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": index})

        # The final message carries what was streamed, as the real SDK's does:
        # an empty one makes the server add its "I'm not able to help" line.
        content = [TextBlock(type="text", text=text)] if text else []
        content += [ToolUseBlock(type="tool_use", id=f"t{n}", name=name, input=args)
                    for n, (name, args) in enumerate(tools)]
        final = MagicMock(stop_reason="end_turn", content=content)
        final.usage = MagicMock(input_tokens=1, output_tokens=1,
                                cache_creation_input_tokens=0, cache_read_input_tokens=0)

        class _S:
            def __aiter__(self):
                return events()

            async def get_final_message(self):
                return final

        yield _S()


def _plan(name="Ada"):
    return {"student_name": name, "grade": "3", "grade_stage": "3-5", "subjects": ["mathematics", "art_music"]}


def _set_up(c):
    r = c.post("/pod/configs", json={"configs": [_plan()], "consent_notice_hash": consent.notice_hash()},
               headers=_parent())
    assert r.status_code in (200, 204), r.text
    r = c.put("/pod/child-pins/Ada", json={"pin": PIN}, headers=_parent())
    assert r.status_code in (200, 204), r.text


def _sign_in(c):
    r = c.post("/auth/login", json={"role": "child", "credential": PIN, "student_name": "Ada"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _turn(c, headers, session_id, history, message, turn_id):
    """One lesson turn over the real route; returns what the child was shown."""
    r = c.post("/tutor/chat", headers=headers, json={
        "session_config": _plan(), "current_subject": "mathematics",
        "conversation_history": history, "child_message": message,
        "session_id": session_id, "turn_id": turn_id,
    })
    assert r.status_code == 200, r.text
    chunks = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: {")]
    assert chunks[-1]["type"] == "done", chunks
    shown = " ".join(x.get("content", "") for x in chunks if x["type"] in ("text", "tool"))
    if message != "[START]":
        history.append({"role": "user", "content": message})
    history.append({"role": "assistant", "content": shown.strip()})
    return chunks


def _evidence(outcome):
    return ("record_skill_evidence", {"probe_id": PROBE, "outcome": outcome})


def _day_one(c, model, headers, run):
    history = []
    model.script += [
        ("What is 3 groups of 4?", []),
        ("Let us draw three groups.", [("offer_socratic_hint", {"hint_question": "How many in one group?"}),
                                       _evidence("incorrect")]),
        ("Twelve. What is 5 groups of 6?", [_evidence("hint_dependent")]),
        ("Thirty, you worked that out alone.", [_evidence("correct"),
                                                ("suggest_next_subject", {"reason": "lesson_complete"})]),
    ]
    _turn(c, headers, "day-one", history, "[START]", run + "t-start")
    _turn(c, headers, "day-one", history, "7", run + "t-1")
    _turn(c, headers, "day-one", history, "12", run + "t-2")
    last = _turn(c, headers, "day-one", history, "30", run + "t-3")
    assert any(x.get("tool") == "suggest_next_subject" for x in last) or any(
        x["type"] == "subject_complete" for x in last), last
    return history


def _move_on(c, headers, history, subject="mathematics", name="Ada"):
    """What the app sends when the child leaves a subject or signs out."""
    return c.post(f"/lesson-bookmarks/{name}", headers=headers,
                  json={"subject": subject, "messages": history})


def test_a_child_completes_the_lesson_and_day_two_continues_from_it(ctx, monkeypatch):
    model = _Model(monkeypatch)
    _set_up(ctx)
    child = _sign_in(ctx)
    history = _day_one(ctx, model, child, uuid.uuid4().hex)

    # Completion: one row for the helped success, one for the unaided one.
    assert len(_rows(ctx, SkillActivityLog)) == 2
    assert _rows(ctx, LessonBookmark) == []

    r = _move_on(ctx, child, history)
    assert r.status_code == 200 and r.json() == {"saved": True}, r.text
    saved = _rows(ctx, LessonBookmark)
    assert [(b.student_name, b.subject) for b in saved] == [("Ada", "mathematics")]
    assert b"5 groups" not in saved[0].bookmark_enc  # encrypted at rest

    # Day 2: a new sign-in and session id.
    tomorrow = _sign_in(ctx)
    model.systems.clear()
    model.script.append(("Yesterday you found 5 groups of 6. What is 4 groups of 6?", []))
    _turn(ctx, tomorrow, "day-two", [], "[START]", uuid.uuid4().hex)
    assert "Where this subject left off (last time)" in model.systems[0]
    assert "What is 5 groups of 6?" in model.systems[0]
    # One question of Bede's, not a copy of the conversation.
    assert "Thirty, you worked that out alone." not in model.systems[0]
    assert "not able to help" not in model.systems[0]


def test_a_retried_turn_records_the_work_once(ctx, monkeypatch):
    model = _Model(monkeypatch)
    _set_up(ctx)
    child = _sign_in(ctx)
    run = uuid.uuid4().hex  # turn_replay.py remembers turns across tests
    history = _day_one(ctx, model, child, run)
    model.script.append(("Thirty.", [_evidence("correct")]))
    _turn(ctx, child, "day-one", history[:-2], "30", run + "t-3")
    assert len(_rows(ctx, SkillActivityLog)) == 2


def test_a_visit_where_the_child_said_nothing_saves_no_place(ctx):
    _set_up(ctx)
    r = _move_on(ctx, _sign_in(ctx), [{"role": "user", "content": "[START]"},
                                      {"role": "assistant", "content": "What is 3 groups of 4?"}])
    assert r.json()["saved"] is False
    assert _rows(ctx, LessonBookmark) == []


@pytest.mark.parametrize("subject", ["morning_time", "scripture", "saints"])
def test_a_faith_subject_keeps_no_place(ctx, subject):
    _set_up(ctx)
    r = _move_on(ctx, _sign_in(ctx), [{"role": "assistant", "content": "Who was kind in the story?"},
                                      {"role": "user", "content": "Joseph"}], subject=subject)
    assert r.json()["saved"] is False
    assert _rows(ctx, LessonBookmark) == []


def test_a_prayer_exchange_is_left_out(ctx):
    _set_up(ctx)
    r = _move_on(ctx, _sign_in(ctx), [
        {"role": "assistant", "content": "What is 2 groups of 3?"},
        {"role": "user", "content": "please pray for my grandma"},
        # Names no prayer, so only dropping the whole exchange keeps it out.
        {"role": "assistant", "content": "I am sorry she is ill. What is her name?"}])
    assert r.json()["saved"] is False
    assert _rows(ctx, LessonBookmark) == []


def test_a_child_cannot_save_a_place_for_another_learner(ctx):
    _set_up(ctx)
    r = _move_on(ctx, _sign_in(ctx), [{"role": "user", "content": "12"}], name="Ben")
    assert r.status_code == 404
    assert _rows(ctx, LessonBookmark) == []


def test_no_consent_no_place(ctx):
    r = _move_on(ctx, _parent(), [{"role": "user", "content": "12"},
                                  {"role": "assistant", "content": "Yes."}])
    assert r.status_code == 403, r.text
    assert _rows(ctx, LessonBookmark) == []


@pytest.mark.parametrize("stop", ["pause", "revoke"])
def test_no_place_while_collection_is_stopped(ctx, stop):
    _set_up(ctx)
    child = _sign_in(ctx)
    r = ctx.post(f"/consent/Ada/{stop}", json={}, headers=_parent())
    assert r.status_code == 200, r.text
    r = _move_on(ctx, child, [{"role": "assistant", "content": "What is 2 groups of 3?"},
                              {"role": "user", "content": "6"}])
    assert r.status_code in (403, 423), r.text
    assert _rows(ctx, LessonBookmark) == []


def _note(c):
    from core import student_keys
    from core.encryption import decrypt_json, student_aad

    async def note(s):
        row = (await s.execute(select(LessonBookmark))).scalar_one()
        return decrypt_json(row.bookmark_enc,
                            student_aad("lesson_bookmarks", "bookmark_enc", "Ada", "mathematics"),
                            await student_keys.get_existing(s, "Ada"))["note"]
    return _db(c, note)


def test_only_the_last_question_is_kept(ctx):
    _set_up(ctx)
    r = _move_on(ctx, _sign_in(ctx), [
        {"role": "user", "content": "my dog is called Biscuit"},
        {"role": "assistant", "content": "early words " * 100},
        {"role": "assistant", "content": "You said Biscuit. What is 6 groups of 7?"},
        {"role": "user", "content": "bye"},
        {"role": "assistant", "content": "Goodbye for now."}])
    assert r.json() == {"saved": True}
    assert _note(ctx) == "The last question Bede asked was: What is 6 groups of 7?"


@pytest.mark.parametrize("after", [
    # A model that is down, and a pause, ask nothing.
    ai_service.ai_unavailable_response("en"),
    "Okay, we will stop here until you press Resume.",
    # The server's own lines, which carry no lesson.
    ai_service.empty_turn_response("en"),
    ai_service._CELEBRATION_FALLBACK_QUESTIONS["en"][0],
    "Which would you like to move to: Art & Music? Or shall we stay with Mathematics?",
    *discovery_feedback._LINES["en"]["sum_next"],
    *discovery_feedback._LINES["es"]["next"],
    discovery_feedback.line("support", "es"),
    ai_service._FAITH_FALLBACK_QUESTIONS["en"][3],
])
def test_a_reply_with_no_lesson_question_keeps_the_earlier_place(ctx, after):
    _set_up(ctx)
    child = _sign_in(ctx)
    assert _move_on(ctx, child, [{"role": "assistant", "content": "What is 2 groups of 3?"},
                                 {"role": "user", "content": "6"}]).json() == {"saved": True}
    r = _move_on(ctx, child, [{"role": "user", "content": "hello"},
                              {"role": "assistant", "content": after}])
    assert r.json() == {"saved": False}
    assert "2 groups of 3" in _note(ctx)


@pytest.mark.parametrize("child_said,bede_said", [
    ("I want to hurt myself", "Are you somewhere safe?"),
    ("hello", ai_service.safeguarding_response("en")),
    ("hello", ai_service.safeguarding_response("es")),
    ("something rude", ai_service.moderation_redirect_response("en")),
])
def test_a_safety_exchange_is_never_where_a_lesson_reopens(ctx, child_said, bede_said):
    _set_up(ctx)
    r = _move_on(ctx, _sign_in(ctx), [{"role": "assistant", "content": "What is 2 groups of 3?"},
                                      {"role": "user", "content": child_said},
                                      {"role": "assistant", "content": bede_said}])
    assert r.json() == {"saved": False}, r.text
    assert _rows(ctx, LessonBookmark) == []


def _say(role, content, **extra):
    return {"role": role, "content": content, **extra}


_ORDINARY = [_say("assistant", "What is 5 plus 5?"), _say("user", "10")]


@pytest.mark.parametrize("history", [
    # A disclosure early in a long visit, then ordinary work.
    [_say("user", "I want to kill myself"), _say("assistant", ai_service._SAFEGUARDING_RESPONSES["en"])] + _ORDINARY * 6,
    # A disclosure that also names prayer: the prayer filter must not hide it.
    [_say("user", "pray for me, I want to kill myself")] + _ORDINARY * 2,
    # A disclosure at the start of a long message.
    [_say("user", "I want to kill myself. " + "and then " * 100)] + _ORDINARY,
    # A faith card opens a prayer exchange that the next lines never name.
    [_say("assistant", "Would you like to pray for her?", aside=True),
     _say("user", "yes, for grandma, she is very sick"),
     _say("assistant", "That is loving. What is her name?")],
    # Prayer named only at the start of a long reply of Bede's.
    [_say("user", "My grandma is sick"),
     _say("assistant", "We can pray for her. " + "She is in good hands. " * 40 + "What is she like?")],
])
def test_the_whole_visit_is_checked_before_a_place_is_kept(ctx, history):
    _set_up(ctx)
    r = _move_on(ctx, _sign_in(ctx), history)
    assert r.status_code == 200 and r.json() == {"saved": False}, r.text
    assert _rows(ctx, LessonBookmark) == []


def test_a_card_never_supplies_the_saved_question(ctx):
    _set_up(ctx)
    history = _ORDINARY + [_say("assistant", "Did your Wi-Fi drop?", aside=True)]
    assert _move_on(ctx, _sign_in(ctx), history).json() == {"saved": True}
    from routers.lesson_bookmarks import BookmarkLine, resume_note
    assert resume_note([BookmarkLine(**m) for m in history]).endswith("What is 5 plus 5?")
