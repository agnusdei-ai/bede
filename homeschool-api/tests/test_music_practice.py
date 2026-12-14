"""Music Practice round, grades 3-12: the builders (services/music_practice.py),
the routes over real HTTP (routers/music_practice.py), and Bede's invitation
through the real prompt builder and the real dispatch loop.

Every answer is worked out in code and nothing calls a model. A "Your turn"
answer records at the practice weights (0.5 first try, 0.25 after a hint,
nothing when the answer is shown), one recorded round per sign-in, ledger
source "practice_round", always against an existing music domain id. K-2 is
refused at every step. The round plays no sound and asks nothing about how a
student feels about music.
"""
import asyncio
import inspect
import json as _json
import re
import tempfile
from fractions import Fraction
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
from routers import music_practice as routes
from services import ai_service, music_practice as practice, tool_registry
from services.action_governance import LONG_FORM_TOOLS, MIN_SECONDS_FOR_LONG_FORM_TASK
from services.diagnostic import music as music_record
from tests.test_agentic_tool_loop import _multi_round_stream, _tool_use_events


# ── Independent second readings of every table (written out by hand) ──────

HAND_BEATS = {"whole": 4, "dotted_half": 3, "half": 2, "dotted_quarter": 1.5, "quarter": 1, "eighth": 0.5,
              "sixteenth": 0.25}
HAND_TREBLE = {-4: "A", -3: "B", -2: "C", -1: "D", 0: "E", 1: "F", 2: "G", 3: "A", 4: "B", 5: "C", 6: "D",
               7: "E", 8: "F", 9: "G", 10: "A", 11: "B", 12: "C"}
HAND_BASS = {-4: "C", -3: "D", -2: "E", -1: "F", 0: "G", 1: "A", 2: "B", 3: "C", 4: "D", 5: "E", 6: "F",
             7: "G", 8: "A", 9: "B", 10: "C", 11: "D", 12: "E"}
HAND_KEYS = {  # (sharps or flats) -> major key, the standard table
    ("sharp", 0): "C", ("sharp", 1): "G", ("sharp", 2): "D", ("sharp", 3): "A", ("sharp", 4): "E",
    ("sharp", 5): "B", ("sharp", 6): "F♯", ("sharp", 7): "C♯",
    ("flat", 1): "F", ("flat", 2): "B♭", ("flat", 3): "E♭", ("flat", 4): "A♭", ("flat", 5): "D♭",
    ("flat", 6): "G♭", ("flat", 7): "C♭",
}
HAND_INTERVALS = {("C", "E"): "third", ("C", "G"): "fifth", ("D", "C"): "seventh", ("G", "C"): "fourth",
                  ("A", "B"): "second", ("E", "C"): "sixth", ("B", "G"): "sixth", ("F", "A"): "third"}


def _tasks(levels=practice.LEVELS, locale="en", seeds=30):
    for level in levels:
        for focus in practice.domains_for(level):
            for seed in range(seeds):
                for phase, count in (("watch", 1), ("together", 1), ("your_turn", practice.YOUR_TURN_TASKS)):
                    for index in range(count):
                        yield level, focus, seed, phase, index, practice.build_task(
                            level, focus, seed, phase, index, locale)


# ── The builders ─────────────────────────────────────────────────────────

def test_note_values_match_a_hand_table():
    assert {k: float(v) for k, v in practice.NOTE_VALUES.items()} == HAND_BEATS


def test_staff_names_match_hand_tables_including_ledger_lines():
    for position, letter in HAND_TREBLE.items():
        assert practice.letter_at("treble", position) == letter
    for position, letter in HAND_BASS.items():
        assert practice.letter_at("bass", position) == letter
    # Middle C: one ledger line below the treble staff and above the bass staff.
    assert practice.letter_at("treble", -2) == "C" and practice.letter_at("bass", 10) == "C"


def test_every_staff_question_answer_is_the_hand_table():
    seen = set()
    for item in practice.items_for("6") + practice.items_for("9"):
        if item.kind == "staff_note":
            clef, position = item.key.split(":")
            table = HAND_TREBLE if clef == "treble" else HAND_BASS
            assert practice.answer_for(item) == table[int(position)]
            seen.add((clef, int(position)))
    assert {(c, p) for c in ("treble", "bass") for p in range(-4, 13)} <= seen


