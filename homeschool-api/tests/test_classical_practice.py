"""Latin and Greek practice rounds: the builder (services/classical_practice.py)
and its routes (routers/classical_practice.py), the routes over real HTTP.

Every word, letter, line, choice and answer comes from the verbatim catalogs;
answers are checked in code; the voice is never handed Greek letters; the K-2
practice rules (two tries, one recorded round per sign-in, the weights) hold.
"""
import asyncio
import inspect
import tempfile
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import consent, student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, get_db
from core.encryption import decrypt_json, student_aad
from core.security import create_access_token
from models.schemas import GradeStage
from routers import classical_practice as routes
from routers import k2_practice as k2_routes
from services import classical_practice as cp
from services import greek_catalog, latin_catalog
from services.diagnostic import classical_languages as cl

DAY = date(2026, 12, 8)
BANDS = tuple(cp.BAND_STAGE)


def _all_lessons(seeds=range(25)):
    for language in cp.LANGUAGES:
        for band in BANDS:
            for locale in ("en", "es"):
                for salt in (1, 3):
                    for seed in seeds:
                        yield language, band, locale, cp.build_lesson(language, band, locale, salt, seed, DAY)


def _tasks(lesson):
    return [lesson["watch"], *lesson["together"], *lesson["your_turn"]]


# ── Verbatim only ────────────────────────────────────────────────────────

def _catalog_text(language):
    """Every string the catalog stores, flattened: what a round may show."""
    cat = latin_catalog if language == "latin" else greek_catalog
    out = set()
    for t in cat._TERMS:
        out.update(str(v) for v in t.values() if isinstance(v, str))
    for stage_words in cat._VOCABULARY.values():
        for row in stage_words:
            out.update(row)
    out.update(v for v in cat.GREAT_COMMANDMENT.values())
    if language == "greek":
        for upper, lower, name, sound in cat.ALPHABET:
            out.update({f"{upper} {lower}", name, sound})
    return out


def test_every_shown_text_answer_and_choice_is_the_catalogs_own():
    """Nothing in a round is composed: what is shown, the right answer and
    every wrong choice are each a string the catalog stores (or, in Spanish,
    that word's gloss in SPANISH_GLOSSES)."""
    for language, band, locale, lesson in _all_lessons():
        allowed = _catalog_text(language) | set(cp.SPANISH_GLOSSES[language].values())
        for task in _tasks(lesson):
            assert task.shown in allowed, (language, band, task.shown)
            assert task.answer in allowed, (language, band, task.answer)
            assert all(c in allowed for c in task.choices), (language, band, task.choices)
            if task.translit:
                assert task.translit in allowed


def test_each_question_has_three_distinct_choices_and_one_right_answer():
    for language, band, locale, lesson in _all_lessons():
        for task in _tasks(lesson):
            assert len(task.choices) == cp.CHOICES == len(set(task.choices))
            assert [c for c in task.choices if task.is_right(c)] == [task.answer]


def test_the_right_answer_is_the_catalogs_own_meaning_name_or_transliteration():
    """Recomputed a second way, straight from the catalog."""
    latin = {t["latin"]: t["english"] for t in latin_catalog._TERMS}
    latin.update({w: e for rows in latin_catalog._VOCABULARY.values() for w, e, _ in rows})
    greek = {t["greek"]: (t["english"], t["transliteration"]) for t in greek_catalog._TERMS}
    greek.update({g: (e, tr) for rows in greek_catalog._VOCABULARY.values() for g, tr, e, _ in rows})
    letters = {f"{u} {lo}": (n, s) for u, lo, n, s in greek_catalog.ALPHABET}
    lines = {t["anchor_latin"]: t["anchor_english"] for t in latin_catalog._TERMS}
    lines.update({t["anchor_greek"]: t["anchor_english"] for t in greek_catalog._TERMS})
    for gc in (latin_catalog.GREAT_COMMANDMENT, greek_catalog.GREAT_COMMANDMENT):
        for k in ("first", "second"):
            lines[gc.get(f"{k}_latin") or gc.get(f"{k}_greek")] = gc[f"{k}_english"]
    for language, band, locale, lesson in _all_lessons(range(8)):
        for t in _tasks(lesson):
            if t.kind == "letter_name":
                assert t.answer == letters[t.shown][0]
            elif t.kind == "letter_sound":
                assert t.answer == letters[t.shown][1]
            elif t.kind == "transliteration":
                assert t.answer == greek[t.shown][1]
            elif t.kind == "line":
                assert t.answer == lines[t.shown]
            elif locale == "en":
                assert t.answer == (latin[t.shown] if language == "latin" else greek[t.shown][0])
            else:
                assert t.answer == cp.SPANISH_GLOSSES[language][t.shown]


