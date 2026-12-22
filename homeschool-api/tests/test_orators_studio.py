"""Orator's Studio (services/orators_studio.py): the passages, a parent's own
passage, the word comparison, Bede's invitation through the real prompt
builder and the real tutor loop, and the routes over real HTTP through the
assembled app.

Sample learners only. Every guard here was verified by breaking the code it
guards (see the PR's test plan)."""
import asyncio
import inspect
import json
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from turn_fallback import without_fallback
from core import consent, student_keys
from core.config import settings
from core.database import Base, SkillActivityLog, get_db
from core.encryption import decrypt_json, student_aad
from core.security import create_access_token
from models.schemas import VALID_GRADES, ChatMessage, SessionConfig, Subject, grade_to_stage
from routers import orators_studio as routes
from services import (
    ai_service, k2_practice, orators_studio as studio, poetry_catalog, prayer_catalog,
    shakespeare_catalog, shakespeare_scenes, tool_registry,
)
from services.action_governance import LONG_FORM_TOOLS, MIN_SECONDS_FOR_LONG_FORM_TASK

ROOT = Path(__file__).resolve().parents[1]
AM, LA = Subject.art_music, Subject.language_arts


def _cfg(name="Ada", grade="7", **kw) -> SessionConfig:
    base = dict(student_name=name, grade=grade, grade_stage=grade_to_stage(grade),
                subjects=[Subject.morning_time, LA, AM])
    base.update(kw)
    return SessionConfig(**base)


def _walk(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)
    else:
        yield value


# ── The scenes ───────────────────────────────────────────────────────────────

def test_every_scene_is_sourced_and_gives_several_parts_something_to_say():
    assert len(shakespeare_scenes.SOURCES) >= 2
    ids = [s.id for s in shakespeare_scenes.SCENES]
    assert len(ids) == len(set(ids)) and ids
    for s in shakespeare_scenes.SCENES:
        assert s.min_grade in VALID_GRADES and s.last_line >= s.first_line
        assert len(s.parts) >= 2, s.id
        for t in s.turns:
            assert t.speaker and t.lines and all(l == l.strip() and l for l in t.lines)
            for idx in t.variants:
                assert 0 <= idx < len(t.lines)


def test_the_casting_scene_stops_before_the_part_is_described():
    text = " ".join(l for s in shakespeare_scenes.SCENES for t in s.turns for l in t.lines).lower()
    assert "kills himself" not in text
    assert shakespeare_scenes.get("casting").turns[-1].lines == ("You, Nick Bottom, are set down for Pyramus.",)


# ── The library ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("grade,open_", [("K", False), ("2", False), ("3", True), ("8", True), ("12", True)])
def test_grades_3_to_12_only(grade, open_):
    assert studio.grade_allows(grade) is open_
    assert bool(studio.library(_cfg(grade=grade))) is open_
    assert (studio.closed_reason(_cfg(grade=grade)) is None) is open_


def test_the_plan_must_hold_art_music_or_language_arts():
    assert studio.closed_reason(_cfg(subjects=[Subject.history])) == "subject"
    assert studio.closed_reason(_cfg(subjects=[LA])) is None
    assert studio.closed_reason(_cfg(), Subject.history) == "subject"


def test_a_harder_scene_waits_for_its_grade():
    ids = {p.id for p in studio.library(_cfg(grade="3"))}
    assert "scene.witches" in ids and "scene.casting" not in ids and "scene.soothsayer" not in ids
    ids = {p.id for p in studio.library(_cfg(grade="12"))}
    assert {"scene.witches", "scene.casting", "scene.soothsayer"} <= ids
    assert "shakespeare.crispin" in ids


def test_every_passage_is_quoted_verbatim_from_its_catalog():
    lib = {p.id: p for p in studio.library(_cfg(grade="8", subjects=[LA, AM, Subject.latin]))}
    for p in shakespeare_catalog.passages_for_grade("8"):
        assert lib[f"shakespeare.{p.id}"].turns[0].lines == p.lines
    for s in shakespeare_scenes.scenes_for_grade("8"):
        assert [t.lines for t in lib[f"scene.{s.id}"].turns] == [t.lines for t in s.turns]
    for e in poetry_catalog._entries_for("8", grade_to_stage("8")):
        lines = lib[f"poem.{studio._slug(e['title'])}"].turns[0].lines
        assert list(lines) == [l.strip() for l in e["text"].splitlines() if l.strip()]
    for e in prayer_catalog._entries_for("8", grade_to_stage("8")):
        assert " ".join(lib[f"prayer.{studio._slug(e['title'])}"].turns[0].lines) == e["text_en"]
    from services.latin_catalog import GREAT_COMMANDMENT as gc
    assert lib["scripture.great_commandment_latin"].turns[0].lines == (gc["first_latin"], gc["second_latin"])


