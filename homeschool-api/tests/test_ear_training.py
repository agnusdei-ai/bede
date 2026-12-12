"""Ear Training round, grades 3-12 (services/ear_training.py): the builders,
the routes over real HTTP (routers/ear_training.py), Bede's invitation through
the real prompt builder and the real dispatch loop, and the standing refusal.

THE REFUSAL (owner rule: never score talent, taste or response). A listening
question is not a measure of a child's ear, so no answer, right or wrong, ever
reaches a mastery estimate or the work ledger, and the one ledger row says only
that a round was finished. The tests below drive whole rounds in every way a
child could go through one and read the database back.

Every tone is worked out in code; nothing calls a model; the browser makes the
sound (homeschool-tutor/src/utils/toneEngine.ts). The audio itself cannot be
heard here: what is checked is exactly which notes, lengths and gaps the
screen is told to play.
"""
import asyncio
import inspect
import json as _json
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import consent, student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, get_db
from core.encryption import decrypt_json, student_aad
from core.security import create_access_token
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from routers import ear_training as routes
from routers import k2_practice
from services import ai_service, ear_training as ear, tool_registry
from services.action_governance import LONG_FORM_TOOLS, MIN_SECONDS_FOR_LONG_FORM_TASK
from tests.test_agentic_tool_loop import _multi_round_stream, _tool_use_events

# Hand tables, written out independently of the module under test.
HAND_HZ = {"C4": 261.6256, "D4": 293.6648, "E4": 329.6276, "F4": 349.2282, "G4": 391.9954, "A4": 440.0,
           "B4": 493.8833, "C5": 523.2511, "D5": 587.3295, "E5": 659.2551, "F5": 698.4565, "G5": 783.9909}
HAND_TREBLE = {-2: "C", -1: "D", 0: "E", 1: "F", 2: "G", 3: "A", 4: "B", 5: "C", 6: "D", 7: "E", 8: "F", 9: "G"}
HAND_NAMES = {"second": 1, "third": 2, "fourth": 3, "fifth": 4, "octave": 7}
ORDER = list(HAND_HZ)            # C4 ... G5, one letter step apart


def _hz(note):
    letters = "CDEFGAB"
    semis = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    midi = 12 * (int(note[1:]) + 1) + semis[note[0]]
    return 440 * 2 ** ((midi - 69) / 12)


def _step(note):
    return ORDER.index(note)


def _tasks(levels=ear.LEVELS, locale="en", seeds=60):
    for level in levels:
        for seed in range(seeds):
            for phase, count in (("watch", 1), ("together", 1), ("your_turn", ear.YOUR_TURN_TASKS)):
                for index in range(count):
                    yield level, seed, phase, index, ear.build_task(level, seed, phase, index, locale)


# ── The tone plan ────────────────────────────────────────────────────────

def test_the_note_table_is_equal_tempered_and_matches_a_hand_table():
    for note, hz in HAND_HZ.items():
        assert _hz(note) == pytest.approx(hz, abs=1e-3), note
    # The module names the same notes the hand table does, in the same order.
    assert [ear.note_name(d) for d in range(12)] == ORDER
    # A higher letter step is a higher pitch, always.
    assert all(ear.note_semitones(d) < ear.note_semitones(d + 1) for d in range(11))


def test_every_tone_is_inside_the_engines_safe_range_and_short():
    for level, seed, phase, index, task in _tasks():
        tones = task.item.tones
        assert 1 <= len(tones) <= ear.MAX_TONES
        for tone in tones:
            assert 100 <= _hz(tone["note"]) <= 2100
            assert 60 <= tone["ms"] <= 3000 and 0 <= tone["gap_ms"] <= 2000
        total = sum(t["ms"] + t["gap_ms"] for t in tones)
        assert total <= 6000


def test_the_level_pools_hold():
    top = {"3": "C5", "6": "G5", "9": "G5"}
    for level, seed, phase, index, task in _tasks():
        for tone in task.item.tones:
            assert _step(tone["note"]) <= _step(top[level]), (level, task.item.kind)
        if task.item.kind == "echo":
            assert all(_step(t["note"]) <= 6 for t in task.item.tones)       # one octave, no repeated letter names


