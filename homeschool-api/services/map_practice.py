"""Map-reading practice, K-12, drawn and checked by code.

Charlotte Mason's "home geography" for K-2: maps of places a child knows,
with position and direction words. Three early levels, kept distinct on
purpose:

    K   position words, a map as a picture from above, following a path
    1   symbols and a key, the four directions, placing things on a map
    2   the compass rose, grid squares, land and water

The abstract parts (scale, latitude and longitude) are left out of K-2,
which is too early for them. From grade 3 the same Watch, Together, Your
turn routine carries on into the map skills those grades are ready for
(owner direction 2026-12-08), three more levels, each a band of grades:

    3   grades 3-5    letter-number grid references, the eight directions,
                      a scale bar and distance, reading a key
    6   grades 6-8    four-figure grid references (eastings then
                      northings), compass bearings, distance along a route,
                      latitude and longitude in one hemisphere
    9   grades 9-12   bearings and back bearings, ratio scales (1:50,000),
                      latitude and longitude across the equator and the
                      prime meridian

Rules this module holds:

1. **Maps are drawn by code, never by a model.** Every scene is built here
   from a closed set of symbols, and every answer is computed here. No model
   output reaches a map, and no real place is ever named or drawn: a
   latitude and longitude grid is a practice grid of numbered lines with
   the same farm symbols on it, not a map of anywhere. Real geography facts
   stay in lessons, from the sourced visual-aid catalog.
2. **Nothing about where a child lives.** No task asks for a street, a town
   or a neighbourhood, and no free text is accepted: an answer is a tapped
   square, one of the offered choices, or a spoken word matched to one of
   those choices.
3. **K-2: no mastery score.** Completed K-2 practice goes in the work ledger
   only (services/diagnostic/activity.py), as an event, exactly as before.
   **Grades 3-12 are measured**: a right "Your turn" answer is a ledger row
   and a weighted observation for that skill in the geography estimate
   (services/diagnostic/geography.py), under the K-2 practice rounds' own
   rules (see routers/map_practice.py).

Everything is a pure function of (level, skill, seed), so a lesson is never
stored: the routes rebuild the same lesson to check an answer.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Optional

# ── Closed vocabularies ──────────────────────────────────────────────────────

#: Everything a practice map can show. The frontend draws exactly these.
SYMBOLS = ("house", "tree", "pond", "gate", "well", "barn", "bridge", "rock", "flower", "bench")

#: The K-2 levels (home geography, recorded in the work ledger only) and the
#: grades 3-12 levels (recorded in the geography estimate as well).
K2_LEVELS = ("K", "1", "2")
UPPER_LEVELS = ("3", "6", "9")
LEVELS = K2_LEVELS + UPPER_LEVELS

#: Which level each grade 3-12 practises at.
_GRADE_LEVEL = {
    "3": "3", "4": "3", "5": "3",
    "6": "6", "7": "6", "8": "6",
    "9": "9", "10": "9", "11": "9", "12": "9",
}

#: Each level's skills, in teaching order. A level never borrows another
#: level's skill: that is what keeps the levels distinct.
SKILLS: dict[str, tuple[str, ...]] = {
    "K": ("position_words", "birds_eye", "follow_path"),
    "1": ("symbols_and_key", "four_directions", "place_on_map"),
    "2": ("compass_rose", "grid_squares", "land_and_water"),
    "3": ("grid_references", "eight_directions", "scale_distance", "map_key"),
    "6": ("four_figure_references", "bearings", "route_distance", "latitude_longitude"),
    "9": ("back_bearings", "ratio_scale", "world_coordinates"),
}

#: Every grades 3-12 skill, in order: the geography estimate's domains.
UPPER_SKILLS: tuple[str, ...] = tuple(s for level in UPPER_LEVELS for s in SKILLS[level])

#: What a parent reads in the work ledger.
SKILL_LABELS: dict[str, str] = {
    "position_words": "Map skills: position words",
    "birds_eye": "Map skills: a map is a picture from above",
    "follow_path": "Map skills: following a path",
    "symbols_and_key": "Map skills: symbols and a key",
    "four_directions": "Map skills: north, south, east and west",
    "place_on_map": "Map skills: placing things on a map",
    "compass_rose": "Map skills: using a compass rose",
    "grid_squares": "Map skills: finding a grid square",
    "land_and_water": "Map skills: land and water",
    "grid_references": "Map skills: letter and number grid references",
    "eight_directions": "Map skills: the eight compass directions",
    "scale_distance": "Map skills: using a scale bar to find a distance",
    "map_key": "Map skills: reading a map key",
    "four_figure_references": "Map skills: four-figure grid references",
    "bearings": "Map skills: compass bearings",
    "route_distance": "Map skills: distance along a route",
    "latitude_longitude": "Map skills: latitude and longitude",
    "back_bearings": "Map skills: bearings and back bearings",
    "ratio_scale": "Map skills: ratio scales",
    "world_coordinates": "Map skills: latitude and longitude across the equator and prime meridian",
}

#: K-2 practice is a ledger event under this area; grades 3-12 record under
#: the geography estimate's own area (services/diagnostic/geography.py).
LEDGER_SUBJECT_AREA = "map_skills"
UPPER_LEDGER_SUBJECT_AREA = "geography"

DIRECTIONS = ("north", "south", "east", "west")
_STEP = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}
POSITIONS = ("above", "below", "left_of", "right_of")
_POSITION_STEP = {"above": (0, -1), "below": (0, 1), "left_of": (-1, 0), "right_of": (1, 0)}
GROUND = ("land", "water")
COLUMN_LETTERS = "ABCDEFGH"

#: The eight directions, clockwise from north, and their bearings.
DIRECTIONS8 = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
_STEP8 = {
    "north": (0, -1), "northeast": (1, -1), "east": (1, 0), "southeast": (1, 1),
    "south": (0, 1), "southwest": (-1, 1), "west": (-1, 0), "northwest": (-1, -1),
}
BEARING = {d: 45 * i for i, d in enumerate(DIRECTIONS8)}

TOGETHER_TASKS = 2
YOUR_TURN_TASKS = 3

#: Words a child may say for a choice, per locale. Matching is whole-word and
#: only ever resolves to one of the task's own choices.
_SPOKEN = {
    "north": ("north", "norte"), "south": ("south", "sur"),
    "east": ("east", "este"), "west": ("west", "oeste"),
    "above": ("above", "over", "arriba", "encima"),
    "below": ("below", "under", "abajo", "debajo"),
    "left_of": ("left", "izquierda"), "right_of": ("right", "derecha"),
    "land": ("land", "tierra"), "water": ("water", "agua"),
    "house": ("house", "casa"), "tree": ("tree", "arbol", "árbol"),
    "pond": ("pond", "estanque"), "gate": ("gate", "puerta", "reja"),
    "well": ("well", "pozo"), "barn": ("barn", "granero"),
    "bridge": ("bridge", "puente"), "rock": ("rock", "roca", "piedra"),
    "flower": ("flower", "flor"), "bench": ("bench", "banca", "banco"),
    "northeast": ("northeast", "noreste", "nordeste"), "southeast": ("southeast", "sureste", "sudeste"),
    "southwest": ("southwest", "suroeste", "sudoeste"), "northwest": ("northwest", "noroeste"),
}

Cell = tuple[int, int]


def level_for_grade(grade: str) -> Optional[str]:
    """The practice level for a grade (K, 1 and 2 their own; grades 3-12 a
    band each), or None for anything unrecognised."""
    g = (grade or "").strip().upper()
    if g in K2_LEVELS:
        return g
    return _GRADE_LEVEL.get(g)


def is_upper_level(level: Optional[str]) -> bool:
    """Whether a level is one of grades 3-12's, which are measured."""
    return level in UPPER_LEVELS


