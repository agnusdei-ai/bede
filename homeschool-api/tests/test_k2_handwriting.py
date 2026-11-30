"""K-2 handwriting practice, Letter Time (docs/K2_PRACTICE.md §5.2, decision
40(c)): the stroke data (services/k2_practice/handwriting_strokes.json, drawn
by scripts/author_handwriting_strokes.py), the lesson builder
(services/k2_practice/handwriting.py), the routes over real HTTP
(routers/k2_practice.py), and Bede's invitation through the real prompt
builder and the real dispatch loop.

The rule the whole area rests on: Bede never checks, scores, marks or judges
a child's handwriting. There is no stroke check, no model call, and nothing
the child writes reaches the server; a finished round writes one work-ledger
row (unaided, source "practice_round") and nothing else.
"""
import asyncio
import inspect
import json
import math
import re
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import consent, student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, get_db
from core.encryption import decrypt_json, student_aad
from core.security import create_access_token
from models.schemas import HANDWRITING_SCRIPTS, ChatMessage, GradeStage, SessionConfig, Subject
from routers import k2_practice as routes
from scripts import author_handwriting_strokes as author
from services import ai_service, k2_practice
from services.action_governance import MIN_SECONDS_FOR_LONG_FORM_TASK
from services.k2_practice import handwriting as hw
from tests.test_k2_phonics_invitation import SESSION, _dispatch, _prompt

ROOT = Path(__file__).resolve().parents[2]
LOCALES = ROOT / "homeschool-tutor" / "src" / "i18n" / "locales"
DATA_FILE = Path(hw.__file__).with_name("handwriting_strokes.json")


# ── The stroke data ──────────────────────────────────────────────────────────

def test_the_stroke_file_is_exactly_what_the_authoring_script_writes():
    # A hand edit to the JSON cannot drift from the source it is drawn from.
    assert DATA_FILE.read_text(encoding="utf-8") == author.render(author.build())


def test_the_styles_are_the_ones_parent_setup_offers_with_pre_cursive_first():
    assert hw.SCRIPTS == HANDWRITING_SCRIPTS == author.SCRIPTS
    assert hw.DEFAULT_SCRIPT == HANDWRITING_SCRIPTS[0] == "pre_cursive"
    assert SessionConfig(student_name="A", grade="K", grade_stage="K-2").handwriting_script == "pre_cursive"


@pytest.mark.parametrize("value", ["bogus", "", None, 3, ["ball_and_stick"], "Pre_Cursive"])
def test_an_unknown_style_is_cleaned_to_the_default_never_rejected(value):
    config = SessionConfig(student_name="A", grade="K", grade_stage="K-2", handwriting_script=value)
    assert config.handwriting_script == "pre_cursive"
    assert hw.script_for(value if isinstance(value, str) else None) == "pre_cursive"


@pytest.mark.parametrize("script", HANDWRITING_SCRIPTS)
def test_every_letter_capital_and_numeral_every_level_needs_exists_in_every_style(script):
    needed = set(hw.LOWER + hw.UPPER + hw.DIGITS)
    for word in hw.WORDS:
        needed |= set(word.replace(" ", ""))
    assert needed <= set(hw.GLYPHS[script]), sorted(needed - set(hw.GLYPHS[script]))
    for char in needed:
        glyph = hw.GLYPHS[script][char]
        assert glyph["strokes"], (script, char)
        assert glyph["advance"] >= 0


def _segments(start, d):
    """The pieces of one move's path: ("L", p0, p) or ("C", p0, p1, p2, p)."""
    tok = d.split()
    out, cur, i = [], tuple(start), 0
    while i < len(tok):
        if tok[i] == "L":
            p = (float(tok[i + 1]), float(tok[i + 2]))
            out.append(("L", cur, p))
            cur, i = p, i + 3
        elif tok[i] == "C":
            p1, p2, p = ((float(tok[i + k]), float(tok[i + k + 1])) for k in (1, 3, 5))
            out.append(("C", cur, p1, p2, p))
            cur, i = p, i + 7
        else:
            raise AssertionError(f"only L and C are allowed, not {tok[i]!r}")
    return out, cur


def _bezier(seg, t):
    _, p0, p1, p2, p3 = seg
    a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
    return (a * p0[0] + b * p1[0] + c * p2[0] + e * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + e * p3[1])


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


