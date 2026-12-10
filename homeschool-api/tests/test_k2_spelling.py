"""Sound Time's spelling step for kindergarten to grade 2: the builder
(services/k2_practice/phonics.py's build_spelling_*) and its routes over real
HTTP (routers/k2_practice.py).

The words are the authored decodable lists, the tiles are the word's own
letters plus authored distractor letters, the answer is checked in code (the
tapped tiles must spell exactly the word), nothing typed or spoken is
accepted, and a right "Your turn" spelling writes to the reading-and-spelling
record's K-2 spelling domain at the same weights as phonics practice (0.5 on
the first try, 0.25 on the second, nothing when the answer was shown),
without the early boost and without counting toward calibration, once per
question and only in the sign-in's first recorded round.

Kindergarten (owner requirement 2026-12-10) is sound-to-letter encoding: one
of four kinds per lesson (the letter for a sound, the letter a pictured word
starts or ends with, sound boxes), every letter and sound one the phonics
domains already teach, answered by tile positions alone.
"""
import asyncio
import inspect
import tempfile
from datetime import timedelta


import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import consent, student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, get_db
from core.encryption import decrypt_json, student_aad
from core.security import create_access_token
from models.practice import ICONS
from routers import k2_practice as routes
from services.diagnostic import literacy
from services.k2_practice import phonics
from services.practice.evidence import QUIZ_EVIDENCE_WEIGHT


def _every_task(levels=None):
    for level in levels or phonics.SPELLING_WORD_LEVELS:
        for seed in range(60):
            for phase in phonics.PHASES:
                for index in range(phonics._PHASE_COUNT[phase]):
                    yield level, seed, phase, index, phonics.build_spelling_task(level, seed, phase, index)


# ── The builder ──────────────────────────────────────────────────────────────

def test_only_kindergarten_to_grade_2_have_a_spelling_step():
    assert phonics.spelling_level_for_grade("K") == "K"
    assert phonics.spelling_level_for_grade("k") == "K"
    assert phonics.spelling_level_for_grade("1") == "1"
    assert phonics.spelling_level_for_grade("2") == "2"
    for grade in ("0", "3", "8", "9", "12", "", "Pre-K"):
        assert phonics.spelling_level_for_grade(grade) is None
    with pytest.raises(ValueError):
        phonics.build_spelling_lesson("3", 1)


def test_every_word_comes_from_the_authored_lists_and_has_a_picture():
    authored = {level: {w for w, _ in phonics.spelling_words(level)}
                for level in phonics.SPELLING_WORD_LEVELS}
    for level, _seed, _phase, _index, task in _every_task():
        assert task.word in authored[level]
        assert task.word in ICONS


def test_the_tiles_spell_the_word_one_way_and_the_answer_is_that_way():
    for level, seed, phase, index, task in _every_task():
        where = (level, seed, phase, index)
        assert task.is_right(list(task.answer)), where
        assert "".join(task.tiles[i] for i in task.answer) == task.word, where
        # The distractors share no letter with the word, so no other choice of
        # tiles spells it: every right answer uses exactly the word's tiles.
        extra = [t for i, t in enumerate(task.tiles) if i not in task.answer]
        assert len(extra) == phonics.SPELLING_DISTRACTORS[level], where
        assert not any(set(e) & set(task.word) for e in extra), where
        assert len(task.tile_sounds) == len(task.tiles)


def test_a_wrong_or_malformed_answer_is_never_right():
    task = phonics.build_spelling_task("2", 7, "your_turn", 0)
    answer = list(task.answer)
    assert not task.is_right([])
    assert not task.is_right(answer[::-1])
    assert not task.is_right(answer + answer[:1])          # a tile used twice
    assert not task.is_right(answer[:-1])                  # a letter short
    assert not task.is_right(answer + [len(task.tiles)])   # off the tiles
    assert not task.is_right([True] * len(answer))
    extra = next(i for i in range(len(task.tiles)) if i not in task.answer)
    assert not task.is_right(answer[:-1] + [extra])