def cell_label(cell: Cell) -> str:
    """'B2' for column 1, row 1. Letters run west to east, numbers north to south."""
    return f"{COLUMN_LETTERS[cell[0]]}{cell[1] + 1}"


# ── Scene and task ───────────────────────────────────────────────────────────

@dataclass
class Scene:
    cols: int
    rows: int
    items: list[tuple[str, Cell]] = field(default_factory=list)
    water: list[Cell] = field(default_factory=list)
    path: list[Cell] = field(default_factory=list)
    #: "none", "north_only" (an arrow marked N), "labeled" (N, S, E, W) or
    #: "eight" (the eight points, grades 3-12 Together only).
    compass: str = "none"
    grid_labels: bool = False
    key: bool = False
    #: "picture" for K (a picture seen from above), "map" for every other level.
    style: str = "map"
    #: Grades 3-12 only. Numbers written along the columns (west to east) and
    #: rows (north to south) in place of letters: eastings and northings.
    col_labels: tuple[str, ...] = ()
    row_labels: tuple[str, ...] = ()
    #: Grades 6-12 only. The longitude of each column and latitude of each
    #: row in whole degrees (east and north positive). The screen writes the
    #: hemisphere letter in the child's language.
    lon_lines: tuple[int, ...] = ()
    lat_lines: tuple[int, ...] = ()
    #: Grades 3-12 only. {"per_square": 100, "unit": "m"} (a scale bar) or
    #: {"ratio": 50000, "square_cm": 2} (a ratio scale and the size of a square).
    scale: Optional[dict] = None

    def at(self, cell: Cell) -> Optional[str]:
        return next((s for s, c in self.items if c == cell), None)

    def where(self, symbol: str) -> Cell:
        return next(c for s, c in self.items if s == symbol)

    def inside(self, cell: Cell) -> bool:
        return 0 <= cell[0] < self.cols and 0 <= cell[1] < self.rows

    def public(self) -> dict:
        out = {
            "cols": self.cols, "rows": self.rows, "style": self.style,
            "items": [{"symbol": s, "col": c[0], "row": c[1]} for s, c in self.items],
            "water": [list(c) for c in self.water],
            "path": [list(c) for c in self.path],
            "compass": self.compass, "grid_labels": self.grid_labels, "key": self.key,
        }
        # Sent only when set, so a K-2 lesson is exactly what it always was.
        if self.col_labels:
            out["col_labels"], out["row_labels"] = list(self.col_labels), list(self.row_labels)
        if self.lon_lines:
            out["lon_lines"], out["lat_lines"] = list(self.lon_lines), list(self.lat_lines)
        if self.scale is not None:
            out["scale"] = dict(self.scale)
        return out


@dataclass
class Task:
    scene: Scene
    prompt_key: str
    prompt_args: dict
    #: "tap" (a square), "choice" (one of `choices`) or "scene_choice" (one
    #: of `options`, each a small map).
    answer_kind: str
    choices: tuple[str, ...] = ()
    options: tuple[Scene, ...] = ()
    #: Squares that are right, for a tap. One square for most tasks.
    accept_cells: frozenset = frozenset()
    #: The right choice, or the right option's index as a string.
    accept_choice: Optional[str] = None
    #: A side view shown above the options (birds_eye only): symbols left to right.
    side_view: tuple[str, ...] = ()
    #: Squares softly marked in Together only. Never sent in Your turn.
    guide_cells: tuple[Cell, ...] = ()
    #: One square the question is about, ringed in every phase.
    marked: Optional[Cell] = None

    def is_right(self, *, cell: Optional[Cell] = None, choice: Optional[str] = None) -> bool:
        if self.answer_kind == "tap":
            return cell is not None and tuple(cell) in self.accept_cells
        return choice is not None and choice == self.accept_choice

    def reveal(self) -> dict:
        """The answer, for showing after a miss. Deterministic."""
        if self.answer_kind == "tap":
            return {"cell": list(min(self.accept_cells))}
        return {"choice": self.accept_choice}

    def public(self, phase: str, index: int) -> dict:
        out = {
            "phase": phase, "index": index, "scene": self.scene.public(),
            "prompt": {"key": self.prompt_key, "args": self.prompt_args},
            "answer_kind": self.answer_kind,
        }
        if self.choices:
            out["choices"] = list(self.choices)
        if self.options:
            out["options"] = [o.public() for o in self.options]
        if self.side_view:
            out["side_view"] = list(self.side_view)
        if self.marked is not None:
            out["marked"] = list(self.marked)
        if phase == "together" and self.guide_cells:
            out["guide_cells"] = [list(c) for c in self.guide_cells]
        return out


