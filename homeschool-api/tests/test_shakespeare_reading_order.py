"""Per-play 'usually read around grade N' guidance
(services/shakespeare_reading_order.py): guidance only, never a gate, and it
reaches the passage the studio serves."""
import re

from models.schemas import SessionConfig, Subject, grade_to_stage
from services import orators_studio as studio, shakespeare_catalog, shakespeare_reading_order as ro, shakespeare_scenes

SIX = {"A Midsummer Night's Dream": 5, "Julius Caesar": 6, "The Merchant of Venice": 8,
       "Macbeth": 10, "The Tempest": 10, "Henry V": 11}


def _cfg(grade):
    return SessionConfig(student_name="Ada", grade=grade, grade_stage=grade_to_stage(grade),
                         subjects=[Subject.morning_time, Subject.language_arts, Subject.art_music])


def test_the_six_values():
    assert ro.USUALLY_READ_AROUND_GRADE == SIX
    assert set(ro._PLAY_ES) == set(SIX)


def test_notes_are_plain_complete_in_both_languages_and_never_a_requirement():
    for play, g in SIX.items():
        en, es = ro.note(play, "en"), ro.note(play, "es")
        assert str(g) in en and str(g) in es and en != es
        assert "only a guide" in en and "solo una guía" in es
        assert not re.search(r"\b(must|required|should|behind|ahead|fail)\b", en.lower())
    assert ro.note("Hamlet") == "" and ro.grade_for("Hamlet") is None


def test_it_reaches_the_studio_payload_and_names_the_whole_play():
    for locale in ("en", "es"):
        built = {p.id: p for p in studio.library(_cfg("12"), locale)}
        for pid, play in (("scene.casting", "A Midsummer Night's Dream"), ("scene.soothsayer", "Julius Caesar"),
                          ("scene.witches", "Macbeth")):
            full = studio.full(built[pid])
            assert full["usually_read_around_grade"] == SIX[play]
            assert full["reading_order_note"] == ro.note(play, locale)
        # a speech passage from a listed play carries it too
        speech = next(p for p in built.values() if p.kind == "shakespeare" and p.source.find("Henry V") == 0)
        assert studio.full(speech)["usually_read_around_grade"] == 11
        other = next(p for p in built.values() if p.kind == "shakespeare" and "Hamlet" not in p.source
                     and not any(k in p.source for k in SIX))
        assert studio.full(other)["usually_read_around_grade"] is None
        assert studio.full(other)["reading_order_note"] == ""


def test_it_never_changes_what_is_offered():
    """The scene's or passage's own min_grade stays the only gate: a grade 3
    child is still offered the Macbeth scene although the play is usually read
    around grade 10, and a grade 12 child is still offered Midsummer pieces."""
    ids3 = {p.id for p in studio.library(_cfg("3"), "en")}
    assert "scene.witches" in ids3
    offered = {p.id for p in studio.library(_cfg("7"), "en") if p.kind in ("shakespeare", "scene")}
    expected = {f"shakespeare.{p.id}" for p in shakespeare_catalog.passages_for_grade("7")} | \
               {f"scene.{s.id}" for s in shakespeare_scenes.scenes_for_grade("7")}
    assert offered == expected