def test_a_spanish_session_gets_spanish_prayers_and_no_english_poem():
    es = studio.library(_cfg(grade="5"), "es")
    prayers = [p for p in es if p.kind == "prayer"]
    assert prayers and all(p.lang == "es" for p in prayers)
    by_title = {e["title"]: e for e in prayer_catalog._COLLECTION}
    for p in prayers:
        english = next(t for t, s in studio.PRAYER_TITLES_ES.items() if s == p.title)
        assert " ".join(p.turns[0].lines) == by_title[english]["text_es"]
    assert not [p for p in es if p.kind == "poem"]
    assert "scripture.great_commandment" not in {p.id for p in es}
    assert all("Act" not in p.source for p in es)          # the frame is Spanish


def test_every_prayer_has_a_spanish_title():
    assert {e["title"] for e in prayer_catalog._COLLECTION} == set(studio.PRAYER_TITLES_ES)


def test_latin_only_for_a_latin_student_and_never_greek():
    ids = {p.id for p in studio.library(_cfg())}
    assert "scripture.great_commandment_latin" not in ids
    ids = {p.id for p in studio.library(_cfg(subjects=[LA, Subject.latin, Subject.greek]))}
    assert "scripture.great_commandment_latin" in ids
    assert not any(p.lang == "el" or re.search(r"[Ͱ-Ͽ]", " ".join(
        l for t in p.turns for l in t.lines)) for p in studio.library(_cfg(subjects=[LA, Subject.greek])))


def test_prayer_and_scripture_are_never_checked_or_recorded_and_devotional_verse_never_recorded():
    lib = studio.library(_cfg(grade="8", subjects=[LA, Subject.latin]))
    kinds = {p.kind for p in lib}
    assert {"prayer", "scripture", "poem", "shakespeare", "scene"} <= kinds
    for p in lib:
        if p.kind in ("prayer", "scripture"):
            assert not p.checks and not p.records, p.id
        elif p.kind == "poem":
            assert not p.records, p.id
        else:
            assert p.checks and p.records, p.id


def test_a_prayer_is_shown_in_full_and_scripture_keeps_the_aids():
    lib = studio.library(_cfg(grade="8", subjects=[LA, Subject.latin],
                              orator_passages=[{"title": "Creed", "text": "I believe", "kind": "prayer_or_scripture"}]))
    for p in lib:
        if p.kind == "prayer" or (p.kind == "parent" and not p.records):
            assert not p.aids, p.id
        elif p.kind == "scripture":
            assert p.aids and not p.checks and not p.records, p.id
        else:
            assert p.aids, p.id
    assert studio.summary(next(p for p in lib if p.kind == "prayer"))["aids"] is False


def test_the_parents_pick_for_art_music_is_suggested():
    assert studio.suggested_id(_cfg(recitation_passage="seven_ages")) == "shakespeare.seven_ages"
    assert studio.suggested_id(_cfg()) is None


# ── A parent's own passage ──────────────────────────────────────────────────

def test_a_parents_passage_is_cleaned_never_rejected():
    cfg = _cfg(orator_passages=[
        {"title": "<b>Our</b> poem\x07", "text": "Line <i>one</i>\r\n\r\n  line\ttwo  "},
        {"title": "Nothing", "text": "   "},
        {"text": "The quality of mercy is not strained, it droppeth"},
        {"title": "x", "text": "a", "kind": "mystery"},
        {"title": "x", "text": "a"},                           # the same passage again
        *[{"title": f"p{i}", "text": f"text {i}"} for i in range(10)],
        "not a passage",
    ])
    ps = cfg.orator_passages
    assert len(ps) == studio.MAX_PARENT_PASSAGES
    assert ps[0].title == "Our poem" and ps[0].text == "Line one\nline two"
    assert ps[1].title == "The quality of mercy is not"
    assert ps[2].kind == "recitation"
    assert [p.title for p in ps].count("x") == 1
    assert _cfg(orator_passages="nope").orator_passages == []


def test_a_parents_prayer_is_neither_checked_nor_recorded():
    cfg = _cfg(orator_passages=[{"title": "Creed", "text": "I believe", "kind": "prayer_or_scripture"},
                                {"title": "Poem", "text": "A line"}])
    mine = [p for p in studio.library(cfg) if p.kind == "parent"]
    assert [(p.title, p.checks, p.records) for p in mine] == [("Creed", False, False), ("Poem", True, True)]


def test_a_pasted_scene_becomes_parts_and_anything_else_stays_as_pasted():
    turns = studio.parse_turns("ROMEO: Hello there\nJULIET: Good night, good night\nparting is such sweet sorrow\nALL: Farewell")
    assert [(t.speaker, t.lines) for t in turns] == [
        ("Romeo", ("Hello there",)), ("Juliet", ("Good night, good night", "parting is such sweet sorrow")),
        (studio.ALL, ("Farewell",))]
    caps = studio.parse_turns("QUINCE. Is all our company here?\nBOTTOM. You were best to call them")
    assert [t.speaker for t in caps] == ["Quince", "Bottom"]
    one = studio.parse_turns("Note: learn this by Friday\nThe rest of the poem")
    assert len(one) == 1 and one[0].speaker is None and one[0].lines[0] == "Note: learn this by Friday"
    verse = studio.parse_turns("He said: come away with me\nShe said: I cannot go\nThe wind cried: hush\nAnd so the night came down")
    assert len(verse) == 1 and verse[0].speaker is None and len(verse[0].lines) == 4
    sparse = studio.parse_turns("Mother: hush\nthe stars are out\nthe moon is high\nChild: why\nand still the night")
    assert len(sparse) == 1 and sparse[0].speaker is None          # most lines carry no name
    late = studio.parse_turns("A poem first\nMARY: then a name")
    assert len(late) == 1 and late[0].speaker is None