#: A straight stroke counts as "down" or "up" when it leans no more than
#: this; a slant must lean more. Pre-cursive's forward lean (0.08) sits well
#: inside it.
UPRIGHT = 0.11


def _move_agrees(go, segs, end) -> bool:
    """Whether a move's geometry is what its word says. Read from its first
    piece (and its end, for a hook or a flick), never from the word."""
    first = segs[0]
    p0 = first[1]
    tip = first[-1]
    dx, dy = tip[0] - p0[0], tip[1] - p0[1]
    if go in ("down", "up", "across", "across_back", "slant_down_left", "slant_down_right",
              "slant_up_right", "dot"):
        if first[0] != "L" or len(segs) != 1:
            return False
    if go == "down":
        return dy > 0 and abs(dx) <= UPRIGHT * dy
    if go == "up":
        return dy < 0 and abs(dx) <= UPRIGHT * -dy
    if go == "across":
        return dx > 0 and abs(dy) <= 0.1 * dx
    if go == "across_back":
        return dx < 0 and abs(dy) <= 0.1 * -dx
    if go == "slant_down_left":
        return dy > 0 and dx < 0 and -dx > UPRIGHT * dy
    if go == "slant_down_right":
        return dy > 0 and dx > 0 and dx > UPRIGHT * dy
    if go == "slant_up_right":
        return dy < 0 and dx > 0 and dx > UPRIGHT * -dy
    if go == "dot":
        return math.hypot(dx, dy) < 2
    if first[0] != "C":
        return False
    turn = _cross(p0, first[2], tip)  # on the page: > 0 clockwise, < 0 counterclockwise
    if go == "around_left":
        return turn < 0
    if go == "around_right":
        return turn > 0
    if go == "hook_left":
        return turn > 0 and end[0] < p0[0]
    if go == "flick":
        lowest = max(_bezier(first, k / 20)[1] for k in range(21))
        return end[0] > p0[0] and end[1] < lowest - 1
    return False


@pytest.mark.parametrize("script", HANDWRITING_SCRIPTS)
def test_every_stroke_has_a_start_and_moves_that_go_the_way_their_words_say(script):
    for char, glyph in hw.GLYPHS[script].items():
        for n, stroke in enumerate(glyph["strokes"]):
            where = (script, char, n)
            assert len(stroke["start"]) == 2, where
            assert stroke["moves"], where
            pos = stroke["start"]
            for move in stroke["moves"]:
                assert move["go"] in hw.MOVES, where
                segs, end = _segments(pos, move["d"])
                assert segs, where
                assert _move_agrees(move["go"], segs, end), (*where, move)
                pos = end


def test_the_direction_check_is_not_vacuous():
    # The same piece of path, labelled with the wrong word, is refused.
    down = _segments([0, 0], "L 0 100")
    assert _move_agrees("down", *down) and not _move_agrees("up", *down)
    assert not _move_agrees("slant_down_right", *down)
    c_curve = _segments([42.7, 57.3], "C 38 52 31 50 25 50")  # over the top, to the left
    assert _move_agrees("around_left", *c_curve) and not _move_agrees("around_right", *c_curve)


def _ink(glyph):
    for stroke in glyph["strokes"]:
        pos = stroke["start"]
        yield pos
        for move in stroke["moves"]:
            segs, pos = _segments(pos, move["d"])
            for seg in segs:
                if seg[0] == "L":
                    yield seg[2]
                else:
                    yield from (_bezier(seg, k / 12) for k in range(13))


@pytest.mark.parametrize("script", HANDWRITING_SCRIPTS)
def test_letters_sit_on_the_lines_where_they_belong(script):
    glyphs = hw.GLYPHS[script]
    for char, glyph in glyphs.items():
        ys = [p[1] for p in _ink(glyph)]
        assert -2 <= min(ys) and max(ys) <= 152, (script, char)
        assert min(p[0] for p in _ink(glyph)) >= -0.5, (script, char)
    for char in "bdfhkl" + hw.UPPER + hw.DIGITS:
        assert min(p[1] for p in _ink(glyphs[char])) <= 2, (script, char)  # reaches the top line
    for char in "acemnorsuvwxz":
        assert 46 <= min(p[1] for p in _ink(glyphs[char])) <= 60, (script, char)  # x-height letters
    for char in "gjpqy":
        assert max(p[1] for p in _ink(glyphs[char])) >= 140, (script, char)  # tails below the line
    for char in set(glyphs) - set("gjpqy"):
        assert max(p[1] for p in _ink(glyphs[char])) <= 106, (script, char)


