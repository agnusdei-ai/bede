"""The NumPy speaker encoder must equal the original Resemblyzer/PyTorch model.

tests/data/speaker_encoder_golden.json holds embeddings produced by the ORIGINAL
Resemblyzer 0.1.4 model (pretrained.pt) for deterministic synthetic waveforms.
These tests compare services/speaker_encoder.py against them, so CI proves the
two agree without installing PyTorch. Voice thresholds and every enrolled voice
profile depend on that equality.

Synthetic tones only: no learner voice data, and not an accuracy or
speaker-discrimination qualification.
"""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from services import speaker_encoder
from services.speaker_encoder import SpeakerEncoder

GOLDEN = json.loads((Path(__file__).parent / "data" / "speaker_encoder_golden.json").read_text())["cases"]


def tone(seconds: float, f0: float) -> np.ndarray:
    """The recipe the golden embeddings were made from. Deterministic: no RNG."""
    t = np.arange(int(16000 * seconds), dtype=np.float64) / 16000
    x = sum(np.sin(2 * np.pi * f0 * k * t + 0.37 * k) / k for k in range(1, 9)) * (
        0.65 + 0.35 * np.sin(2 * np.pi * 3.1 * t)
    )
    return (x / np.abs(x).max() * 0.5).astype(np.float32)


@pytest.fixture(scope="module")
def encoder() -> SpeakerEncoder:
    return SpeakerEncoder()


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_embedding_equals_the_original_model(encoder, name):
    case = GOLDEN[name]
    got = encoder.embed_utterance(tone(case["seconds"], case["f0"]))
    want = np.asarray(case["embedding"], dtype=np.float64)
    cosine = float(np.dot(got, want) / (np.linalg.norm(got) * np.linalg.norm(want)))
    assert got.shape == (256,) and got.dtype == np.float32
    assert cosine > 0.99999, f"{name}: cosine {cosine} vs the original model"
    assert np.max(np.abs(got - want)) < 1e-4


def test_embedding_is_unit_length_and_non_negative(encoder):
    emb = encoder.embed_utterance(tone(2.0, 150.0))
    assert abs(float(np.linalg.norm(emb)) - 1.0) < 1e-5
    assert np.all(emb >= 0.0)


def test_embedding_is_deterministic(encoder):
    wav = tone(2.5, 170.0)
    assert np.array_equal(encoder.embed_utterance(wav), encoder.embed_utterance(wav))


def test_different_voices_give_different_embeddings(encoder):
    a = encoder.embed_utterance(tone(2.0, 110.0))
    b = encoder.embed_utterance(tone(2.0, 260.0))
    assert float(np.dot(a, b)) < 0.97, "two different tones should not look identical"


def test_clips_shorter_and_longer_than_one_partial_both_work(encoder):
    for seconds in (0.3, 1.0, 1.6, 7.9):
        emb = encoder.embed_utterance(tone(seconds, 140.0))
        assert emb.shape == (256,) and np.all(np.isfinite(emb))


def test_altered_weights_are_refused(tmp_path):
    bad = tmp_path / "ge2e_weights.npz"
    shutil.copy(speaker_encoder.WEIGHTS_PATH, bad)
    with open(bad, "ab") as handle:
        handle.write(b"x")
    with pytest.raises(RuntimeError, match="pinned checksum"):
        SpeakerEncoder(bad)


def test_missing_weights_are_refused(tmp_path):
    with pytest.raises(OSError):
        SpeakerEncoder(tmp_path / "absent.npz")


def test_weights_never_load_pickled_objects(tmp_path):
    """allow_pickle=False: a weights file cannot smuggle code in through np.load."""
    import hashlib
    import io

    buf = io.BytesIO()
    np.savez(buf, evil=np.array([object()], dtype=object))
    raw = buf.getvalue()
    path = tmp_path / "evil.npz"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        SpeakerEncoder(path, expected_sha256=hashlib.sha256(raw).hexdigest())