# ── The comparison ───────────────────────────────────────────────────────────

def _flat(result):
    return [w for line in result["lines"] for w in line]


def test_every_checked_passage_said_back_is_all_said():
    for grade in ("3", "12"):
        for p in studio.library(_cfg(grade=grade)):
            if not p.checks:
                continue
            for t in p.turns:
                r = studio.compare(t, " ".join(t.lines))
                assert {w["status"] for w in _flat(r)} == {"said"}, (p.id, r)


def test_missed_swapped_and_added_words_are_marked_where_they_fall():
    t = studio.Turn(None, ("When shall we three meet again", "In thunder, lightning, or in rain?"))
    r = studio.compare(t, "when shall three meet again in thunder and lightning or in snow")
    words = _flat(r)
    assert [w["word"] for w in words if w["status"] == "missed"] == ["we"]
    swapped = [w for w in words if w["status"] == "swapped"]
    assert [(w["word"], w["heard"]) for w in swapped] == [("rain?", "snow")]
    assert [w["word"] for w in r["lines"][1]] == ["In", "thunder,", "and", "lightning,", "or", "in", "rain?"]
    assert r["lines"][1][2]["status"] == "added"


def test_a_repeated_word_marks_the_later_copy():
    r = studio.compare(studio.Turn(None, ("Good night, good night",)), "good night")
    assert [w["status"] for w in _flat(r)] == ["said", "said", "missed", "missed"]
    r = studio.compare(studio.Turn(None, ("meet again",)), "meet again again")
    assert [w["status"] for w in _flat(r)] == ["said", "said", "added"]


def test_the_other_editions_reading_is_never_a_missed_word():
    brutus = next(t for t in shakespeare_scenes.get("soothsayer").turns if t.speaker == "Brutus")
    turn = studio.Turn(brutus.speaker, brutus.lines, brutus.variants)
    r = studio.compare(turn, "A soothsayer you beware the ides of March")
    assert {w["status"] for w in _flat(r)} == {"said"}


def test_accents_case_spelling_and_split_words_are_the_same_word():
    r = studio.compare(studio.Turn(None, ("Dios te salve, María, llena eres de gracia",)),
                       "DIOS TE SALVE MARIA LLENA ERES DE GRACIA")
    assert {w["status"] for w in _flat(r)} == {"said"}
    # Short words are where the accent matters: no spelling tolerance covers them.
    r = studio.compare(studio.Turn(None, ("Y tú, ¿qué más?",)), "y tu que mas")
    assert {w["status"] for w in _flat(r)} == {"said"}
    r = studio.compare(studio.Turn(None, ("I do wander everywhere,", "Cry 'Caesar!' Caesar is turn'd")),
                       "i do wander every where cry caesar caesar is turned")
    assert {w["status"] for w in _flat(r)} == {"said"}


def test_the_comparison_carries_no_count_score_or_percentage():
    t = studio.find(_cfg(), "shakespeare.mercy").turns[0]
    r = studio.compare(t, "The quality of mercy is not strained")
    assert set(r) == {"lines", "heard_nothing", "checked_all", "pause_help"}
    assert r["checked_all"] is True
    keys = {k for line in r["lines"] for w in line for k in w}
    assert keys <= {"word", "status", "heard"}
    assert {w["status"] for w in _flat(r)} <= {"said", "missed", "swapped", "added"}
    # pause_help carries places in the text (line and word positions), never a count or total.
    assert not any(isinstance(v, (int, float)) and not isinstance(v, bool)
                   for v in _walk({k: v for k, v in r.items() if k != "pause_help"}))
    assert set(r["pause_help"]) == {"attempt_has_marks", "points"}
    assert studio.compare(t, "")["heard_nothing"] is True


def _marks(result):
    return [[(w["word"], w["status"], w.get("heard")) for w in line] for line in result["lines"]]


def test_a_first_line_said_alone_is_matched_to_the_first_line():
    # Found walking the demo journey (2026-12-03): "When the hurly burly done"
    # for the Second Witch's two lines was marked as "lost" heard as "hurly",
    # "and" as "burly", "won" as "done", and line 1 all missed.
    turn = studio.Turn("Second Witch", ("When the hurlyburly's done,", "When the battle's lost and won."))
    marks = _marks(studio.compare(turn, "When the hurly burly done"))
    assert marks[0] == [("When", "said", None), ("the", "said", None),
                        ("hurlyburly's", "said", None), ("done,", "said", None)]
    assert [m[1] for m in marks[1]] == ["missed"] * 6