def test_your_turn_sends_no_answer_and_no_tile_sounds_and_never_prints_the_word():
    for level in phonics.SPELLING_LEVELS:
        for seed in range(30):
            lesson = phonics.build_spelling_lesson(level, seed)
            assert lesson["watch"]["answer"]["tiles"]
            for item in lesson["together"]:
                assert "answer" not in item and "tile_sounds" in item
            for item in lesson["your_turn"]:
                assert "answer" not in item and "tile_sounds" not in item
            assert lesson["watch"]["display"]["slots"] == len(lesson["watch"]["answer"]["tiles"])
            for item in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]:
                assert "word" not in item["display"]  # spoken only, through the prompt
            for item in lesson["together"] + lesson["your_turn"]:
                task = phonics.build_spelling_task(level, seed, item["phase"], item["index"])
                assert item["display"]["slots"] == len(task.answer)
                assert item["tiles"] == list(task.tiles)


def test_a_lesson_is_the_same_every_time_and_never_repeats_a_word():
    a = phonics.build_spelling_lesson("1", 5)
    assert a == phonics.build_spelling_lesson("1", 5)
    assert a != phonics.build_spelling_lesson("1", 6)
    for level in phonics.SPELLING_LEVELS:
        for seed in range(30):
            lesson = phonics.build_spelling_lesson(level, seed)
            items = [lesson["watch"]] + lesson["together"] + lesson["your_turn"]
            if level == "K":
                # One kind per lesson, and no item repeats inside it.
                keys = {i["prompt"]["key"] for i in items}
                assert len(keys) == 1 and keys <= set(phonics.K_SPELLING_KINDS)
                asked = [tuple(sorted(i["prompt"]["args"].items())) for i in items]
            else:
                asked = [i["prompt"]["args"]["word"] for i in items]
            assert len(set(asked)) == len(asked), (level, seed)


def test_it_records_to_the_reading_and_spelling_record_never_phonics():
    assert phonics.SPELLING_SUBJECT_AREA == literacy.SUBJECT_AREA == "literacy"
    assert phonics.SPELLING_DOMAIN == "k2_spelling" and phonics.SPELLING_DOMAIN in literacy.EARLY_DOMAINS
    assert phonics.SPELLING_LABEL == literacy.DOMAIN_LABELS["k2_spelling"]


def test_no_model_is_ever_called():
    source = inspect.getsource(phonics._build_spelling) + inspect.getsource(phonics.SpellingTask) + \
        inspect.getsource(routes.answer_spelling) + inspect.getsource(routes._record_spelling) + \
        inspect.getsource(routes.new_spelling_lesson)
    for forbidden in ("ai_service", "adapters", "_client", "messages.create", "anthropic", "openai"):
        assert forbidden not in source, forbidden


# ── The routes, over real HTTP ───────────────────────────────────────────────