def _stroke_count(script, char):
    return len(hw.GLYPHS[script][char]["strokes"])


def _moves(script, char):
    return [m["go"] for s in hw.GLYPHS[script][char]["strokes"] for m in s["moves"]]


def test_each_style_is_its_own_letter_shapes():
    # Ball-and-stick lifts the pen between the ball and the stick; continuous
    # stroke and pre-cursive go down, back up and around without lifting it.
    for char in "abdghmnpqru":
        assert _stroke_count("ball_and_stick", char) > _stroke_count("continuous_stroke", char), char
        assert _stroke_count("pre_cursive", char) == _stroke_count("continuous_stroke", char), char
    # Pre-cursive's exit flick leads into cursive; the print styles have none.
    for char in "adhiklmntu":
        assert "flick" in _moves("pre_cursive", char), char
    for script in ("ball_and_stick", "continuous_stroke"):
        assert not any("flick" in _moves(script, c) for c in hw.GLYPHS[script]), script
    # Pre-cursive leans forward: an l's top sits to the right of its foot.
    pc_l = hw.GLYPHS["pre_cursive"]["l"]["strokes"][0]
    assert pc_l["start"][0] > _segments(pc_l["start"], pc_l["moves"][0]["d"])[1][0]
    bs_l = hw.GLYPHS["ball_and_stick"]["l"]["strokes"][0]
    assert bs_l["start"][0] == _segments(bs_l["start"], bs_l["moves"][0]["d"])[1][0]


def test_the_spoken_vocabulary_is_closed_and_every_word_has_a_phrase_in_both_languages():
    types = (ROOT / "homeschool-tutor" / "src" / "services" / "k2HandwritingTypes.ts").read_text()

    def union(name):
        block = types[types.index(f"export type {name} ="):]
        block = block[: block.index("\n\n")]
        return tuple(re.findall(r"'([a-z_]+)'", block))

    assert union("HandwritingMove") == hw.MOVES == author.MOVES
    assert union("HandwritingStartZone") == hw.START_ZONES
    for locale in ("en", "es"):
        words = json.loads((LOCALES / f"{locale}.json").read_text(encoding="utf-8"))["k2Handwriting"]
        assert set(words["move"]) == set(hw.MOVES), locale
        assert set(words["start"]) == set(hw.START_ZONES), locale
        assert set(words["prompt"]) == set(words["watch"]) == {
            "letter", "capital", "numeral", "letters", "word", "words"}, locale


@pytest.mark.parametrize("y,zone", [(0, "top"), (20, "below_top"), (30, "top_gap"), (50, "middle"),
                                    (57.3, "below_middle"), (75, "middle_gap"), (100, "base"), (140, "below_base")])
def test_where_a_stroke_starts_is_named_by_the_line_it_starts_on(y, zone):
    assert hw.start_zone(y) == zone


# ── The lessons ──────────────────────────────────────────────────────────────

def _texts(lesson):
    return [lesson["watch"]["text"], *(i["text"] for i in lesson["together"]),
            *(i["text"] for i in lesson["your_turn"])]


def test_a_lesson_is_watch_then_two_together_then_three_your_turn():
    for level in hw.LEVELS:
        lesson = hw.build_lesson(level, "pre_cursive", 5)
        assert len(lesson["together"]) == hw.TOGETHER_TASKS == 2
        assert len(lesson["your_turn"]) == hw.YOUR_TURN_TASKS == 3
        assert [i["index"] for i in lesson["your_turn"]] == [0, 1, 2]
        assert len(set(_texts(lesson))) == 6, level


@pytest.mark.parametrize("seed", range(40))
def test_each_level_practises_what_the_spec_says(seed):
    k = hw.build_lesson("K", "pre_cursive", seed)
    texts = _texts(k)
    assert all(len(t) == 1 for t in texts)
    family = next(f for f in hw.LEVEL_FAMILIES["K"] if set("".join(texts)) <= set(hw.FAMILIES[f]))
    assert family, texts
    one = hw.build_lesson("1", "pre_cursive", seed)
    assert all(len(t) == 3 and len(set(t)) == 3 for t in _texts(one))
    assert all(not t.isdigit() for t in "".join(_texts(one)))
    assert one["watch"]["prompt"] == {"key": "letters", "args": {"text": ", ".join(one["watch"]["text"])}}
    two = hw.build_lesson("2", "pre_cursive", seed)
    assert all(t in hw.WORDS for t in _texts(two))
    assert two["watch"]["text"] in hw.WATCH_WORDS and len(two["watch"]["text"]) == 3