def test_key_signatures_match_the_standard_table_both_ways():
    for (kind, count), key in HAND_KEYS.items():
        letter, accidental = key[0], key[1:]
        if count > 0 or key == "C":
            assert practice.major_key_for(count, kind) == (letter, accidental), (kind, count)
            assert practice.signature_for(letter, accidental) == (count, kind if count else "none")
    for item in practice.items_for("9"):
        if item.kind == "sig_count":
            count, kind = practice.signature_for(item.key[0], item.key[1:])
            expected = "none" if count == 0 else f"{kind}{count}"
            assert practice.answer_for(item) == expected


def test_intervals_match_a_hand_table_and_are_counted_in_letters():
    for (a, b), size in HAND_INTERVALS.items():
        assert practice.interval_name(a, b) == size
    for item in practice.items_for("9"):
        if item.kind == "interval":
            a, b = item.key.split(">")
            assert practice.answer_for(item) == practice.interval_name(a, b) != "unison"


def test_every_bar_answer_is_a_plain_fraction_sum():
    lengths = {"2/4": Fraction(2), "3/4": Fraction(3), "4/4": Fraction(4), "6/8": Fraction(3)}
    hand = {"w": 4, "dh": 3, "h": 2, "dq": 1.5, "q": 1, "e": 0.5, "s": 0.25}
    seen = {"short": 0, "full": 0, "long": 0}
    for level in ("3", "6", "9"):
        for item in practice.items_for(level):
            if item.kind == "bar_check":
                ts, body = item.key.split("|")
                total = sum(Fraction(str(hand[t.lstrip("r")] if t not in ("rq",) else 1)) for t in body.split())
                want = "full" if total == lengths[ts] else ("short" if total < lengths[ts] else "long")
                assert practice.answer_for(item) == want, item.key
                seen[want] += 1
            if item.kind == "bar_complete":
                ts, body = item.key.split("|")
                missing = lengths[ts] - sum(Fraction(str(hand[t])) for t in body.split())
                answer = practice.answer_for(item)
                assert Fraction(str(HAND_BEATS[answer])) == missing, item.key
                # Exactly one of the offered notes fills the bar.
                task_choices = practice._choice_ids(item, 1)
                assert [c for c in task_choices if Fraction(str(HAND_BEATS[c])) == missing] == [answer]
    assert all(seen.values())    # short, full and long bars all occur


def test_time_signature_questions_follow_the_numbers():
    for item in practice.items_for("6"):
        if item.kind == "time_top":
            assert practice.answer_for(item) == item.key.split("/")[0]
        if item.kind == "time_bottom":
            assert practice.answer_for(item) == {"2": "half", "4": "quarter", "8": "eighth"}[item.key.split("/")[1]]


def test_term_questions_use_choices_from_the_same_group_with_one_meaning_each():
    meanings = practice.WORDING["en"]["term_meanings"]
    assert len(set(meanings.values())) == len(meanings)
    for level, focus, seed, phase, index, task in _tasks(("6",), seeds=10):
        if task.item.kind in ("term", "term_word"):
            groups = {practice.TERM_GROUP[c] for c in task.choices}
            assert groups == {practice.TERM_GROUP[task.item.key]}


def test_form_and_sonata_answers():
    assert {k: "".join(v) for k, v in practice.FORM_DIAGRAMS.items()} == {
        "binary": "AB", "ternary": "ABA", "rondo": "ABACA", "variations": "AA′A″A‴"}
    order = {"first": "exposition", "after_exposition": "development", "after_development": "recapitulation",
             "last": "recapitulation"}
    for item in practice.items_for("9"):
        if item.kind == "sonata_order":
            assert practice.answer_for(item) == order[item.key]


def test_every_question_has_exactly_one_right_choice_among_its_own():
    for where in _tasks():
        task = where[-1]
        assert len(set(task.choices)) == len(task.choices) >= 2, where[:5]
        assert [c for c in task.choices if task.is_right(c)] == [task.answer], where[:5]