# ── Building blocks ──────────────────────────────────────────────────────────

def _all_cells(cols: int, rows: int) -> list[Cell]:
    return [(c, r) for r in range(rows) for c in range(cols)]


def _scatter(rng: random.Random, scene: Scene, symbols: list[str], avoid: set) -> None:
    free = [c for c in _all_cells(scene.cols, scene.rows)
            if c not in avoid and scene.at(c) is None and c not in scene.water]
    rng.shuffle(free)
    for symbol, cell in zip(symbols, free, strict=False):  # more free cells than symbols is normal
        scene.items.append((symbol, cell))


def _line(scene: Scene, start: Cell, direction: str) -> list[Cell]:
    """Squares from `start` (not included) to the edge, going `direction`."""
    dc, dr = _STEP[direction]
    out, cur = [], (start[0] + dc, start[1] + dr)
    while scene.inside(cur):
        out.append(cur)
        cur = (cur[0] + dc, cur[1] + dr)
    return out


def _pick(rng: random.Random, pool, n: int, exclude=()) -> list:
    choices = [p for p in pool if p not in exclude]
    rng.shuffle(choices)
    return choices[:n]


def _with_hints(scene: Scene, phase: str, *, labeled_compass: bool = False, eight: bool = False) -> None:
    """Together shows the supports; Your turn takes them away."""
    if labeled_compass:
        scene.compass = "labeled" if phase != "your_turn" else "north_only"
    if eight:
        scene.compass = "eight" if phase != "your_turn" else "north_only"


# ── Level K ──────────────────────────────────────────────────────────────────

def _k_position_words(rng: random.Random, phase: str) -> Task:
    scene = Scene(4, 3, style="picture")
    a, b, c = _pick(rng, SYMBOLS, 3)
    centre = (1, 1)
    position = rng.choice(POSITIONS)
    dc, dr = _POSITION_STEP[position]
    # A third thing in the far column: two squares from the centre, so it
    # does not touch it even at a corner and "next to" has one answer.
    scene.items = [(b, centre), (a, (1 + dc, 1 + dr)), (c, (3, rng.randrange(3)))]
    if rng.random() < 0.5:
        return Task(scene, "position_choice", {"thing": a, "reference": b}, "choice",
                    choices=POSITIONS, accept_choice=position,
                    guide_cells=(scene.where(a), centre))
    return Task(scene, "next_to_tap", {"reference": b}, "tap",
                accept_cells=frozenset({scene.where(a)}),
                guide_cells=(centre,))


def _k_birds_eye(rng: random.Random, phase: str) -> Task:
    symbols = _pick(rng, SYMBOLS, 3)
    rows = [0, 1, 2]
    rng.shuffle(rows)

    def overhead(order: list[str]) -> Scene:
        return Scene(3, 3, items=[(s, (col, rows[col])) for col, s in enumerate(order)], style="picture")

    orders = [symbols, [symbols[1], symbols[0], symbols[2]], [symbols[0], symbols[2], symbols[1]]]
    slots = [0, 1, 2]
    rng.shuffle(slots)
    options = [None, None, None]
    for order, slot in zip(orders, slots, strict=True):
        options[slot] = overhead(order)
    return Task(overhead(symbols), "birds_eye_match", {}, "scene_choice",
                options=tuple(options), accept_choice=str(slots[0]), side_view=tuple(symbols))


def _k_follow_path(rng: random.Random, phase: str) -> Task:
    scene = Scene(4, 3, style="picture")
    start = (0, rng.randrange(3))
    end = (3, rng.choice([r for r in range(3) if r != start[1]]))
    turn_col = rng.choice([1, 2])
    path = [(c, start[1]) for c in range(1, turn_col + 1)]
    step = 1 if end[1] > start[1] else -1
    path += [(turn_col, r) for r in range(start[1] + step, end[1] + step, step)]
    path += [(c, end[1]) for c in range(turn_col + 1, 3)]
    target, other = _pick(rng, SYMBOLS, 2, exclude=("gate",))
    scene.items = [("gate", start), (target, end)]
    scene.path = path
    # Nothing else may touch the path's last square, or the path would seem
    # to end at two things.
    last = path[-1]
    beside_end = {(last[0] + dc, last[1] + dr) for dc, dr in _STEP.values()}
    _scatter(rng, scene, [other], avoid=set(path) | {start, end} | beside_end)
    return Task(scene, "path_end_tap", {"start": "gate"}, "tap",
                accept_cells=frozenset({end}), guide_cells=tuple(path))


# ── Level 1 ──────────────────────────────────────────────────────────────────

def _one_symbols_and_key(rng: random.Random, phase: str) -> Task:
    scene = Scene(4, 4, key=True)
    symbols = _pick(rng, SYMBOLS, 4)
    _scatter(rng, scene, symbols, avoid=set())
    target = symbols[0]
    cell = scene.where(target)
    if rng.random() < 0.5:
        return Task(scene, "find_symbol_tap", {"thing": target}, "tap",
                    accept_cells=frozenset({cell}), guide_cells=())
    choices = tuple(sorted(symbols))
    return Task(scene, "symbol_meaning_choice", {"square": list(cell)}, "choice",
                choices=choices, accept_choice=target, marked=cell)


def _aligned_scene(rng: random.Random, size: int, reference: str) -> tuple[Scene, dict[str, str]]:
    """A map with `reference` away from the edge and one thing in each of
    two or three directions from it, in a straight line."""
    scene = Scene(size, size)
    ref = (rng.randrange(1, size - 1), rng.randrange(1, size - 1))
    scene.items.append((reference, ref))
    placed: dict[str, str] = {}
    directions = _pick(rng, DIRECTIONS, rng.choice([2, 3]))
    things = _pick(rng, SYMBOLS, len(directions), exclude=(reference,))
    for direction, thing in zip(directions, things, strict=True):
        scene.items.append((thing, rng.choice(_line(scene, ref, direction))))
        placed[direction] = thing
    return scene, placed