ADA, BEN, CAL, DOT, KAY = "Ada", "Ben", "Cal", "Dot", "Kay"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/spelling.sqlite"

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
    routes._rounds.clear()
    routes._progress.clear()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        parent = {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}
        configs = [
            dict(student_name=ADA, grade="1", grade_stage="K-2", subjects=["language_arts"]),
            dict(student_name=BEN, grade="2", grade_stage="K-2", subjects=["language_arts"]),
            dict(student_name=KAY, grade="K", grade_stage="K-2", subjects=["language_arts"]),
            dict(student_name=CAL, grade="3", grade_stage="3-5", subjects=["language_arts"]),
            dict(student_name=DOT, grade="1", grade_stage="K-2", subjects=["language_arts"],
                 practice_offers="off"),
        ]
        r = c.post("/pod/configs", headers=parent,
                   json={"configs": configs, "consent_notice_hash": consent.notice_hash()})
        assert r.status_code == 204, r.text

        def ledger(name):
            async def _q():
                async with factory() as s:
                    rows = (await s.execute(select(SkillActivityLog).where(
                        SkillActivityLog.student_name == name))).scalars().all()
                    out = []
                    for row in rows:
                        key = await student_keys.get_existing(s, name)
                        out.append(decrypt_json(row.detail_enc, student_aad(
                            "skill_activity_log", "detail_enc", name, row.subject_area, row.skill_id), key))
                    return out
            return c.portal.call(_q)

        def record(name, area="literacy"):
            async def _q():
                async with factory() as s:
                    row = (await s.execute(select(MasteryProfile).where(
                        MasteryProfile.student_name == name, MasteryProfile.subject_area == area,
                    ))).scalar_one_or_none()
                    if row is None:
                        return None
                    vec = decrypt_json(row.profile_enc, student_aad(
                        "mastery_profiles", "profile_enc", name, area), await student_keys.get_existing(s, name))
                    return row.evidence_count, vec
            return c.portal.call(_q)

        yield c, parent, ledger, record
        main.app.dependency_overrides.pop(get_db, None)
    student_keys.clear_cache()


def _lesson(c, headers, name, query=""):
    return c.get(f"/k2-practice/{name}/spelling/lesson{query}", headers=headers)


def _answer(c, headers, name, lesson_id, phase, index, tiles):
    return c.post(f"/k2-practice/{name}/spelling/lessons/{lesson_id}/answers", headers=headers,
                  json={"phase": phase, "index": index, "tiles": tiles})


def _task(name, lesson, phase, index):
    level, _d, seed, _a = routes.read_lesson_id(name, lesson["lesson_id"], area="spelling")
    return phonics.build_spelling_task(level, seed, phase, index)


def _wrong(task):
    return list(reversed(task.answer)) if list(reversed(task.answer)) != list(task.answer) \
        else list(task.answer[:-1])


def test_the_level_comes_from_the_saved_grade_and_nothing_in_the_request_chooses_it(ctx):
    c, parent, _ledger, _record = ctx
    assert _lesson(c, parent, ADA).json()["level"] == "1"
    assert _lesson(c, parent, BEN, "?level=1&grade=1").json()["level"] == "2"
    assert _lesson(c, parent, KAY, "?level=2&grade=2").json()["level"] == "K"
    # Grade 3, practice switched off, and no learner: no step.
    for name in (CAL, DOT, "Nobody"):
        assert _lesson(c, parent, name).status_code == 404, name
    # Every question is spoken, so a device that cannot speak gets no step.
    assert _lesson(c, parent, ADA, "?audio=false").status_code == 404


def test_a_right_first_try_writes_a_ledger_row_and_a_half_weight_k2_spelling_observation(ctx):
    c, parent, ledger, record = ctx
    lesson = _lesson(c, parent, ADA).json()
    task = _task(ADA, lesson, "your_turn", 0)
    r = _answer(c, parent, ADA, lesson["lesson_id"], "your_turn", 0, list(task.answer))
    assert r.status_code == 200, r.text
    assert r.json() == {"understood": True, "correct": True, "recorded": True}
    rows = ledger(ADA)
    assert [(x["subject_area"], x["skill_id"], x["assistance"], x["source"]) for x in rows] == [
        ("literacy", "k2_spelling", "unaided", "practice_round")]
    count, vector = record(ADA)
    # The practice answer does not count toward calibration, and moves the
    # estimate by its weight alone: 0.5 + 0.5 * (1.0 - 0.5).
    assert count == 0
    assert vector["k2_spelling"] == pytest.approx(0.5 + QUIZ_EVIDENCE_WEIGHT * 0.5)
    assert set(vector) == set(literacy.early_domains("1"))
    # Never the phonics record.
    assert record(ADA, "phonics") is None