def test_every_answer_is_recomputed_from_the_tones_independently():
    seen = set()
    for level, seed, phase, index, task in _tasks():
        item, tones = task.item, task.item.tones
        steps = [_step(t["note"]) for t in tones]
        hz = [_hz(t["note"]) for t in tones]
        ms = [t["ms"] for t in tones]
        seen.add(item.kind)
        assert task.answer in task.choices and len(set(task.choices)) == len(task.choices)
        if item.kind == "higher_lower":
            assert task.answer == ("first" if hz[0] > hz[1] else "second")
            assert abs(steps[0] - steps[1]) >= (3 if level == "3" else 2)
        elif item.kind == "long_short":
            assert hz[0] == hz[1] and ms[0] != ms[1]
            assert task.answer == ("first" if ms[0] > ms[1] else "second")
            assert max(ms) / min(ms) >= 2
        elif item.kind == "same_different":
            assert task.answer == ("same" if steps[0] == steps[1] else "different")
        elif item.kind == "step_leap":
            gap = abs(steps[0] - steps[1])
            assert task.answer == ("step" if gap == 1 else "leap") and gap in (1, 3, 4, 5)
        elif item.kind == "contour":
            rising = all(a < b for a, b in zip(steps, steps[1:]))
            falling = all(a > b for a, b in zip(steps, steps[1:]))
            flat = len(set(steps)) == 1
            bump = len(steps) == 4 and steps[0] < steps[1] < steps[2] > steps[3]
            assert {"up": rising, "down": falling, "same": flat, "bump": bump}[task.answer]
            assert len(steps) == (3 if level == "3" else 4)
            assert ("bump" in task.choices) == (level != "3")
        elif item.kind == "interval":
            assert level in ("6", "9")
            assert HAND_NAMES[task.answer] == steps[1] - steps[0]
            assert ("fourth" in task.choices) == (level == "9")
            assert steps[1] > steps[0]
        elif item.kind == "echo":
            assert task.answer == "-".join(t["note"] for t in tones) and len(task.choices) == 3
        else:
            raise AssertionError(item.kind)
    assert seen == {"higher_lower", "long_short", "same_different", "step_leap", "contour", "interval", "echo"}


def test_a_lesson_is_five_different_questions_when_the_level_has_enough_kinds():
    for level in ear.LEVELS:
        for seed in range(40):
            items = ear.items_for(level, seed)
            kinds = [i.kind for i in items["your_turn"] + items["together"] + items["watch"]]
            assert len(kinds) == 5 and len(set(kinds)) == 5, (level, seed, kinds)


def test_lessons_are_fixed_by_level_and_seed_and_vary_with_the_seed():
    a = ear.build_lesson("6", 11, "en")
    assert a == ear.build_lesson("6", 11, "en")
    assert a["your_turn"] != ear.build_lesson("6", 12, "en")["your_turn"]


def test_the_written_drawing_agrees_with_the_tones():
    for level, seed, phase, index, task in _tasks():
        item = task.item
        figure = ear.written_figure(item)
        if item.kind == "long_short":
            values = [i["value"] for i in figure["items"]]
            assert [{"eighth": 225, "quarter": 450, "half": 900}[v] for v in values] == [t["ms"] for t in item.tones]
        else:
            assert figure["type"] == "notes" and figure["clef"] == "treble"
            letters = [HAND_TREBLE[p] for p in figure["positions"]]
            assert letters == [t["note"][0] for t in item.tones]
            for position, tone in zip(figure["positions"], item.tones):
                # Position counts steps above the bottom line E4: the same ordering as the pitch.
                assert position == _step(tone["note"]) - 2


def test_the_figure_is_geometry_only_and_names_nothing():
    for level, seed, phase, index, task in _tasks(seeds=10):
        text = _json.dumps(ear.written_figure(task.item))
        assert not re.search(r"[A-G]\d|first|second|higher|lower|longer|step|leap", text)


# ── Wording ───────────────────────────────────────────────────────────────

#: The words a listening round must never use. Talent, ability, accuracy and
#: any way of rating how well someone hears are the standing refusal; so is
#: asking what anyone felt or liked.
FORBIDDEN = (
    "talent", "gifted", "tone deaf", "tone-deaf", "good ear", "poor ear", "bad ear", "perfect pitch", "absolute pitch",
    "musical ability", "aptitude", "accuracy", "accurate", "score", "percent", "grade", "wrong", "incorrect",
    "mistake", "failed", "excellent ear", "great ear", "enjoy", "beautiful", "pretty", "like it", "love ", "feel",
    "how well", "do you hear well", "talento", "buen oído", "mal oído", "oído absoluto", "puntaje", "puntuación",
    "porcentaje", "incorrecto", "error", "hermoso", "bonito", "te gust", "sientes", "disfrut", "qué tan bien",
)


