"""Every one of Shakespeare's 37 plays, a selection of the Sonnets, and a
reference to the open texts for each passage.

data/shakespeare/passages.json is built by scripts/build_shakespeare_passages.py,
which fetches the MIT Moby edition and compares it with Project Gutenberg. CI
never fetches; these tests hold the built file to the script's own selection
and to the promises the catalog makes about it.
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest

from services import orators_studio as studio
from services import recitation, shakespeare_catalog as cat, shakespeare_scenes
from services.shakespeare_sources import MIT_BASE, PLAY_SLUGS, references, sonnet_url

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "data" / "shakespeare" / "passages.json").read_text(encoding="utf-8"))


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_shakespeare_passages", ROOT / "scripts" / "build_shakespeare_passages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILD = _builder()


def test_the_canon_is_the_37_plays():
    assert len(PLAY_SLUGS) == 37
    assert len(set(PLAY_SLUGS.values())) == 37


def test_every_play_has_a_passage_to_learn():
    offered = {p.play for p in cat.PASSAGES if p.kind == "speech"} | {s.play for s in shakespeare_scenes.SCENES}
    assert offered == set(PLAY_SLUGS), sorted(set(PLAY_SLUGS) - offered)


def test_every_comedy_is_there_and_most_more_than_once():
    comedies = list(PLAY_SLUGS)[:17]
    counts = {c: sum(p.play == c for p in cat.PASSAGES) + sum(s.play == c for s in shakespeare_scenes.SCENES)
              for c in comedies}
    assert all(n >= 1 for n in counts.values()), counts
    assert sum(n >= 2 for n in counts.values()) >= 5, counts


def test_a_selection_of_the_sonnets_whole_and_numbered():
    sonnets = [p for p in cat.PASSAGES if p.kind == "sonnet"]
    numbers = [p.scene for p in sonnets]
    assert len(sonnets) >= 12 and len(set(numbers)) == len(numbers)
    for p in sonnets:
        assert 1 <= p.scene <= 154 and len(p.lines) == 14, p.id
        assert p.play == "Sonnets" and p.act == 0 and p.reference == f"Sonnet {p.scene}"
    for n in (18, 116, 130):
        assert n in numbers
    for n in (129, 135, 136, 138, 151):       # desire and jealousy: not for a child's recitation
        assert n not in numbers


def test_the_narrative_poems_are_not_offered():
    text = " ".join(p.play for p in cat.PASSAGES).lower()
    for title in ("venus", "lucrece", "lover's complaint", "phoenix", "passionate pilgrim"):
        assert title not in text
    assert {p.kind for p in cat.PASSAGES} == {"speech", "sonnet"}


def test_the_built_file_is_exactly_the_scripts_selection():
    built = {e["id"]: e for e in DATA["passages"]}
    chosen = {row[0]: row for row in BUILD.SPEECHES} | {f"sonnet_{n}": (n, g) for n, g, _ in BUILD.SONNETS}
    assert set(built) == set(chosen)
    for pid, row in ((r[0], r) for r in BUILD.SPEECHES):
        e = built[pid]
        assert (e["play"], e["act"], e["scene"], e["min_grade"]) == (row[2], row[3], row[4], row[8]), pid
        assert e["first_line"] <= e["last_line"]
    for n, grade, _ in BUILD.SONNETS:
        assert built[f"sonnet_{n}"]["min_grade"] == grade
    for e in DATA["passages"]:
        assert e["comparison"], e["id"]    # every passage was compared with the other edition


def test_new_ids_never_collide_and_the_written_out_nine_still_come_first():
    ids = [p.id for p in cat.PASSAGES]
    assert len(ids) == len(set(ids))
    assert ids[:9] == ["over_hill", "where_the_bee", "greenwood", "puck_epilogue", "mercy",
                       "seven_ages", "friends_romans", "crispin", "scepterd_isle"]


def test_every_passage_points_at_the_open_texts():
    for p in cat.PASSAGES:
        mit, gut = p.sources
        if p.kind == "sonnet":
            assert mit["url"] == sonnet_url(p.scene)
            assert re.fullmatch(rf"{MIT_BASE}/Poetry/sonnet\.[IVXLC]+\.html", mit["url"])
        else:
            slug = PLAY_SLUGS[p.play]
            assert mit["url"] == f"{MIT_BASE}/{slug}/{slug}.{p.act}.{p.scene}.html#{p.first_line}", p.id
        want = 1537 if p.play == "Pericles, Prince of Tyre" else 100
        assert gut["url"] == f"https://www.gutenberg.org/ebooks/{want}", p.id
    for s in shakespeare_scenes.SCENES:
        assert references(s.play, s.act, s.scene, s.first_line)[0]["url"].endswith(f"#{s.first_line}")


def test_the_parent_and_the_studio_get_the_references():
    p = cat.get("sonnet_18")
    assert cat.summary(p)["sources"][0]["url"].endswith("sonnet.XVIII.html")
    from models.schemas import SessionConfig, Subject, grade_to_stage
    config = SessionConfig(student_name="Ada", grade="10", grade_stage=grade_to_stage("10"),
                           subjects=[Subject.language_arts, Subject.art_music])
    full = studio.full(studio.find(config, "shakespeare.sonnet_18"))
    assert full["sources"][0]["url"].endswith("sonnet.XVIII.html")
    assert full["source"] == "Shakespeare's Sonnets, Sonnet 18"
    scene = studio.full(studio.find(config, "scene.witches"))
    assert scene["sources"][0]["url"] == f"{MIT_BASE}/macbeth/macbeth.1.1.html#1"


def test_a_sonnet_is_never_named_by_act_and_scene():
    p = cat.get("sonnet_116")
    note = cat.recitation_note(p)
    assert "from Shakespeare's Sonnets" in note and "Act 0" not in note
    assert "\n".join(p.lines) in note


def test_every_new_passage_said_back_whole_or_in_the_other_edition_counts_every_word():
    for p in cat.PASSAGES[9:]:
        assert recitation.recall(p.lines, p.variants, " ".join(p.lines))["recalled"] > 0
        for idx, readings in p.variants.items():
            assert all(r != p.lines[idx] for r in readings), p.id
            other = list(p.lines)
            other[idx] = readings[0]
            r = recitation.recall(p.lines, p.variants, " ".join(other))
            assert r["recalled"] == r["total"], p.id


def test_the_base_texts_slips_are_fixed_and_said_so():
    assert "Because his feathers are more beautiful?" in cat.get("mind_makes_rich").lines
    assert cat.get("mind_makes_rich").corrections
    assert "Crooked eclipses 'gainst his glory fight," in cat.get("sonnet_60").lines


def test_songs_are_credited_to_their_singers_not_the_pages_headings():
    assert cat.get("full_fathom_five").speaker == "Ariel"
    assert cat.get("who_is_silvia").speaker == "Musicians"
    assert cat.get("spotted_snakes").speaker == "Fairies"


@pytest.mark.parametrize("phrase", [
    "hold hard the breath", "to be, or not to be", "excrement", "sluttery",
    "tomorrow, and tomorrow",
])
def test_lines_kept_out_stay_out(phrase):
    text = " ".join(l for p in cat.PASSAGES for l in p.lines).lower()
    assert phrase not in text


def test_young_children_are_offered_only_short_gentle_passages():
    for p in cat.passages_for_grade("2"):
        assert p.kind == "speech" and len(p.lines) <= 16, p.id
    assert not [p for p in cat.passages_for_grade("8") if p.kind == "sonnet" and p.scene != 18]
