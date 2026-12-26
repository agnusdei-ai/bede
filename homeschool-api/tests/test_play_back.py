"""Play It Back: a melody, a recording of it, and code that compares the two."""
import base64
import io

import numpy as np
import pytest
import soundfile as sf

from services import play_back

SR = 22050


def _played(midis, cents=0, vibrato=True, noise=0.0, rate=SR):
    rng = np.random.default_rng(1)
    parts = [np.zeros(rate // 4)]
    for m in midis:
        t = np.arange(int(rate * 0.45)) / rate
        f = 440 * 2 ** ((m - 69 + cents / 100) / 12)
        ph = 2 * np.pi * f * t + (0.6 * np.sin(2 * np.pi * 5.5 * t) * f / 200 if vibrato else 0)
        y = (np.sin(ph) + 0.25 * np.sin(2 * ph)) * np.minimum(1, t / 0.05) * np.minimum(1, (0.45 - t) / 0.04)
        parts += [0.3 * y, np.zeros(int(rate * 0.04))]
    y = np.concatenate(parts + [np.zeros(rate // 4)])
    out = io.BytesIO()
    sf.write(out, y + noise * rng.standard_normal(len(y)), rate, format="WAV", subtype="PCM_16")
    return out.getvalue()


@pytest.mark.parametrize("level", ["3", "6", "9"])
def test_a_melody_has_the_levels_length_and_never_repeats_a_note(level):
    for seed in range(200):
        notes = play_back.melody(level, seed)
        assert len(notes) == play_back.LENGTH[level]
        assert set(notes) <= set(play_back.SCALE)
        assert all(a != b for a, b in zip(notes, notes[1:]))


@pytest.mark.parametrize("how", [{}, {"cents": -30}, {"cents": 30}, {"noise": 0.02}, {"rate": 16000}])
def test_a_right_playing_is_heard_note_for_note(how):
    notes = play_back.melody("6", 3)
    heard = play_back.hear(_played(notes, **how))
    assert [n % 12 for n in heard] == [n % 12 for n in notes], (how, heard, notes)


def test_another_octave_counts_and_a_wrong_note_is_found():
    notes = play_back.melody("6", 3)
    assert play_back.matched(notes, play_back.hear(_played([n + 12 for n in notes]))) == len(notes)
    wrong = notes[:2] + [notes[2] + 1] + notes[3:]
    assert play_back.matched(notes, play_back.hear(_played(wrong))) == 2


def test_silence_is_no_notes_and_junk_is_refused():
    assert play_back.hear(_played([])) == []
    assert play_back.hear(b"RIFF0000WAVEnot really") is None
    assert play_back.hear(_played([60] * 40)) is None          # longer than the limit


def test_the_sounds_are_wav():
    for sound in (play_back.melody_sound([60, 62]), play_back.cheer_sound()):
        assert base64.b64decode(sound)[:4] == b"RIFF"


def test_the_melody_bede_plays_is_heard_as_itself():
    notes = play_back.melody("9", 5)
    heard = play_back.hear(base64.b64decode(play_back.melody_sound(notes)))
    assert [n % 12 for n in heard] == [n % 12 for n in notes]


def test_a_melody_id_is_one_learners_own():
    from fastapi import HTTPException

    from routers import play_back as router

    minted = router.mint_melody_id("Ava", "6", 42)
    assert router.read_melody_id("Ava", minted) == ("6", 42)
    for student, value in (("Ben", minted), ("Ava", minted[:-1] + "0"), ("Ava", "nonsense")):
        if value != minted or student != "Ava":
            with pytest.raises(HTTPException):
                router.read_melody_id(student, value)


def test_nothing_about_the_child_is_recorded_and_no_model_is_asked():
    import inspect

    from routers import play_back as router

    source = inspect.getsource(router) + inspect.getsource(play_back)
    for word in ("record_activity", "process_evidence", "MasteryProfile", "ai_service", "log_event", "_client", "db.add", "commit("):
        assert word not in source, word