def _every_string(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _every_string(k)
            yield from _every_string(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _every_string(v)


def test_no_word_in_either_language_rates_hearing_or_asks_a_feeling():
    pool = list(_every_string(ear.WORDING))
    for locale in ("en", "es"):
        for level in ear.LEVELS:
            for seed in range(20):
                pool += list(_every_string(ear.build_lesson(level, seed, locale)))
    for text in pool:
        low = text.lower()
        for word in FORBIDDEN:
            assert word not in low, (word, text)


def test_the_words_exist_in_both_languages_and_spanish_is_not_english():
    en, es = ear.WORDING["en"], ear.WORDING["es"]
    def shape(d):
        return {k: shape(v) if isinstance(v, dict) else None for k, v in d.items()}
    assert shape(en) == shape(es)
    for kind, text in en["question"].items():
        assert es["question"][kind] != text
        assert es["written"][kind] != en["written"][kind]
    lesson = ear.build_lesson("6", 5, "es")
    assert lesson["watch"]["question"] == es["question"][lesson["watch"]["kind"]]
    spoken = " ".join(ear.build_task("6", n, "watch", 0, "es").why for n in range(40))
    assert re.search(r"\b(Do|Re|Mi|Fa|Sol|La|Si)\b", spoken)


def test_only_watch_carries_its_answer_and_why():
    lesson = ear.build_lesson("6", 3, "en")
    assert lesson["watch"]["answer"] and lesson["watch"]["why"]
    for item in lesson["together"] + lesson["your_turn"]:
        assert "answer" not in item and "why" not in item
        assert item["written"]["question"] and item["tones"]


def test_the_module_makes_no_model_call_and_reads_no_audio_file():
    source = Path(ear.__file__).read_text() + Path(routes.__file__).read_text()
    for banned in ("anthropic", "openai", "_client", "messages.create", "open(", ".wav", ".mp3", ".ogg", "requests", "httpx"):
        assert banned not in source, banned
    # It records nothing about music knowledge: that engine is not even imported.
    assert "diagnostic.music" not in source and "music_record" not in source and "process_evidence" not in source


# ── The routes over real HTTP ────────────────────────────────────────────

AVA, BEN, CAL, EVE = "Ava", "Ben", "Cal", "Eve"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/ear_training.sqlite"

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
            dict(student_name=AVA, grade="4", grade_stage="3-5", subjects=["art_music", "mathematics"]),
            dict(student_name=BEN, grade="7", grade_stage="6-8", subjects=["art_music"]),
            dict(student_name=CAL, grade="2", grade_stage="K-2", subjects=["art_music", "mathematics"]),
            dict(student_name=EVE, grade="10", grade_stage="6-8", subjects=["art_music"]),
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
    return c.get(f"/ear-training/{name}/lesson", headers=headers)


def _answer(c, headers, name, lesson_id, phase, index, choice):
    return c.post(f"/ear-training/{name}/lessons/{lesson_id}/answers", headers=headers,
                  json={"phase": phase, "index": index, "choice": choice})


def _done(c, headers, name, lesson_id):
    return c.post(f"/ear-training/{name}/lessons/{lesson_id}/done", headers=headers, json={})


def _task(name, lesson, phase, index):
    level, seed = routes.read_lesson_id(name, lesson["lesson_id"])
    return ear.build_task(level, seed, phase, index)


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


async def _profiles(s):
    return (await s.execute(select(func.count()).select_from(MasteryProfile))).scalar_one()


def _walk(c, headers, name, how):
    """Walk a whole round: how(task, index) -> list of choices to tap, in order."""
    lesson = _lesson(c, headers, name).json()
    t = _task(name, lesson, "together", 0)
    _answer(c, headers, name, lesson["lesson_id"], "together", 0, t.answer)
    for index in range(3):
        task = _task(name, lesson, "your_turn", index)
        for choice in how(task):
            _answer(c, headers, name, lesson["lesson_id"], "your_turn", index, choice)
    return lesson


def test_the_level_comes_from_the_saved_plan_and_k2_is_refused(ctx):
    c, parent, _q = ctx
    assert [_lesson(c, parent, n).json()["level"] for n in (AVA, BEN, EVE)] == ["3", "6", "9"]
    assert set(inspect.signature(routes.new_lesson).parameters) == {"student_name", "auth", "db"}
    for name in (CAL, "Nobody"):
        assert _lesson(c, parent, name).status_code == 404, name


def test_a_plan_without_art_and_music_is_refused(ctx, monkeypatch):
    c, parent, _q = ctx
    real = k2_practice._saved_config

    async def _without(db, name):
        config = await real(db, name)
        config.subjects = [Subject.mathematics]
        return config

    monkeypatch.setattr(k2_practice, "_saved_config", _without)
    assert _lesson(c, parent, AVA).status_code == 404


def test_a_miss_is_never_called_wrong_and_the_second_miss_shows_the_answer_and_why(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "together", 0)
    miss = _answer(c, parent, AVA, lesson["lesson_id"], "together", 0, _wrong(task)).json()
    assert miss == {"understood": True, "correct": False, "reveal": {"choice": task.answer, "why": task.why}}
    t0 = _task(AVA, lesson, "your_turn", 0)
    first = _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, _wrong(t0)).json()
    assert first == {"understood": True, "correct": False, "tries_left": 1}
    second = _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, _wrong(t0)).json()
    assert second["reveal"] == {"choice": t0.answer, "why": t0.why} and second["tries_left"] == 0


