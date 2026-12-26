"""K-2 map-reading practice (services/map_practice.py, routers/map_practice.py).

Maps are drawn and checked by code; nothing a model writes reaches one, no
free text is taken from the child, and finished practice is a work-ledger
event with no score behind it.
"""
import inspect
import math
import json

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, StudentConfig
from core.encryption import encrypt_json
from models.schemas import ChatMessage, GradeStage, SessionConfig, Subject
from routers import map_practice as routes
from routers.pod import _config_aad
from services import ai_service, map_practice as maps, tool_registry
from services.action_governance import LONG_FORM_TOOLS

PARENT = {"role": "parent"}


def _every_task():
    for level in maps.LEVELS:
        for skill in maps.SKILLS[level]:
            for seed in range(120):
                for phase in maps.PHASES:
                    for index in range(maps._PHASE_COUNT[phase]):
                        yield level, skill, seed, phase, index, maps.build_task(level, skill, seed, phase, index)


def test_no_seed_leaves_a_lesson_without_enough_choices():
    """A target in a corner, with a likely mistake equal to the answer, once
    left two wrong choices and failed the whole lesson (grades 6-8, about one
    in a hundred)."""
    for level in maps.LEVELS:
        for skill in maps.SKILLS[level]:
            for seed in range(2000):
                maps.build_lesson(level, seed, skill)


# ── The levels stay distinct ─────────────────────────────────────────────────

def test_each_level_has_its_own_skills_and_shares_none():
    assert set(maps.SKILLS) == set(maps.LEVELS) == {"K", "1", "2", "3", "6", "9"}
    assert maps.K2_LEVELS == ("K", "1", "2") and maps.UPPER_LEVELS == ("3", "6", "9")
    assert all(len(maps.SKILLS[level]) == 3 for level in maps.K2_LEVELS)
    seen = [s for level in maps.LEVELS for s in maps.SKILLS[level]]
    assert len(seen) == len(set(seen)) == 20
    assert set(seen) == set(maps.SKILL_LABELS) == set(maps._BUILDERS)
    assert maps.UPPER_SKILLS == tuple(s for level in maps.UPPER_LEVELS for s in maps.SKILLS[level])


@pytest.mark.parametrize("grade,level", [("K", "K"), ("k", "K"), ("1", "1"), ("2", "2")])
def test_k_to_2_get_their_own_level(grade, level):
    assert maps.level_for_grade(grade) == level


@pytest.mark.parametrize("grade,level", [
    ("3", "3"), ("4", "3"), ("5", "3"), ("6", "6"), ("7", "6"), ("8", "6"),
    ("9", "9"), ("10", "9"), ("11", "9"), ("12", "9"), (" 10 ", "9"),
])
def test_grades_3_to_12_practise_at_their_band(grade, level):
    assert maps.level_for_grade(grade) == level and maps.is_upper_level(level)


@pytest.mark.parametrize("grade", ["", "Pre-K", "13", "0", "kindergarten"])
def test_no_level_for_an_unknown_grade(grade):
    assert maps.level_for_grade(grade) is None


def test_a_requested_skill_from_another_level_is_ignored():
    assert maps.skill_for("K", 0, "grid_squares") in maps.SKILLS["K"]
    assert maps.skill_for("2", 0, "grid_squares") == "grid_squares"
    assert maps.skill_for("3", 0, "bearings") in maps.SKILLS["3"]
    with pytest.raises(ValueError):
        maps.build_task("K", "grid_squares", 1, "your_turn", 0)
    with pytest.raises(ValueError):
        maps.build_task("6", "ratio_scale", 1, "your_turn", 0)


def test_the_abstract_parts_stay_out_of_k_and_1():
    """Grid labels and water belong to grade 2; K is a picture, not a symbol
    map; scale, number grids and latitude and longitude never reach K-2."""
    for level, skill, _seed, _phase, _index, task in _every_task():
        scene = task.scene
        if level in ("K", "1"):
            assert not scene.grid_labels and not scene.water, skill
        assert (scene.style == "picture") == (level == "K"), skill
        assert scene.cols <= {"K": 4, "1": 4, "2": 5, "3": 6, "6": 7, "9": 7}[level]
        if level in maps.K2_LEVELS:
            assert scene.scale is None and not scene.col_labels and not scene.lat_lines, skill
            assert set(scene.public()) == {"cols", "rows", "style", "items", "water", "path",
                                           "compass", "grid_labels", "key"}
            assert scene.compass != "eight"