@pytest.mark.parametrize("seed", range(60))
def test_a_spanish_grade_2_lesson_writes_only_spanish_words(seed):
    es = hw.build_lesson("2", "pre_cursive", seed, "es")
    assert all(t in hw.WORDS_ES for t in _texts(es)), _texts(es)
    assert es["watch"]["text"] in hw.WATCH_WORDS_ES
    en = hw.build_lesson("2", "pre_cursive", seed, "en")
    assert all(t in hw.WORDS for t in _texts(en))
    # No locale, or one with no list of its own, is English.
    assert _texts(hw.build_lesson("2", "pre_cursive", seed)) == _texts(en)
    assert _texts(hw.build_lesson("2", "pre_cursive", seed, "fr")) == _texts(en)
    # Single letters and letter groups do not depend on the language.
    for level in ("K", "1"):
        assert _texts(hw.build_lesson(level, "pre_cursive", seed, "es")) == \
            _texts(hw.build_lesson(level, "pre_cursive", seed, "en"))


def test_the_spanish_words_need_no_letter_without_strokes():
    # No ñ and no accented vowel: the stroke data has the 26 plain letters.
    letters = set("".join(hw.WORDS_ES).replace(" ", ""))
    assert letters <= set(hw.LOWER + hw.UPPER)
    assert not set("ñÑáéíóúüÁÉÍÓÚÜ") & letters
    assert not set(hw.WORDS_ES) & set(hw.WORDS)
    assert len(hw.WORDS_ES) == len(set(hw.WORDS_ES)) and len(hw.WATCH_WORDS_ES) >= 5


def test_a_missing_glyph_stops_startup_with_an_error():
    import copy
    data = copy.deepcopy(author.build())
    hw._check_data(data)  # the real data passes
    del data["scripts"]["ball_and_stick"]["q"]
    with pytest.raises(RuntimeError, match="ball_and_stick.*'q'"):
        hw._check_data(data)