def test_choice_words_are_distinct_within_a_question_in_both_languages():
    for locale in ("en", "es"):
        for level in practice.LEVELS:
            for focus in practice.domains_for(level):
                for seed in range(15):
                    lesson = practice.build_lesson(level, focus, seed, locale)
                    for item in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]:
                        words = [c["words"] for c in item["choices"]]
                        assert len(set(words)) == len(words), (locale, item["question"], words)


def test_every_question_belongs_to_one_existing_domain_of_its_band():
    assert set(practice.LEVEL_DOMAINS["3"]) | set(practice.LEVEL_DOMAINS["6"]) <= set(music_record.DOMAINS)
    assert set(practice.LEVEL_DOMAINS["9"]) <= set(music_record.UPPER_DOMAINS)
    for level in practice.LEVELS:
        for item in practice.items_for(level):
            assert item.domain in music_record.ALL_DOMAINS
            assert item.domain in practice.LEVEL_DOMAINS[level]
            assert (item.domain in music_record.UPPER_DOMAINS) == (level == "9")
        assert {i.domain for i in practice.items_for(level)} == set(practice.LEVEL_DOMAINS[level])
    # No domain id was invented, and the list of ids is music.py's own.
    assert music_record.ALL_DOMAINS == music_record.DOMAINS + music_record.UPPER_DOMAINS


def test_a_lesson_is_stable_by_seed_and_never_repeats_a_question():
    assert practice.build_lesson("6", "musical_elements", 5) == practice.build_lesson("6", "musical_elements", 5)
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            for seed in range(40):
                items = practice._lesson_items(level, focus, seed)
                flat = items["watch"] + items["together"] + items["your_turn"]
                assert len({i.source_id for i in flat}) == len(flat) == 5
                assert {i.domain for i in flat} == {focus}


def test_only_watch_carries_its_answer_and_reason():
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            lesson = practice.build_lesson(level, focus, 3)
            assert "answer" in lesson["watch"] and "why" in lesson["watch"]
            for item in lesson["together"] + lesson["your_turn"]:
                assert "answer" not in item and "why" not in item


def test_a_figure_never_states_the_answer_in_words():
    """The drawing is geometry (a position, a marked key, note shapes); no
    figure carries a letter name, a beat count or a verdict."""
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            for seed in range(20):
                lesson = practice.build_lesson(level, focus, seed)
                for item in lesson["together"] + lesson["your_turn"]:
                    figure = item["figure"]
                    if figure is None:
                        continue
                    assert figure["type"] in ("rhythm", "staff", "keyboard", "sections")
                    if figure["type"] == "staff":
                        assert set(figure) == {"type", "clef", "position"}
                    if figure["type"] == "keyboard":
                        assert set(figure) == {"type", "marked"}


@pytest.mark.parametrize("grade,level", [
    ("K", None), ("1", None), ("2", None), ("", None), ("Pre-K", None), ("0", None),
    ("3", "3"), ("5", "3"), ("6", "6"), ("8", "6"), ("9", "9"), ("12", "9"),
])
def test_the_level_comes_from_the_grade_and_k2_has_none(grade, level):
    assert practice.level_for_grade(grade) == level


def test_nine_to_twelve_is_read_from_the_grade_not_the_stage():
    source = Path(practice.__file__).read_text()
    assert "is_upper_school_grade" in source
    assert "grade_to_stage" not in source and ".grade_stage" not in source
    # Grade 9-12 questions use hs_ ids and a 3-8 grade never gets one.
    assert practice.available_domains("5") == ("musical_elements",)
    assert practice.available_domains("K") == ()


def test_grades_9_to_12_ask_only_the_domains_the_course_teaches_and_fail_closed(monkeypatch):
    for grade in ("9", "10", "11"):
        assert set(practice.available_domains(grade)) <= set(music_record.recordable_domains(grade))
        assert practice.available_domains(grade)
    # Grade 12's fine arts course cites neither notation nor form: no round.
    assert practice.available_domains("12") == ()
    # An unreadable scope, or the evidence switch off, gives no 9-12 round.
    monkeypatch.setattr("services.catalog_service.get_upper_school_scope", lambda *a, **k: None)
    assert practice.available_domains("10") == ()
    monkeypatch.undo()
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert practice.available_domains("10") == ()
    assert practice.available_domains("5") == ("musical_elements",)