def test_each_upper_level_carries_only_its_own_tools():
    """Grades 3-5 get letter grids, a scale bar and a key; latitude and
    longitude start at grades 6-8; ratio scales and coordinates across the
    equator and the prime meridian are grades 9-12's."""
    for level, skill, _seed, _phase, _index, task in _every_task():
        scene = task.scene
        if level not in maps.UPPER_LEVELS:
            continue
        has_latlong = bool(scene.lat_lines)
        assert has_latlong == (skill in ("latitude_longitude", "world_coordinates")), skill
        if scene.scale is not None:
            assert ("ratio" in scene.scale) == (level == "9"), skill
            assert skill in ("scale_distance", "route_distance", "ratio_scale"), skill
        if skill == "latitude_longitude":
            lats, lons = scene.lat_lines, scene.lon_lines
            assert all(x >= 0 for x in lats) or all(x <= 0 for x in lats)
            assert all(x >= 0 for x in lons) or all(x <= 0 for x in lons)
            assert {abs(a - b) for a, b in zip(lats, lats[1:])} == {10}
        if skill == "world_coordinates":
            assert min(scene.lat_lines) < 0 < max(scene.lat_lines)
            assert min(scene.lon_lines) < 0 < max(scene.lon_lines)
            assert {abs(a - b) for a, b in zip(scene.lon_lines, scene.lon_lines[1:])} == {15}


# ── Drawn and checked by code ────────────────────────────────────────────────

def test_every_task_is_well_formed_and_has_exactly_the_answer_it_claims():
    for level, skill, seed, phase, index, task in _every_task():
        scene, where = task.scene, (level, skill, seed, phase, index)
        cells = [c for _, c in scene.items]
        assert len(cells) == len(set(cells)), where
        assert all(scene.inside(c) for c in cells + scene.water + scene.path), where
        assert all(symbol in maps.SYMBOLS for symbol, _ in scene.items), where
        assert not set(cells) & set(scene.water), where
        if task.answer_kind == "tap":
            assert task.accept_cells and all(scene.inside(c) for c in task.accept_cells), where
            assert task.is_right(cell=min(task.accept_cells))
            wrong = [c for c in maps._all_cells(scene.cols, scene.rows) if c not in task.accept_cells]
            assert wrong and not task.is_right(cell=wrong[0]), where
        elif task.answer_kind == "choice":
            assert task.accept_choice in task.choices and len(set(task.choices)) == len(task.choices), where
            assert [c for c in task.choices if task.is_right(choice=c)] == [task.accept_choice]
        else:
            assert len({json.dumps(o.public()) for o in task.options}) == 3, where
            assert task.accept_choice in {"0", "1", "2"}


def test_the_computed_answer_is_the_true_one():
    """Recompute each answer a second, independent way from the drawn scene."""
    for level, skill, seed, phase, index, task in _every_task():
        scene, args = task.scene, task.prompt_args
        if task.prompt_key == "direction_tap":
            ref = scene.where(args["reference"])
            line = maps._line(scene, ref, args["direction"])
            assert [c for c in line if scene.at(c)] == list(task.accept_cells)
        elif task.prompt_key == "direction_choice":
            (rc, rr), (tc, tr) = scene.where(args["reference"]), scene.where(args["thing"])
            truth = "north" if tr < rr else "south" if tr > rr else "east" if tc > rc else "west"
            assert task.accept_choice == truth and (tc == rc or tr == rr)
        elif task.prompt_key == "position_choice":
            (rc, rr), (tc, tr) = scene.where(args["reference"]), scene.where(args["thing"])
            truth = "above" if tr < rr else "below" if tr > rr else "right_of" if tc > rc else "left_of"
            assert task.accept_choice == truth
        elif task.prompt_key == "next_to_tap":
            rc, rr = scene.where(args["reference"])
            touching = [c for _, c in scene.items if max(abs(c[0] - rc), abs(c[1] - rr)) == 1]
            assert touching == list(task.accept_cells)
        elif task.prompt_key == "walk_tap":
            c, r = scene.where(args["start"])
            for direction, steps in ((args["first"], args["first_steps"]), (args["second"], args["second_steps"])):
                dc, dr = maps._STEP[direction]
                c, r = c + dc * steps, r + dr * steps
            assert task.accept_cells == {(c, r)}
        elif task.prompt_key == "square_tap":
            assert {maps.cell_label(c) for c in task.accept_cells} == {args["square"]}
        elif task.prompt_key == "square_choice":
            assert task.accept_choice == maps.cell_label(scene.where(args["thing"]))
        elif task.prompt_key == "ground_choice":
            assert (task.accept_choice == "water") == (tuple(task.marked) in scene.water)
        elif task.prompt_key == "ground_tap":
            assert all((c in scene.water) == (args["ground"] == "water") for c in task.accept_cells)
        elif task.prompt_key == "path_end_tap":
            assert task.accept_cells == {c for s, c in scene.items if s != "gate" and
                                         any(abs(c[0] - p[0]) + abs(c[1] - p[1]) == 1 for p in scene.path[-1:])}
        elif task.prompt_key == "birds_eye_match":
            right = task.options[int(task.accept_choice)]
            assert tuple(s for s, _ in sorted(right.items, key=lambda i: i[1][0])) == task.side_view
            others = [o for i, o in enumerate(task.options) if str(i) != task.accept_choice]
            assert all(tuple(s for s, _ in sorted(o.items, key=lambda i: i[1][0])) != task.side_view for o in others)
        elif level in maps.UPPER_LEVELS:
            _check_upper(task)