def test_a_choice_that_is_not_offered_is_422_and_a_made_up_id_is_404(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, AVA).json()
    assert _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, "zzz").status_code == 422
    assert _answer(c, parent, AVA, "3-1-20260101-" + "0" * 20, "your_turn", 0, "first").status_code == 404
    # Ben's lesson is not Ava's, and a Music Practice id is not an Ear Training id.
    ben = _lesson(c, parent, BEN).json()
    assert _answer(c, parent, AVA, ben["lesson_id"], "your_turn", 0, "first").status_code == 404
    from routers import music_practice
    assert _answer(c, parent, AVA, music_practice.mint_lesson_id(AVA, "3", "musical_elements", 4),
                   "your_turn", 0, "first").status_code == 404


@pytest.mark.parametrize("name", [AVA, BEN, EVE])
@pytest.mark.parametrize("how", ["all_right", "all_wrong", "mixed", "second_try"])
def test_no_answer_in_any_round_reaches_a_mastery_estimate_or_the_ledger(ctx, monkeypatch, name, how):
    """THE REFUSAL. However the child answers, with the mastery switch ON,
    nothing about the answers is written anywhere."""
    c, parent, query = ctx
    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", True)
    plans = {
        "all_right": lambda t, i: [t.answer],
        "all_wrong": lambda t, i: [_wrong(t), _wrong(t)],
        "mixed": lambda t, i: [t.answer] if i == 0 else [_wrong(t), _wrong(t)],
        "second_try": lambda t, i: [_wrong(t), t.answer],
    }
    lesson = _lesson(c, parent, name).json()
    for index in range(3):
        task = _task(name, lesson, "your_turn", index)
        for choice in plans[how](task, index):
            reply = _answer(c, parent, name, lesson["lesson_id"], "your_turn", index, choice).json()
            assert reply.get("recorded") in (None, False)
    assert query(lambda s: _ledger(s, name)) == []
    assert query(_profiles) == 0
    # The music summary a parent can open shows nothing from a listening round.
    summary = c.get(f"/diagnostic/{name}/summary?subject_area=music_knowledge", headers=parent)
    if summary.status_code == 200:
        assert summary.json().get("evidence_count", 0) == 0 and summary.json().get("practice_answers", 0) == 0


def test_the_finished_round_writes_one_ledger_row_that_is_the_same_however_it_went(ctx):
    c, parent, query = ctx
    ledgers = []
    for name, how in ((AVA, lambda t: [t.answer]), (BEN, lambda t: [_wrong(t), _wrong(t)])):
        lesson = _walk(c, parent, name, how)
        reply = _done(c, parent, name, lesson["lesson_id"]).json()
        assert reply == {"recorded": True}
        [(area, skill, detail)] = query(lambda s, n=name: _ledger(s, n))
        assert (area, skill, detail["source"]) == ("ear_training", "listening_round", "practice_round")
        ledgers.append(detail)
        assert query(_profiles) == 0
    # The row is identical for the child who got everything and the child who got nothing:
    # it carries no information about the answers (only the date differs).
    strip = lambda d: {k: v for k, v in d.items() if k not in ("at", "date", "created_at", "day")}
    assert strip(ledgers[0]) == strip(ledgers[1])
    for detail in ledgers:
        assert not {"quality", "distinction", "speed", "words_recalled", "words_total", "title"} & {k for k, v in detail.items() if v}