def test_the_focus_walks_taught_order_from_the_saved_record():
    assert practice.focus_domain("10") == "hs_notation_and_theory"
    secure = {"hs_notation_and_theory": 0.95}
    assert practice.focus_domain("10", secure) == "hs_musical_form"
    assert practice.focus_domain("4", {"musical_elements": 0.95}) == "musical_elements"
    assert practice.focus_domain("2") is None


# ── Spanish ──────────────────────────────────────────────────────────────

def _shape(value):
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    return None


def test_every_english_string_has_a_spanish_twin():
    assert _shape(practice.WORDING["en"]) == _shape(practice.WORDING["es"])


def test_no_english_is_left_in_a_spanish_lesson():
    english = re.compile(r"\b(which|what|how many|do the|the|note|notes|beat|beats|bar|count|sharps?|flats?|"
                         r"letter|keyboard|key of|major|first|second|third|rest)\b", re.I)
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            for seed in range(25):
                lesson = practice.build_lesson(level, focus, seed, "es")
                for item in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]:
                    text = " ".join(item["lines"] + [item["question"]] + [c["words"] for c in item["choices"]]
                                    + [item.get("why", "")])
                    found = english.findall(text)
                    # "do" in "Do the" is English; "la"/"re"/"mi" are Spanish.
                    assert not found, (item["question"], found)


def test_spanish_shows_do_re_mi_beside_the_letter_and_english_does_not():
    assert practice._letter_words("C", "", "es") == "C (do)"
    assert practice._letter_words("B", "♭", "es") == "B♭ (si bemol)"
    assert practice._letter_words("C", "", "en") == "C"
    assert set(practice.SOLFEGE) == set(practice.LETTERS)


# ── What the round refuses ───────────────────────────────────────────────

def _all_text(locale):
    for level in practice.LEVELS:
        for focus in practice.domains_for(level):
            for seed in range(20):
                lesson = practice.build_lesson(level, focus, seed, locale)
                for item in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]:
                    yield " ".join(item["lines"] + [item["question"], item.get("why", "")]
                                   + [c["words"] for c in item["choices"]]).lower()


def test_nothing_asks_about_feeling_taste_talent_or_response():
    """music.py's own refusal list, reused (never copied) over the round's
    domain ids, tool schema, card text and every question."""
    forbidden = music_record.FORBIDDEN_DOMAIN_SUBSTRINGS
    for domain in practice.LEVEL_DOMAINS["3"] + practice.LEVEL_DOMAINS["6"] + practice.LEVEL_DOMAINS["9"]:
        assert not any(bad in domain for bad in forbidden), domain
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_music_practice")
    assert schema["input_schema"] == {"type": "object", "properties": {}}
    card_text = _json.dumps([ai_service.card_phrases(l)[k] for l in ("en", "es") for k in ("music_title", "music_body")])
    description = schema["description"].lower()
    extra = ("talent", "performance", "enjoyment", "preference", "faith", "pray", "church", "god", "audio", "listen",
             "ear training", "sing", "tap the", "tempo accuracy", "rhythm accuracy")
    for locale in ("en", "es"):
        for text in _all_text(locale):
            for bad in list(forbidden) + list(extra):
                assert not re.search(rf"\b{re.escape(bad)}", text), (bad, text)
    for bad in ("talent", "performance", "taste", "beauty"):
        assert bad not in card_text.lower()
    # The description may say what the round does NOT do; it must not ask for any of it.
    assert "plays no sound" in description and "feels about" in description


def test_the_synonym_list_is_wide_enough_to_catch_what_someone_would_reach_for():
    for word in ("enjoyment", "preference", "favourite", "beautiful", "emotion", "appreciation", "love", "reaction"):
        assert any(bad in word for bad in music_record.FORBIDDEN_DOMAIN_SUBSTRINGS), word


def test_the_payload_has_no_audio_and_no_timing():
    for level in practice.LEVELS:
        lesson = practice.build_lesson(level, practice.domains_for(level)[0], 1)
        blob = _json.dumps(lesson).lower()
        for key in ("audio", "sound", "tone", "pitch_hz", "frequency", "tempo_bpm", "timing", "milliseconds", "timer"):
            assert f'"{key}' not in blob, key


