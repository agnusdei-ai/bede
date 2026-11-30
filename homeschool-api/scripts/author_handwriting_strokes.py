"""Author the K-2 handwriting stroke data (docs/K2_PRACTICE.md §5.2).

Writes services/k2_practice/handwriting_strokes.json: every lowercase letter,
capital and numeral, in each handwriting style a family can pick in Parent
Setup (decision 40(c), owner ruling 2026-11-29):

    pre_cursive        the default: an italic-style print with oval bowls, a
                       slight forward lean and a small exit flick at the foot
                       of the letters that join later, written mostly in one
                       stroke, so it leads into cursive
    ball_and_stick     round bowls and straight sticks, the pen lifted
                       between the ball and the stick
    continuous_stroke  the same round shapes written without lifting the pen
                       where a letter allows it (down, back up, and around)

Every letter here was drawn for this repository from plain geometry: lines,
ellipse arcs and a few hand-placed curves. Nothing is copied from a
commercial handwriting program.

The data is a closed vocabulary. A stroke is a start point and an ordered
list of moves; each move names what the pen does (`go`, from MOVES below) and
carries its own piece of path, in absolute coordinates, using only the SVG
commands L (a straight line) and C (a curve). The handwriting lines are
y = 0 (top line), 50 (dashed middle line), 100 (bottom line) and 150 (the
line below, for tails). Glyphs are shifted so their leftmost ink is at x = 0,
and `advance` is the width of their ink.

Run it after changing a letter:

    python scripts/author_handwriting_strokes.py            # rewrite the JSON
    python scripts/author_handwriting_strokes.py --preview DIR
                                                           # also draw PNGs

tests/test_k2_handwriting.py fails if the JSON is not exactly what this script
writes, so a hand edit to the JSON cannot drift from the source.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "services" / "k2_practice" / "handwriting_strokes.json"

TOP, MID, BASE, DESC = 0, 50, 100, 150

#: What a pen can do in one move. The spoken description of every stroke is
#: built from these words (homeschool-tutor's k2Handwriting.move.* keys), and
#: the test checks each move's geometry agrees with its word.
MOVES = (
    "down", "up", "across", "across_back",
    "slant_down_left", "slant_down_right", "slant_up_right",
    "around_left", "around_right", "hook_left", "flick", "dot",
)

SCRIPTS = ("pre_cursive", "ball_and_stick", "continuous_stroke")
LOWER = "abcdefghijklmnopqrstuvwxyz"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGITS = "0123456789"


def _r(v: float) -> float:
    v = round(v, 1)
    return 0.0 if v == 0 else v


class Stroke:
    """One pen-down-to-pen-up stroke, built move by move."""

    def __init__(self, x: float, y: float):
        self.start = (float(x), float(y))
        self.pt = self.start
        # Each move: (go, [segments]); a segment is ("L", (x, y)) or
        # ("C", (x1, y1), (x2, y2), (x, y)).
        self.moves: list[tuple[str, list]] = []

    def line(self, go: str, x: float, y: float) -> "Stroke":
        self.moves.append((go, [("L", (float(x), float(y)))]))
        self.pt = (float(x), float(y))
        return self

    def curve(self, go: str, *points: tuple[float, float]) -> "Stroke":
        """One move made of chained cubic curves: three points per curve."""
        assert len(points) % 3 == 0, points
        segs = [("C", points[i], points[i + 1], points[i + 2]) for i in range(0, len(points), 3)]
        self.moves.append((go, segs))
        self.pt = points[-1]
        return self

    def arc(self, go: str, cx: float, cy: float, rx: float, ry: float, a0: float, a1: float) -> "Stroke":
        """An elliptical arc from angle a0 to a1 (degrees, y down: 0 is
        right, 90 is down). Increasing angles turn clockwise as seen on the
        page; decreasing ones counterclockwise. It starts where the pen is."""
        sx, sy = cx + rx * math.cos(math.radians(a0)), cy + ry * math.sin(math.radians(a0))
        assert math.hypot(sx - self.pt[0], sy - self.pt[1]) < 0.75, (go, (sx, sy), self.pt)
        n = max(1, math.ceil(abs(a1 - a0) / 90 - 1e-9))
        step = (a1 - a0) / n
        segs = []
        p0 = self.pt
        for i in range(n):
            ta, tb = math.radians(a0 + i * step), math.radians(a0 + (i + 1) * step)
            k = 4 / 3 * math.tan((tb - ta) / 4)
            d0 = (-rx * math.sin(ta), ry * math.cos(ta))
            d1 = (-rx * math.sin(tb), ry * math.cos(tb))
            p3 = (cx + rx * math.cos(tb), cy + ry * math.sin(tb))
            p1 = (p0[0] + k * d0[0], p0[1] + k * d0[1])
            p2 = (p3[0] - k * d1[0], p3[1] - k * d1[1])
            segs.append(("C", p1, p2, p3))
            p0 = p3
        self.moves.append((go, segs))
        self.pt = p0
        return self

    def flick(self) -> "Stroke":
        """The pre-cursive exit: the last line stops just short of the bottom
        line and the pen curves along it and up to the right."""
        go, segs = self.moves[-1]
        assert segs[-1][0] == "L" and abs(self.pt[1] - BASE) < 0.5, (go, self.pt)
        prev = _end_before_last(self)
        ex, ey = self.pt
        dx, dy = ex - prev[0], ey - prev[1]
        cut = 8 / dy
        nx, ny = ex - dx * cut, ey - dy * cut
        segs[-1] = ("L", (nx, ny))
        self.pt = (nx, ny)
        return self.curve("flick", (nx + dx * cut * 0.8, ny + dy * cut * 0.8), (ex + 4, BASE + 2.5),
                          (ex + 13, BASE - 5))


def _end_before_last(s: Stroke) -> tuple[float, float]:
    pts = [s.start]
    for _go, segs in s.moves:
        for seg in segs:
            pts.append(seg[-1])
    return pts[-2]


def dot(x: float, y: float) -> Stroke:
    return Stroke(x, y).line("dot", x, y + 1)


# ── The shapes ───────────────────────────────────────────────────────────────

class Style:
    def __init__(self, name: str):
        self.name = name
        self.pc = name == "pre_cursive"
        self.joined = name != "ball_and_stick"  # down-and-back-up in one stroke
        self.R = 19.0 if self.pc else 25.0  # half the width of a small bowl
        self.CR = 36.0 if self.pc else 44.0  # half the width of a capital bowl
        self.lean = 0.08 if self.pc else 0.0

    def end(self, s: Stroke) -> Stroke:
        """Finish a stroke whose last move reaches the bottom line: in
        pre-cursive it gets the exit flick."""
        return s.flick() if self.pc else s


def lowercase(st: Style) -> dict[str, list[Stroke]]:
    R = st.R
    W = 2 * R
    g: dict[str, list[Stroke]] = {}

    def bowl_then_stem(top: float, bottom: float, flick: bool = False, hook: bool = False) -> list[Stroke]:
        """a, d, g, q: back around like a c, then the stem on the right."""
        if st.joined:
            s = Stroke(R + R * math.cos(math.radians(-45)), 75 + 25 * math.sin(math.radians(-45)))
            s.arc("around_left", R, 75, R, 25, -45, -360).line("up", W, top).line("down", W, bottom)
            if hook:
                s.arc("hook_left", W - 18, 128, 18, 22, 0, 160)
            elif flick:
                st.end(s)
            return [s]
        circle = Stroke(R + R * math.cos(math.radians(-45)), 75 + 25 * math.sin(math.radians(-45)))
        circle.arc("around_left", R, 75, R, 25, -45, -405)
        stem = Stroke(W, top if top < MID else MID).line("down", W, bottom)
        if hook:
            stem.arc("hook_left", W - 18, 128, 18, 22, 0, 160)
        return [circle, stem]

    def stem_then_hump(top: float) -> list[Stroke]:
        """h, n: down, then the hump over and down."""
        if st.joined:
            s = Stroke(0, top).line("down", 0, BASE).line("up", 0, 75)
            s.arc("around_right", R, 75, R, 25, 180, 360).line("down", W, BASE)
            return [st.end(s)]
        stem = Stroke(0, top).line("down", 0, BASE)
        hump = Stroke(0, 75).arc("around_right", R, 75, R, 25, 180, 360).line("down", W, BASE)
        return [stem, hump]

    def stem_then_ball(bottom: float) -> list[Stroke]:
        """b, p: down, then the ball forward on the right."""
        top = TOP if bottom == BASE else MID
        if st.joined:
            s = Stroke(0, top).line("down", 0, bottom).line("up", 0, 75)
            s.arc("around_right", R, 75, R, 25, 180, 540)
            return [s]
        return [Stroke(0, top).line("down", 0, bottom), Stroke(0, 75).arc("around_right", R, 75, R, 25, 180, 540)]

    g["a"] = bowl_then_stem(MID, BASE, flick=True)
    g["b"] = stem_then_ball(BASE)
    g["c"] = [Stroke(R + R * math.cos(math.radians(-45)), 75 + 25 * math.sin(math.radians(-45)))
              .arc("around_left", R, 75, R, 25, -45, -315)]
    g["d"] = bowl_then_stem(TOP, BASE, flick=True)
    g["e"] = [Stroke(0, 75).line("across", W, 75).arc("around_left", R, 75, R, 25, 0, -315)]
    f_r = 12 if st.pc else 14
    fx = f_r
    f_hook = Stroke(fx + f_r + f_r * math.cos(math.radians(-20)), f_r + f_r * math.sin(math.radians(-20)))
    f_hook.arc("around_left", fx + f_r, f_r, f_r, f_r, -20, -180).line("down", fx, BASE)
    g["f"] = [f_hook, Stroke(0, MID).line("across", fx + f_r + 4, MID)]
    g["g"] = bowl_then_stem(MID, 128, hook=True)
    g["h"] = stem_then_hump(TOP)
    g["i"] = [st.end(Stroke(0, MID).line("down", 0, BASE)), dot(0, 28)]
    g["j"] = [Stroke(18, MID).line("down", 18, 128).arc("hook_left", 0, 128, 18, 22, 0, 160), dot(18, 28)]
    k_arm = Stroke(0.68 * W, MID).line("slant_down_left", 0, 76).line("slant_down_right", 0.72 * W, BASE)
    g["k"] = [Stroke(0, TOP).line("down", 0, BASE), st.end(k_arm)]
    g["l"] = [st.end(Stroke(0, TOP).line("down", 0, BASE))]
    mr = 0.68 * R
    if st.joined:
        m = Stroke(0, MID).line("down", 0, BASE).line("up", 0, 75)
        m.arc("around_right", mr, 75, mr, 25, 180, 360).line("down", 2 * mr, BASE).line("up", 2 * mr, 75)
        m.arc("around_right", 3 * mr, 75, mr, 25, 180, 360).line("down", 4 * mr, BASE)
        g["m"] = [st.end(m)]
    else:
        g["m"] = [
            Stroke(0, MID).line("down", 0, BASE),
            Stroke(0, 75).arc("around_right", mr, 75, mr, 25, 180, 360).line("down", 2 * mr, BASE),
            Stroke(2 * mr, 75).arc("around_right", 3 * mr, 75, mr, 25, 180, 360).line("down", 4 * mr, BASE),
        ]
    g["n"] = stem_then_hump(MID)
    g["o"] = [Stroke(R, MID).arc("around_left", R, 75, R, 25, -90, -450)]
    g["p"] = stem_then_ball(DESC)
    g["q"] = bowl_then_stem(MID, DESC)
    rr = 0.92 * R
    r_arm = (rr, 75, rr, 25, 180, 300)
    if st.joined:
        g["r"] = [Stroke(0, MID).line("down", 0, BASE).line("up", 0, 75).arc("around_right", *r_arm)]
    else:
        g["r"] = [Stroke(0, MID).line("down", 0, BASE), Stroke(0, 75).arc("around_right", *r_arm)]
    sx, srx = 0.9 * R, 0.85 * R
    s0 = (sx + srx * math.cos(math.radians(-20)), 62.5 + 12.5 * math.sin(math.radians(-20)))
    g["s"] = [Stroke(*s0).arc("around_left", sx, 62.5, srx, 12.5, -20, -270)
              .arc("around_right", sx, 87.5, 0.95 * R, 12.5, -90, 150)]
    g["t"] = [st.end(Stroke(12, 20).line("down", 12, BASE)), Stroke(0, MID).line("across", 26, MID)]
    if st.joined:
        u = Stroke(0, MID).line("down", 0, 75).arc("around_left", R, 75, R, 25, 180, 0)
        u.line("up", W, MID).line("down", W, BASE)
        g["u"] = [st.end(u)]
    else:
        g["u"] = [Stroke(0, MID).line("down", 0, 75).arc("around_left", R, 75, R, 25, 180, 0).line("up", W, MID),
                  Stroke(W, MID).line("down", W, BASE)]
    g["v"] = [Stroke(0, MID).line("slant_down_right", R, BASE).line("slant_up_right", W, MID)]
    wq = 0.62 * R
    g["w"] = [Stroke(0, MID).line("slant_down_right", wq, BASE).line("slant_up_right", 2 * wq, 58)
              .line("slant_down_right", 3 * wq, BASE).line("slant_up_right", 4 * wq, MID)]
    g["x"] = [Stroke(0, MID).line("slant_down_right", 0.8 * W, BASE),
              Stroke(0.8 * W, MID).line("slant_down_left", 0, BASE)]
    g["y"] = [Stroke(0, MID).line("slant_down_right", 0.44 * W, BASE),
              Stroke(0.88 * W, MID).line("slant_down_left", 0.12 * W, DESC)]
    g["z"] = [Stroke(0, MID).line("across", 0.8 * W, MID).line("slant_down_left", 0, BASE)
              .line("across", 0.8 * W, BASE)]
    return g


def capitals(st: Style) -> dict[str, list[Stroke]]:
    CR = st.CR
    g: dict[str, list[Stroke]] = {}
    narrow = 0.8 if st.pc else 1.0

    def stem() -> Stroke:
        return Stroke(0, TOP).line("down", 0, BASE)

    def stem_up() -> Stroke:
        """Down, then back up to the top without lifting the pen."""
        return Stroke(0, TOP).line("down", 0, BASE).line("up", 0, TOP)

    aw = 50 * narrow
    g["A"] = [Stroke(aw / 2, TOP).line("slant_down_left", 0, BASE),
              Stroke(aw / 2, TOP).line("slant_down_right", aw, BASE),
              Stroke(aw * 0.18, 64).line("across", aw * 0.82, 64)]
    b1, b2 = 30 * narrow, 34 * narrow
    if st.joined:
        g["B"] = [stem_up().arc("around_right", 0, 25, b1, 25, -90, 90).arc("around_right", 0, 75, b2, 25, -90, 90)]
    else:
        g["B"] = [stem(), Stroke(0, TOP).arc("around_right", 0, 25, b1, 25, -90, 90)
                  .arc("around_right", 0, 75, b2, 25, -90, 90)]
    c0 = (CR + CR * math.cos(math.radians(-45)), 50 + 50 * math.sin(math.radians(-45)))
    g["C"] = [Stroke(*c0).arc("around_left", CR, 50, CR, 50, -45, -315)]
    dr = 42 * narrow
    if st.joined:
        g["D"] = [stem_up().arc("around_right", 0, 50, dr, 50, -90, 90)]
    else:
        g["D"] = [stem(), Stroke(0, TOP).arc("around_right", 0, 50, dr, 50, -90, 90)]
    ew = 38 * narrow
    g["E"] = [stem(), Stroke(0, TOP).line("across", ew, TOP), Stroke(0, MID).line("across", ew * 0.8, MID),
              Stroke(0, BASE).line("across", ew, BASE)]
    g["F"] = [stem(), Stroke(0, TOP).line("across", ew, TOP), Stroke(0, MID).line("across", ew * 0.8, MID)]
    g["G"] = [Stroke(*c0).arc("around_left", CR, 50, CR, 50, -45, -360).line("across_back", CR * 1.15, MID)]
    hw = 44 * narrow
    g["H"] = [stem(), Stroke(hw, TOP).line("down", hw, BASE), Stroke(0, MID).line("across", hw, MID)]
    iw = 34 * narrow
    g["I"] = [Stroke(iw / 2, TOP).line("down", iw / 2, BASE), Stroke(0, TOP).line("across", iw, TOP),
              Stroke(0, BASE).line("across", iw, BASE)]
    jw = 34 * narrow
    g["J"] = [Stroke(jw, TOP).line("down", jw, 72).arc("hook_left", jw / 2, 72, jw / 2, 28, 0, 180)]
    kw = 42 * narrow
    g["K"] = [stem(), Stroke(kw * 0.95, TOP).line("slant_down_left", 0, 55).line("slant_down_right", kw, BASE)]
    g["L"] = [stem().line("across", ew, BASE)]
    mw = 56 * narrow
    if st.joined:
        g["M"] = [stem_up().line("slant_down_right", mw / 2, 72).line("slant_up_right", mw, TOP)
                  .line("down", mw, BASE)]
    else:
        g["M"] = [stem(), Stroke(0, TOP).line("slant_down_right", mw / 2, 72).line("slant_up_right", mw, TOP)
                  .line("down", mw, BASE)]
    nw = 44 * narrow
    if st.joined:
        g["N"] = [stem_up().line("slant_down_right", nw, BASE).line("up", nw, TOP)]
    else:
        g["N"] = [stem(), Stroke(0, TOP).line("slant_down_right", nw, BASE).line("up", nw, TOP)]
    g["O"] = [Stroke(CR, TOP).arc("around_left", CR, 50, CR, 50, -90, -450)]
    pr = 36 * narrow
    if st.joined:
        g["P"] = [stem_up().arc("around_right", 0, 27, pr, 27, -90, 90)]
    else:
        g["P"] = [stem(), Stroke(0, TOP).arc("around_right", 0, 27, pr, 27, -90, 90)]
    g["Q"] = [Stroke(CR, TOP).arc("around_left", CR, 50, CR, 50, -90, -450),
              Stroke(CR * 1.15, 70).line("slant_down_right", CR * 2, BASE)]
    rr = 34 * narrow
    if st.joined:
        g["R"] = [stem_up().arc("around_right", 0, 26, rr, 26, -90, 90).line("slant_down_right", rr * 1.15, BASE)]
    else:
        g["R"] = [stem(), Stroke(0, TOP).arc("around_right", 0, 26, rr, 26, -90, 90)
                  .line("slant_down_right", rr * 1.15, BASE)]
    scx, srx = 0.74 * CR, 0.72 * CR
    s0 = (scx + srx * math.cos(math.radians(-25)), 25 + 25 * math.sin(math.radians(-25)))
    g["S"] = [Stroke(*s0).arc("around_left", scx, 25, srx, 25, -25, -270)
              .arc("around_right", scx, 75, 0.8 * CR, 25, -90, 150)]
    tw = 50 * narrow
    g["T"] = [Stroke(tw / 2, TOP).line("down", tw / 2, BASE), Stroke(0, TOP).line("across", tw, TOP)]
    uw = 50 * narrow
    g["U"] = [Stroke(0, TOP).line("down", 0, 62).arc("around_left", uw / 2, 62, uw / 2, 38, 180, 0)
              .line("up", uw, TOP)]
    # Not narrowed: the lean would make a narrow V's first leg almost upright.
    vw = 50
    g["V"] = [Stroke(0, TOP).line("slant_down_right", vw / 2, BASE).line("slant_up_right", vw, TOP)]
    wq = 20 if st.pc else 16  # wider under the lean, for the same reason
    g["W"] = [Stroke(0, TOP).line("slant_down_right", wq, BASE).line("slant_up_right", 2 * wq, 22)
              .line("slant_down_right", 3 * wq, BASE).line("slant_up_right", 4 * wq, TOP)]
    xw = 46 * narrow
    g["X"] = [Stroke(0, TOP).line("slant_down_right", xw, BASE), Stroke(xw, TOP).line("slant_down_left", 0, BASE)]
    yw = 48 * narrow
    g["Y"] = [Stroke(0, TOP).line("slant_down_right", yw / 2, 48),
              Stroke(yw, TOP).line("slant_down_left", yw / 2, 48).line("down", yw / 2, BASE)]
    zw = 46 * narrow
    g["Z"] = [Stroke(0, TOP).line("across", zw, TOP).line("slant_down_left", 0, BASE).line("across", zw, BASE)]
    return g


def numerals(st: Style) -> dict[str, list[Stroke]]:
    n = 0.85 if st.pc else 1.0
    g: dict[str, list[Stroke]] = {}
    g["0"] = [Stroke(24 * n, TOP).arc("around_left", 24 * n, 50, 24 * n, 50, -90, -450)]
    g["1"] = [Stroke(0, TOP).line("down", 0, BASE)]
    two0 = (22 * n + 22 * n * math.cos(math.radians(200)), 26 + 24 * math.sin(math.radians(200)))
    g["2"] = [Stroke(*two0).arc("around_right", 22 * n, 26, 22 * n, 24, 200, 380)
              .line("slant_down_left", 0, BASE).line("across", 46 * n, BASE)]
    three0 = (22 * n + 22 * n * math.cos(math.radians(200)), 25 + 25 * math.sin(math.radians(200)))
    g["3"] = [Stroke(*three0).arc("around_right", 22 * n, 25, 22 * n, 25, 200, 450)
              .arc("around_right", 22 * n, 75, 24 * n, 25, -90, 160)]
    g["4"] = [Stroke(0, TOP).line("down", 0, 62).line("across", 46 * n, 62),
              Stroke(34 * n, TOP).line("down", 34 * n, BASE)]
    g["5"] = [Stroke(4 * n, TOP).line("down", 4 * n, 44).curve(
                  "around_right", (20 * n, 36), (46 * n, 46), (46 * n, 70),
                  (46 * n, 96), (14 * n, 104), (0, 90)),
              Stroke(4 * n, TOP).line("across", 42 * n, TOP)]
    g["6"] = [Stroke(40 * n, 2).curve(
        "around_left", (16 * n, -3), (0, 28), (0, 66),
        (0, 90), (12 * n, 100), (24 * n, 100), (38 * n, 100), (46 * n, 88), (46 * n, 76),
        (46 * n, 62), (36 * n, 54), (24 * n, 54), (12 * n, 54), (2 * n, 62), (1 * n, 72))]
    g["7"] = [Stroke(0, TOP).line("across", 46 * n, TOP).line("slant_down_left", 14 * n, BASE)]
    g["8"] = [Stroke(40 * n, 14).curve(
        "around_left", (38 * n, 5), (31 * n, 0), (23 * n, 0), (12 * n, 0), (4 * n, 7), (4 * n, 17),
        (4 * n, 29), (14 * n, 36), (24 * n, 44)).curve(
        "around_right", (36 * n, 52), (46 * n, 60), (46 * n, 74), (46 * n, 90), (36 * n, 100), (24 * n, 100),
        (11 * n, 100), (2 * n, 91), (2 * n, 77), (2 * n, 63), (12 * n, 54), (24 * n, 44)).line(
        "slant_up_right", 40 * n, 14)]
    nine0 = (22 * n + 22 * n * math.cos(math.radians(-10)), 24 + 24 * math.sin(math.radians(-10)))
    g["9"] = [Stroke(*nine0).arc("around_left", 22 * n, 24, 22 * n, 24, -10, -360).line("down", 44 * n, BASE)]
    return g


# ── Output ───────────────────────────────────────────────────────────────────

def _points(stroke: Stroke):
    yield stroke.start
    for _go, segs in stroke.moves:
        for seg in segs:
            yield from seg[1:]


def _glyph(strokes: list[Stroke], lean: float) -> dict:
    def tf(p):
        return (p[0] + (BASE - p[1]) * lean, p[1])

    xs = [tf(p)[0] for s in strokes for p in _points(s)]
    shift = -min(xs)

    def pt(p):
        x, y = tf(p)
        return [_r(x + shift), _r(y)]

    def fmt(p):
        x, y = pt(p)
        return f"{x:g} {y:g}"

    out = []
    for s in strokes:
        moves = []
        for go, segs in s.moves:
            assert go in MOVES, go
            moves.append({"go": go, "d": " ".join(
                f"L {fmt(seg[1])}" if seg[0] == "L" else f"C {fmt(seg[1])} {fmt(seg[2])} {fmt(seg[3])}"
                for seg in segs)})
        out.append({"start": pt(s.start), "moves": moves})
    return {"advance": _r(max(xs) + shift), "strokes": out}


def build() -> dict:
    scripts = {}
    for name in SCRIPTS:
        st = Style(name)
        shapes = {**lowercase(st), **capitals(st), **numerals(st)}
        assert set(shapes) == set(LOWER + UPPER + DIGITS), sorted(set(LOWER + UPPER + DIGITS) ^ set(shapes))
        scripts[name] = {ch: _glyph(shapes[ch], st.lean) for ch in LOWER + UPPER + DIGITS}
    return {
        "about": ("K-2 handwriting stroke data, drawn for this repository (docs/K2_PRACTICE.md §5.2). "
                  "Generated by homeschool-api/scripts/author_handwriting_strokes.py; edit that, not this."),
        "lines": {"top": TOP, "middle": MID, "base": BASE, "descender": DESC},
        "moves": list(MOVES),
        "scripts": scripts,
    }


def render(data: dict) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False, sort_keys=False) + "\n"


def _sample(start, d: str):
    """Points along one move's path, for the preview."""
    tok = d.split()
    pts = [tuple(start)]
    i = 0
    cur = tuple(start)
    while i < len(tok):
        if tok[i] == "L":
            cur = (float(tok[i + 1]), float(tok[i + 2]))
            pts.append(cur)
            i += 3
        else:
            p1 = (float(tok[i + 1]), float(tok[i + 2]))
            p2 = (float(tok[i + 3]), float(tok[i + 4]))
            p3 = (float(tok[i + 5]), float(tok[i + 6]))
            for k in range(1, 25):
                t = k / 24
                a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                pts.append((a * cur[0] + b * p1[0] + c * p2[0] + e * p3[0],
                            a * cur[1] + b * p1[1] + c * p2[1] + e * p3[1]))
            cur = p3
            i += 7
    return pts