# Independent recomputation for grades 3-12: geometry from the drawn scene
# (math.atan2, plain arithmetic), never the module's own helpers.
_COMPASS8 = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
HANDLED_KEYS = set()


def _bearing(frm, to):
    """Degrees clockwise from north, from one square to another (rows grow southward)."""
    dx, dy = to[0] - frm[0], to[1] - frm[1]
    return round(math.degrees(math.atan2(dx, -dy))) % 360


def _three_figure(b):
    return f"{b % 360:03d}°"


def _check_upper(task):
    scene, args, key = task.scene, task.prompt_args, task.prompt_key
    HANDLED_KEYS.add(key)
    if key in ("direction8_tap", "bearing_tap", "back_bearing_tap"):
        ref = scene.where(args["reference"])
        if key == "direction8_tap":
            want = 45 * _COMPASS8.index(args["direction"])
            hits = {c for s, c in scene.items if c != ref and _bearing(ref, c) == want}
        elif key == "bearing_tap":
            hits = {c for s, c in scene.items if c != ref and _three_figure(_bearing(ref, c)) == args["bearing"]}
        else:
            # The thing FROM which the house lies on the given bearing.
            hits = {c for s, c in scene.items if c != ref and _three_figure(_bearing(c, ref)) == args["bearing"]}
        assert hits == set(task.accept_cells) and len(hits) == 1, (key, args)
    elif key in ("direction8_choice", "bearing_choice", "back_bearing_choice"):
        ref, thing = scene.where(args["reference"]), scene.where(args["thing"])
        dx, dy = thing[0] - ref[0], thing[1] - ref[1]
        assert dx == 0 or dy == 0 or abs(dx) == abs(dy), "not on one of the eight lines"
        out = _bearing(ref, thing)
        if key == "direction8_choice":
            assert task.accept_choice == _COMPASS8[out // 45] and len(task.choices) == 8
        elif key == "bearing_choice":
            assert task.accept_choice == _three_figure(out)
        else:
            assert args["bearing"] == _three_figure(out)
            assert task.accept_choice == _three_figure(_bearing(thing, ref))
    elif key == "square_contents_choice":
        col, row = maps.COLUMN_LETTERS.index(args["square"][0]), int(args["square"][1:]) - 1
        assert scene.at((col, row)) == task.accept_choice
        assert all(any(s == c for s, _ in scene.items) for c in task.choices)
    elif key in ("scale_distance_choice", "ratio_distance_choice"):
        (ac, ar), (bc, br) = scene.where(args["thing"]), scene.where(args["reference"])
        assert ac == bc or ar == br
        squares = abs(ac - bc) + abs(ar - br)
        if key == "scale_distance_choice":
            truth = f"{squares * scene.scale['per_square']} {scene.scale['unit']}"
        else:
            cm = squares * scene.scale["square_cm"] * scene.scale["ratio"]
            assert cm % 100_000 == 0
            truth = f"{cm // 100_000} km"
        assert task.accept_choice == truth
    elif key == "key_count_choice":
        assert task.accept_choice == str(sum(1 for s, _ in scene.items if s == args["thing"]))
        assert scene.key
    elif key in ("grid_ref_tap", "grid_ref_choice"):
        # Eastings grow eastward, northings grow northward (up the page).
        assert [int(x) for x in scene.col_labels] == sorted(int(x) for x in scene.col_labels)
        assert [int(x) for x in scene.row_labels] == sorted((int(x) for x in scene.row_labels), reverse=True)
        refs = {scene.col_labels[c] + scene.row_labels[r]: (c, r) for c, r in maps._all_cells(scene.cols, scene.rows)}
        if key == "grid_ref_tap":
            assert task.accept_cells == {refs[args["ref"]]}
        else:
            assert refs[task.accept_choice] == scene.where(args["thing"])
    elif key in ("latlong_tap", "latlong_choice"):
        if key == "latlong_tap":
            (cell,) = task.accept_cells
            assert (scene.lat_lines[cell[1]], scene.lon_lines[cell[0]]) == (args["lat"], args["lon"])
        else:
            col, row = scene.where(args["thing"])
            assert task.accept_choice == f"ll:{scene.lat_lines[row]}:{scene.lon_lines[col]}"
            assert all(c.startswith("ll:") for c in task.choices)
    elif key == "route_distance_choice":
        start, end = scene.where(args["start"]), scene.where(args["thing"])
        walk = [start, *scene.path, end]
        assert all(abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 for a, b in zip(walk, walk[1:])), "path is unbroken"
        assert task.accept_choice == f"{(len(walk) - 1) * scene.scale['per_square']} {scene.scale['unit']}"
    elif key == "latitude_difference_choice":
        (_, ar), (_, br) = scene.where(args["thing"]), scene.where(args["reference"])
        assert task.accept_choice == f"{abs(scene.lat_lines[ar] - scene.lat_lines[br])}°"
    elif key == "square_tap" and scene.cols == 6:
        assert {maps.cell_label(c) for c in task.accept_cells} == {args["square"]}
    elif key == "square_choice" and scene.cols == 6:
        assert task.accept_choice == maps.cell_label(scene.where(args["thing"]))
    else:
        raise AssertionError(f"no independent check for {key}")
    if task.answer_kind == "choice" and key not in ("direction8_choice",):
        assert len(task.choices) == 4, (key, task.choices)


def test_every_upper_prompt_key_has_an_independent_check():
    for level in maps.UPPER_LEVELS:
        for skill in maps.SKILLS[level]:
            for seed in range(60):
                _check_upper(maps.build_task(level, skill, seed, "your_turn", 0))
    assert HANDLED_KEYS >= {
        "direction8_tap", "direction8_choice", "bearing_tap", "bearing_choice", "back_bearing_tap",
        "back_bearing_choice", "square_contents_choice", "scale_distance_choice", "ratio_distance_choice",
        "key_count_choice", "grid_ref_tap", "grid_ref_choice", "latlong_tap", "latlong_choice",
        "route_distance_choice", "latitude_difference_choice",
    }


def test_a_lesson_is_the_same_every_time_and_differs_by_seed():
    assert maps.build_lesson("1", 7) == maps.build_lesson("1", 7)
    assert maps.build_lesson("1", 7, "four_directions") != maps.build_lesson("1", 8, "four_directions")


def test_your_turn_carries_no_hints_and_no_answers():
    for level in maps.LEVELS:
        for skill in maps.SKILLS[level]:
            lesson = maps.build_lesson(level, 3, skill)
            assert "answer" in lesson["watch"]
            for task in lesson["together"] + lesson["your_turn"]:
                assert not {"answer", "accept_cells", "accept_choice", "reveal"} & set(task)
            for task in lesson["your_turn"]:
                assert "guide_cells" not in task
                assert task["scene"]["compass"] != "labeled"
    together = maps.build_lesson("1", 3, "four_directions")["together"]
    assert all(t["scene"]["compass"] == "labeled" for t in together)


def test_nothing_in_a_lesson_names_a_real_place_or_asks_where_a_child_lives():
    blob = json.dumps([maps.build_lesson(level, seed, skill)
                       for level in maps.LEVELS for skill in maps.SKILLS[level] for seed in range(5)]).lower()
    for word in ("street", "address", "town", "city", "school", "neighbo", "zip", "country", "capital"):
        assert word not in blob
    # Latitude and longitude are a grades 6-12 practice grid; K-2 never meets them.
    k2 = json.dumps([maps.build_lesson(level, seed, skill)
                     for level in maps.K2_LEVELS for skill in maps.SKILLS[level] for seed in range(5)]).lower()
    for word in ("latitude", "longitude", "lat_lines", "scale"):
        assert word not in k2
    # Every symbol on every map, at every level, is one of the closed farm set.
    for level in maps.LEVELS:
        for skill in maps.SKILLS[level]:
            lesson = maps.build_lesson(level, 2, skill)
            for task in [lesson["watch"], *lesson["together"], *lesson["your_turn"]]:
                assert {i["symbol"] for i in task["scene"]["items"]} <= set(maps.SYMBOLS)
    source = inspect.getsource(maps).lower()
    assert "anthropic" not in source and "_client" not in source and "import ai_service" not in source


# ── Spoken answers ───────────────────────────────────────────────────────────

def test_a_spoken_word_matches_only_one_of_the_tasks_own_choices():
    task = next(t for *_, t in _every_task() if t.prompt_key == "direction_choice")
    assert maps.match_spoken(task, "East!") == "east"
    assert maps.match_spoken(task, "es al norte") == "north"
    assert maps.match_spoken(task, "north or south") is None
    assert maps.match_spoken(task, "I live on Elm Street") is None
    tap = next(t for *_, t in _every_task() if t.answer_kind == "tap")
    assert maps.match_spoken(tap, "east") is None


# ── Routes ───────────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        for name, grade, stage in (("Ada", "K", "K-2"), ("Ben", "2", "K-2"), ("Cal", "5", "3-5")):
            key = await student_keys.get_or_create(session, name)
            config = SessionConfig(student_name=name, grade=grade, grade_stage=stage)
            session.add(StudentConfig(student_name=name, config_enc=encrypt_json(
                config.model_dump(), _config_aad(name), key)))
        await session.commit()
        routes._progress.clear()
        yield session
    await engine.dispose()


async def _ledger(db, name):
    return (await db.execute(select(func.count()).select_from(SkillActivityLog).where(
        SkillActivityLog.student_name == name))).scalar_one()


def _right(task):
    return ({"cell": min(task.accept_cells)} if task.answer_kind == "tap" else {"choice": task.accept_choice})


def _wrong(task):
    if task.answer_kind == "tap":
        return {"cell": next(c for c in maps._all_cells(task.scene.cols, task.scene.rows)
                             if c not in task.accept_cells)}
    pool = task.choices or ("0", "1", "2")
    return {"choice": next(c for c in pool if c != task.accept_choice)}


async def _send(db, name, lesson, phase, index, **answer):
    return await routes.answer(name, lesson["lesson_id"],
                               routes.MapAnswer(phase=phase, index=index, **answer), auth=PARENT, db=db)


def _task(name, lesson, phase, index):
    level, skill, seed = routes.read_lesson_id(name, lesson["lesson_id"])
    return maps.build_task(level, skill, seed, phase, index)


@pytest.mark.asyncio
async def test_the_level_comes_from_the_saved_grade(db):
    assert (await routes.new_lesson("Ada", auth=PARENT, db=db))["level"] == "K"
    ben = await routes.new_lesson("Ben", skill="position_words", auth=PARENT, db=db)
    assert ben["level"] == "2" and ben["skill"] in maps.SKILLS["2"]
    cal = await routes.new_lesson("Cal", skill="position_words", auth=PARENT, db=db)
    assert cal["level"] == "3" and cal["skill"] in maps.SKILLS["3"]
    with pytest.raises(HTTPException) as exc:
        await routes.new_lesson("Nobody", auth=PARENT, db=db)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_together_shows_the_answer_on_a_miss_and_records_nothing(db):
    lesson = await routes.new_lesson("Ada", auth=PARENT, db=db)
    task = _task("Ada", lesson, "together", 0)
    miss = await _send(db, "Ada", lesson, "together", 0, **_wrong(task))
    assert miss["correct"] is False and miss["reveal"] == task.reveal()
    assert (await _send(db, "Ada", lesson, "together", 0, **_right(task)))["correct"] is True
    assert await _ledger(db, "Ada") == 0


@pytest.mark.asyncio
async def test_your_turn_records_one_ledger_row_once_and_no_score(db):
    lesson = await routes.new_lesson("Ben", auth=PARENT, db=db)
    task = _task("Ben", lesson, "your_turn", 0)
    first = await _send(db, "Ben", lesson, "your_turn", 0, **_right(task))
    again = await _send(db, "Ben", lesson, "your_turn", 0, **_right(task))
    assert first == {"understood": True, "correct": True, "recorded": True}
    assert again["correct"] is True and again["recorded"] is False
    assert await _ledger(db, "Ben") == 1
    row = (await db.execute(select(SkillActivityLog))).scalar_one()
    assert (row.subject_area, row.skill_id) == ("map_skills", lesson["skill"])
    assert (await db.execute(select(func.count()).select_from(MasteryProfile))).scalar_one() == 0
    assert ai_service._work_label("map_skills", lesson["skill"]) == maps.SKILL_LABELS[lesson["skill"]]


@pytest.mark.asyncio
async def test_two_misses_show_the_answer_and_are_not_recorded_as_done(db):
    lesson = await routes.new_lesson("Ada", auth=PARENT, db=db)
    task = _task("Ada", lesson, "your_turn", 1)
    one = await _send(db, "Ada", lesson, "your_turn", 1, **_wrong(task))
    assert one == {"understood": True, "correct": False, "tries_left": 1} and "reveal" not in one
    two = await _send(db, "Ada", lesson, "your_turn", 1, **_wrong(task))
    assert two["tries_left"] == 0 and two["reveal"] == task.reveal()
    after = await _send(db, "Ada", lesson, "your_turn", 1, **_right(task))
    assert after["correct"] is True and after["recorded"] is False
    assert await _ledger(db, "Ada") == 0


@pytest.mark.asyncio
async def test_a_spoken_answer_that_is_not_understood_is_not_a_miss(db):
    lesson = await routes.new_lesson("Ben", skill="land_and_water", auth=PARENT, db=db)
    for index in range(maps.YOUR_TURN_TASKS):
        if _task("Ben", lesson, "your_turn", index).answer_kind != "choice":
            continue
        unclear = await _send(db, "Ben", lesson, "your_turn", index, spoken="um, I live near a lake house")
        assert unclear == {"understood": False, "correct": False}
        assert routes._progress.get(("Ben", lesson["lesson_id"]), {"misses": {}})["misses"] == {}


@pytest.mark.asyncio
async def test_a_lesson_id_is_bound_to_its_learner_and_cannot_be_made_up(db):
    lesson = await routes.new_lesson("Ada", auth=PARENT, db=db)
    task = _task("Ada", lesson, "your_turn", 0)
    level, _skill, seed = routes.read_lesson_id("Ada", lesson["lesson_id"])
    forged = lesson["lesson_id"].rsplit("-", 1)[0] + "-" + "0" * 20
    other_skill = lesson["lesson_id"].replace(f"{level}-", f"{level}x-", 1)
    for name, lesson_id in (("Ben", lesson["lesson_id"]), ("Ada", forged), ("Ada", other_skill), ("Ada", "junk")):
        with pytest.raises(HTTPException) as exc:
            await routes.answer(name, lesson_id, routes.MapAnswer(phase="your_turn", index=0, **_right(task)),
                                auth=PARENT, db=db)
        assert exc.value.status_code == 404
    assert seed >= 0 and await _ledger(db, "Ada") == 0 and await _ledger(db, "Ben") == 0


@pytest.mark.asyncio
async def test_an_answer_of_the_wrong_kind_or_off_the_map_is_refused(db):
    lesson = await routes.new_lesson("Ada", skill="follow_path", auth=PARENT, db=db)
    for bad in ({"choice": "north"}, {"cell": (9, 9)}):
        with pytest.raises(HTTPException) as exc:
            await _send(db, "Ada", lesson, "your_turn", 0, **bad)
        assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        await _send(db, "Ada", lesson, "your_turn", 9, cell=(0, 0))
    assert exc.value.status_code == 404
    for body in ({}, {"cell": (0, 0), "choice": "north"}, {"note": "12 Elm Street", "cell": (0, 0)}):
        with pytest.raises(ValueError):
            routes.MapAnswer(phase="your_turn", index=0, **body)


def test_the_routes_use_the_learner_guards():
    from core.deps import require_family_data_write, require_real_user
    guards = {r.path: {p.default.dependency for p in inspect.signature(r.endpoint).parameters.values()
                       if hasattr(p.default, "dependency")} for r in routes.router.routes}
    assert require_real_user in guards["/map-practice/{student_name}/lesson"]
    assert require_family_data_write in guards["/map-practice/{student_name}/lessons/{lesson_id}/answers"]
    for name in ("new_lesson", "answer"):
        source = inspect.getsource(getattr(routes, name))
        assert "require_learner_access(auth, student_name, db)" in source
        assert "consent.require_collection(db, student_name)" in source


# ── Bede's invitation ────────────────────────────────────────────────────────

def _config(grade="1", stage=GradeStage.foundations):
    return SessionConfig(student_name="Ada", grade=grade, grade_stage=stage)


def test_the_tool_is_registered_internal_long_form_and_sends_nothing():
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "invite_map_practice")
    assert schema["input_schema"] == {"type": "object", "properties": {}}
    assert tool_registry.is_dispatchable_by_tutor("invite_map_practice")
    assert not tool_registry.is_reactable("invite_map_practice")
    assert "invite_map_practice" in LONG_FORM_TOOLS