def test_a_second_try_records_a_quarter_weight_and_a_shown_answer_records_nothing(ctx):
    c, parent, ledger, record = ctx
    lesson = _lesson(c, parent, BEN).json()
    t0, t1 = _task(BEN, lesson, "your_turn", 0), _task(BEN, lesson, "your_turn", 1)
    miss = _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, _wrong(t0)).json()
    assert miss == {"understood": True, "correct": False, "tries_left": 1}
    assert _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, list(t0.answer)).json()["recorded"] is True
    _count, vector = record(BEN)
    assert vector["k2_spelling"] == pytest.approx(0.5 + QUIZ_EVIDENCE_WEIGHT / 2 * 0.5)
    assert ledger(BEN)[0]["assistance"] == "with_a_hint"
    # Two misses show the answer and write nothing.
    _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 1, _wrong(t1))
    shown = _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 1, _wrong(t1)).json()
    assert shown["reveal"] == {"tiles": list(t1.answer)} and shown["tries_left"] == 0
    assert len(ledger(BEN)) == 1
    assert record(BEN)[1] == vector


def test_together_records_nothing_and_shows_the_answer_on_a_miss(ctx):
    c, parent, ledger, record = ctx
    lesson = _lesson(c, parent, ADA).json()
    task = _task(ADA, lesson, "together", 0)
    assert _answer(c, parent, ADA, lesson["lesson_id"], "together", 0, list(task.answer)).json() == {
        "understood": True, "correct": True}
    miss = _answer(c, parent, ADA, lesson["lesson_id"], "together", 1,
                   _wrong(_task(ADA, lesson, "together", 1))).json()
    assert miss["correct"] is False and miss["reveal"]["tiles"]
    assert ledger(ADA) == [] and record(ADA) is None


def test_each_question_records_once_and_only_the_first_round_records(ctx):
    c, parent, ledger, _record = ctx
    first = _lesson(c, parent, ADA).json()
    task = _task(ADA, first, "your_turn", 0)
    assert _answer(c, parent, ADA, first["lesson_id"], "your_turn", 0, list(task.answer)).json()["recorded"]
    again = _answer(c, parent, ADA, first["lesson_id"], "your_turn", 0, list(task.answer)).json()
    assert again["recorded"] is False
    second = _lesson(c, parent, ADA).json()
    t2 = _task(ADA, second, "your_turn", 0)
    practice = _answer(c, parent, ADA, second["lesson_id"], "your_turn", 0, list(t2.answer)).json()
    assert practice == {"understood": True, "correct": True, "recorded": False, "practice_only": True}
    assert len(ledger(ADA)) == 1
    # A new sign-in may record a round again.
    other = {"Authorization": "Bearer " + create_access_token({"sub": "parent", "role": "parent"},
                                                              expires_delta=timedelta(minutes=7))}
    third = _lesson(c, other, ADA).json()
    t3 = _task(ADA, third, "your_turn", 0)
    assert _answer(c, other, ADA, third["lesson_id"], "your_turn", 0, list(t3.answer)).json()["recorded"]
    assert len(ledger(ADA)) == 2


def test_spelling_has_its_own_round_beside_sound_time(ctx):
    """Sound Time's phonics round and its spelling step are counted apart, so
    a child who answers a phonics round can still have a spelling round
    recorded in the same sign-in."""
    c, parent, ledger, _record = ctx
    sound = c.get(f"/k2-practice/{ADA}/phonics/lesson", headers=parent).json()
    level, domain, seed, _a = routes.read_lesson_id(ADA, sound["lesson_id"])
    ptask = phonics.build_task(level, domain, seed, "your_turn", 0)
    r = c.post(f"/k2-practice/{ADA}/phonics/lessons/{sound['lesson_id']}/answers", headers=parent,
               json={"phase": "your_turn", "index": 0, "choice": ptask.accept_choice}).json()
    assert r["recorded"] is True
    lesson = _lesson(c, parent, ADA).json()
    task = _task(ADA, lesson, "your_turn", 0)
    assert _answer(c, parent, ADA, lesson["lesson_id"], "your_turn", 0, list(task.answer)).json()["recorded"]
    assert sorted(x["subject_area"] for x in ledger(ADA)) == ["literacy", "phonics"]