def test_every_catalog_word_has_a_spanish_gloss_and_no_gloss_is_latin_or_greek():
    for t in latin_catalog._TERMS:
        assert t["latin"] in cp.SPANISH_GLOSSES["latin"]
    for rows in latin_catalog._VOCABULARY.values():
        assert all(w in cp.SPANISH_GLOSSES["latin"] for w, _, _ in rows)
    for t in greek_catalog._TERMS:
        assert t["greek"] in cp.SPANISH_GLOSSES["greek"]
    for rows in greek_catalog._VOCABULARY.values():
        assert all(g in cp.SPANISH_GLOSSES["greek"] for g, _, _, _ in rows)
    for glosses in cp.SPANISH_GLOSSES.values():
        assert not any(cp.has_greek(v) for v in glosses.values())


def test_every_instruction_a_round_can_send_is_worded_in_both_locales():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "homeschool-tutor" / "src" / "i18n" / "locales"
    keys = {t.prompt_key for _l, _b, _loc, lesson in _all_lessons(range(10)) for t in _tasks(lesson)}
    for locale in ("en", "es"):
        words = json.loads((root / f"{locale}.json").read_text(encoding="utf-8"))["classicalPractice"]
        assert keys <= set(words["prompt"]) and keys <= set(words["watch"]), (locale, keys)


def test_nothing_here_calls_a_model():
    for module in (cp, routes):
        src = inspect.getsource(module)
        for forbidden in ("ai_service", "_client", "messages.create", "resolve_", "anthropic", "openai"):
            assert forbidden not in src, (module.__name__, forbidden)


# ── What each band asks ──────────────────────────────────────────────────

def test_kindergarten_to_grade_2_greek_asks_only_about_letters_taught_so_far():
    for salt in (1, 2, 3):
        for day in (DAY, DAY + timedelta(days=21), DAY + timedelta(days=140)):
            week = greek_catalog.letters_for_week(GradeStage.foundations, salt, day)
            taught_to = max(greek_catalog.ALPHABET.index(week[-1]) + 1, 6)
            taught = {f"{u} {lo}" for u, lo, _, _ in greek_catalog.ALPHABET[:taught_to]}
            for seed in range(10):
                lesson = cp.build_lesson("greek", "K-2", "en", salt, seed, day)
                for t in _tasks(lesson):
                    assert t.kind in ("letter_name", "letter_sound") and t.shown in taught


def test_lines_are_asked_only_from_grade_6_in_english_and_spanish_has_no_sounds():
    for language, band, locale, lesson in _all_lessons():
        kinds = {t.kind for t in _tasks(lesson)}
        if "line" in kinds:
            assert band in ("6-8", "9-12") and locale == "en"
        if locale == "es":
            assert "letter_sound" not in kinds
        if language == "latin":
            assert not kinds & {"letter_name", "letter_sound", "transliteration"}
        if band == "K-2" and language == "latin":
            assert kinds == {"meaning"}


def test_every_question_records_a_domain_its_band_may_record():
    grade = {"K-2": "1", "3-5": "4", "6-8": "7", "9-12": "10"}
    for language, band, locale, lesson in _all_lessons():
        for t in _tasks(lesson):
            assert cl.is_recordable(language, grade[band], t.domain), (language, band, t.domain)