def test_two_words_join_when_close_to_the_passages_word_and_a_real_slip_stays_a_swap():
    turn = studio.Turn(None, ("Where the bee sucks, there suck I:",))
    assert _marks(studio.compare(turn, "Where the see sucks there suck I"))[0][2] == ("bee", "swapped", "see")
    joined = studio._join_split(studio._tokens("hurly burly done"), {"hurlyburlys", "done"})
    assert [k for _, k in joined] == ["hurlyburly", "done"]
    # An exact join still happens when the second word is also a passage word.
    exact = studio._join_split(studio._tokens("every where"), {"everywhere", "where"})
    assert [k for _, k in exact] == ["everywhere"]
    # Two words that are each in the passage stay two words.
    kept = studio._join_split(studio._tokens("the bee"), {"the", "bee", "thebee"})
    assert [k for _, k in kept] == ["the", "bee"]


def test_a_worst_case_check_finishes_quickly_and_bounded():
    """Words of five letters or more that differ by one letter make every cell
    of the alignment run the spelling comparison; twelve lines with variants
    would be 4096 readings. Bound: under 5 seconds on a CI runner (1.4 s
    measured in the development sandbox), and it runs in a worker thread."""
    import time

    long_words = [f"wor{chr(97 + i % 26)}{chr(97 + (i // 26) % 26)}d" for i in range(2000)]
    turn = studio.Turn(None, tuple(" ".join(long_words[i:i + 20]) for i in range(0, 2000, 20)),
                       {i: (f"variant reading {i}",) for i in range(12)})
    assert studio.reading_count(turn) == 4096 > studio.MAX_READINGS
    assert len(list(studio._readings(turn))) == 1
    attempt = " ".join(w[::-1] for w in long_words)[: studio.MAX_ATTEMPT_CHARS * 3]
    t0 = time.perf_counter()
    r = studio.compare(turn, attempt)
    took = time.perf_counter() - t0
    assert took < 5, took
    assert r["checked_all"] is False
    assert sum(1 for line in r["lines"] for w in line if w["status"] != "added") == studio.MAX_COMPARE_WORDS
    # And no more of the attempt than the cap is lined up either.
    assert sum(1 for line in r["lines"] for w in line if w["status"] != "missed") <= studio.MAX_COMPARE_WORDS


def test_a_few_variants_are_all_tried_but_many_fall_back_to_the_first_reading():
    few = studio.Turn(None, ("a b", "c d"), {0: ("x y",), 1: ("z w",)})
    assert len(list(studio._readings(few))) == 4
    many = studio.Turn(None, tuple(f"l{i}" for i in range(5)), {i: ("p", "q") for i in range(5)})
    assert studio.reading_count(many) == 243 and list(studio._readings(many)) == [many.lines]


def test_nothing_in_the_studio_calls_a_model_but_the_own_passage_photo_reader():
    # The library, the comparison and the records call no model. The one
    # exception (owner direction 2026-12-03) is a photo a student adds for
    # their own passage: the lesson content check, the safeguarding path, and
    # read_page_text, which only copies the page's words.
    allowed = {studio: (studio.read_page_text,),
               routes: (routes._own_file, routes._own_passage, routes._safeguarding_hit)}
    for module in (studio, routes, shakespeare_scenes):
        src = inspect.getsource(module)
        for fn in allowed.get(module, ()):
            src = src.replace(inspect.getsource(fn), "")
        for forbidden in ("ai_service", "adapters", "_client", "messages.create", "anthropic", "openai"):
            assert forbidden not in src, (module.__name__, forbidden)
    assert "messages.create" in inspect.getsource(studio.read_page_text)


def test_a_parents_passage_never_reaches_the_prompt():
    assert "orator_passages" not in Path(ai_service.__file__).read_text()
    cfg = _cfg(orator_passages=[{"title": "Sentinel", "text": "QUIXOTIC-PARENT-PASSAGE-7731"}])
    for subject in (AM, LA):
        prompt = asyncio.run(ai_service._build_subject_prompt(cfg, subject, session_id="s"))
        assert "QUIXOTIC-PARENT-PASSAGE-7731" not in prompt


# ── Bede's invitation, through the real prompt builder and the real loop ─────

@pytest.fixture
def _fresh(monkeypatch):
    k2_practice._offered.clear()
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    yield
    k2_practice._offered.clear()


def test_the_tool_is_registered_internal_and_long_form():
    tool = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_orators_studio")
    assert tool["input_schema"] == {"type": "object", "properties": {}}
    assert tool_registry.is_dispatchable_by_tutor("invite_orators_studio")
    assert "invite_orators_studio" in LONG_FORM_TOOLS


@pytest.mark.parametrize("locale,title", [("en", "Orator's Studio"), ("es", "Estudio del Orador")])
def test_the_card_is_wholly_server_composed(locale, title):
    card = ai_service._process_tool_use("invite_orators_studio", {"anything": "the model wrote"}, locale)
    phrases = ai_service.card_phrases(locale)
    assert card == f"{studio.CARD_PREFIX}*{title}* — {phrases['orator_body']}"
    assert "the model wrote" not in card