def _one_four_directions(rng: random.Random, phase: str) -> Task:
    scene, placed = _aligned_scene(rng, 4, "house")
    _with_hints(scene, phase, labeled_compass=True)
    direction = rng.choice(sorted(placed))
    thing = placed[direction]
    ref = scene.where("house")
    if rng.random() < 0.5:
        return Task(scene, "direction_tap", {"direction": direction, "reference": "house"}, "tap",
                    accept_cells=frozenset({scene.where(thing)}),
                    guide_cells=tuple(_line(scene, ref, direction)))
    return Task(scene, "direction_choice", {"thing": thing, "reference": "house"}, "choice",
                choices=DIRECTIONS, accept_choice=direction,
                guide_cells=(ref, scene.where(thing)))


def _one_place_on_map(rng: random.Random, phase: str) -> Task:
    scene = Scene(4, 4)
    ref = (rng.randrange(1, 3), rng.randrange(1, 3))
    reference, thing, other = _pick(rng, SYMBOLS, 3)
    scene.items.append((reference, ref))
    direction = rng.choice(DIRECTIONS)
    line = _line(scene, ref, direction)
    _scatter(rng, scene, [other], avoid=set(line) | {ref})
    _with_hints(scene, phase, labeled_compass=True)
    return Task(scene, "place_tap", {"thing": thing, "direction": direction, "reference": reference},
                "tap", accept_cells=frozenset(line), guide_cells=tuple(line))


# ── Level 2 ──────────────────────────────────────────────────────────────────

def _two_compass_rose(rng: random.Random, phase: str) -> Task:
    scene = Scene(5, 5, grid_labels=False)
    _with_hints(scene, phase, labeled_compass=True)
    start = (rng.randrange(1, 4), rng.randrange(1, 4))
    first = rng.choice(DIRECTIONS)
    second = rng.choice([d for d in DIRECTIONS if _STEP[d][0] != _STEP[first][0] and _STEP[d][1] != _STEP[first][1]])

    def walk(cell: Cell, direction: str, steps: int) -> Cell:
        return (cell[0] + _STEP[direction][0] * steps, cell[1] + _STEP[direction][1] * steps)

    first_steps = rng.choice([n for n in (1, 2) if scene.inside(walk(start, first, n))])
    mid = walk(start, first, first_steps)
    second_steps = rng.choice([n for n in (1, 2) if scene.inside(walk(mid, second, n))])
    end = walk(mid, second, second_steps)
    scene.items.append(("gate", start))
    route = [walk(start, first, n) for n in range(1, first_steps + 1)]
    route += [walk(mid, second, n) for n in range(1, second_steps + 1)]
    _scatter(rng, scene, _pick(rng, SYMBOLS, 2, exclude=("gate",)), avoid={start, *route})
    return Task(scene, "walk_tap",
                {"start": "gate", "first_steps": first_steps, "first": first,
                 "second_steps": second_steps, "second": second},
                "tap", accept_cells=frozenset({end}), guide_cells=tuple(route))


def _two_grid_squares(rng: random.Random, phase: str) -> Task:
    scene = Scene(5, 5, grid_labels=True)
    symbols = _pick(rng, SYMBOLS, 3)
    _scatter(rng, scene, symbols, avoid=set())
    target = symbols[0]
    cell = scene.where(target)
    column = tuple((cell[0], r) for r in range(5))
    row = tuple((c, cell[1]) for c in range(5))
    if rng.random() < 0.5:
        return Task(scene, "square_tap", {"square": cell_label(cell)}, "tap",
                    accept_cells=frozenset({cell}), guide_cells=column + row)
    wrong = _pick(rng, [cell_label(c) for c in _all_cells(5, 5)], 3, exclude=(cell_label(cell),))
    choices = tuple(sorted(wrong + [cell_label(cell)]))
    return Task(scene, "square_choice", {"thing": target}, "choice",
                choices=choices, accept_choice=cell_label(cell), guide_cells=column + row)


def _two_land_and_water(rng: random.Random, phase: str) -> Task:
    scene = Scene(5, 5, grid_labels=True)
    river_col = rng.randrange(1, 4)
    water = [(river_col, r) for r in range(5)]
    bend = rng.randrange(1, 4)
    side = rng.choice([-1, 1])
    water += [(river_col + side, r) for r in range(bend, 5)] if rng.random() < 0.5 else []
    scene.water = sorted(set(c for c in water if scene.inside(c)))
    _scatter(rng, scene, _pick(rng, SYMBOLS, 2, exclude=("pond", "bridge", "well")), avoid=set(scene.water))
    if rng.random() < 0.5:
        ground = rng.choice(GROUND)
        accept = frozenset(scene.water) if ground == "water" else frozenset(
            c for c in _all_cells(5, 5) if c not in scene.water)
        return Task(scene, "ground_tap", {"ground": ground}, "tap",
                    accept_cells=accept, guide_cells=tuple(sorted(accept)))
    cell = rng.choice(_all_cells(5, 5))
    ground = "water" if cell in scene.water else "land"
    return Task(scene, "ground_choice", {"square": cell_label(cell)}, "choice",
                choices=GROUND, accept_choice=ground, marked=cell)


# ── Grades 3-12: shared helpers ──────────────────────────────────────────────

#: Scale bars a grades 3-5 map may carry: (amount per square, unit).
_BAR_SCALES = ((10, "m"), (50, "m"), (100, "m"), (200, "m"), (1, "km"), (2, "km"), (5, "km"))
#: Scale bars for a grades 6-8 route.
_ROUTE_SCALES = ((100, "m"), (200, "m"), (500, "m"), (1, "km"), (2, "km"), (5, "km"))
#: Ratio scales for grades 9-12: (ratio, centimetres a square is on the
#: printed map). Every pair makes a whole number of kilometres a square.
_RATIO_SCALES = ((25000, 4), (50000, 2), (50000, 4), (100000, 1), (100000, 2), (200000, 1), (250000, 2))