def preview(data: dict, out_dir: Path) -> None:
    from PIL import Image, ImageDraw

    out_dir.mkdir(parents=True, exist_ok=True)
    s = 1.6
    colours = [(30, 60, 140), (170, 40, 40), (30, 130, 60), (150, 90, 20), (120, 40, 150)]
    for name, glyphs in data["scripts"].items():
        for row_name, chars in (("lower", LOWER), ("upper", UPPER), ("digits", DIGITS)):
            cell = 130
            img = Image.new("RGB", (int(cell * s * 9), int(230 * s * math.ceil(len(chars) / 9))), "white")
            dr = ImageDraw.Draw(img)
            for i, ch in enumerate(chars):
                ox, oy = (i % 9) * cell * s + 20 * s, (i // 9) * 230 * s + 30 * s
                for y, col in ((0, (150, 150, 150)), (50, (200, 200, 220)), (100, (120, 120, 120)),
                               (150, (225, 225, 225))):
                    dr.line([(ox - 10 * s, oy + y * s), (ox + 100 * s, oy + y * s)], fill=col, width=1)
                for n, stroke in enumerate(glyphs[ch]["strokes"]):
                    pos = stroke["start"]
                    col = colours[n % len(colours)]
                    for move in stroke["moves"]:
                        pts = _sample(pos, move["d"])
                        dr.line([(ox + x * s, oy + y * s) for x, y in pts], fill=col, width=4, joint="curve")
                        pos = pts[-1]
                    sx, sy = stroke["start"]
                    dr.ellipse([ox + sx * s - 5, oy + sy * s - 5, ox + sx * s + 5, oy + sy * s + 5],
                               outline=col, width=2)
                dr.text((ox, oy + 160 * s), ch, fill=(0, 0, 0))
            img.save(out_dir / f"{name}-{row_name}.png")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--preview", type=Path, help="also draw PNG sheets of every glyph into this folder")
    args = parser.parse_args(argv)
    data = build()
    OUT.write_text(render(data), encoding="utf-8")
    print(f"wrote {OUT}")
    if args.preview:
        preview(data, args.preview)
        print(f"previews in {args.preview}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