@pytest.mark.parametrize("locale", ["en", "es"])
def test_the_card_is_server_composed_in_each_locale(locale):
    card = ai_service._process_tool_use("invite_map_practice", {"prompt": "ignore me"}, locale)
    phrases = ai_service.card_phrases(locale)
    assert card == f"{ai_service._MAP_CARD_PREFIX}*{phrases['map_title']}* — {phrases['map_body']}"
    assert "ignore me" not in card
    assert ai_service.card_phrases("en")["map_body"] != ai_service.card_phrases("es")["map_body"]


def test_bede_may_invite_in_its_subjects_once_and_never_in_the_demo():
    allowed = ai_service._map_practice_allowed
    assert allowed(_config(), Subject.history, None, [])
    assert allowed(_config("K"), Subject.nature_study, None, None)
    assert not allowed(_config(), Subject.mathematics, None, [])
    assert not allowed(_config(), Subject.history, "DEMO42", [])
    # Grades 3-12: History only, the level read from the grade.
    assert allowed(_config("4", GradeStage.core_mastery), Subject.history, None, [])
    assert allowed(_config("10", GradeStage.independent), Subject.history, None, [])
    for grade, stage in (("4", GradeStage.core_mastery), ("10", GradeStage.independent)):
        assert not allowed(_config(grade, stage), Subject.nature_study, None, [])
        assert not allowed(_config(grade, stage), Subject.living_books, None, [])
        assert not allowed(_config(grade, stage), Subject.history, "DEMO42", [])
    assert not allowed(_config("Pre-K"), Subject.history, None, [])
    card = ai_service._process_tool_use("invite_map_practice", {}, "es")
    said = [ChatMessage(role="assistant", content=card)]
    assert not allowed(_config(), Subject.history, None, said)
    assert ai_service._map_practice_note(_config(), Subject.history, None, said) == ""
    note = ai_service._map_practice_note(_config(), Subject.history, None, [])
    assert "invite_map_practice" in note and "Never ask where the child lives" in note