@pytest.mark.parametrize("body", [
    {"phase": "your_turn", "index": 0, "tiles": [0], "letters": "cat"},
    {"phase": "your_turn", "index": 0, "spoken": "c a t"},
    {"phase": "your_turn", "index": 0, "choice": "cat"},
    {"phase": "your_turn", "index": 0, "tiles": []},
    {"phase": "your_turn", "index": 0, "tiles": ["c", "a", "t"]},
    {"phase": "your_turn", "index": 0, "tiles": [99]},
    {"phase": "watch", "index": 0, "tiles": [0]},
])
def test_nothing_but_tile_positions_is_accepted(ctx, body):
    c, parent, ledger, _record = ctx
    lesson = _lesson(c, parent, ADA).json()
    r = c.post(f"/k2-practice/{ADA}/spelling/lessons/{lesson['lesson_id']}/answers", headers=parent, json=body)
    assert r.status_code == 422, (body, r.text)
    assert ledger(ADA) == []


def test_a_phonics_lesson_id_is_a_forgery_to_the_spelling_route(ctx):
    c, parent, ledger, _record = ctx
    sound = c.get(f"/k2-practice/{ADA}/phonics/lesson", headers=parent).json()
    r = _answer(c, parent, ADA, sound["lesson_id"], "your_turn", 0, [0, 1, 2])
    assert r.status_code == 404
    # And a spelling id is a forgery to another learner.
    lesson = _lesson(c, parent, ADA).json()
    assert _answer(c, parent, BEN, lesson["lesson_id"], "your_turn", 0, [0, 1, 2]).status_code == 404
    assert ledger(ADA) == [] and ledger(BEN) == []


def test_with_mastery_profiles_off_only_the_ledger_is_written(ctx, monkeypatch):
    c, parent, ledger, record = ctx
    monkeypatch.setattr(settings, "retain_mastery_profiles", False)
    lesson = _lesson(c, parent, ADA).json()
    task = _task(ADA, lesson, "your_turn", 0)
    assert _answer(c, parent, ADA, lesson["lesson_id"], "your_turn", 0, list(task.answer)).json()["recorded"]
    assert len(ledger(ADA)) == 1 and record(ADA) is None


def test_the_routes_use_the_learner_and_consent_guards():
    from core.deps import require_family_data_write, require_real_user
    guards = {r.path: {p.default.dependency for p in inspect.signature(r.endpoint).parameters.values()
                       if hasattr(p.default, "dependency")} for r in routes.router.routes}
    assert require_real_user in guards["/k2-practice/{student_name}/spelling/lesson"]
    assert require_family_data_write in guards["/k2-practice/{student_name}/spelling/lessons/{lesson_id}/answers"]
    for name in ("new_spelling_lesson", "answer_spelling"):
        source = inspect.getsource(getattr(routes, name))
        assert "require_learner_access(auth, student_name, db)" in source
        assert "consent.require_collection(db, student_name)" in source



# ── NEW_EVIDENCE_ENGINES_ENABLED switches only model-judged check-ins ────────

def test_the_code_checked_step_works_with_the_judged_check_ins_off(ctx, monkeypatch):
    """The spelling step is checked in code, so the setting that switches
    Bede's model-judged check-ins does not gate it (owner ruling
    2026-12-10, the shared rule of the learning-evidence coverage work).
    The per-child practice setting does, as for every Sound Time round."""
    c, parent, ledger, record = ctx
    monkeypatch.setattr(settings, "new_evidence_engines_enabled", False)
    assert c.get(f"/k2-practice/{ADA}/phonics/lesson", headers=parent).json()["spelling_offered"] is True
    lesson = _lesson(c, parent, ADA).json()
    task = _task(ADA, lesson, "your_turn", 0)
    assert _answer(c, parent, ADA, lesson["lesson_id"], "your_turn", 0, list(task.answer)).json()["recorded"]
    assert len(ledger(ADA)) == 1 and record(ADA) is not None
    # Practice switched off for the child: no step.
    assert _lesson(c, parent, DOT).status_code == 404