def test_nothing_here_calls_a_model_or_the_network_or_the_clock():
    source = Path(practice.__file__).read_text() + inspect.getsource(routes)
    for forbidden in ("ai_service", "adapters", "_client", "messages.create", "anthropic", "openai", "httpx",
                      "requests", "socket", "time.time", "perf_counter", "monotonic", "AudioContext", "oscillator"):
        assert forbidden not in source, forbidden


def test_the_tables_name_their_sources_and_say_what_is_unverified():
    for name in ("note_values", "time_signatures", "terms", "staff", "keys", "intervals", "forms", "spanish"):
        assert "review owed" in practice.SOURCES[name].lower()
    assert "not verified" in practice.SOURCES["note_values"].lower()


def test_no_composer_period_or_catalog_fact_is_asked_in_phase_one():
    source = Path(practice.__file__).read_text()
    for name in ("composer_catalog", "get_composer_works", "composer_dates", "stage_notes"):
        assert name not in source, name
    assert not re.search(r"\bera\b", source.replace("`era`", ""))


# ── Practice recording (the shared answer rules, unchanged) ──────────────

AVA, BEN, CAL, DOT, EVE, FAY = "Ava", "Ben", "Cal", "Dot", "Eve", "Fay"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/music_practice.sqlite"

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
            dict(student_name=FAY, grade="12", grade_stage="6-8", subjects=["art_music"]),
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
    return c.get(f"/music-practice/{name}/lesson", headers=headers)


def _answer(c, headers, name, lesson_id, phase, index, choice):
    return c.post(f"/music-practice/{name}/lessons/{lesson_id}/answers", headers=headers,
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
        MasteryProfile.student_name == name, MasteryProfile.subject_area == "music_knowledge"))).scalar_one_or_none()
    if row is None:
        return None, None
    return decrypt_json(row.profile_enc, student_aad("mastery_profiles", "profile_enc", name, "music_knowledge"),
                        await student_keys.get_existing(s, name)), row.evidence_count


def test_the_level_and_focus_come_from_the_saved_plan_and_k2_is_refused(ctx):
    c, parent, _q = ctx
    ava = _lesson(c, parent, AVA).json()
    ben = _lesson(c, parent, BEN).json()
    eve = _lesson(c, parent, EVE).json()
    assert (ava["level"], ava["focus"]) == ("3", "musical_elements")
    assert (ben["level"], ben["focus"]) == ("6", "musical_elements")
    assert (eve["level"], eve["focus"]) == ("9", "hs_notation_and_theory")
    assert set(inspect.signature(routes.new_lesson).parameters) == {"student_name", "auth", "db"}
    # K-2 (Cal), a grade 9-12 whose course asks nothing here (Fay) and an unknown learner are refused.
    for name in (CAL, FAY, "Nobody"):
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


@pytest.mark.parametrize("name,grade", [(AVA, "4"), (EVE, "10")])
@pytest.mark.parametrize("misses,weight,assistance", [(0, 0.5, "unaided"), (1, 0.25, "with_a_hint")])
def test_a_right_answer_records_one_ledger_row_and_one_weighted_observation(ctx, name, grade, misses, weight, assistance):
    c, parent, query = ctx
    seen = []
    real = music_record.process_evidence

    async def _spy(db_, who, domain, outcome, grade_, **kw):
        seen.append((who, domain, outcome, grade_, kw))
        return await real(db_, who, domain, outcome, grade_, **kw)

    lesson = _lesson(c, parent, name).json()
    task = _task(name, lesson, "your_turn", 0)
    with patch.object(routes.music_record, "process_evidence", _spy):
        for _ in range(misses):
            assert _answer(c, parent, name, lesson["lesson_id"], "your_turn", 0, _wrong(task)).json()["tries_left"] == 1
        result = _answer(c, parent, name, lesson["lesson_id"], "your_turn", 0, task.answer).json()
    assert result == {"understood": True, "correct": True, "recorded": True}
    domain = task.item.domain
    assert seen == [(name, domain, "correct", grade,
                     {"weight": weight, "skip_calibration_boost": True, "count_toward_calibration": False})]
    [(area, skill, detail)] = query(lambda s: _ledger(s, name))
    assert (area, skill, detail["assistance"], detail["source"]) == ("music_knowledge", domain, assistance, "practice_round")
    vector, count = query(lambda s: _vector(s, name))
    assert vector[domain] == pytest.approx(0.5 + weight * 0.5)   # its weight alone, no boost
    assert count == 0                                            # kept out of the early-evidence count


