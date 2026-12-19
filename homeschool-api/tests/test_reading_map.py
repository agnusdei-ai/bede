"""The reading map (services/reading_map.py): pauses from punctuation, run-on
lines, approximate syllables, the pace aid, and the comparison's pause help.
Built only from the catalog's own lines; nothing is scored or recorded.

Sample learners only. Every guard was verified by breaking what it guards."""
import re

import pytest

from models.schemas import SessionConfig, Subject, grade_to_stage
from services import orators_studio as studio, reading_map as rm, shakespeare_catalog


def _cfg(grade="7"):
    return SessionConfig(student_name="Ada", grade=grade, grade_stage=grade_to_stage(grade),
                         subjects=[Subject.morning_time, Subject.language_arts, Subject.art_music])


def test_pauses_follow_the_punctuation():
    assert rm.line_marks("Friends, Romans, countrymen; lend me your ears.") == [
        (0, "short"), (1, "short"), (2, "medium"), (6, "long")]
    assert rm.line_marks("What man is that?") == [(3, "long")]
    assert rm.line_marks("Stop! Wait: go on") == [(0, "long"), (1, "medium")]
    assert rm.line_marks('He said "no."') == [(2, "long")]
    assert rm.line_marks("To be -- or not") == [(1, "medium")]
    assert rm.line_marks("no marks at all") == []


def test_a_line_with_no_mark_at_the_end_runs_on():
    assert rm.line_end("When shall we three meet again") == "run_on"
    assert rm.line_end("In thunder, lightning, or in rain?") == "long"
    assert rm.line_end("Over hill, over dale,") == "short"
    assert rm.line_end("Hello, my good friend") == "run_on"   # a mark inside the line is not a stop at its end
    assert rm.line_end("Thus far; and no more:") == "medium"


def test_the_syllable_rule_is_the_documented_one():
    assert rm.approx_syllables("Shall I compare thee to a summer's day?") == 10
    assert rm.approx_syllables("strain'd") == 1       # a final "ed" is not a syllable
    assert rm.approx_syllables("walked") == 1        # a final "ed" is not a syllable here
    assert rm.approx_syllables("wanted") == 2        # "ted" is
    assert rm.approx_syllables("the table") == 3     # "le" counts
    assert rm.approx_syllables("") == 0


def test_every_verse_passage_in_the_library_has_lines_of_about_the_same_length():
    """The reason for the counts: a learner can feel the lines match. A sonnet's
    lines stay close to ten syllables by this approximate rule."""
    for p in shakespeare_catalog.PASSAGES:
        if p.kind == "sonnet":
            counts = [rm.approx_syllables(l) for l in p.lines]
            assert all(8 <= c <= 13 for c in counts), (p.id, counts)


def test_prose_is_told_from_verse_by_how_it_is_printed():
    casting = studio.find(_cfg(), "scene.casting")
    witches = studio.find(_cfg(), "scene.witches")
    assert rm.looks_like_prose([l for t in casting.turns for l in t.lines])
    assert not rm.looks_like_prose([l for t in witches.turns for l in t.lines])
    assert all(m["kind"] == "prose" for m in casting.maps)
    assert all(m["kind"] == "verse" for m in witches.maps)
    for m in casting.maps:
        assert "segments" in m
        assert all("syllables_approx" not in row for row in m["lines"])
        assert all("ends_like" not in row for row in m["lines"])


def test_depth_follows_the_grade():
    over_hill = list(shakespeare_catalog.get("over_hill").lines)
    for grade, depth in (("K", "stops"), ("2", "stops"), ("4", "count"), ("7", "names"), ("12", "names")):
        # the studio itself opens in grade 3; the map's K-2 depth is for the lesson screens that use it
        m = (rm.build(over_hill, False, grade) if depth == "stops"
             else studio.find(_cfg(grade), "shakespeare.over_hill").maps[0])
        assert m["depth"] == depth
        rows = m["lines"]
        assert all(("syllables_approx" in r) == (depth != "stops") for r in rows)
        assert any("ends_like" in r for r in rows) == (depth == "names")