def test_the_gate(_fresh):
    allowed = ai_service._orators_studio_allowed
    ok = _cfg()
    assert allowed(ok, AM, None, [], session_id="s") and allowed(ok, LA, None, [], session_id="s")
    assert allowed(_cfg(grade="3"), AM, None, [], session_id="s")
    assert not allowed(_cfg(grade="2"), AM, None, [], session_id="s")
    assert not allowed(ok, Subject.history, None, [], session_id="s")
    assert not allowed(_cfg(subjects=[AM]), LA, None, [], session_id="s")        # not in today's plan
    # The public demo is offered it too (owner direction 2026-12-03).
    assert allowed(ok, AM, "DEMO1", [], session_id="s")
    assert not allowed(ok, AM, None, [], time_remaining_seconds=MIN_SECONDS_FOR_LONG_FORM_TASK - 1, session_id="s")
    assert allowed(ok, AM, None, [], time_remaining_seconds=MIN_SECONDS_FOR_LONG_FORM_TASK, session_id="s")
    card = ChatMessage(role="assistant", content=studio.CARD_PREFIX + "*Orator's Studio* — x")
    assert not allowed(ok, AM, None, [card], session_id="s")
    k2_practice.mark_offered("Ada", "s", "orators_studio")
    assert not allowed(ok, AM, None, [], session_id="s")


@pytest.mark.asyncio
async def test_the_real_prompt_carries_the_note_only_when_the_gate_opens(_fresh):
    prompt = await ai_service._build_subject_prompt(_cfg(), AM, session_id="s")
    assert "<orators_studio>" in prompt and "invite_orators_studio" in prompt
    assert "Never comment on" in prompt
    # The public demo gets the note too (owner direction 2026-12-03).
    assert "<orators_studio>" in await ai_service._build_subject_prompt(_cfg(), AM, session_id="s", demo_code="D1")
    for cfg, subject, kw in ((_cfg(grade="2"), AM, {}), (_cfg(), Subject.history, {}),
                             (_cfg(), AM, {"time_remaining_seconds": 60})):
        assert "<orators_studio>" not in await ai_service._build_subject_prompt(cfg, subject, session_id="s", **kw)


async def _dispatch(config, subject, *, history=None, demo_code=None, time_remaining_seconds=None, session_id="s"):
    from tests.test_agentic_tool_loop import _multi_round_stream, _tool_use_events

    fake, _ = _multi_round_stream([(list(_tool_use_events("t0", "invite_orators_studio", {})), "end_turn")])
    seen = {}

    def spy(**kw):
        seen["system"] = kw.get("system")
        return fake(**kw)

    chunks = []
    with patch.object(ai_service._client.messages, "stream", side_effect=spy):
        async for chunk in ai_service.stream_tutor_response(
            config=config, subject=subject, history=history or [], child_message="hello",
            demo_code=demo_code, time_remaining_seconds=time_remaining_seconds, session_id=session_id,
        ):
            chunks.append(json.loads(chunk))
    system = " ".join(b.get("text", "") for b in seen.get("system") or [] if isinstance(b, dict))
    return [c for c in without_fallback(chunks) if c["type"] == "tool"], system


@pytest.mark.asyncio
async def test_the_invitation_reaches_the_child_once_a_session(_fresh):
    tools, system = await _dispatch(_cfg(), AM)
    assert "<orators_studio>" in system
    assert len(tools) == 1 and tools[0]["tool"] == "invite_orators_studio"
    assert tools[0]["content"].startswith(studio.CARD_PREFIX)
    again, system = await _dispatch(_cfg(), AM)
    assert again == [] and "<orators_studio>" not in system


@pytest.mark.asyncio
@pytest.mark.parametrize("config,subject,kw", [
    (_cfg(grade="2"), AM, {}),                                        # grade
    (_cfg(), Subject.history, {}),                                    # subject
    (_cfg(subjects=[AM]), LA, {}),                                    # not in today's plan
    (_cfg(), AM, {"time_remaining_seconds": 60}),                     # too little time
])
async def test_an_invitation_the_gate_refuses_is_dropped(_fresh, config, subject, kw):
    tools, system = await _dispatch(config, subject, **kw)
    assert tools == [] and "<orators_studio>" not in system


@pytest.mark.asyncio
async def test_a_demo_lesson_turn_carries_the_invitation(_fresh):
    # The public demo is offered it too (owner direction 2026-12-03): the real
    # dispatch loop, with a demo code, emits the server-composed card.
    tools, system = await _dispatch(_cfg(), AM, demo_code="D1", session_id="demo-s")
    assert "<orators_studio>" in system
    assert len(tools) == 1 and tools[0]["tool"] == "invite_orators_studio"
    assert tools[0]["content"].startswith(studio.CARD_PREFIX)


# ── The routes, over real HTTP ───────────────────────────────────────────────