def test_the_call_site_passes_the_music_record_function_and_the_saved_grade(ctx):
    """The invocation, not only the function: a sentinel grade saved for the
    learner arrives at the engine."""
    source = inspect.getsource(routes)
    assert "music_record.process_evidence(" in source
    assert "skip_calibration_boost=True" in source and "count_toward_calibration=False" in source
    assert "config.grade" in inspect.getsource(routes.answer)


def test_process_evidence_without_the_flags_behaves_exactly_as_before(ctx):
    from services.diagnostic.mastery import _blend, calibration_weight_for

    c, _parent, query = ctx
    # "partial" (0.65), not "correct": a correct answer on a fresh domain
    # clamps to 1.0 with or without the early boost and could not tell them apart.
    out = query(lambda s: music_record.process_evidence(s, "Zed", "musical_elements", "partial", "4"))
    expected = _blend(0.5, 0.65, calibration_weight_for(0, music_record.CALIBRATION_THRESHOLD))
    assert expected == pytest.approx(0.8) and out["musical_elements"] == pytest.approx(expected)
    assert query(lambda s: _vector(s, "Zed"))[1] == 1      # Bede's own check-in counts, as it always did
    # The flags change exactly what they say and nothing else.
    out = query(lambda s: music_record.process_evidence(
        s, "Yan", "musical_elements", "correct", "4",
        weight=0.5, skip_calibration_boost=True, count_toward_calibration=False))
    assert out["musical_elements"] == pytest.approx(0.75)
    assert query(lambda s: _vector(s, "Yan"))[1] == 0
    for bad in (0, -1, 1.5, True, "x"):
        assert query(lambda s, b=bad: music_record.process_evidence(
            s, "Xi", "musical_elements", "correct", "4", weight=b)) is None
    # A domain outside the grade's band is still a no-op.
    assert query(lambda s: music_record.process_evidence(s, "Wu", "hs_musical_form", "correct", "4")) is None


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


def test_with_retain_mastery_profiles_off_only_the_ledger_is_written(ctx, monkeypatch):
    c, parent, query = ctx
    monkeypatch.setattr(settings, "retain_mastery_profiles", False)
    lesson = _lesson(c, parent, BEN).json()
    task = _task(BEN, lesson, "your_turn", 0)
    assert _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, task.answer).json()["recorded"] is True
    assert len(query(lambda s: _ledger(s, BEN))) == 1 and query(lambda s: _vector(s, BEN)) == (None, None)


@pytest.mark.parametrize("flag", [False, True])
def test_the_round_records_for_grades_3_to_8_whatever_the_check_in_flag_says(ctx, monkeypatch, flag):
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


def test_music_is_counted_apart_from_the_other_practice_areas(ctx):
    c, parent, _q = ctx
    assert routes.AREA == "music" and routes.AREA not in ("logic", "phonics", "math", "handwriting")
    assert routes.LESSON_PREFIX == "music-practice"


def test_a_forged_other_learners_or_other_practices_lesson_id_is_404(ctx):
    c, parent, _q = ctx
    from routers import logic_practice
    lesson = _lesson(c, parent, BEN).json()
    lid = lesson["lesson_id"]
    forged = lid[:-1] + ("0" if lid[-1] != "0" else "1")
    assert _answer(c, parent, BEN, forged, "your_turn", 0, "full").status_code == 404
    # Ben's id is a forgery for Ava, and another practice's id is a forgery here.
    assert _answer(c, parent, AVA, lid, "your_turn", 0, "full").status_code == 404
    logic_id = logic_practice.mint_lesson_id(BEN, "formal", "categorical_syllogisms", 4)
    assert _answer(c, parent, BEN, logic_id, "your_turn", 0, "full").status_code == 404
    # A level minted for another band (the grade changed since) cannot be answered.
    other = routes.mint_lesson_id(BEN, "3", "musical_elements", 4)
    assert _answer(c, parent, BEN, other, "your_turn", 0, "full").status_code == 404
    # A real id minted for a K-2 learner cannot be answered either.
    k2_id = routes.mint_lesson_id(CAL, "3", "musical_elements", 4)
    assert _answer(c, parent, CAL, k2_id, "your_turn", 0, "full").status_code == 404