def bearing_text(bearing: int) -> str:
    """A three-figure bearing: 45 -> '045°'."""
    return f"{bearing % 360:03d}°"


def latlong_choice(lat: int, lon: int) -> str:
    """A latitude and longitude as a choice id. The screen writes it out in
    the child's language (20°N, 30°O)."""
    return f"ll:{lat}:{lon}"


def _ray(scene: Scene, start: Cell, direction: str) -> list[Cell]:
    """Squares from `start` (not included) to the edge in one of the eight directions."""
    dc, dr = _STEP8[direction]
    out, cur = [], (start[0] + dc, start[1] + dr)
    while scene.inside(cur):
        out.append(cur)
        cur = (cur[0] + dc, cur[1] + dr)
    return out


def _lead_number(choice: str) -> float:
    """The first number in a choice, for ordering: '300 m' 300, '045°' 45,
    'B3' 3, 'll:-20:30' -20."""
    found = re.search(r"-?\d+", choice)
    return float(found.group()) if found else 0.0


def _with_wrong(rng: random.Random, right: str, candidates: list[str], extra: list[str],
                spare: tuple[str, ...] = ()) -> tuple[str, ...]:
    """The right answer and three wrong ones: the likely mistakes first
    (`candidates`, in order), then `extra` shuffled, never a repeat. Sorted
    by number so the order gives nothing away. `spare` is drawn on only
    when a corner square and a mistake that equals the answer leave too few."""
    wrong: list[str] = []
    for c in candidates:
        if c != right and c not in wrong:
            wrong.append(c)
    pool = [c for c in extra if c != right and c not in wrong]
    rng.shuffle(pool)
    wrong = (wrong[:3] + pool)[:3]
    if len(wrong) < 3:
        rest = [c for c in spare if c != right and c not in wrong]
        rng.shuffle(rest)
        wrong = (wrong + rest)[:3]
    if len(wrong) < 3:
        raise ValueError("not enough distinct choices")
    return tuple(sorted([right, *wrong], key=lambda c: (_lead_number(c), c)))


def _amount(n: int, unit: str) -> str:
    return f"{n} {unit}"


def _in_line(rng: random.Random, size: int, gap: int) -> tuple[Cell, Cell, list[Cell]]:
    """Two squares `gap` apart in one row or one column, and the squares
    from the first (not included) to the second (included)."""
    fixed = rng.randrange(size)
    start = rng.randrange(0, size - gap)
    if rng.random() < 0.5:
        a, b = (start, fixed), (start + gap, fixed)
        between = [(c, fixed) for c in range(start + 1, start + gap + 1)]
    else:
        a, b = (fixed, start), (fixed, start + gap)
        between = [(fixed, r) for r in range(start + 1, start + gap + 1)]
    return a, b, between