ADA, BEN, CAL = "Ada", "Ben", "Cal"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/orators.sqlite"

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
    routes._recorded.clear()
    routes._seen_rehearsals.clear()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        parent = {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}
        configs = [
            dict(student_name=ADA, grade="7", grade_stage="6-8", subjects=["language_arts", "art_music"],
                 orator_passages=[{"title": "Our <b>scene</b>", "text": "ANNE: Hello\nBEN: Good day",
                                   "kind": "recitation"},
                                  {"title": "Creed", "text": "I believe", "kind": "prayer_or_scripture"}]),
            dict(student_name=BEN, grade="2", grade_stage="K-2", subjects=["language_arts", "art_music"]),
            dict(student_name=CAL, grade="10", grade_stage="6-8", subjects=["art_music"]),
        ]
        r = c.post("/pod/configs", headers=parent, json={"configs": configs, "consent_notice_hash": consent.notice_hash()})
        assert r.status_code == 204, r.text

        def ledger(name):
            async def _q():
                async with factory() as s:
                    rows = (await s.execute(select(SkillActivityLog).where(
                        SkillActivityLog.student_name == name))).scalars().all()
                    key = await student_keys.get_existing(s, name)
                    return [(row.subject_area, row.skill_id, decrypt_json(row.detail_enc, student_aad(
                        "skill_activity_log", "detail_enc", name, row.subject_area, row.skill_id), key))
                        for row in rows]
            return c.portal.call(_q)

        yield c, parent, ledger
        main.app.dependency_overrides.pop(get_db, None)
    student_keys.clear_cache()


def _child(name, **claims):
    return {"Authorization": "Bearer " + create_access_token({"sub": "child", "role": "child", "learner": name, **claims})}


def _finish(c, headers, name, pid, rid="rehearsal-0001"):
    return c.post(f"/orators-studio/{name}/rehearsals", headers=headers, json={"passage_id": pid, "rehearsal_id": rid})


def test_status_says_why_it_is_closed(ctx):
    c, parent, _ = ctx
    assert c.get(f"/orators-studio/{ADA}/status", headers=parent).json() == {"available": True, "reason": None}
    assert c.get(f"/orators-studio/{BEN}/status", headers=parent).json() == {"available": False, "reason": "grade"}
    assert c.get(f"/orators-studio/{BEN}/passages", headers=parent).status_code == 404


def test_the_passages_come_from_the_saved_plan(ctx):
    c, parent, _ = ctx
    got = c.get(f"/orators-studio/{ADA}/passages", headers=parent).json()
    ids = [p["id"] for p in got["passages"]]
    mine = [p for p in got["passages"] if p["kind"] == "parent"]
    assert [p["title"] for p in mine] == ["Our scene", "Creed"]
    assert mine[0]["parts"] == ["Anne", "Ben"] and mine[0]["checks"] is True and mine[1]["checks"] is False
    assert "scene.casting" in ids and "scene.soothsayer" in ids
    assert all("turns" not in p for p in got["passages"])
    full = c.get(f"/orators-studio/{ADA}/passages/scene.witches", headers=parent).json()
    first = dict(full["turns"][0])
    assert first.pop("map")["kind"] == "verse"  # the reading map (tests/test_reading_map.py)
    assert first == {"speaker": "First Witch", "lines": ["When shall we three meet again",
                                                         "In thunder, lightning, or in rain?"]}
    assert c.get(f"/orators-studio/{ADA}/passages/nope", headers=parent).status_code == 404