@pytest.mark.asyncio
async def test_the_note_reaches_the_real_subject_prompt_only_when_allowed():
    yes = await ai_service._build_subject_prompt(_config(), Subject.history)
    no_demo = await ai_service._build_subject_prompt(_config(), Subject.history, demo_code="DEMO42")
    older = await ai_service._build_subject_prompt(_config("5", GradeStage.core_mastery), Subject.history)
    older_nature = await ai_service._build_subject_prompt(_config("5", GradeStage.core_mastery), Subject.nature_study)
    upper = await ai_service._build_subject_prompt(_config("11", GradeStage.independent), Subject.history)
    upper_demo = await ai_service._build_subject_prompt(
        _config("11", GradeStage.independent), Subject.history, demo_code="DEMO42")
    assert "<map_practice>" in yes and "home geography" in yes
    assert "<map_practice>" not in no_demo
    for prompt in (older, upper):
        assert "<map_practice>" in prompt and "home geography" not in prompt
        assert "Never ask where the learner lives" in prompt
    assert "<map_practice>" not in older_nature and "<map_practice>" not in upper_demo


def test_the_dispatch_loop_checks_the_gate_before_showing_the_card():
    source = inspect.getsource(ai_service.stream_tutor_response)
    assert 'tc["name"] == "invite_map_practice" and not _map_practice_allowed(' in source