def test_sound_time_offers_spelling_for_kindergarten_to_grade_2_with_a_voice(ctx):
    c, parent, _ledger, _record = ctx
    get = lambda name, q="": c.get(f"/k2-practice/{name}/phonics/lesson{q}", headers=parent).json()
    assert get(ADA)["spelling_offered"] is True and get(BEN)["spelling_offered"] is True
    assert get(KAY)["spelling_offered"] is True
    assert get(ADA, "?audio=false")["spelling_offered"] is False


# ── Kindergarten: sounds to letters ──────────────────────────────────────────

def _k_tasks():
    for seed in range(80):
        for phase in phonics.PHASES:
            for index in range(phonics._PHASE_COUNT[phase]):
                yield seed, phase, index, phonics.build_spelling_task("K", seed, phase, index)
        yield seed, "watch", 0, phonics._build_spelling("K", seed, "watch", 0)


def test_kindergarten_asks_one_of_four_kinds_per_lesson_and_all_four_come_up():
    seen = set()
    for seed in range(80):
        lesson = phonics.build_spelling_lesson("K", seed)
        assert lesson["level"] == "K" and lesson["domain"] == "k2_spelling" and lesson["kind"] in phonics.K_SPELLING_KINDS
        assert {i["prompt"]["key"] for i in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]} == {lesson["kind"]}
        seen.add(lesson["kind"])
    four = {"letter_for_sound", "beginning_letter", "ending_letter", "sound_boxes"}
    assert seen == set(phonics.K_SPELLING_KINDS) == four == set(phonics.K_CHOICES)


def test_every_kindergarten_letter_and_sound_is_one_the_phonics_domains_already_teach():
    taught = {}
    for _word, graphemes in phonics.DECODABLE["cvc_blending"]:
        for letters, sound in graphemes:
            if len(letters) == 1 and sound != "ks":
                taught.setdefault(letters, sound)
    taught.update(phonics.LETTER_SOUNDS)
    assert phonics.K_LETTER_SOUNDS == taught
    for _seed, _phase, _index, task in _k_tasks():
        for letter, sound in zip(task.tiles, task.tile_sounds):
            assert phonics.K_LETTER_SOUNDS[letter] == sound
        if task.box_sounds:
            assert len(task.box_sounds) == 3 == len(task.answer)
    # No digraph or blend tile ever reaches a five-year-old's step.
    assert all(len(t) == 1 for _s, _p, _i, task in _k_tasks() for t in task.tiles)


def test_a_kindergarten_question_has_exactly_one_right_letter_and_no_look_alike_sounds():
    for seed, phase, index, task in _k_tasks():
        where = (seed, phase, index, task.kind)
        assert task.is_right(list(task.answer)), where
        assert "".join(task.tiles[i] for i in task.answer) == task.word, where
        assert not task.is_right([]) and not task.is_right(list(task.answer) + list(task.answer))
        assert len(task.tiles) == phonics.K_CHOICES[task.kind], where
        assert len(set(task.tiles)) == len(task.tiles), where
        # No other tile says the same sound as a right one, so a tapped
        # alternative that sounds right is impossible ("c" and "k").
        right = [task.tile_sounds[i] for i in task.answer]
        others = [task.tile_sounds[i] for i in range(len(task.tiles)) if i not in task.answer]
        assert not set(right) & set(others), where
        if task.kind in ("beginning_letter", "ending_letter", "sound_boxes"):
            assert task.icon in ICONS, where
        if task.kind == "beginning_letter":
            from services.k2_practice.phonics import FIRST_SOUNDS
            assert (task.prompt_args["word"], task.word) in FIRST_SOUNDS
        if task.kind == "ending_letter":
            assert task.prompt_args["word"].endswith(task.word), where
        if task.kind == "sound_boxes":
            assert "".join(task.tiles[i] for i in task.answer) == task.prompt_args["word"]