def _around_house(rng: random.Random, size: int, count: int, max_steps: int,
                  first_diagonal: bool = False) -> tuple[Scene, dict[str, str]]:
    """A map with a house in the middle and one thing in each of `count` of
    the eight directions from it, nothing else."""
    scene = Scene(size, size)
    ref = (size // 2, size // 2)
    scene.items.append(("house", ref))
    if first_diagonal:
        diagonal = rng.choice(("northeast", "southeast", "southwest", "northwest"))
        directions = [diagonal] + _pick(rng, DIRECTIONS8, count - 1, exclude=(diagonal,))
    else:
        directions = _pick(rng, DIRECTIONS8, count)
    things = _pick(rng, SYMBOLS, count, exclude=("house",))
    placed: dict[str, str] = {}
    for direction, thing in zip(directions, things, strict=True):
        steps = rng.randint(1, max_steps)
        dc, dr = _STEP8[direction]
        scene.items.append((thing, (ref[0] + dc * steps, ref[1] + dr * steps)))
        placed[direction] = thing
    return scene, placed


def _graticule(lats: list[int], lons: list[int]) -> Scene:
    scene = Scene(len(lons), len(lats), lon_lines=tuple(lons), lat_lines=tuple(lats))
    scene.compass = "north_only"
    return scene


def _latlong_tasks(rng: random.Random, scene: Scene) -> Task:
    """Find a place by its latitude and longitude, or name a thing's."""
    symbols = _pick(rng, SYMBOLS, 4)
    _scatter(rng, scene, symbols, avoid=set())
    target = symbols[0]
    cell = scene.where(target)
    lat, lon = scene.lat_lines[cell[1]], scene.lon_lines[cell[0]]
    column = tuple((cell[0], r) for r in range(scene.rows))
    row = tuple((c, cell[1]) for c in range(scene.cols))
    if rng.random() < 0.5:
        return Task(scene, "latlong_tap", {"lat": lat, "lon": lon}, "tap",
                    accept_cells=frozenset({cell}), guide_cells=column + row)
    mistakes = [latlong_choice(lon, lat)]
    if lat:
        mistakes.append(latlong_choice(-lat, lon))
    if lon:
        mistakes.append(latlong_choice(lat, -lon))
    near = [latlong_choice(scene.lat_lines[r], scene.lon_lines[c])
            for c, r in ((cell[0] + 1, cell[1]), (cell[0] - 1, cell[1]), (cell[0], cell[1] + 1), (cell[0], cell[1] - 1))
            if scene.inside((c, r))]
    rng.shuffle(mistakes)
    return Task(scene, "latlong_choice", {"thing": target}, "choice",
                choices=_with_wrong(rng, latlong_choice(lat, lon), mistakes[:2], near,
                                    tuple(latlong_choice(y, x) for y in scene.lat_lines for x in scene.lon_lines)),
                accept_choice=latlong_choice(lat, lon), guide_cells=column + row)


# ── Level 3 (grades 3-5) ─────────────────────────────────────────────────────

def _three_grid_references(rng: random.Random, phase: str) -> Task:
    scene = Scene(6, 6, grid_labels=True)
    symbols = _pick(rng, SYMBOLS, 5)
    _scatter(rng, scene, symbols, avoid=set())
    target = symbols[0]
    cell = scene.where(target)
    column = tuple((cell[0], r) for r in range(6))
    row = tuple((c, cell[1]) for c in range(6))
    kind = rng.randrange(3)
    if kind == 0:
        return Task(scene, "square_tap", {"square": cell_label(cell)}, "tap",
                    accept_cells=frozenset({cell}), guide_cells=column + row)
    if kind == 1:
        # The likeliest slip is reading the row as the column.
        mistakes = [cell_label(c) for c in ((cell[1], cell[0]), (cell[0] + 1, cell[1]), (cell[0], cell[1] + 1),
                                            (cell[0] - 1, cell[1]), (cell[0], cell[1] - 1)) if scene.inside(c)]
        return Task(scene, "square_choice", {"thing": target}, "choice",
                    choices=_with_wrong(rng, cell_label(cell), mistakes,
                                        [cell_label(c) for c in _all_cells(6, 6)]),
                    accept_choice=cell_label(cell), guide_cells=column + row)
    return Task(scene, "square_contents_choice", {"square": cell_label(cell)}, "choice",
                choices=tuple(sorted(symbols[:4])), accept_choice=target, guide_cells=column + row)


def _three_eight_directions(rng: random.Random, phase: str) -> Task:
    scene, placed = _around_house(rng, 5, 3, 2, first_diagonal=True)
    _with_hints(scene, phase, eight=True)
    direction = rng.choice(sorted(placed))
    thing = placed[direction]
    ref = scene.where("house")
    if rng.random() < 0.5:
        return Task(scene, "direction8_tap", {"direction": direction, "reference": "house"}, "tap",
                    accept_cells=frozenset({scene.where(thing)}), guide_cells=tuple(_ray(scene, ref, direction)))
    return Task(scene, "direction8_choice", {"thing": thing, "reference": "house"}, "choice",
                choices=DIRECTIONS8, accept_choice=direction, guide_cells=(ref, scene.where(thing)))


def _three_scale_distance(rng: random.Random, phase: str) -> Task:
    scene = Scene(6, 6)
    per, unit = rng.choice(_BAR_SCALES)
    scene.scale = {"per_square": per, "unit": unit}
    gap = rng.randint(2, 5)
    a_cell, b_cell, between = _in_line(rng, 6, gap)
    a, b, other = _pick(rng, SYMBOLS, 3)
    scene.items += [(a, a_cell), (b, b_cell)]
    _scatter(rng, scene, [other], avoid=set(between) | {a_cell})
    right = _amount(gap * per, unit)
    mistakes = [_amount(gap, unit), _amount((gap - 1) * per, unit), _amount((gap + 1) * per, unit)]
    return Task(scene, "scale_distance_choice", {"thing": a, "reference": b}, "choice",
                choices=_with_wrong(rng, right, mistakes, [_amount((gap + 2) * per, unit), _amount(2 * gap * per, unit)]),
                accept_choice=right, guide_cells=tuple(between))


def _three_map_key(rng: random.Random, phase: str) -> Task:
    scene = Scene(6, 6, key=True)
    kinds = _pick(rng, SYMBOLS, 3)
    counts = [rng.randint(1, 4) for _ in kinds]
    for kind, count in zip(kinds, counts, strict=True):
        _scatter(rng, scene, [kind] * count, avoid=set())
    pick = rng.randrange(3)
    target, count = kinds[pick], counts[pick]
    low = rng.randint(max(1, count - 3), count)
    choices = tuple(str(n) for n in range(low, low + 4))
    return Task(scene, "key_count_choice", {"thing": target}, "choice",
                choices=choices, accept_choice=str(count),
                guide_cells=tuple(c for s, c in scene.items if s == target))


# ── Level 6 (grades 6-8) ─────────────────────────────────────────────────────

def grid_reference(scene: Scene, cell: Cell) -> str:
    """A four-figure grid reference: the easting, then the northing."""
    return f"{scene.col_labels[cell[0]]}{scene.row_labels[cell[1]]}"


def _six_four_figure_references(rng: random.Random, phase: str) -> Task:
    size = 6
    east0, north0 = rng.randrange(10, 90 - size), rng.randrange(10, 90 - size)
    # Eastings grow eastward and northings grow NORTHWARD, so the top row
    # carries the largest northing, as on a real grid.
    scene = Scene(size, size, grid_labels=True,
                  col_labels=tuple(str(east0 + c) for c in range(size)),
                  row_labels=tuple(str(north0 + size - 1 - r) for r in range(size)))
    _with_hints(scene, phase, labeled_compass=True)
    symbols = _pick(rng, SYMBOLS, 5)
    _scatter(rng, scene, symbols, avoid=set())
    target = symbols[0]
    cell = scene.where(target)
    ref = grid_reference(scene, cell)
    column = tuple((cell[0], r) for r in range(size))
    row = tuple((c, cell[1]) for c in range(size))
    if rng.random() < 0.5:
        return Task(scene, "grid_ref_tap", {"ref": ref}, "tap",
                    accept_cells=frozenset({cell}), guide_cells=column + row)
    # The likeliest slip is giving the northing first.
    mistakes = [scene.row_labels[cell[1]] + scene.col_labels[cell[0]]]
    near = [grid_reference(scene, c) for c in ((cell[0] + 1, cell[1]), (cell[0] - 1, cell[1]),
                                               (cell[0], cell[1] + 1), (cell[0], cell[1] - 1)) if scene.inside(c)]
    return Task(scene, "grid_ref_choice", {"thing": target}, "choice",
                choices=_with_wrong(rng, ref, mistakes, near,
                                    tuple(grid_reference(scene, c) for c in _all_cells(size, size))),
                accept_choice=ref, guide_cells=column + row)


def _six_bearings(rng: random.Random, phase: str) -> Task:
    scene, placed = _around_house(rng, 7, 3, 3)
    _with_hints(scene, phase, eight=True)
    direction = rng.choice(sorted(placed))
    thing = placed[direction]
    ref = scene.where("house")
    right = bearing_text(BEARING[direction])
    if rng.random() < 0.5:
        return Task(scene, "bearing_tap", {"bearing": right, "reference": "house"}, "tap",
                    accept_cells=frozenset({scene.where(thing)}), guide_cells=tuple(_ray(scene, ref, direction)))
    # Likely slips: measuring anticlockwise, or from the other end.
    mistakes = [bearing_text(360 - BEARING[direction]), bearing_text(BEARING[direction] + 180)]
    return Task(scene, "bearing_choice", {"thing": thing, "reference": "house"}, "choice",
                choices=_with_wrong(rng, right, mistakes, [bearing_text(b) for b in BEARING.values()]),
                accept_choice=right, guide_cells=(ref, scene.where(thing)))


def _walk(cell: Cell, direction: str, steps: int) -> Cell:
    return (cell[0] + _STEP[direction][0] * steps, cell[1] + _STEP[direction][1] * steps)


def _six_route_distance(rng: random.Random, phase: str) -> Task:
    scene = Scene(7, 7)
    per, unit = rng.choice(_ROUTE_SCALES)
    scene.scale = {"per_square": per, "unit": unit}
    while True:
        start = (rng.randrange(7), rng.randrange(7))
        first = rng.choice(DIRECTIONS)
        second = rng.choice([d for d in DIRECTIONS if _STEP[d][0] != _STEP[first][0] and _STEP[d][1] != _STEP[first][1]])
        firsts = [n for n in (1, 2, 3) if scene.inside(_walk(start, first, n))]
        if not firsts:
            continue
        first_steps = rng.choice(firsts)
        mid = _walk(start, first, first_steps)
        seconds = [n for n in (1, 2, 3) if scene.inside(_walk(mid, second, n))]
        if seconds:
            break
    second_steps = rng.choice(seconds)
    route = [_walk(start, first, n) for n in range(1, first_steps + 1)]
    route += [_walk(mid, second, n) for n in range(1, second_steps + 1)]
    end = route[-1]
    target, other = _pick(rng, SYMBOLS, 2, exclude=("gate",))
    scene.items += [("gate", start), (target, end)]
    scene.path = route[:-1]
    _scatter(rng, scene, [other], avoid=set(route) | {start})
    steps = first_steps + second_steps
    right = _amount(steps * per, unit)
    mistakes = [_amount(first_steps * per, unit), _amount((steps - 1) * per, unit), _amount(steps, unit),
                _amount((steps + 1) * per, unit)]
    return Task(scene, "route_distance_choice", {"start": "gate", "thing": target}, "choice",
                choices=_with_wrong(rng, right, mistakes, [_amount((steps + 2) * per, unit)]),
                accept_choice=right, guide_cells=tuple(route))


def _six_latitude_longitude(rng: random.Random, phase: str) -> Task:
    """One hemisphere at a time: lines ten degrees apart, all north or all
    south of the equator and all east or all west of the prime meridian."""
    lat0, lon0 = rng.choice((0, 10, 20, 30)), rng.choice((0, 10, 20, 30))
    lats = ([lat0 + 40 - 10 * r for r in range(5)] if rng.random() < 0.5
            else [-(lat0 + 10 * r) for r in range(5)])
    lons = ([lon0 + 10 * c for c in range(5)] if rng.random() < 0.5
            else [-(lon0 + 40) + 10 * c for c in range(5)])
    return _latlong_tasks(rng, _graticule(lats, lons))


# ── Level 9 (grades 9-12) ────────────────────────────────────────────────────

def _nine_back_bearings(rng: random.Random, phase: str) -> Task:
    scene, placed = _around_house(rng, 7, 3, 3)
    _with_hints(scene, phase, eight=True)
    direction = rng.choice(sorted(placed))
    thing = placed[direction]
    ref = scene.where("house")
    there = BEARING[direction]
    back = (there + 180) % 360
    if rng.random() < 0.5:
        # From the thing, the house lies on the back bearing.
        return Task(scene, "back_bearing_tap", {"bearing": bearing_text(back), "reference": "house"}, "tap",
                    accept_cells=frozenset({scene.where(thing)}), guide_cells=tuple(_ray(scene, ref, direction)))
    mistakes = [bearing_text(there), bearing_text(360 - there), bearing_text(there + 90)]
    return Task(scene, "back_bearing_choice",
                {"thing": thing, "reference": "house", "bearing": bearing_text(there)}, "choice",
                choices=_with_wrong(rng, bearing_text(back), mistakes, [bearing_text(b) for b in BEARING.values()]),
                accept_choice=bearing_text(back), guide_cells=(scene.where(thing), ref))


def _nine_ratio_scale(rng: random.Random, phase: str) -> Task:
    scene = Scene(7, 7)
    ratio, square_cm = rng.choice(_RATIO_SCALES)
    scene.scale = {"ratio": ratio, "square_cm": square_cm}
    km_a_square = ratio * square_cm // 100_000
    gap = rng.randint(2, 6)
    a_cell, b_cell, between = _in_line(rng, 7, gap)
    a, b, other = _pick(rng, SYMBOLS, 3)
    scene.items += [(a, a_cell), (b, b_cell)]
    _scatter(rng, scene, [other], avoid=set(between) | {a_cell})
    km = gap * km_a_square
    # Likely slips: the map's centimetres read as kilometres, a factor of ten.
    mistakes = [_amount(gap * square_cm, "km"), _amount(km * 10, "km"), _amount((gap + 1) * km_a_square, "km"),
                _amount((gap - 1) * km_a_square, "km")]
    return Task(scene, "ratio_distance_choice", {"thing": a, "reference": b}, "choice",
                choices=_with_wrong(rng, _amount(km, "km"), mistakes, [_amount(km * 2, "km")]),
                accept_choice=_amount(km, "km"), guide_cells=tuple(between))


def _nine_world_coordinates(rng: random.Random, phase: str) -> Task:
    """Lines fifteen degrees apart that cross the equator and the prime
    meridian, so north and south, east and west are both in play."""
    lat_shift, lon_shift = rng.choice((-15, 0, 15)), rng.choice((-15, 0, 15))
    lats = [30 + lat_shift - 15 * r for r in range(5)]
    lons = [-30 + lon_shift + 15 * c for c in range(5)]
    scene = _graticule(lats, lons)
    if rng.random() < 2 / 3:
        return _latlong_tasks(rng, scene)
    # How far apart in latitude two things are, across the equator.
    north_rows = [r for r, lat in enumerate(lats) if lat > 0]
    south_rows = [r for r, lat in enumerate(lats) if lat < 0]
    a, b, other = _pick(rng, SYMBOLS, 3)
    a_cell = (rng.randrange(5), rng.choice(north_rows))
    b_cell = (rng.choice([c for c in range(5) if c != a_cell[0]]), rng.choice(south_rows))
    scene.items += [(a, a_cell), (b, b_cell)]
    _scatter(rng, scene, [other], avoid=set())
    lat_a, lat_b = lats[a_cell[1]], lats[b_cell[1]]
    right = f"{lat_a - lat_b}°"
    mistakes = [f"{abs(abs(lat_a) - abs(lat_b))}°", f"{lat_a - lat_b + 15}°", f"{lat_a - lat_b - 15}°"]
    column_a = tuple((a_cell[0], r) for r in range(5))
    return Task(scene, "latitude_difference_choice", {"thing": a, "reference": b}, "choice",
                choices=_with_wrong(rng, right, [m for m in mistakes if m not in ("0°",)], [f"{lat_a - lat_b + 30}°"]),
                accept_choice=right, guide_cells=column_a + ((b_cell[0], b_cell[1]),))


_BUILDERS = {
    "position_words": _k_position_words, "birds_eye": _k_birds_eye, "follow_path": _k_follow_path,
    "symbols_and_key": _one_symbols_and_key, "four_directions": _one_four_directions,
    "place_on_map": _one_place_on_map,
    "compass_rose": _two_compass_rose, "grid_squares": _two_grid_squares,
    "land_and_water": _two_land_and_water,
    "grid_references": _three_grid_references, "eight_directions": _three_eight_directions,
    "scale_distance": _three_scale_distance, "map_key": _three_map_key,
    "four_figure_references": _six_four_figure_references, "bearings": _six_bearings,
    "route_distance": _six_route_distance, "latitude_longitude": _six_latitude_longitude,
    "back_bearings": _nine_back_bearings, "ratio_scale": _nine_ratio_scale,
    "world_coordinates": _nine_world_coordinates,
}

PHASES = ("together", "your_turn")
_PHASE_COUNT = {"together": TOGETHER_TASKS, "your_turn": YOUR_TURN_TASKS}


# ── The lesson ───────────────────────────────────────────────────────────────

def skill_for(level: str, seed: int, requested: Optional[str] = None) -> str:
    """The skill a lesson practises: the requested one when it belongs to
    this level, otherwise the level's skills in turn by seed."""
    skills = SKILLS[level]
    return requested if requested in skills else skills[seed % len(skills)]


def build_task(level: str, skill: str, seed: int, phase: str, index: int) -> Task:
    """One task, the same every time for the same arguments."""
    if level not in LEVELS or skill not in SKILLS[level]:
        raise ValueError("unknown level or skill")
    if phase not in PHASES or not 0 <= index < _PHASE_COUNT[phase]:
        raise ValueError("unknown task")
    rng = random.Random(f"map:{level}:{skill}:{seed}:{phase}:{index}")
    return _BUILDERS[skill](rng, phase)


def build_watch(level: str, skill: str, seed: int) -> dict:
    """The Watch step: a scene that tilts from a side view to a view from
    above, then one move shown. The move is a real task with its answer, so
    what Bede shows is exactly what the child is about to do."""
    rng = random.Random(f"map:{level}:{skill}:{seed}:watch")
    task = _BUILDERS[skill](rng, "together")
    return {
        "scene": task.scene.public(),
        "prompt": {"key": task.prompt_key, "args": task.prompt_args},
        "answer_kind": task.answer_kind,
        **({"choices": list(task.choices)} if task.choices else {}),
        **({"options": [o.public() for o in task.options]} if task.options else {}),
        **({"side_view": list(task.side_view)} if task.side_view else {}),
        **({"marked": list(task.marked)} if task.marked is not None else {}),
        "guide_cells": [list(c) for c in task.guide_cells],
        "answer": task.reveal(),
    }


def build_lesson(level: str, seed: int, requested_skill: Optional[str] = None) -> dict:
    """The whole lesson as sent to the child's screen. Answers are included
    for Watch only; Together and Your turn are checked on the server."""
    if level not in LEVELS:
        raise ValueError("unknown level")
    skill = skill_for(level, seed, requested_skill)
    return {
        "level": level, "skill": skill, "symbols": list(SYMBOLS),
        "watch": build_watch(level, skill, seed),
        "together": [build_task(level, skill, seed, "together", i).public("together", i)
                     for i in range(TOGETHER_TASKS)],
        "your_turn": [build_task(level, skill, seed, "your_turn", i).public("your_turn", i)
                      for i in range(YOUR_TURN_TASKS)],
    }


def match_spoken(task: Task, text: str) -> Optional[str]:
    """The task's own choice a spoken answer names, or None when it names
    none or more than one. Never returns anything outside `task.choices`."""
    if task.answer_kind != "choice":
        return None
    words = set("".join(ch.lower() if ch.isalnum() else " " for ch in (text or "")[:200]).split())
    hits = []
    for choice in task.choices:
        spoken = _SPOKEN.get(choice, (choice.lower(),))
        if any(w in words for w in spoken):
            hits.append(choice)
    return hits[0] if len(hits) == 1 else None