def test_across_lessons_each_band_offers_more_than_one_kind_where_it_can():
    for language in cp.LANGUAGES:
        for band in BANDS:
            kinds = {t.kind for seed in range(20)
                     for t in _tasks(cp.build_lesson(language, band, "en", 1, seed, DAY))}
            # Latin before grade 6 has only words and terms to ask about.
            least = 1 if (language, band) in (("latin", "K-2"), ("latin", "3-5")) else 2
            assert len(kinds) >= least, (language, band, kinds)


def test_a_lesson_is_a_pure_function_of_its_inputs():
    a = cp.lesson_payload(cp.build_lesson("latin", "6-8", "en", 1, 7, DAY))
    assert a == cp.lesson_payload(cp.build_lesson("latin", "6-8", "en", 1, 7, DAY))
    assert a != cp.lesson_payload(cp.build_lesson("latin", "6-8", "en", 1, 8, DAY))


# ── The voice never says Greek ───────────────────────────────────────────

def test_nothing_the_voice_may_say_carries_greek_letters():
    for language, band, locale, lesson in _all_lessons():
        for t in _tasks(lesson):
            assert not any(cp.has_greek(str(v)) for v in t.say_args.values()), (t.kind, t.say_args)
            if t.kind != "line":
                assert not cp.has_greek(t.answer)
            assert not any(cp.has_greek(c) for c in t.choices)


def test_has_greek_is_not_vacuous():
    assert cp.has_greek("ἀγάπη") and cp.has_greek("Ω") and not cp.has_greek("agapē Caritas")


def test_your_turn_payloads_carry_no_answer():
    lesson = cp.lesson_payload(cp.build_lesson("greek", "3-5", "en", 1, 3, DAY))
    assert "answer" in lesson["watch"]
    assert all("answer" not in t for t in lesson["together"] + lesson["your_turn"])


def test_a_spoken_answer_counts_only_when_it_names_one_choice():
    task = cp.Task("meaning", "foundational_terms", "Caritas", "", "", "love, charity",
                   ["love, charity", "hope", "faith"], "meaning_latin", {"word": "Caritas"})
    assert cp.match_spoken(task, "Charity!") == "love, charity"
    assert cp.match_spoken(task, "hope") == "hope"
    assert cp.match_spoken(task, "light") is None
    line = cp.Task("line", "translation", "x", "", "r", "a", ["a", "b", "c"], "line_latin", {})
    assert cp.match_spoken(line, "a") is None


# ── The routes, over real HTTP ───────────────────────────────────────────

ADA, BEN, CAL, DOT, EVE = "Ada", "Ben", "Cal", "Dot", "Eve"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/classical.sqlite"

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
    k2_routes._progress.clear()
    k2_routes._rounds.clear()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        parent = {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}
        configs = [
            dict(student_name=ADA, grade="K", grade_stage="K-2", subjects=["greek", "latin"]),
            dict(student_name=BEN, grade="5", grade_stage="3-5", subjects=["latin"]),
            dict(student_name=CAL, grade="10", grade_stage="6-8", subjects=["greek", "latin"]),
            dict(student_name=DOT, grade="5", grade_stage="3-5", subjects=["latin"], practice_offers="off"),
            dict(student_name=EVE, grade="7", grade_stage="6-8", subjects=["history"]),
        ]
        r = c.post("/pod/configs", headers=parent, json={"configs": configs, "consent_notice_hash": consent.notice_hash()})
        assert r.status_code == 204, r.text

        def records(name, language):
            async def _q():
                async with factory() as s:
                    rows = (await s.execute(select(SkillActivityLog).where(
                        SkillActivityLog.student_name == name))).scalars().all()
                    prof = (await s.execute(select(MasteryProfile).where(
                        MasteryProfile.student_name == name, MasteryProfile.subject_area == language,
                    ))).scalar_one_or_none()
                    vector = None
                    if prof is not None:
                        vector = decrypt_json(prof.profile_enc, student_aad(
                            "mastery_profiles", "profile_enc", name, language), await student_keys.get_existing(s, name))
                    return [(row.subject_area, row.skill_id) for row in rows], prof, vector
            return c.portal.call(_q)

        yield c, parent, records
        main.app.dependency_overrides.pop(get_db, None)
    student_keys.clear_cache()