def test_kindergarten_your_turn_sends_no_sounds_and_the_lesson_is_stable():
    a = phonics.build_spelling_lesson("K", 11)
    assert a == phonics.build_spelling_lesson("K", 11) and a != phonics.build_spelling_lesson("K", 12)
    for seed in range(40):
        lesson = phonics.build_spelling_lesson("K", seed)
        for item in lesson["your_turn"]:
            assert "tile_sounds" not in item and "answer" not in item
            assert "box_sounds" not in item["display"]
        for item in [lesson["watch"]] + lesson["together"]:
            if lesson["kind"] == "sound_boxes":
                assert len(item["display"]["box_sounds"]) == 3
        for item in [lesson["watch"]] + lesson["together"] + lesson["your_turn"]:
            assert "word" not in item["display"]
            if lesson["kind"] == "letter_for_sound":
                assert item["display"]["kind"] == "sound" and "icon" not in item["display"]


def test_kindergarten_is_recorded_to_the_same_spelling_domain_as_grades_1_and_2():
    assert literacy.EARLY_SPELLING_DOMAIN in literacy.early_domains("K")
    assert literacy.EARLY_SPELLING_DOMAIN in literacy.recordable_domains("K")
    assert literacy.EARLY_SPELLING_DOMAIN not in literacy.recordable_domains("3")
    assert literacy.EARLY_SPELLING_DOMAIN not in literacy.recordable_domains("9")
    # Additive: the stored ids are unchanged.
    assert literacy.EARLY_DOMAINS[0] == "k2_spelling" and literacy.EARLY_SPELLING_DOMAIN == "k2_spelling"


def test_a_kindergarten_right_first_try_records_a_half_weight_spelling_observation_in_the_literacy_record(ctx):
    c, parent, ledger, record = ctx
    lesson = _lesson(c, parent, KAY).json()
    assert lesson["level"] == "K"
    task = _task(KAY, lesson, "your_turn", 0)
    r = _answer(c, parent, KAY, lesson["lesson_id"], "your_turn", 0, list(task.answer))
    assert r.json() == {"understood": True, "correct": True, "recorded": True}
    assert [(x["subject_area"], x["skill_id"], x["assistance"], x["source"]) for x in ledger(KAY)] == [
        ("literacy", "k2_spelling", "unaided", "practice_round")]
    count, vector = record(KAY)
    assert count == 0 and vector["k2_spelling"] == pytest.approx(0.5 + QUIZ_EVIDENCE_WEIGHT * 0.5)
    assert record(KAY, "phonics") is None


def test_kindergarten_second_try_quarter_weight_shown_answer_nothing_once_and_first_round_only(ctx):
    c, parent, ledger, record = ctx
    lesson = _lesson(c, parent, KAY).json()
    t0, t1, t2 = (_task(KAY, lesson, "your_turn", i) for i in range(3))
    wrong0 = [i for i in range(len(t0.tiles)) if i not in t0.answer][:len(t0.answer)]
    assert _answer(c, parent, KAY, lesson["lesson_id"], "your_turn", 0, wrong0).json() == {
        "understood": True, "correct": False, "tries_left": 1}
    assert _answer(c, parent, KAY, lesson["lesson_id"], "your_turn", 0, list(t0.answer)).json()["recorded"]
    assert record(KAY)[1]["k2_spelling"] == pytest.approx(0.5 + QUIZ_EVIDENCE_WEIGHT / 2 * 0.5)
    again = _answer(c, parent, KAY, lesson["lesson_id"], "your_turn", 0, list(t0.answer)).json()
    assert again["recorded"] is False
    # A question missed twice shows the letter and records nothing.
    wrong1 = [i for i in range(len(t1.tiles)) if i not in t1.answer][:len(t1.answer)]
    _answer(c, parent, KAY, lesson["lesson_id"], "your_turn", 1, wrong1)
    shown = _answer(c, parent, KAY, lesson["lesson_id"], "your_turn", 1, wrong1).json()
    assert shown["reveal"] == {"tiles": list(t1.answer)}
    assert len(ledger(KAY)) == 1
    # "Another one": practice only.
    other = _lesson(c, parent, KAY).json()
    to = _task(KAY, other, "your_turn", 0)
    assert _answer(c, parent, KAY, other["lesson_id"], "your_turn", 0, list(to.answer)).json() == {
        "understood": True, "correct": True, "recorded": False, "practice_only": True}
    assert len(ledger(KAY)) == 1


