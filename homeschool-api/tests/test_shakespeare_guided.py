"""Guided weekly entry routes for the Midsummer casting scene and the Julius
Caesar soothsayer scene (services/shakespeare_guided.py), and that they reach
the passage a student opens in Orator's Studio.

Sample learners only. Every guard was verified by breaking what it guards."""
import re

import pytest

from models.schemas import SessionConfig, Subject, grade_to_stage
from services import orators_studio as studio, shakespeare_guided as guided, shakespeare_scenes

SCENE_IDS = ("scene.casting", "scene.soothsayer")


def _cfg(grade="7"):
    return SessionConfig(student_name="Ada", grade=grade, grade_stage=grade_to_stage(grade),
                         subjects=[Subject.morning_time, Subject.language_arts, Subject.art_music])


def _scene_text(passage_id):
    s = shakespeare_scenes.get(passage_id.split(".", 1)[1])
    return " ".join(l for t in s.turns for l in t.lines)


def _norm(text):
    return re.sub(r"\s+", " ", text)


def test_two_plays_three_steps_each_in_both_languages():
    assert set(guided.GUIDED) == set(SCENE_IDS)
    for pid in SCENE_IDS:
        assert len(guided.GUIDED[pid]) == 3
        for step in guided.GUIDED[pid]:
            assert step["en"].strip() and step["es"].strip()
            assert step["en"] != step["es"]


def test_every_passage_id_is_a_real_scene():
    for pid in guided.GUIDED:
        assert shakespeare_scenes.get(pid.split(".", 1)[1]) is not None


def test_every_quoted_phrase_is_in_the_scene_and_in_both_languages():
    quoted = 0
    for pid, steps in guided.GUIDED.items():
        text = _norm(_scene_text(pid))
        for step in steps:
            for q in step["quotes"]:
                quoted += 1
                assert _norm(q) in text, (pid, q)
                assert q in step["en"] and q in step["es"], (pid, q)
    assert quoted >= 5


def test_no_unlisted_quotation_marks_hide_a_line_the_scene_lacks():
    # Anything in quotation marks must be a declared quote.
    for pid, steps in guided.GUIDED.items():
        for step in steps:
            for lang in ("en", "es"):
                for m in re.findall(r'"([^"]+)"', step[lang]):
                    assert m in step["quotes"], (pid, lang, m)


def test_the_steps_judge_no_one_and_score_nothing():
    banned = re.compile(r"\b(score|rate|points|faith|pray|prayer|god|guilty|villain|"
                        r"calificación|puntos|dios|rezar|culpable|villano)\b")
    for steps in guided.GUIDED.values():
        for step in steps:
            for lang in ("en", "es"):
                low = step[lang].lower()
                assert not banned.search(low), (lang, step[lang])


def test_the_steps_carry_the_open_ended_supports():
    flat_en = " ".join(s["en"] for st in guided.GUIDED.values() for s in st).lower()
    assert "not judged" in flat_en and "scribe" in flat_en


def test_steps_follow_the_session_language():
    assert guided.steps("scene.casting", "en") == tuple(s["en"] for s in guided.GUIDED["scene.casting"])
    assert guided.steps("scene.casting", "es") == tuple(s["es"] for s in guided.GUIDED["scene.casting"])
    assert guided.steps("scene.casting", "fr") == guided.steps("scene.casting", "en")
    assert guided.steps("scene.witches") == ()


def test_the_steps_reach_the_passage_the_studio_serves():
    """The call site: library() builds each scene with its steps, in the
    session's language, and full() puts them in what the screen is sent."""
    for locale in ("en", "es"):
        built = {p.id: p for p in studio.library(_cfg("7"), locale)}
        for pid in SCENE_IDS:
            assert built[pid].guided == guided.steps(pid, locale)
            assert studio.full(built[pid])["guided"] == list(built[pid].guided)
            assert len(studio.full(built[pid])["guided"]) == 3
        assert built["scene.witches"].guided == ()
        assert studio.full(built["scene.witches"])["guided"] == []


def test_a_scene_not_yet_offered_to_the_grade_brings_no_steps():
    ids = {p.id for p in studio.library(_cfg("3"), "en")}
    assert "scene.soothsayer" not in ids