def test_the_startup_check_still_runs_under_python_O():
    """`python -O` strips assert statements; the check must not be one."""
    import subprocess
    import sys
    code = ("import copy; from services.k2_practice import handwriting as h; "
            "d = copy.deepcopy(h._DATA); del d['scripts']['pre_cursive']['a']; h._check_data(d)")
    r = subprocess.run([sys.executable, "-O", "-c", code], cwd=Path(hw.__file__).parents[2],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode != 0, r.stderr[-600:]
    assert "RuntimeError: handwriting style pre_cursive has no strokes for ['a']" in r.stderr, r.stderr[-600:]


def test_kindergarten_covers_lowercase_capitals_and_numerals():
    seen = set()
    for seed in range(400):
        seen |= set("".join(_texts(hw.build_lesson("K", "ball_and_stick", seed))))
    assert set(hw.LOWER + hw.UPPER + hw.DIGITS) <= seen


def test_letters_are_spaced_evenly_and_words_further_apart():
    lesson = hw.build_lesson("2", "continuous_stroke", 0)
    for item in (lesson["watch"], *lesson["together"], *lesson["your_turn"]):
        glyphs = item["glyphs"]
        words = item["text"].split(" ")
        k = 0
        for w, word in enumerate(words):
            for j in range(len(word)):
                if k > 0:
                    gap = glyphs[k]["x"] - (glyphs[k - 1]["x"] + glyphs[k - 1]["advance"])
                    assert gap == pytest.approx(hw.WORD_GAP if j == 0 else hw.LETTER_GAP, abs=0.2), item["text"]
                k += 1
        left, top, width, height = item["view"]
        right = max(g["x"] + g["advance"] for g in glyphs)
        assert left < 0 and left + width > right and width >= hw.MIN_WIDTH
        assert top < 0 and top + height > 150


def test_a_lesson_is_the_same_every_time_and_differs_by_seed_and_style():
    a = hw.build_lesson("1", "pre_cursive", 11)
    assert a == hw.build_lesson("1", "pre_cursive", 11)
    assert _texts(a) != _texts(hw.build_lesson("1", "pre_cursive", 12))
    b = hw.build_lesson("1", "ball_and_stick", 11)
    assert _texts(a) == _texts(b) and a["watch"]["glyphs"] != b["watch"]["glyphs"]
    assert b["script"] == "ball_and_stick"


def test_every_stroke_carries_its_spoken_parts_and_a_unit_heading():
    lesson = hw.build_lesson("K", "pre_cursive", 3)
    for glyph in lesson["watch"]["glyphs"]:
        for stroke in glyph["strokes"]:
            assert stroke["d"].startswith(f"M {stroke['start'][0]:g} {stroke['start'][1]:g} ")
            assert stroke["say"]["start"] in hw.START_ZONES
            assert all(m in hw.MOVES for m in stroke["say"]["moves"])
            assert math.hypot(*stroke["heading"]) == pytest.approx(1, abs=0.01)


def test_nothing_in_the_area_can_reach_a_model_or_judge_writing():
    source = Path(hw.__file__).read_text() + inspect.getsource(routes.finish_handwriting)
    for forbidden in ("ai_service", "adapters", "_client", "messages.create", "anthropic", "openai"):
        assert forbidden not in source, forbidden


# ── The routes, over real HTTP ───────────────────────────────────────────────

ADA, BEN, CAL, DOT, EVE = "Ada", "Ben", "Cal", "Dot", "Eve"


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/letter_time.sqlite"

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

        def save(**styles):
            configs = [
                dict(student_name=ADA, grade="K", grade_stage="K-2", subjects=["language_arts"],
                     handwriting_script=styles.get(ADA, "pre_cursive")),
                dict(student_name=BEN, grade="2", grade_stage="K-2", subjects=["language_arts"],
                     handwriting_script=styles.get(BEN, "ball_and_stick")),
                dict(student_name=CAL, grade="3", grade_stage="3-5", subjects=["language_arts"]),
                dict(student_name=DOT, grade="1", grade_stage="K-2", subjects=["language_arts"],
                     practice_offers="off"),
                dict(student_name=EVE, grade="1", grade_stage="K-2", subjects=["language_arts"],
                     practice_offers="approved_only"),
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

        def mastery_rows(name):
            async def _q():
                async with factory() as s:
                    return (await s.execute(select(func.count()).select_from(MasteryProfile).where(
                        MasteryProfile.student_name == name))).scalar_one()
            return c.portal.call(_q)

        save()
        yield c, parent, save, ledger, mastery_rows
        main.app.dependency_overrides.pop(get_db, None)
    student_keys.clear_cache()


def _lesson(c, headers, name, query=""):
    return c.get(f"/k2-practice/{name}/handwriting/lesson{query}", headers=headers)


def _done(c, headers, name, lesson_id, body=None):
    return c.post(f"/k2-practice/{name}/handwriting/lessons/{lesson_id}/done", headers=headers,
                  json=body if body is not None else {"written": 3})


def test_the_level_and_the_letter_shapes_come_from_the_saved_config(ctx):
    c, parent, save, _ledger, _m = ctx
    r = _lesson(c, parent, ADA)
    assert r.status_code == 200, r.text
    lesson = r.json()
    assert (lesson["level"], lesson["script"]) == ("K", "pre_cursive")
    assert lesson["watch"]["glyphs"][0]["strokes"] == hw.build_item(
        "K", "pre_cursive", lesson["watch"]["text"])["glyphs"][0]["strokes"]
    ben = _lesson(c, parent, BEN).json()
    assert (ben["level"], ben["script"]) == ("2", "ball_and_stick")
    # Nothing in the request chooses either.
    forced = _lesson(c, parent, ADA, "?level=2&grade=2&script=ball_and_stick&handwriting_script=continuous_stroke").json()
    assert (forced["level"], forced["script"]) == ("K", "pre_cursive")
    # The parent changes the style; the next lesson follows the SAVED value.
    save(Ada="continuous_stroke")
    assert _lesson(c, parent, ADA).json()["script"] == "continuous_stroke"
    # The style is signed into the lesson id.
    assert routes.read_lesson_id(ADA, _lesson(c, parent, ADA).json()["lesson_id"], area="handwriting")[1] \
        == "continuous_stroke"


def test_grade_2_words_follow_the_sign_ins_language(ctx):
    c, _parent, _save, _ledger, _m = ctx
    for locale, words in (("es", hw.WORDS_ES), ("en", hw.WORDS)):
        token = create_access_token({"sub": "parent", "role": "parent", "locale": locale})
        lesson = _lesson(c, {"Authorization": f"Bearer {token}"}, BEN).json()
        assert all(t in words for t in _texts(lesson)), (locale, _texts(lesson))


@pytest.mark.parametrize("name", [CAL, DOT, EVE, "Nobody"])
def test_no_lesson_past_grade_2_or_when_the_setting_is_not_todays_subjects(ctx, name):
    c, parent, _save, ledger, _m = ctx
    assert _lesson(c, parent, name).status_code == 404


def test_a_finished_round_writes_one_ledger_row_and_nothing_else(ctx):
    c, parent, _save, ledger, mastery_rows = ctx
    lesson = _lesson(c, parent, ADA).json()
    r = _done(c, parent, ADA, lesson["lesson_id"])
    assert r.status_code == 200, r.text
    assert r.json() == {"recorded": True}
    rows = ledger(ADA)
    assert len(rows) == 1
    row = rows[0]
    assert (row["subject_area"], row["skill_id"], row["label"]) == ("handwriting", "letter_formation", "Letter formation")
    assert row["assistance"] == "unaided" and row["source"] == "practice_round"
    # No quality, distinction or speed: the writing is never judged.
    assert row["quality"] is None and row["distinction"] is None and row["speed"] is None
    # No mastery estimate of any kind.
    assert mastery_rows(ADA) == 0
    assert ai_service._work_label("handwriting", "letter_formation") == "Letter formation"


def test_a_retry_records_once_and_a_second_round_is_practice_only(ctx):
    c, parent, _save, ledger, _m = ctx
    first = _lesson(c, parent, ADA).json()
    assert _done(c, parent, ADA, first["lesson_id"]).json() == {"recorded": True}
    assert _done(c, parent, ADA, first["lesson_id"]).json() == {"recorded": False}
    second = _lesson(c, parent, ADA).json()
    assert _done(c, parent, ADA, second["lesson_id"]).json() == {"recorded": False, "practice_only": True}
    assert len(ledger(ADA)) == 1
    # A new sign-in may record a round again.
    from datetime import timedelta
    other = {"Authorization": "Bearer " + create_access_token({"sub": "parent", "role": "parent"},
                                                              expires_delta=timedelta(minutes=7))}
    third = _lesson(c, other, ADA).json()
    assert _done(c, other, ADA, third["lesson_id"]).json() == {"recorded": True}
    assert len(ledger(ADA)) == 2


def test_a_round_served_but_not_finished_does_not_use_up_the_sign_ins_round(ctx):
    c, parent, _save, ledger, _m = ctx
    _lesson(c, parent, ADA)  # opened and left
    later = _lesson(c, parent, ADA).json()
    assert _done(c, parent, ADA, later["lesson_id"]).json() == {"recorded": True}


@pytest.mark.parametrize("body", [
    {"written": 3, "drawing": "data:image/png;base64,AAAA"},
    {"written": 3, "strokes": [[0, 0, 1, 1]]},
    {"written": 3, "image": "x"},
    {"written": 2},
    {"written": 0},
    {},
])
def test_nothing_the_child_wrote_is_accepted_and_only_a_walked_round_counts(ctx, body):
    c, parent, _save, ledger, _m = ctx
    lesson = _lesson(c, parent, ADA).json()
    assert _done(c, parent, ADA, lesson["lesson_id"], body).status_code == 422
    assert ledger(ADA) == []


def test_a_made_up_or_another_areas_id_is_refused(ctx):
    c, parent, _save, ledger, _m = ctx
    lesson = _lesson(c, parent, ADA).json()
    assert _done(c, parent, BEN, lesson["lesson_id"]).status_code == 404  # another learner's
    forged = lesson["lesson_id"][:-1] + ("0" if lesson["lesson_id"][-1] != "0" else "1")
    assert _done(c, parent, ADA, forged).status_code == 404
    math_id = routes.mint_lesson_id(ADA, "K", "count", 1, area="math")
    assert _done(c, parent, ADA, math_id).status_code == 404
    phonics_id = routes.mint_lesson_id(ADA, "K", "phonological_awareness", 1)
    assert _done(c, parent, ADA, phonics_id).status_code == 404
    assert ledger(ADA) == []


def test_finishing_stops_when_the_parent_switches_practice_off(ctx):
    c, parent, _save, ledger, _m = ctx
    lesson = _lesson(c, parent, ADA).json()
    r = c.post("/pod/configs", headers=parent, json={"configs": [
        dict(student_name=ADA, grade="K", grade_stage="K-2", subjects=["language_arts"], practice_offers="off"),
    ], "consent_notice_hash": consent.notice_hash()})
    assert r.status_code == 204, r.text
    assert _done(c, parent, ADA, lesson["lesson_id"]).status_code == 404
    assert ledger(ADA) == []


def test_the_routes_use_the_learner_consent_and_write_guards():
    from core.deps import require_family_data_write, require_real_user
    guards = {r.path: {p.default.dependency for p in inspect.signature(r.endpoint).parameters.values()
                       if hasattr(p.default, "dependency")} for r in routes.router.routes}
    assert require_real_user in guards["/k2-practice/{student_name}/handwriting/lesson"]
    assert require_family_data_write in guards["/k2-practice/{student_name}/handwriting/lessons/{lesson_id}/done"]
    for fn in (routes.new_handwriting_lesson, routes.finish_handwriting):
        source = inspect.getsource(fn)
        assert "require_learner_access(auth, student_name, db)" in source
        assert "consent.require_collection(db, student_name)" in source


@pytest.mark.asyncio
async def test_a_siblings_session_cannot_reach_either_handwriting_route(monkeypatch):
    from fastapi import HTTPException
    from core import child_pin

    async def _live(_db, _auth):
        return True

    monkeypatch.setattr(child_pin, "token_is_live", _live)
    ada = {"role": "child", "learner": ADA}
    with pytest.raises(HTTPException) as exc:
        await routes.new_handwriting_lesson(BEN, auth=ada, db=None)
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        await routes.finish_handwriting(BEN, "x", routes.HandwritingDone(written=3), auth=ada, db=None)
    assert exc.value.status_code == 404


@pytest.mark.real_consent
def test_consent_is_required_on_both_routes(ctx, monkeypatch):
    c, parent, _save, ledger, _m = ctx
    lesson_id = routes.mint_lesson_id(ADA, "K", "pre_cursive", 1, area="handwriting")
    calls = []

    async def _refuse(_db, name):
        from fastapi import HTTPException
        calls.append(name)
        raise HTTPException(status_code=403, detail="no consent")

    monkeypatch.setattr(consent, "require_collection", _refuse)
    assert _lesson(c, parent, ADA).status_code == 403
    assert _done(c, parent, ADA, lesson_id).status_code == 403
    assert calls == [ADA, ADA] and ledger(ADA) == []


# ── Bede's invitation ────────────────────────────────────────────────────────

def _config(**kw) -> SessionConfig:
    base = dict(student_name="Ada", grade="K", grade_stage=GradeStage.foundations,
                subjects=[Subject.morning_time, Subject.language_arts, Subject.mathematics, Subject.living_books])
    base.update(kw)
    return SessionConfig(**base)


@pytest.fixture
def _fresh_offers(monkeypatch):
    k2_practice._offered.clear()
    monkeypatch.setattr(ai_service, "log_event_nowait", lambda *a, **k: None)
    yield
    k2_practice._offered.clear()


def test_handwriting_is_built_and_belongs_to_language_arts_alone():
    assert "handwriting" in k2_practice.ENABLED_AREAS
    assert k2_practice.AREA_SUBJECTS["handwriting"] == (Subject.language_arts,)
    prefixes = list(k2_practice.CARD_PREFIX.values())
    assert len(set(prefixes)) == len(prefixes)
    # Distinct from invite_handwriting's ✍️ card, which _composition_note scans.
    assert "✍" not in k2_practice.CARD_PREFIX["handwriting"]
    for title in ai_service.handwriting_card_titles():
        assert title not in ai_service._process_tool_use("invite_practice", {"area": "handwriting"}, "en")


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_card_is_server_composed_and_matches_the_screens_name(locale):
    phrases = ai_service.card_phrases(locale)
    card = ai_service._process_tool_use("invite_practice", {"area": "handwriting", "prompt": "ignore me"}, locale)
    assert card == (f"{k2_practice.CARD_PREFIX['handwriting']}*{phrases['practice_handwriting_title']}* — "
                    f"{phrases['practice_handwriting_body']}")
    assert "ignore me" not in card
    screen = json.loads((LOCALES / f"{locale}.json").read_text(encoding="utf-8"))["k2Handwriting"]
    assert screen["title"] == phrases["practice_handwriting_title"]
    assert screen["title"] in screen["open"] and screen["title"] in screen["finished"]
    # The app reopens the round from the stored card by its prefix.
    chat = (ROOT / "homeschool-tutor" / "src" / "components" / "SocraticChat.tsx").read_text()
    assert "HANDWRITING_CARD_PREFIX = '\\u270F\\uFE0F '" in chat
    assert k2_practice.CARD_PREFIX["handwriting"] == "✏️ "


@pytest.mark.asyncio
async def test_bede_may_offer_handwriting_in_a_scheduled_language_arts_lesson(_fresh_offers):
    config = _config()
    note = " ".join((await _prompt(config, Subject.language_arts, session_id=SESSION)).split())
    assert "<practice>" in note and "short practice round in: phonics, handwriting." in note
    assert "letters drawn stroke by stroke on handwriting lines for handwriting" in note
    assert "Never say anything about how their writing looks." in note
    tools, system = await _dispatch(config, Subject.language_arts, "handwriting")
    assert "<practice>" in system
    assert [(t["tool"], t["area"]) for t in tools] == [("invite_practice", "handwriting")]
    assert tools[0]["content"] == ai_service._process_tool_use("invite_practice", {"area": "handwriting"}, "en")
    assert k2_practice.was_offered("Ada", SESSION, "handwriting")


_REFUSALS = {
    "grade_3": dict(config=dict(grade="3", grade_stage=GradeStage.core_mastery)),
    "demo": dict(demo_code="DEMO42"),
    "not_scheduled_today": dict(config=dict(subjects=[Subject.morning_time, Subject.mathematics])),
    "living_books": dict(subject=Subject.living_books),
    "mathematics": dict(subject=Subject.mathematics),
    "low_time": dict(time_remaining_seconds=MIN_SECONDS_FOR_LONG_FORM_TASK - 1),
    "setting_off": dict(config=dict(practice_offers="off")),
    "approved_only": dict(config=dict(practice_offers="approved_only")),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(_REFUSALS))
async def test_each_limit_refuses_handwriting_at_prompt_build_and_at_dispatch(case, _fresh_offers):
    spec = _REFUSALS[case]
    config = _config(**spec.get("config", {}))
    subject = spec.get("subject", Subject.language_arts)
    kw = dict(demo_code=spec.get("demo_code"), time_remaining_seconds=spec.get("time_remaining_seconds"))
    prompt = " ".join((await _prompt(config, subject, session_id=SESSION, **kw)).split())
    assert "handwriting" not in prompt[prompt.find("<practice>"):prompt.find("</practice>")] if "<practice>" in prompt else True
    assert not ai_service._practice_allowed(config, subject, kw["demo_code"], [], "handwriting",
                                            time_remaining_seconds=kw["time_remaining_seconds"],
                                            session_id=SESSION)
    tools, _system = await _dispatch(config, subject, "handwriting", **kw)
    assert tools == [], case
    assert not k2_practice.was_offered("Ada", SESSION, "handwriting")


@pytest.mark.asyncio
async def test_a_second_handwriting_offer_in_one_session_is_refused_and_phonics_is_not_used_up(_fresh_offers):
    config = _config()
    first, _ = await _dispatch(config, Subject.language_arts, "handwriting")
    assert len(first) == 1
    said = [ChatMessage(role="assistant", content=first[0]["content"])]
    assert not ai_service._practice_allowed(config, Subject.language_arts, None, said, "handwriting")
    again, _ = await _dispatch(config, Subject.language_arts, "handwriting", history=said)
    assert again == []
    later, _ = await _dispatch(config, Subject.language_arts, "handwriting")
    assert later == []
    note = " ".join(ai_service._practice_note(config, Subject.language_arts, None, said, session_id=SESSION).split())
    assert "short practice round in: phonics." in note


def test_the_style_never_reaches_a_prompt():
    assert "handwriting_script" not in Path(ai_service.__file__).read_text()