def test_kindergarten_together_records_nothing_and_a_wrong_tile_is_never_right(ctx):
    c, parent, ledger, record = ctx
    lesson = _lesson(c, parent, KAY).json()
    task = _task(KAY, lesson, "together", 0)
    bad = [i for i in range(len(task.tiles)) if i not in task.answer][:len(task.answer)]
    miss = _answer(c, parent, KAY, lesson["lesson_id"], "together", 0, bad).json()
    assert miss["correct"] is False and miss["reveal"] == {"tiles": list(task.answer)}
    assert ledger(KAY) == [] and record(KAY) is None


def test_a_kindergarten_lesson_id_is_a_forgery_to_another_learner_and_to_the_phonics_route(ctx):
    c, parent, ledger, _record = ctx
    lesson = _lesson(c, parent, KAY).json()
    assert _answer(c, parent, ADA, lesson["lesson_id"], "your_turn", 0, [0]).status_code == 404
    r = c.post(f"/k2-practice/{KAY}/phonics/lessons/{lesson['lesson_id']}/answers", headers=parent,
               json={"phase": "your_turn", "index": 0, "choice": "a"})
    assert r.status_code == 404
    assert ledger(KAY) == [] and ledger(ADA) == []


def test_a_kindergarten_spelling_step_needs_a_voice_and_a_saved_kindergarten_grade(ctx):
    c, parent, _ledger, _record = ctx
    assert _lesson(c, parent, KAY, "?audio=false").status_code == 404
    # The level is the saved grade's: nothing in the request moves it.
    assert _lesson(c, parent, KAY, "?level=1&grade=1").json()["level"] == "K"


def test_grade_1_spells_short_vowel_words_and_grade_2_adds_blends_digraphs_and_long_vowels():
    one = {w for w, _ in phonics.spelling_words("1")}
    two = {w for w, _ in phonics.spelling_words("2")}
    assert one == {w for w, _ in phonics.DECODABLE["cvc_blending"]}
    assert {w for w, _ in phonics.DECODABLE["blends_digraphs"]} <= two
    assert {w for w, _ in phonics.DECODABLE["long_vowel_patterns"]} <= two
    assert not one & two, "grade 2 must not repeat grade 1's simple words"
    # Grade 2 really does ask each pattern across lessons.
    asked = {t.word for _l, _s, _p, _i, t in _every_task(("2",))}
    assert {"ship", "frog", "cake", "rain", "boat", "tree", "leaf"} <= asked
    # A silent e is its own tile with no sound, and a vowel team one tile.
    task = next(t for _l, _s, _p, _i, t in _every_task(("2",)) if t.word == "cake")
    assert [task.tiles[i] for i in task.answer] == ["c", "a", "k", "e"]
    assert task.tile_sounds[task.answer[3]] == ""
    team = next(t for _l, _s, _p, _i, t in _every_task(("2",)) if t.word == "rain")
    assert [team.tiles[i] for i in team.answer] == ["r", "ai", "n"]