def test_done_needs_the_whole_round_and_records_once_per_sign_in(ctx):
    c, parent, query = ctx
    lesson = _lesson(c, parent, AVA).json()
    assert _done(c, parent, AVA, lesson["lesson_id"]).status_code == 422          # nothing answered
    for index in range(2):
        task = _task(AVA, lesson, "your_turn", index)
        _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", index, task.answer)
    assert _done(c, parent, AVA, lesson["lesson_id"]).status_code == 422          # two of three
    task = _task(AVA, lesson, "your_turn", 2)
    _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 2, task.answer)
    assert _done(c, parent, AVA, lesson["lesson_id"]).json() == {"recorded": True}
    assert _done(c, parent, AVA, lesson["lesson_id"]).json() == {"recorded": False}
    other = _walk(c, parent, AVA, lambda t: [t.answer])
    assert _done(c, parent, AVA, other["lesson_id"]).json() == {"recorded": False, "practice_only": True}
    assert len(query(lambda s: _ledger(s, AVA))) == 1


def test_done_takes_no_body_fields_so_an_accuracy_cannot_be_sent(ctx):
    c, parent, _q = ctx
    lesson = _walk(c, parent, AVA, lambda t: [t.answer])
    for extra in ({"correct": 3}, {"score": 1}, {"answers": ["a"]}):
        assert c.post(f"/ear-training/{AVA}/lessons/{lesson['lesson_id']}/done", headers=parent,
                      json=extra).status_code == 422
    from routers.ear_training import EarDone
    assert EarDone.model_fields == {}


def test_a_lesson_for_another_band_cannot_be_finished(ctx, monkeypatch):
    c, parent, _q = ctx
    lesson = _walk(c, parent, AVA, lambda t: [t.answer])
    real = k2_practice._saved_config

    async def _older(db, name):
        config = await real(db, name)
        config.grade = "7"
        return config

    monkeypatch.setattr(k2_practice, "_saved_config", _older)
    assert _done(c, parent, AVA, lesson["lesson_id"]).status_code == 404


def test_the_answer_route_never_calls_a_record_function(ctx):
    source = inspect.getsource(routes.answer)
    assert "record_activity" not in source and "process_evidence" not in source
    assert "_nothing_recorded" in source
    assert "record_activity" in inspect.getsource(routes.finish)


# ── Bede's invitation: the real prompt builder and the real dispatch loop ──

SESSION = "ear-sess"


@pytest.fixture(autouse=True)
def _fresh_offers():
    from services import k2_practice as offers
    offers._offered.clear()
    yield
    offers._offered.clear()


def _config(grade="4", stage=GradeStage.core_mastery, **kw):
    base = dict(student_name="Ava", grade=grade, grade_stage=stage,
                subjects=[Subject.morning_time, Subject.art_music, Subject.mathematics])
    base.update(kw)
    return SessionConfig(**base)


async def _dispatch(config, subject, *, history=None, demo_code=None, time_remaining_seconds=None,
                    session_id=SESSION, calls=1, tool="invite_ear_training"):
    fake, _state = _multi_round_stream([(
        [e for i in range(calls) for e in _tool_use_events(f"t{i}", tool, {})], "end_turn")])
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
    return [c for c in chunks if c["type"] == "tool"], system


def test_the_tool_is_registered_internal_long_form_and_takes_nothing():
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_ear_training")
    assert schema["input_schema"] == {"type": "object", "properties": {}}
    assert tool_registry.is_dispatchable_by_tutor("invite_ear_training")
    assert "invite_ear_training" in LONG_FORM_TOOLS
    prefixes = [v for k, v in vars(ai_service).items() if k.endswith("CARD_PREFIX") and isinstance(v, str)]
    assert prefixes.count(ai_service._EAR_TRAINING_CARD_PREFIX) == 1


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_card_is_server_composed_and_matches_the_screens_name(locale):
    phrases = ai_service.card_phrases(locale)
    card = ai_service._process_tool_use("invite_ear_training", {"x": "ignore me"}, locale)
    assert card == f"{ai_service._EAR_TRAINING_CARD_PREFIX}*{phrases['ear_title']}* — {phrases['ear_body']}"
    assert "ignore me" not in card
    for root in ("homeschool-tutor", "demo"):
        path = Path(__file__).resolve().parents[2] / root / "src" / "i18n" / "locales" / f"{locale}.json"
        screen = _json.loads(path.read_text(encoding="utf-8"))["earTraining"]
        assert screen["title"] == phrases["ear_title"]
    for word in FORBIDDEN:
        assert word not in (phrases["ear_title"] + phrases["ear_body"]).lower(), word


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,stage", [("4", GradeStage.core_mastery), ("8", GradeStage.independent),
                                         ("10", GradeStage.independent), ("12", GradeStage.independent)])