def test_both_languages_are_plain_and_complete():
    for grade in ("4", "8"):
        en = studio.find(_cfg(grade), "shakespeare.over_hill").maps[0]
        for loc in ("en", "es"):
            m = {p.id: p for p in studio.library(_cfg(grade), loc)}["shakespeare.over_hill"].maps[0]
            assert m["note"].strip() and m["pace"]["note"].strip()
        es = {p.id: p for p in studio.library(_cfg(grade), "es")}["shakespeare.over_hill"].maps[0]
        assert es["note"] != en["note"] and es["pace"]["note"] != en["pace"]["note"]


def test_the_pace_aid_is_a_count_the_child_sets_and_never_a_target():
    m = studio.find(_cfg("5"), "scene.witches").maps[0]
    pace = m["pace"]
    assert pace["set_by"] == "child" and pace["min"] <= pace["start"] <= pace["max"]
    assert all(b - a + 1 <= rm.MAX_LINES_PER_BREATH for a, b in pace["breath_groups"])
    # the groups cover every line once, in order
    flat = [i for a, b in pace["breath_groups"] for i in range(a, b + 1)]
    assert flat == list(range(len(m["lines"])))
    text = " ".join(str(v) for v in _walk(m)).lower()
    assert not re.search(r"too (slow|fast)|faster|slower|score|grade|timer|seconds|wrong", text)


def _walk(v):
    if isinstance(v, dict):
        for k, x in v.items():
            yield k
            yield from _walk(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _walk(x)
    else:
        yield v


def test_breath_groups_close_at_long_stops():
    assert rm._groups(["run_on", "long", "run_on", "run_on"]) == [[0, 1], [2, 3]]
    assert rm._groups(["run_on"] * 5) == [[0, 3], [4, 4]]


def test_the_map_reaches_the_passage_the_screen_is_sent():
    """Call site: library() builds a map per turn and full() sends it."""
    p = studio.find(_cfg("7"), "scene.soothsayer")
    assert len(p.maps) == len(p.turns)
    full = studio.full(p)
    assert all("map" in t and len(t["map"]["lines"]) == len(t["lines"]) for t in full["turns"])
    speech = studio.find(_cfg("7"), "shakespeare.mercy")
    assert studio.full(speech)["turns"][0]["map"]["kind"] == "verse"
    # not built for poems or prayers
    prayer = next(x for x in studio.library(_cfg("7"), "en") if x.kind == "prayer")
    assert prayer.maps == () and "map" not in studio.full(prayer)["turns"][0]


def test_compare_shows_where_the_attempt_paused_against_the_text():
    t = studio.find(_cfg(), "scene.witches").turns[0]
    r = studio.compare(t, "When shall we three meet again, In thunder, lightning, or in rain?")
    help_ = r["pause_help"]
    assert help_["attempt_has_marks"] is True
    run_on = next(p for p in help_["points"] if p["line"] == 0 and p["text"] == "run_on")
    assert run_on["yours"] == "short"          # the child paused where the text runs on
    end = next(p for p in help_["points"] if p["line"] == 1 and p["text"] == "long")
    assert end["yours"] == "none" or end["yours"] == "long"
    # no marks in the attempt: nothing is implied
    r2 = studio.compare(t, "when shall we three meet again in thunder lightning or in rain")
    assert r2["pause_help"]["attempt_has_marks"] is False
    assert all("yours" not in p for p in r2["pause_help"]["points"])
    # nothing said: no help, no verdict
    assert studio.compare(t, "")["pause_help"]["attempt_has_marks"] is False


def test_the_pause_help_never_judges():
    t = studio.find(_cfg(), "scene.witches").turns[0]
    r = studio.compare(t, "When shall we three meet again. In thunder")
    keys = {k for p in r["pause_help"]["points"] for k in p}
    assert keys <= {"line", "after_word", "text", "yours"}
    assert set(r["pause_help"]) == {"attempt_has_marks", "points"}
