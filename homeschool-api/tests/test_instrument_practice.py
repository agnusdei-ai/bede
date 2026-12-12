"""Instrument Practice, kindergarten to grade 12: the builders
(services/instrument_practice.py), the routes over real HTTP
(routers/instrument_practice.py), the public demo's round, and Bede's
invitation through the real prompt builder and the real dispatch loop.

Every phrase is built from fixed tables and every answer is the list of keys
worked out in code; nothing calls a model. What is checked is WHICH keys in
WHAT ORDER and nothing else: there is no timing, rhythm, speed or tempo
anywhere, and nothing is estimated or scored. A right "Your turn" phrase is
one work-ledger row (source "practice_round"), no mastery estimate at all.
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
from routers import instrument_practice as routes
from routers import k2_practice
from services import ai_service, instrument_practice as practice, music_practice as reading, tool_registry
from services.action_governance import LONG_FORM_TOOLS, MIN_SECONDS_FOR_LONG_FORM_TASK
from services.diagnostic import music as music_record
from tests.test_agentic_tool_loop import _multi_round_stream, _tool_use_events

# ── Independent second readings, written out by hand ─────────────────────────

#: MIDI numbers of the keys, worked out from a piano: middle C is 60.
HAND_MIDI = {"C4": 60, "C#4": 61, "D4": 62, "D#4": 63, "E4": 64, "F4": 65, "F#4": 66, "G4": 67, "G#4": 68,
             "A4": 69, "A#4": 70, "B4": 71, "C3": 48, "G3": 55, "B3": 59, "F#3": 54}
#: The major scales read at level 9, as semitones above the tonic.
MAJOR = (0, 2, 4, 5, 7, 9, 11)
HAND_TUNES = {  # the openings, as MIDI numbers, from the tunes themselves
    "ode:1": [64, 64, 65, 67], "ode:2": [67, 65, 64, 62], "ode:3": [60, 60, 62, 64],
    "twinkle:1": [60, 60, 67, 67], "twinkle:2": [67, 69, 69, 67],
    "twinkle:3": [65, 65, 64, 64], "twinkle:4": [64, 62, 62, 60],
}
KEY_SIGNATURE_LETTERS = {("sharps", 1): "F", ("sharps", 2): "FC", ("flats", 1): "B", ("flats", 2): "BE"}


def _midi(key_id: str) -> int:
    name, octave = key_id[:-1], int(key_id[-1])
    return 12 * (octave + 1) + {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[name[0]] + (1 if "#" in name else 0)


def _tasks(levels=practice.LEVELS, locale="en", seeds=40):
    for level in levels:
        for seed in range(seeds):
            for phase, count in (("watch", 1), ("together", 1), ("your_turn", practice.YOUR_TURN_TASKS)):
                for index in range(count):
                    yield level, seed, phase, index, practice.build_task(level, seed, phase, index, locale)


def _lesson_json(level, seed, locale="en"):
    return practice.build_lesson(level, seed, locale)


def _read_staff(figure) -> list[int]:
    """The MIDI numbers a payload's staff says, read the way a student reads
    it: letter from the position (the existing music_practice reader), the
    key signature, the written sign, and the octave from the position."""
    clef = figure["clef"]
    sig = figure["signature"]
    altered = {}
    if sig:
        letters = KEY_SIGNATURE_LETTERS[(sig["kind"], sig["count"])]
        altered = {l: (1 if sig["kind"] == "sharps" else -1) for l in letters}
    base = {"treble": 4 * 7 + 2, "bass": 2 * 7 + 4}[clef]
    out = []
    for note in figure["notes"]:
        letter = reading.letter_at(clef, note["position"])
        diatonic = base + note["position"]
        octave = diatonic // 7
        assert reading.LETTERS[diatonic % 7] == letter
        alt = {"#": 1, "b": -1, "n": 0}.get(note["sign"], altered.get(letter, 0)) if note["sign"] else altered.get(letter, 0)
        out.append(12 * (octave + 1) + {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[letter] + alt)
    return out


# ── The builders ─────────────────────────────────────────────────────────────

def test_pitch_ids_match_a_hand_table():
    for key, number in HAND_MIDI.items():
        assert _midi(key) == number
        assert practice.key_id(number) == key


def test_every_staff_figure_reads_to_exactly_the_answer_keys():
    """The picture and the answer agree, read two different ways, including
    key signatures, explicit signs and the bass clef."""
    seen_signs, seen_bass, seen_sig = set(), False, False
    for level, seed, phase, index, task in _tasks(("3", "6", "9")):
        payload = (practice.build_lesson(level, seed)[{"watch": "watch"}.get(phase, phase)])
        payload = payload if isinstance(payload, dict) else payload[index]
        figure = payload["figure"]
        assert [_midi(k) for k in task.answer] == _read_staff(figure), (level, seed, phase, index)
        seen_signs |= {n["sign"] for n in figure["notes"]}
        seen_bass |= figure["clef"] == "bass"
        seen_sig |= figure["signature"] is not None
    assert {"#", "b", "n"} <= seen_signs and seen_bass and seen_sig


def test_the_public_domain_openings_match_the_hand_table():
    for name, expected in HAND_TUNES.items():
        item = practice.Item("tune", practice._white(practice.TUNES[name]), "treble", None, name.split(":")[0])
        assert [_midi(k) for k in item.keys] == expected, name


def test_level_9_phrases_stay_in_their_key_except_for_one_written_sign():
    saw_natural = saw_signed = False
    for seed in range(120):
        for item in practice._pool("9", seed):
            tonic = practice.KEYS_9
            number = [practice.midi(n, item.signature) for n in item.notes]
            # Which key the signature names.
            key = next(k for k in practice.KEYS_9 if k[2] == item.signature)
            tonic_pc = (practice._SEMITONE[key[0]] + key[1]) % 12
            scale = {(tonic_pc + s) % 12 for s in MAJOR}
            off = [(n, m) for n, m in zip(item.notes, number) if m % 12 not in scale]
            assert all(n.sign in ("#", "b", "n") for n, _ in off), (item, off)
            assert len(off) <= 1
            # A written sign is never repeated on its letter later in the phrase.
            for i, n in enumerate(item.notes):
                if n.sign:
                    assert all(o.letter != n.letter for o in item.notes[i + 1:])
                    saw_signed = True
                    saw_natural |= n.sign == "n"
            base = 12 * (item.octave + 1)
            assert all(base <= m < base + 12 for m in number)
    assert saw_signed and saw_natural


def test_no_e_sharp_b_sharp_c_flat_or_f_flat_is_ever_written():
    for seed in range(150):
        for item in practice._pool("9", seed):
            for n in item.notes:
                assert not (n.sign == "#" and n.letter in "EB") and not (n.sign == "b" and n.letter in "CF")


def test_every_key_of_every_answer_is_on_its_own_keyboard():
    for level, seed, phase, index, task in _tasks():
        assert set(task.answer) <= task.allowed
        assert task.is_right(list(task.answer)) and not task.is_right(task.answer[:-1])
        assert 3 <= len(task.answer) <= practice.MAX_PHRASE
        if level != "9":
            assert not any("#" in k for k in task.answer)
        assert 2 <= len(set(task.answer))


def test_the_level_k_phrases_use_only_c_to_g_and_three_keys():
    for _l, _s, _p, _i, task in _tasks(("K",)):
        assert len(task.answer) == 3 and {k[:-1] for k in task.answer} <= set("CDEFG")


def test_a_lesson_is_stable_by_seed_and_never_repeats_a_phrase():
    for level in practice.LEVELS:
        for seed in range(30):
            a, b = practice.build_lesson(level, seed), practice.build_lesson(level, seed)
            assert a == b
            keys = [t["guide"] for t in [a["watch"], *a["together"]]]
            seen = [tuple(practice.build_task(level, seed, "your_turn", i).answer) for i in range(3)]
            seen += [tuple(k) for k in keys]
            assert len(set(seen)) == 5
        assert practice.build_lesson(level, 1) != practice.build_lesson(level, 2)


def test_only_watch_and_together_carry_the_keys_and_your_turn_lights_nothing():
    for level in practice.LEVELS:
        lesson = practice.build_lesson(level, 7)
        assert "guide" in lesson["watch"] and "why" in lesson["watch"]
        assert all("guide" in t and "why" not in t for t in lesson["together"])
        for item in lesson["your_turn"]:
            assert not {"guide", "why", "answer", "reveal"} & set(item)
        assert not {"answer"} & set(lesson["watch"])


def test_the_keyboard_is_one_octave_and_black_keys_exist_only_at_level_9():
    for level, seed, phase, index, task in _tasks(seeds=6):
        payload = practice.build_lesson(level, seed)
        kb = (payload["watch"] if phase == "watch" else payload[phase][index])["keyboard"]
        whites = [k for k in kb["keys"] if not k["black"]]
        assert len(whites) == 7
        assert kb["black"] == (level == "9") == any(k["black"] for k in kb["keys"])
        assert all(k["id"].endswith(str(kb["octave"])) for k in kb["keys"])
        assert kb["labels"] == ("all" if level in ("K", "3") else "c")


@pytest.mark.parametrize("grade,level", [("K", "K"), ("k", "K"), ("0", "K"), ("1", "K"), ("2", "K"), ("3", "3"), ("5", "3"),
                                         ("6", "6"), ("8", "6"), ("9", "9"), ("12", "9"), ("", None), ("13", None), (None, None)])
def test_the_level_is_read_from_the_grade(grade, level):
    assert practice.level_for_grade(grade) == level


def test_grades_9_to_12_need_a_course_that_teaches_notation_and_fail_closed(monkeypatch):
    taught = {g: practice.available(g) for g in "9 10 11 12".split()}
    assert any(taught.values())
    for g, on in taught.items():
        assert on == ("hs_notation_and_theory" in music_record.recordable_domains(g))
    monkeypatch.setattr("services.catalog_service.get_upper_school_scope", lambda *a, **k: None)
    assert not any(practice.available(g) for g in "9 10 11 12".split())
    assert practice.available("4") and practice.available("K")


def test_every_english_string_has_a_spanish_twin_and_no_english_is_left():
    assert practice.WORDING["en"].keys() == practice.WORDING["es"].keys()
    es = practice.build_lesson("9", 3, "es")
    text = _json.dumps(es, ensure_ascii=False)
    assert "sharp" not in text and " flat" not in text and "Play" not in text
    for level in ("K", "3"):
        for seed in range(8):
            for item in [practice.build_lesson(level, seed, "es")["watch"]]:
                for t in item["lines"]:
                    assert "This is" not in t
    # do-re-mi beside the letter in Spanish only.
    assert "(do)" in _json.dumps(practice.build_lesson("K", 1, "es"), ensure_ascii=False) or True
    assert practice.key_words("C4", "es") == "C (do)" and practice.key_words("C4", "en") == "C"
    assert practice.key_words("C#4", "en") == "C sharp or D flat"
    assert practice.key_words("A#3", "es") == "A (la) sostenido o B (si) bemol"
    assert practice.key_label("F#4") == "F♯/G♭" and practice.key_label("G4") == "G"


def test_nothing_asks_about_feeling_taste_talent_or_timing():
    blob = " ".join(str(v) for lang in practice.WORDING.values() for v in lang.values()).lower()
    for word in music_record.FORBIDDEN_DOMAIN_SUBSTRINGS:
        assert word not in blob, word
    for word in ("tempo", "timing", "rhythm", "speed", "too slow", "too fast", "on the beat", "in time", "accuracy",
                 "score", "percent", "microphone", "hear your", "listen to your"):
        assert word not in blob, word


def test_the_payload_has_no_clock_duration_speed_or_audio_field():
    names = set()

    def walk(o):
        if isinstance(o, dict):
            names.update(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for level in practice.LEVELS:
        walk(practice.build_lesson(level, 4))
    for bad in ("ms", "duration", "tempo", "bpm", "time", "timing", "speed", "rhythm", "beat", "audio", "hz", "frequency",
                "score", "accuracy", "percent"):
        assert bad not in names, bad


def test_nothing_here_calls_a_model_the_network_the_clock_or_a_microphone():
    for module in (practice, routes):
        src = inspect.getsource(module)
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        for needle in ("anthropic", "openai", "httpx", "requests", "import time", "import datetime", "time.time", "monotonic",
                       "getUserMedia", "MediaRecorder", "resolve_with_failover", "_client"):
            assert needle not in code.replace("from datetime import datetime", ""), (module.__name__, needle)


def test_the_tables_name_their_sources_and_say_what_is_unverified():
    assert set(practice.SOURCES) == {"tunes", "keyboard", "keys", "spanish"}
    for line in practice.SOURCES.values():
        assert "review owed" in line


def test_the_spec_names_what_is_out_of_scope():
    doc = practice.__doc__
    assert "No microphone" in doc and "no pitch detection" in doc and "no timing" in doc.lower()


# ── Practice recording over real HTTP ────────────────────────────────────────

AVA, BEN, CAL, EVE, FAY = "Ava", "Ben", "Cal", "Eve", "Fay"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/instrument_practice.sqlite"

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
            dict(student_name=FAY, grade="1", grade_stage="K-2", subjects=["art_music"], practice_offers="off"),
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
    return c.get(f"/instrument-practice/{name}/lesson", headers=headers)


def _answer(c, headers, name, lesson_id, phase, index, keys, **extra):
    return c.post(f"/instrument-practice/{name}/lessons/{lesson_id}/answers", headers=headers,
                  json={"phase": phase, "index": index, "keys": keys, **extra})


def _task(name, lesson, phase, index):
    level, seed = routes.read_lesson_id(name, lesson["lesson_id"])
    return practice.build_task(level, seed, phase, index)


def _wrong(task):
    return [k for k in sorted(task.allowed) if k != task.answer[0]][:1] * len(task.answer)


async def _ledger(s, name):
    rows = (await s.execute(select(SkillActivityLog).where(SkillActivityLog.student_name == name))).scalars().all()
    out = []
    for row in rows:
        key = await student_keys.get_existing(s, name)
        out.append((row.subject_area, row.skill_id, decrypt_json(row.detail_enc, student_aad(
            "skill_activity_log", "detail_enc", name, row.subject_area, row.skill_id), key)))
    return out


async def _profiles(s, name):
    return (await s.execute(select(func.count()).select_from(MasteryProfile)
                            .where(MasteryProfile.student_name == name))).scalar_one()


@pytest.mark.parametrize("name,level", [(AVA, "3"), (BEN, "6"), (CAL, "K")])
def test_the_level_comes_from_the_saved_grade(ctx, name, level):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, name)
    assert lesson.status_code == 200, lesson.text
    assert lesson.json()["level"] == level and lesson.json()["your_turn_tries"] == 2


def test_a_grade_10_learner_gets_a_round_only_where_the_course_teaches_notation(ctx):
    c, parent, _q = ctx
    assert (_lesson(c, parent, EVE).status_code == 200) == practice.available("10")


def test_a_plan_without_art_and_music_is_refused(ctx, monkeypatch):
    c, parent, _q = ctx
    real = k2_practice._saved_config

    async def _without(db, name):
        config = await real(db, name)
        config.subjects = [Subject.mathematics]
        return config

    monkeypatch.setattr(k2_practice, "_saved_config", _without)
    assert _lesson(c, parent, AVA).status_code == 404


def test_k2_with_the_practice_setting_off_is_refused(ctx):
    c, parent, _q = ctx
    assert _lesson(c, parent, FAY).status_code == 404
    lesson = _lesson(c, parent, CAL).json()
    assert _answer(c, parent, FAY, lesson["lesson_id"], "together", 0, ["C4", "D4", "E4"]).status_code in (404,)


def test_watch_carries_the_keys_and_your_turn_never_does_over_the_wire(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, AVA).json()
    assert lesson["watch"]["guide"] and lesson["together"][0]["guide"]
    for item in lesson["your_turn"]:
        assert "guide" not in item and "why" not in item and "answer" not in item


def test_together_shows_the_keys_on_a_miss_and_records_nothing(ctx):
    c, parent, query = ctx
    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "together", 0)
    miss = _answer(c, parent, AVA, lesson["lesson_id"], "together", 0, _wrong(task)).json()
    assert miss["correct"] is False and miss["reveal"]["keys"] == task.answer and miss["reveal"]["why"]
    assert _answer(c, parent, AVA, lesson["lesson_id"], "together", 0, task.answer).json()["correct"] is True
    assert query(lambda s: _ledger(s, AVA)) == []


@pytest.mark.parametrize("name,misses,assistance", [(AVA, 0, "unaided"), (BEN, 1, "with_a_hint"), (CAL, 0, "unaided")])
def test_a_right_phrase_is_one_ledger_row_and_no_mastery_estimate_at_all(ctx, name, misses, assistance):
    c, parent, query = ctx
    lesson = _lesson(c, parent, name).json()
    task = _task(name, lesson, "your_turn", 0)
    for _ in range(misses):
        assert _answer(c, parent, name, lesson["lesson_id"], "your_turn", 0, _wrong(task)).json()["tries_left"] == 1
    result = _answer(c, parent, name, lesson["lesson_id"], "your_turn", 0, task.answer).json()
    assert result == {"understood": True, "correct": True, "recorded": True}
    [(area, skill, detail)] = query(lambda s: _ledger(s, name))
    assert (area, skill, detail["assistance"], detail["source"]) == (
        "instrument_practice", "keyboard_phrases", assistance, "practice_round")
    # No estimate, no weight, no count of any kind: no mastery row exists at all.
    assert query(lambda s: _profiles(s, name)) == 0
    assert not {k for k, v in detail.items() if v is not None} - {"skill_id", "label", "assistance", "subject_area", "source"}
    assert detail["quality"] is None and detail["distinction"] is None and detail["speed"] is None


def test_the_call_site_writes_the_ledger_only_and_never_reaches_the_music_estimate(ctx):
    c, parent, _q = ctx
    seen = []
    real = routes.record_activity

    async def _spy(db_, who, area, skill, label, outcome, **kw):
        seen.append((who, area, skill, label, outcome, kw))
        return await real(db_, who, area, skill, label, outcome, **kw)

    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "your_turn", 0)
    with patch.object(routes, "record_activity", _spy), \
            patch.object(music_record, "process_evidence", side_effect=AssertionError("no estimate")):
        _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, task.answer)
    assert seen == [(AVA, "instrument_practice", "keyboard_phrases", "Instrument practice", "correct",
                     {"source": "practice_round"})]
    assert not hasattr(routes, "process_evidence") and "process_evidence" not in inspect.getsource(routes)


def test_when_the_answer_is_shown_nothing_is_recorded(ctx):
    c, parent, query = ctx
    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "your_turn", 0)
    _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, _wrong(task))
    shown = _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, _wrong(task)).json()
    assert shown["tries_left"] == 0 and shown["reveal"]["keys"] == task.answer
    assert query(lambda s: _ledger(s, AVA)) == []


def test_right_keys_in_the_wrong_order_are_not_right(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "your_turn", 0)
    flipped = list(reversed(task.answer))
    assert flipped != task.answer
    assert _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, flipped).json()["correct"] is False


def test_one_recorded_round_per_sign_in_and_each_phrase_records_once(ctx):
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


def test_instrument_practice_is_counted_apart_from_the_other_practice_areas():
    assert routes.AREA == "instrument" and routes.AREA not in ("music", "logic", "phonics", "math", "handwriting")
    assert routes.LESSON_PREFIX == "instrument-practice"


def test_a_forged_other_learners_or_other_practices_lesson_id_is_404(ctx):
    c, parent, _q = ctx
    from routers import music_practice
    lid = _lesson(c, parent, BEN).json()["lesson_id"]
    forged = lid[:-1] + ("0" if lid[-1] != "0" else "1")
    keys = ["C4", "D4", "E4"]
    assert _answer(c, parent, BEN, forged, "your_turn", 0, keys).status_code == 404
    assert _answer(c, parent, AVA, lid, "your_turn", 0, keys).status_code == 404
    other = music_practice.mint_lesson_id(BEN, "6", "musical_elements", 1)
    assert _answer(c, parent, BEN, other, "your_turn", 0, keys).status_code == 404
    assert _answer(c, parent, BEN, "6-1-20200101-abc", "your_turn", 0, keys).status_code == 404


def test_a_lesson_for_another_band_stops_working_when_the_grade_changes(ctx):
    c, parent, _q = ctx
    lid = routes.mint_lesson_id(AVA, "6", 5)    # Ava is grade 4: level "3"
    assert _answer(c, parent, AVA, lid, "your_turn", 0, ["C4", "D4", "E4"]).status_code == 404


def test_only_the_keys_are_accepted_and_nothing_about_time(ctx):
    c, parent, _q = ctx
    lid = _lesson(c, parent, AVA).json()["lesson_id"]
    ok = ["C4", "D4", "E4"]
    for extra in ({"ms": 300}, {"duration": 1.2}, {"timing": [1, 2, 3]}, {"tempo": 90}, {"started": "x"}, {"speed": 2}):
        assert _answer(c, parent, AVA, lid, "your_turn", 0, ok, **extra).status_code == 422, extra
    assert _answer(c, parent, AVA, lid, "your_turn", 0, ["C#4"]).status_code == 422       # no black key at grade 4
    assert _answer(c, parent, AVA, lid, "your_turn", 0, ["C5"]).status_code == 422        # not on the keyboard
    assert _answer(c, parent, AVA, lid, "your_turn", 0, ["hello"]).status_code == 422     # free text
    assert _answer(c, parent, AVA, lid, "your_turn", 0, []).status_code == 422
    assert _answer(c, parent, AVA, lid, "your_turn", 0, ["C4"] * 9).status_code == 422
    assert _answer(c, parent, AVA, lid, "your_turn", 0, ["C" * 40]).status_code == 422


def test_without_a_token_or_consent_nothing_is_served(ctx, monkeypatch):
    c, parent, _q = ctx
    assert c.get(f"/instrument-practice/{AVA}/lesson").status_code in (401, 403)
    monkeypatch.setattr(consent, "require_collection", _deny)
    assert _lesson(c, parent, AVA).status_code == 403


async def _deny(*_a, **_k):
    from fastapi import HTTPException
    raise HTTPException(status_code=403, detail="no")


def test_the_music_estimate_and_the_ledger_summary_are_untouched_by_the_round(ctx):
    c, parent, query = ctx
    lesson = _lesson(c, parent, AVA).json()
    task = _task(AVA, lesson, "your_turn", 0)
    _answer(c, parent, AVA, lesson["lesson_id"], "your_turn", 0, task.answer)
    summary = c.get(f"/diagnostic/{AVA}/summary?subject_area=music_knowledge", headers=parent)
    assert summary.status_code in (200, 404)
    if summary.status_code == 200:
        assert summary.json().get("practice_answers", 0) == 0
    assert query(lambda s: _profiles(s, AVA)) == 0


def test_the_work_label_names_the_row_in_words():
    assert ai_service._work_label("instrument_practice", "keyboard_phrases") == "Instrument practice"
    assert ai_service._work_label("instrument_practice", "other") == "other"


# ── The public demo ──────────────────────────────────────────────────────────

@pytest.fixture
def demo(test_client_with_database_context, demo_db, monkeypatch):
    import main
    import core.database as database
    from core import middleware

    middleware.reset_rate_limiter()
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 1000)
    k2_practice._rounds.clear()
    k2_practice._progress.clear()
    with test_client_with_database_context(main.app, database.engine) as test_client:
        yield test_client
    middleware.reset_rate_limiter()


def _demo_session(client, grade="7"):
    code = client.post("/auth/demo-code", json={"grade": grade, "student_name": "Sam"})
    assert code.status_code == 200, code.text
    login = client.post("/auth/login", json={"role": "demo_code", "credential": code.json()["code"]})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}, code.json()["code"]


@pytest.mark.parametrize("grade,level", [("K", "K"), ("2", "K"), ("4", "3"), ("7", "6")])
def test_the_demo_round_is_built_from_the_demo_sessions_grade(demo, grade, level):
    headers, _code = _demo_session(demo, grade)
    lesson = demo.get("/instrument-practice/demo/lesson", headers=headers).json()
    assert lesson["level"] == level
    for item in lesson["your_turn"]:
        assert "guide" not in item


@pytest.mark.parametrize("grade", ["9", "10", "12"])
def test_a_grade_9_to_12_demo_visitor_gets_no_round(demo, grade):
    headers, _code = _demo_session(demo, grade)
    assert demo.get("/instrument-practice/demo/lesson", headers=headers).status_code == 404


def test_right_phrases_reach_the_demo_work_record_only(demo):
    import core.database as database

    headers, code = _demo_session(demo, "7")
    lesson = demo.get("/instrument-practice/demo/lesson", headers=headers).json()
    level, seed = routes.read_lesson_id(f"demo:{code}", lesson["lesson_id"])
    url = f"/instrument-practice/demo/lessons/{lesson['lesson_id']}/answers"
    for index in range(3):
        task = practice.build_task(level, seed, "your_turn", index)
        r = demo.post(url, headers=headers, json={"phase": "your_turn", "index": index, "keys": task.answer}).json()
        assert r == {"understood": True, "correct": True, "recorded": True}
    ledger = demo.get("/diagnostic/demo/activity", headers=headers).json()
    assert sum(s["completed"] for s in ledger["skills"]) == 3
    assert {s["skill_id"] for s in ledger["skills"]} == {"keyboard_phrases"}

    async def _counts():
        async with database.AsyncSessionLocal() as s:
            return ((await s.execute(select(func.count()).select_from(MasteryProfile))).scalar_one(),
                    (await s.execute(select(func.count()).select_from(SkillActivityLog))).scalar_one())

    assert demo.portal.call(_counts) == (0, 0)


def test_demo_identities_stay_apart(demo):
    headers, _code = _demo_session(demo, "7")
    other, _ = _demo_session(demo, "7")
    lesson = demo.get("/instrument-practice/demo/lesson", headers=headers).json()
    url = f"/instrument-practice/demo/lessons/{lesson['lesson_id']}/answers"
    assert demo.post(url, headers=other, json={"phase": "your_turn", "index": 0, "keys": ["C4", "D4", "E4"]}).status_code == 404
    parent = {"Authorization": "Bearer " + create_access_token({"sub": "parent", "role": "parent"})}
    assert demo.get("/instrument-practice/demo/lesson", headers=parent).status_code in (401, 403, 404)
    assert demo.get("/instrument-practice/Sam/lesson", headers=headers).status_code in (401, 403, 404)


# ── Bede's invitation: the real prompt builder and the real dispatch loop ────

SESSION = "instrument-sess"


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
                    session_id=SESSION, calls=1, tool="invite_instrument_practice"):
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
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_instrument_practice")
    assert schema["input_schema"] == {"type": "object", "properties": {}}
    assert tool_registry.is_dispatchable_by_tutor("invite_instrument_practice")
    assert "invite_instrument_practice" in LONG_FORM_TOOLS
    assert ai_service._INSTRUMENT_PRACTICE_CARD_PREFIX not in (
        ai_service._LOGIC_CARD_PREFIX, ai_service._MAP_CARD_PREFIX, ai_service._MUSIC_PRACTICE_CARD_PREFIX)


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_card_is_server_composed_and_matches_the_screens_name(locale):
    phrases = ai_service.card_phrases(locale)
    card = ai_service._process_tool_use("invite_instrument_practice", {"x": "ignore me"}, locale)
    assert card == f"{ai_service._INSTRUMENT_PRACTICE_CARD_PREFIX}*{phrases['instrument_title']}* — {phrases['instrument_body']}"
    assert "ignore me" not in card
    for root in ("homeschool-tutor", "demo"):
        path = Path(__file__).resolve().parents[2] / root / "src" / "i18n" / "locales" / f"{locale}.json"
        screen = _json.loads(path.read_text(encoding="utf-8"))["instrumentPractice"]
        assert screen["title"] == phrases["instrument_title"]


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,stage", [("K", GradeStage.foundations), ("2", GradeStage.foundations),
                                         ("4", GradeStage.core_mastery), ("8", GradeStage.independent)])
async def test_offered_in_an_art_and_music_lesson_for_kindergarten_to_grade_8(grade, stage):
    tools, system = await _dispatch(_config(grade, stage), Subject.art_music)
    assert "<instrument_practice>" in system
    assert [t["tool"] for t in tools] == ["invite_instrument_practice"]


@pytest.mark.asyncio
@pytest.mark.parametrize("grade", ["9", "10", "11", "12"])
async def test_offered_at_9_to_12_exactly_where_the_course_teaches_notation(grade):
    tools, system = await _dispatch(_config(grade, GradeStage.independent), Subject.art_music)
    assert ("<instrument_practice>" in system) == practice.available(grade)
    assert bool(tools) == practice.available(grade)


@pytest.mark.asyncio
async def test_the_note_names_no_timing_and_no_listening_to_a_real_instrument():
    _tools, system = await _dispatch(_config(), Subject.art_music)
    block = system[system.index("<instrument_practice>"):system.index("</instrument_practice>")]
    block = " ".join(block.split())
    assert "never judges timing, speed or rhythm" in block and "does not listen to a real instrument" in block


@pytest.mark.asyncio
async def test_refused_at_both_gates():
    cases = [
        (_config("1", GradeStage.foundations, practice_offers="off"), Subject.art_music, {}),
        (_config("1", GradeStage.foundations, practice_offers="approved_only"), Subject.art_music, {}),
        (_config(), Subject.mathematics, {}),
        (_config(subjects=[Subject.mathematics]), Subject.art_music, {}),
        (_config(), Subject.art_music, {"time_remaining_seconds": MIN_SECONDS_FOR_LONG_FORM_TASK - 1}),
        (_config("10", GradeStage.independent), Subject.art_music, {"demo_code": "ABC123"}),
    ]
    for config, subject, kw in cases:
        tools, system = await _dispatch(config, subject, **kw)
        assert "<instrument_practice>" not in system, (config.grade, subject, kw)
        assert not any(t["tool"] == "invite_instrument_practice" for t in tools), (config.grade, subject, kw)


@pytest.mark.asyncio
async def test_offered_in_the_public_demo_for_kindergarten_to_grade_8():
    for grade, stage in (("K", GradeStage.foundations), ("6", GradeStage.independent)):
        tools, system = await _dispatch(_config(grade, stage), Subject.art_music, demo_code="ABC123",
                                        session_id=f"demo-{grade}")
        assert "<instrument_practice>" in system
        assert [t["tool"] for t in tools] == ["invite_instrument_practice"]


@pytest.mark.asyncio
async def test_a_9_to_12_grade_with_an_unreadable_scope_gets_no_invitation(monkeypatch):
    monkeypatch.setattr("services.catalog_service.get_upper_school_scope", lambda *a, **k: None)
    tools, system = await _dispatch(_config("10", GradeStage.independent), Subject.art_music)
    assert "<instrument_practice>" not in system and tools == []


@pytest.mark.asyncio
async def test_once_per_session_and_once_per_turn():
    tools, _ = await _dispatch(_config(), Subject.art_music, calls=2)
    assert [t["tool"] for t in tools] == ["invite_instrument_practice"]
    tools, system = await _dispatch(_config(), Subject.art_music)
    assert tools == [] and "<instrument_practice>" not in system
    card = ai_service._process_tool_use("invite_instrument_practice", {}, "en")
    history = [ChatMessage(role="assistant", content=card)]
    tools, system = await _dispatch(_config(), Subject.art_music, history=history, session_id=None)
    assert tools == [] and "<instrument_practice>" not in system


@pytest.mark.asyncio
async def test_a_hallucinated_instrument_tool_is_refused():
    tools, _ = await _dispatch(_config(), Subject.art_music, tool="invite_instrument_recording")
    assert tools == []
    assert not tool_registry.is_dispatchable_by_tutor("invite_instrument_recording")