def test_a_lesson_id_for_a_domain_the_grades_course_does_not_teach_is_refused(ctx, monkeypatch):
    """The course still teaches notation but not form: an id minted for form
    is refused, while the grade keeps its notation round."""
    c, parent, _q = ctx
    form_id = routes.mint_lesson_id(EVE, "9", "hs_musical_form", 4)
    task = practice.build_task("9", "hs_musical_form", 4, "your_turn", 0)
    assert _answer(c, parent, EVE, form_id, "your_turn", 0, task.answer).status_code == 200
    monkeypatch.setattr("services.catalog_service.get_upper_school_scope",
                        lambda *a, **k: ("hs_notation_and_theory",))
    assert practice.available_domains("10") == ("hs_notation_and_theory",)
    assert _answer(c, parent, EVE, form_id, "your_turn", 1, task.answer).status_code == 404
    assert _lesson(c, parent, EVE).json()["focus"] == "hs_notation_and_theory"


def test_a_grade_9_to_12_lesson_id_stops_working_when_the_scope_stops_teaching_its_domain(ctx, monkeypatch):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, EVE).json()
    task = _task(EVE, lesson, "your_turn", 0)
    monkeypatch.setattr("services.catalog_service.get_upper_school_scope", lambda *a, **k: None)
    assert _answer(c, parent, EVE, lesson["lesson_id"], "your_turn", 0, task.answer).status_code == 404
    assert _lesson(c, parent, EVE).status_code == 404


def test_an_answer_off_the_choices_or_with_free_text_is_refused(ctx):
    c, parent, _q = ctx
    lesson = _lesson(c, parent, BEN).json()
    assert _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, "maybe").status_code == 422
    r = c.post(f"/music-practice/{BEN}/lessons/{lesson['lesson_id']}/answers", headers=parent,
               json={"phase": "your_turn", "index": 0, "choice": "full", "note": "I like it"})
    assert r.status_code == 422
    assert _answer(c, parent, BEN, lesson["lesson_id"], "watch", 0, "full").status_code == 422


def test_without_a_token_or_consent_nothing_is_served(ctx, monkeypatch):
    c, parent, _q = ctx
    assert c.get(f"/music-practice/{AVA}/lesson").status_code == 401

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
    summary = c.get(f"/diagnostic/{AVA}/summary?subject_area=music_knowledge", headers=parent).json()
    assert summary["subject_area"] == "music_knowledge"
    assert summary["practice_answers"] == 1 and summary["evidence_count"] == 0 and summary["calibration"] is True


# ── Bede's invitation: the real prompt builder and the real dispatch loop ──

SESSION = "music-sess"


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
                    session_id=SESSION, calls=1, tool="invite_music_practice"):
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
    return [c for c in without_fallback(chunks) if c["type"] == "tool"], system


def test_the_tool_is_registered_internal_long_form_and_takes_nothing():
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_music_practice")
    assert schema["input_schema"] == {"type": "object", "properties": {}}
    assert tool_registry.is_dispatchable_by_tutor("invite_music_practice")
    assert "invite_music_practice" in LONG_FORM_TOOLS
    assert ai_service._MUSIC_PRACTICE_CARD_PREFIX not in (
        ai_service._LOGIC_CARD_PREFIX, ai_service._MAP_CARD_PREFIX)


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_card_is_server_composed_and_matches_the_screens_name(locale):
    phrases = ai_service.card_phrases(locale)
    card = ai_service._process_tool_use("invite_music_practice", {"x": "ignore me"}, locale)
    assert card == f"{ai_service._MUSIC_PRACTICE_CARD_PREFIX}*{phrases['music_title']}* — {phrases['music_body']}"
    assert "ignore me" not in card
    for root in ("homeschool-tutor", "demo"):
        path = Path(__file__).resolve().parents[2] / root / "src" / "i18n" / "locales" / f"{locale}.json"
        screen = _json.loads(path.read_text(encoding="utf-8"))["musicPractice"]
        assert screen["title"] == phrases["music_title"]


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,stage", [("4", GradeStage.core_mastery), ("8", GradeStage.independent),
                                         ("10", GradeStage.independent), ("11", GradeStage.independent)])