def test_compare_checks_a_turn_and_writes_nothing(ctx):
    c, parent, ledger = ctx
    r = c.post(f"/orators-studio/{ADA}/compare", headers=parent,
               json={"passage_id": "scene.witches", "turn": 0, "text": "When shall we three meet in thunder"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"lines", "heard_nothing", "checked_all", "pause_help"}
    assert [w["word"] for line in body["lines"] for w in line if w["status"] == "missed"] == [
        "again", "lightning,", "or", "in", "rain?"]
    prayer = next(p["id"] for p in c.get(f"/orators-studio/{ADA}/passages", headers=parent).json()["passages"]
                  if p["kind"] == "prayer")
    r = c.post(f"/orators-studio/{ADA}/compare", headers=parent, json={"passage_id": prayer, "turn": 0, "text": "x"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_checked"
    r = c.post(f"/orators-studio/{ADA}/compare", headers=parent, json={"passage_id": "scene.witches", "turn": 99, "text": "x"})
    assert r.status_code == 404
    assert ledger(ADA) == []


def test_a_finished_rehearsal_is_one_ledger_row_and_nothing_else(ctx):
    c, parent, ledger = ctx
    assert _finish(c, parent, ADA, "shakespeare.mercy").json() == {"recorded": True}
    assert _finish(c, parent, ADA, "shakespeare.mercy").json() == {"recorded": False}   # a retry
    rows = ledger(ADA)
    assert len(rows) == 1
    area, skill, detail = rows[0]
    assert (area, skill) == ("orators_studio", "orator.shakespeare.mercy")
    assert detail == {"skill_id": "orator.shakespeare.mercy", "label": 'Rehearsed "The quality of mercy"',
                      "assistance": "unaided", "subject_area": "orators_studio", "source": "recitation_rehearsal",
                      # The ledger's three work scores, never given for a rehearsal.
                      "quality": None, "distinction": None, "speed": None,
                      # The title on its own, so the parent's list never parses the label.
                      "title": "The quality of mercy"}
    hist = c.get(f"/orators-studio/{ADA}/history", headers=parent).json()["rehearsals"]
    assert [(h["passage_id"], h["title"]) for h in hist] == [("shakespeare.mercy", "The quality of mercy")]
    assert set(hist[0]) == {"passage_id", "title", "at"}


def test_a_long_attempt_is_cut_and_checked_not_refused(ctx):
    c, parent, _ = ctx
    long_text = ("When shall we three meet again " * 400)[:9000]
    r = c.post(f"/orators-studio/{ADA}/compare", headers=parent,
               json={"passage_id": "scene.witches", "turn": 0, "text": long_text})
    assert r.status_code == 200
    r = c.post(f"/orators-studio/{ADA}/compare", headers=parent,
               json={"passage_id": "scene.witches", "turn": 0, "text": "x" * (routes._MAX_ATTEMPT_BODY + 1)})
    assert r.status_code == 422
    assert len(routes.CompareRequest(passage_id="p", turn=0, text="y" * 6000).text) == studio.MAX_ATTEMPT_CHARS


def test_the_check_runs_off_the_event_loop():
    assert "await asyncio.to_thread(studio.compare," in inspect.getsource(routes.compare)


def test_a_failed_write_then_a_retry_records_once(ctx, monkeypatch):
    c, parent, ledger = ctx
    real = routes.record_activity
    calls = {"n": 0}

    async def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return False                      # the database write failed
        return await real(*a, **k)

    monkeypatch.setattr(routes, "record_activity", flaky)
    assert _finish(c, parent, ADA, "shakespeare.mercy", rid="rehearsal-flaky").json() == {"recorded": False}
    assert _finish(c, parent, ADA, "shakespeare.mercy", rid="rehearsal-flaky").json() == {"recorded": True}
    assert _finish(c, parent, ADA, "shakespeare.mercy", rid="rehearsal-flaky").json() == {"recorded": False}
    assert len(ledger(ADA)) == 1
    # The failed attempt did not use up a slot of the per-sign-in cap either.
    assert next(iter(routes._recorded.values()))[0] == 1


def test_the_in_memory_maps_stay_bounded(monkeypatch):
    from routers import k2_practice as k2

    monkeypatch.setattr(routes, "_MAX_TRACKED", 8)
    routes._recorded.clear()
    routes._seen_rehearsals.clear()
    for i in range(40):
        auth = {"role": "child", "learner": f"L{i}", "iat": i}
        assert routes._take_slot(f"L{i}", auth, f"p{i}", f"rehearsal-{i:04d}") is not None
        assert len(routes._seen_rehearsals) <= 8 and len(routes._recorded) <= 8
    assert k2.sign_in_key  # the same per-sign-in key the K-2 rounds use
    routes._recorded.clear()
    routes._seen_rehearsals.clear()


def test_a_title_with_quotes_comes_back_whole(ctx):
    c, parent, ledger = ctx
    r = c.post("/pod/configs", headers=parent, json={"configs": [
        dict(student_name=ADA, grade="7", grade_stage="6-8", subjects=["language_arts", "art_music"],
             orator_passages=[{"title": '"Hope" is the thing', "text": "A line", "kind": "recitation"}]),
    ], "consent_notice_hash": consent.notice_hash()})
    assert r.status_code == 204, r.text
    pid = studio.parent_passage_id('"Hope" is the thing', "A line")
    assert _finish(c, parent, ADA, pid).json() == {"recorded": True}
    assert ledger(ADA)[0][2]["title"] == '"Hope" is the thing'
    hist = c.get(f"/orators-studio/{ADA}/history", headers=parent).json()["rehearsals"]
    assert hist[0]["title"] == '"Hope" is the thing'
    # A row written before the title had its own field is read from the label.
    assert routes._title_from_label('Rehearsed ""Hope" is the thing"') == '"Hope" is the thing'
    assert routes._title_from_label('Rehearsed "The quality of mercy"') == "The quality of mercy"


def test_prayer_scripture_and_devotional_verse_are_never_recorded(ctx):
    c, parent, ledger = ctx
    lib = c.get(f"/orators-studio/{ADA}/passages", headers=parent).json()["passages"]
    devotional = [p["id"] for p in lib if p["kind"] in ("prayer", "scripture", "poem")]
    devotional.append(next(p["id"] for p in lib if p["title"] == "Creed"))
    assert len(devotional) > 5
    for i, pid in enumerate(devotional):
        assert _finish(c, parent, ADA, pid, rid=f"rehearsal-{i:04d}").json() == {"recorded": False}
    assert ledger(ADA) == []
    pasted = next(p["id"] for p in lib if p["title"] == "Our scene")
    assert _finish(c, parent, ADA, pasted).json() == {"recorded": True}
    assert ledger(ADA)[0][2]["label"] == 'Rehearsed "Our scene"'


def test_records_are_capped_per_passage_per_sign_in(ctx):
    c, parent, ledger = ctx
    for i in range(routes.MAX_RECORDED_PER_SIGN_IN + 2):
        got = _finish(c, parent, CAL, "shakespeare.crispin", rid=f"rehearsal-{i:04d}").json()
        assert got["recorded"] is (i < routes.MAX_RECORDED_PER_SIGN_IN)
    assert len(ledger(CAL)) == routes.MAX_RECORDED_PER_SIGN_IN


def test_a_child_reaches_only_their_own_learner_and_never_the_history(ctx, monkeypatch):
    from core import child_pin

    async def _live(_db, _auth):
        return True

    monkeypatch.setattr(child_pin, "token_is_live", _live)
    c, _parent, ledger = ctx
    ada = _child(ADA)
    assert c.get(f"/orators-studio/{ADA}/passages", headers=ada).status_code == 200
    assert c.get(f"/orators-studio/{CAL}/passages", headers=ada).status_code == 404
    assert _finish(c, ada, CAL, "shakespeare.crispin").status_code == 404
    assert c.get(f"/orators-studio/{ADA}/history", headers=ada).status_code == 403
    assert ledger(CAL) == []


def test_the_demo_cannot_reach_the_studio(ctx):
    c, _parent, _ = ctx
    demo = {"Authorization": "Bearer " + create_access_token({"sub": "demo", "role": "demo_code", "code": "123456"})}
    assert c.get(f"/orators-studio/{ADA}/status", headers=demo).status_code in (401, 403)
    assert _finish(c, demo, ADA, "shakespeare.mercy").status_code in (401, 403)


@pytest.mark.real_consent
def test_consent_is_required_to_check_or_record(ctx, monkeypatch):
    c, parent, ledger = ctx
    calls = []

    async def _refuse(_db, name):
        calls.append(name)
        raise HTTPException(status_code=403, detail="no consent")

    monkeypatch.setattr(consent, "require_collection", _refuse)
    r = c.post(f"/orators-studio/{ADA}/compare", headers=parent,
               json={"passage_id": "scene.witches", "turn": 0, "text": "When shall we"})
    assert r.status_code == 403
    assert _finish(c, parent, ADA, "shakespeare.mercy").status_code == 403
    assert calls == [ADA, ADA] and ledger(ADA) == []


def test_the_routes_use_the_learner_and_write_guards():
    for fn in (routes.passages, routes.passage, routes.compare, routes.finish, routes.status):
        assert "_learner(auth, student_name, db)" in inspect.getsource(fn) or \
            "_open_learner(auth, student_name, db)" in inspect.getsource(fn)
    assert "require_learner_access(auth, student_name, db)" in inspect.getsource(routes._learner)
    for fn in (routes.compare, routes.finish):
        assert "consent.require_collection(db, student_name)" in inspect.getsource(fn)


def test_the_ledger_source_is_registered():
    from services.diagnostic.activity import ACTIVITY_SOURCES

    assert studio.LEDGER_SOURCE == "recitation_rehearsal" and studio.LEDGER_SOURCE in ACTIVITY_SOURCES
    assert "recitation_rehearsal" in inspect.getsource(routes.finish) or "LEDGER_SOURCE" in inspect.getsource(routes.finish)


def test_a_student_practices_their_own_typed_passage_and_nothing_is_recorded(ctx):
    c, parent, ledger = ctx
    text = "The rain it raineth every day"
    r = c.post(f"/orators-studio/{ADA}/own-passage", headers=parent, json={"text": text})
    assert r.status_code == 200, r.text
    p = r.json()["passage"]
    assert p["kind"] == "own" and p["id"].startswith(studio.OWN_PREFIX)
    checked = c.post(f"/orators-studio/{ADA}/compare", headers=parent,
                     json={"passage_id": p["id"], "turn": 0, "text": text, "own_text": text})
    assert checked.status_code == 200
    assert _finish(c, parent, ADA, p["id"]).status_code == 404   # an own passage is never recorded
    assert ledger(ADA) == []
    # Marked as a prayer or Scripture: shown in full and never checked.
    prayer = c.post(f"/orators-studio/{ADA}/own-passage", headers=parent,
                    json={"text": "Glory be to the Father", "prayer_or_scripture": True}).json()["passage"]
    assert prayer["checks"] is False and prayer["aids"] is False
    refused = c.post(f"/orators-studio/{ADA}/compare", headers=parent, json={
        "passage_id": prayer["id"], "turn": 0, "text": "Glory be", "own_text": "Glory be to the Father"})
    assert refused.status_code == 409
    # Closed below grade 3, like the rest of the studio.
    assert c.post(f"/orators-studio/{BEN}/own-passage", headers=parent, json={"text": text}).status_code == 404