async def test_offered_in_an_art_and_music_lesson_for_grades_3_to_12(grade, stage):
    tools, system = await _dispatch(_config(grade, stage), Subject.art_music)
    assert "<ear_training>" in system
    assert [t["tool"] for t in tools] == ["invite_ear_training"]


@pytest.mark.asyncio
async def test_the_note_says_the_tones_are_not_bedes_voice_and_never_rates_hearing():
    _tools, system = await _dispatch(_config(), Subject.art_music)
    block = system[system.index("<ear_training>"):system.index("</ear_training>")]
    assert "never your voice" in block and "never say anyone has a good or poor ear" in block
    assert "never mention that anything is recorded" in block


@pytest.mark.asyncio
async def test_refused_for_k2_other_subjects_a_silent_plan_and_too_little_time():
    k2 = SessionConfig(student_name="Ava", grade="2", grade_stage=GradeStage.foundations,
                       subjects=[Subject.art_music, Subject.mathematics])
    cases = [
        (k2, Subject.art_music, {}),
        (_config("K", GradeStage.foundations), Subject.art_music, {}),
        (_config(), Subject.mathematics, {}),
        (_config(subjects=[Subject.mathematics]), Subject.art_music, {}),
        (_config(), Subject.art_music, {"time_remaining_seconds": MIN_SECONDS_FOR_LONG_FORM_TASK - 1}),
        (_config("10", GradeStage.independent), Subject.art_music, {"demo_code": "ABC123"}),
    ]
    for config, subject, kw in cases:
        tools, system = await _dispatch(config, subject, **kw)
        assert "<ear_training>" not in system, (config.grade, subject, kw)
        assert not any(t["tool"] == "invite_ear_training" for t in tools), (config.grade, subject, kw)


@pytest.mark.asyncio
async def test_offered_in_the_public_demo_for_grades_3_to_8():
    tools, system = await _dispatch(_config("6", GradeStage.independent), Subject.art_music, demo_code="ABC123")
    assert "<ear_training>" in system and [t["tool"] for t in tools] == ["invite_ear_training"]


@pytest.mark.asyncio
async def test_once_per_session_and_once_per_turn_and_apart_from_music_practice():
    tools, _ = await _dispatch(_config(), Subject.art_music, calls=2)
    assert [t["tool"] for t in tools] == ["invite_ear_training"]
    tools, system = await _dispatch(_config(), Subject.art_music)
    assert tools == [] and "<ear_training>" not in system
    card = ai_service._process_tool_use("invite_ear_training", {}, "en")
    tools, system = await _dispatch(_config(), Subject.art_music, history=[ChatMessage(role="assistant", content=card)],
                                    session_id=None)
    assert tools == [] and "<ear_training>" not in system
    # Having been offered Music Practice does not use up the ear round.
    music = ai_service._process_tool_use("invite_music_practice", {}, "en")
    tools, system = await _dispatch(_config(), Subject.art_music, history=[ChatMessage(role="assistant", content=music)],
                                    session_id=None)
    assert [t["tool"] for t in tools] == ["invite_ear_training"]


@pytest.mark.asyncio
async def test_a_hallucinated_ear_tool_is_refused():
    tools, _ = await _dispatch(_config(), Subject.art_music, tool="invite_ear_recording")
    assert tools == [] and not tool_registry.is_dispatchable_by_tutor("invite_ear_recording")


@pytest.mark.asyncio
async def test_the_ledger_label_is_plain_in_the_real_label_function():
    assert ai_service._work_label("ear_training", "listening_round") == "Listening round"


def test_the_coverage_route_says_ledger_only_and_feeds_no_estimate():
    import importlib.util
    import sys
    path = Path(__file__).resolve().parents[1] / "scripts" / "evidence_coverage.py"
    spec = importlib.util.spec_from_file_location("evidence_coverage_for_ear", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    route = next(r for r in module.ROUTES if r.key == "ear_training")
    assert route.kind == "ledger" and route.areas == ("ear_training",)
    assert route.feeds == () and route.tracked is None and route.recorders == ()
    assert route.call_sites == ("routers/ear_training.py",)
    # Not an estimate route: it never lists the music estimate.
    assert "music_knowledge" not in route.areas