@pytest.fixture(autouse=True)
def _live_child(monkeypatch):
    from core import child_pin

    async def _live(_db, _auth):
        return True
    monkeypatch.setattr(child_pin, "token_is_live", _live)


def _child(name, **claims):
    return {"Authorization": "Bearer " + create_access_token({"sub": "child", "role": "child", "learner": name, **claims})}


def _lesson(c, h, name, language):
    return c.get(f"/classical-practice/{name}/{language}/lesson", headers=h)


def _answer(c, h, name, language, lesson_id, phase, index, **body):
    return c.post(f"/classical-practice/{name}/{language}/lessons/{lesson_id}/answers", headers=h,
                  json={"phase": phase, "index": index, **body})


def _server_task(name, language, lesson_id, phase, index):
    band, salt, seed, day, locale = routes.read_lesson_id(name, language, lesson_id)
    return cp.build_task(language, band, locale, salt, seed, day, phase, index)


def test_the_band_comes_from_the_saved_grade(ctx):
    c, parent, _ = ctx
    assert _lesson(c, parent, ADA, "greek").json()["band"] == "K-2"
    assert _lesson(c, parent, BEN, "latin").json()["band"] == "3-5"
    assert _lesson(c, parent, CAL, "greek").json()["band"] == "9-12"
    assert c.get(f"/classical-practice/{ADA}/greek/lesson?band=9-12", headers=parent).json()["band"] == "K-2"


@pytest.mark.parametrize("name,language", [(BEN, "greek"), (DOT, "latin"), (EVE, "latin"), ("Nobody", "latin")])
def test_no_round_without_the_subject_in_the_saved_plan_or_with_practice_off(ctx, name, language):
    c, parent, _ = ctx
    assert _lesson(c, parent, name, language).status_code == 404


def test_an_unknown_language_is_refused(ctx):
    c, parent, _ = ctx
    assert _lesson(c, parent, ADA, "hebrew").status_code == 422


def test_a_right_first_try_records_one_row_and_a_weighted_observation(ctx):
    c, parent, records = ctx
    lesson = _lesson(c, parent, BEN, "latin").json()
    task = _server_task(BEN, "latin", lesson["lesson_id"], "your_turn", 0)
    r = _answer(c, parent, BEN, "latin", lesson["lesson_id"], "your_turn", 0, choice=task.answer)
    assert r.json() == {"understood": True, "correct": True, "recorded": True}
    ledger, prof, vector = records(BEN, "latin")
    assert ledger == [("latin", task.domain)]
    assert prof.evidence_count == 0 and vector[task.domain] == pytest.approx(0.75)


def test_a_second_try_records_at_half_and_a_shown_answer_records_nothing(ctx):
    c, parent, records = ctx
    lesson = _lesson(c, parent, CAL, "greek").json()
    lid = lesson["lesson_id"]
    t0 = _server_task(CAL, "greek", lid, "your_turn", 0)
    wrong0 = next(x for x in t0.choices if x != t0.answer)
    assert _answer(c, parent, CAL, "greek", lid, "your_turn", 0, choice=wrong0).json()["tries_left"] == 1
    assert _answer(c, parent, CAL, "greek", lid, "your_turn", 0, choice=t0.answer).json()["recorded"] is True
    _, _, vector = records(CAL, "greek")
    assert vector[t0.domain] == pytest.approx(0.625)
    t1 = _server_task(CAL, "greek", lid, "your_turn", 1)
    wrong1 = next(x for x in t1.choices if x != t1.answer)
    _answer(c, parent, CAL, "greek", lid, "your_turn", 1, choice=wrong1)
    shown = _answer(c, parent, CAL, "greek", lid, "your_turn", 1, choice=wrong1).json()
    assert shown["reveal"] == {"choice": t1.answer}
    assert len(records(CAL, "greek")[0]) == 1