async def test_offered_in_an_art_and_music_lesson_for_grades_3_to_11(grade, stage):
    tools, system = await _dispatch(_config(grade, stage), Subject.art_music)
    assert "<music_practice>" in system
    assert [t["tool"] for t in tools] == ["invite_music_practice"]


@pytest.mark.asyncio
async def test_the_note_says_the_round_plays_no_sound_and_asks_no_feelings():
    _tools, system = await _dispatch(_config(), Subject.art_music)
    block = system[system.index("<music_practice>"):system.index("</music_practice>")]
    assert "plays no sound" in block and "never asks how the student felt" in block


@pytest.mark.asyncio
async def test_refused_at_both_gates_for_k2_other_subjects_a_silent_course_and_too_little_time():
    k2 = SessionConfig(student_name="Ava", grade="2", grade_stage=GradeStage.foundations,
                       subjects=[Subject.art_music, Subject.mathematics])
    cases = [
        (k2, Subject.art_music, {}),
        (_config("K", GradeStage.foundations), Subject.art_music, {}),
        (_config(), Subject.mathematics, {}),
        (_config(subjects=[Subject.mathematics]), Subject.art_music, {}),
        (_config(), Subject.art_music, {"time_remaining_seconds": MIN_SECONDS_FOR_LONG_FORM_TASK - 1}),
        # Grade 12's course cites neither notation nor form.
        (_config("12", GradeStage.independent), Subject.art_music, {}),
        # The public demo declines grades 9-12.
        (_config("10", GradeStage.independent), Subject.art_music, {"demo_code": "ABC123"}),
    ]
    for config, subject, kw in cases:
        tools, system = await _dispatch(config, subject, **kw)
        assert "<music_practice>" not in system, (config.grade, subject, kw)
        assert not any(t["tool"] == "invite_music_practice" for t in tools), (config.grade, subject, kw)


@pytest.mark.asyncio
async def test_offered_in_the_public_demo_for_grades_3_to_8():
    tools, system = await _dispatch(_config("6", GradeStage.independent), Subject.art_music, demo_code="ABC123")
    assert "<music_practice>" in system
    assert [t["tool"] for t in tools] == ["invite_music_practice"]


@pytest.mark.asyncio
async def test_a_9_to_12_grade_with_an_unreadable_scope_gets_no_invitation(monkeypatch):
    monkeypatch.setattr("services.catalog_service.get_upper_school_scope", lambda *a, **k: None)
    tools, system = await _dispatch(_config("10", GradeStage.independent), Subject.art_music)
    assert "<music_practice>" not in system and tools == []


@pytest.mark.asyncio
async def test_once_per_session_and_once_per_turn():
    tools, _ = await _dispatch(_config(), Subject.art_music, calls=2)
    assert [t["tool"] for t in tools] == ["invite_music_practice"]
    tools, _ = await _dispatch(_config(), Subject.art_music, calls=2, session_id=None)
    assert [t["tool"] for t in tools] == ["invite_music_practice"]
    tools, system = await _dispatch(_config(), Subject.art_music)
    assert tools == [] and "<music_practice>" not in system
    card = ai_service._process_tool_use("invite_music_practice", {}, "en")
    history = [ChatMessage(role="assistant", content=card)]
    tools, system = await _dispatch(_config(), Subject.art_music, history=history, session_id=None)
    assert tools == [] and "<music_practice>" not in system


@pytest.mark.asyncio
async def test_a_hallucinated_music_tool_is_refused():
    tools, _ = await _dispatch(_config(), Subject.art_music, tool="invite_music_playback")
    assert tools == []
    assert not tool_registry.is_dispatchable_by_tutor("invite_music_playback")
    assert not any(t["name"] == "invite_music_playback" for t in ai_service.TUTOR_TOOLS)