def test_together_shows_the_answer_on_a_miss_and_records_nothing(ctx):
    c, parent, records = ctx
    lesson = _lesson(c, parent, ADA, "greek").json()
    t = _server_task(ADA, "greek", lesson["lesson_id"], "together", 0)
    wrong = next(x for x in t.choices if x != t.answer)
    r = _answer(c, parent, ADA, "greek", lesson["lesson_id"], "together", 0, choice=wrong).json()
    assert r == {"understood": True, "correct": False, "reveal": {"choice": t.answer}}
    assert records(ADA, "greek")[0] == []


def test_one_recorded_round_per_language_per_sign_in(ctx):
    c, parent, records = ctx
    child = _child(CAL)
    for language in ("latin", "greek"):
        first = _lesson(c, child, CAL, language).json()
        for i in range(3):
            t = _server_task(CAL, language, first["lesson_id"], "your_turn", i)
            assert _answer(c, child, CAL, language, first["lesson_id"], "your_turn", i, choice=t.answer).json()["recorded"]
        second = _lesson(c, child, CAL, language).json()
        t = _server_task(CAL, language, second["lesson_id"], "your_turn", 0)
        r = _answer(c, child, CAL, language, second["lesson_id"], "your_turn", 0, choice=t.answer).json()
        assert r["practice_only"] is True and r["recorded"] is False
    assert len(records(CAL, "latin")[0]) == 6  # three Latin and three Greek rows in one ledger


def test_a_retry_records_once_and_off_choice_or_free_text_is_refused(ctx):
    c, parent, records = ctx
    lesson = _lesson(c, parent, BEN, "latin").json()
    t = _server_task(BEN, "latin", lesson["lesson_id"], "your_turn", 0)
    _answer(c, parent, BEN, "latin", lesson["lesson_id"], "your_turn", 0, choice=t.answer)
    again = _answer(c, parent, BEN, "latin", lesson["lesson_id"], "your_turn", 0, choice=t.answer).json()
    assert again["recorded"] is False and len(records(BEN, "latin")[0]) == 1
    assert _answer(c, parent, BEN, "latin", lesson["lesson_id"], "your_turn", 1, choice="made up").status_code == 422
    assert _answer(c, parent, BEN, "latin", lesson["lesson_id"], "your_turn", 1,
                   choice=t.answer, note="free text").status_code == 422


def test_a_forged_other_learners_or_other_languages_lesson_id_is_404(ctx):
    c, parent, _ = ctx
    lid = _lesson(c, parent, CAL, "latin").json()["lesson_id"]
    t = _server_task(CAL, "latin", lid, "your_turn", 0)
    assert _answer(c, parent, CAL, "greek", lid, "your_turn", 0, choice=t.answer).status_code == 404
    assert _answer(c, parent, BEN, "latin", lid, "your_turn", 0, choice=t.answer).status_code == 404
    forged = lid[:-4] + ("0000" if not lid.endswith("0000") else "1111")
    assert _answer(c, parent, CAL, "latin", forged, "your_turn", 0, choice=t.answer).status_code == 404


def test_a_sibling_cannot_reach_another_learners_round(ctx):
    c, _, _ = ctx
    assert _lesson(c, _child(BEN), CAL, "latin").status_code in (403, 404)


def test_the_payload_never_hands_the_voice_greek(ctx):
    c, parent, _ = ctx
    for name in (ADA, CAL):
        lesson = _lesson(c, parent, name, "greek").json()
        for t in [lesson["watch"], *lesson["together"], *lesson["your_turn"]]:
            assert not any(cp.has_greek(str(v)) for v in t["prompt"]["args"].values())
            assert cp.has_greek(t["shown"])


def test_a_spanish_sign_in_gets_spanish_meanings(ctx):
    c, _, _ = ctx
    lesson = _lesson(c, _child(BEN, locale="es"), BEN, "latin").json()
    spanish = set(cp.SPANISH_GLOSSES["latin"].values())
    for t in [lesson["watch"], *lesson["together"], *lesson["your_turn"]]:
        assert set(t["choices"]) <= spanish


def test_the_routes_use_the_learner_and_consent_guards():
    for fn in (routes.new_lesson, routes.answer):
        src = inspect.getsource(fn)
        assert "require_learner_access(auth, student_name, db)" in src
        assert "consent.require_collection(db, student_name)" in src
