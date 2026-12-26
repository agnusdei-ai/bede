"""
The GE2E speaker encoder used by voice sign-in, run in NumPy.

This is Resemblyzer's pretrained speaker encoder (a 3-layer LSTM over 40-band
mel spectrograms, then a linear layer, ReLU and L2 normalisation), computed
without PyTorch. The weights are the unmodified Resemblyzer 0.1.4 weights,
stored as plain arrays in third_party/resemblyzer/ (see its README for the
source, licence and checksums). Embeddings therefore equal the original
model's to float32 rounding, so the voice thresholds in services/voice_auth.py
and every enrolled voice profile are unchanged.

Why it exists: Resemblyzer imports PyTorch, which is about 800 MB of the API
image and the reason that image needs a C compiler (its webrtcvad dependency).
Voice sign-in only ever called `embed_utterance`, which needs none of that.

Fail closed: the weights file is checked against a pinned SHA-256 before it is
used. A missing, altered or unreadable file raises, and voice_auth treats that
as "speaker encoder unavailable" — enrolment and verification are refused, never
approximated.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

# Hyper-parameters of the pretrained model (Resemblyzer's hparams.py). They are
# part of the weights' contract, not tunables.
SAMPLING_RATE = 16000
MEL_WINDOW_LENGTH_MS = 25
MEL_WINDOW_STEP_MS = 10
MEL_N_CHANNELS = 40
PARTIALS_N_FRAMES = 160  # 1600 ms
HIDDEN_SIZE = 256
EMBEDDING_SIZE = 256
NUM_LAYERS = 3

WEIGHTS_PATH = Path(__file__).resolve().parent.parent / "third_party" / "resemblyzer" / "ge2e_weights.npz"
WEIGHTS_SHA256 = "88c9f45e91ab8e672a55c2d54bc072a05f7b37b1729a7d73b1db4839d706e863"


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def compute_partial_slices(n_samples: int, rate: float = 1.3, min_coverage: float = 0.75):
    """Where to split an utterance into 1.6 s partials (Resemblyzer's rule)."""
    assert 0 < min_coverage <= 1
    samples_per_frame = int(SAMPLING_RATE * MEL_WINDOW_STEP_MS / 1000)
    n_frames = int(np.ceil((n_samples + 1) / samples_per_frame))
    frame_step = int(np.round((SAMPLING_RATE / rate) / samples_per_frame))
    assert 0 < frame_step <= PARTIALS_N_FRAMES

    wav_slices, mel_slices = [], []
    steps = max(1, n_frames - PARTIALS_N_FRAMES + frame_step + 1)
    for i in range(0, steps, frame_step):
        mel_range = np.array([i, i + PARTIALS_N_FRAMES])
        wav_range = mel_range * samples_per_frame
        mel_slices.append(slice(*mel_range))
        wav_slices.append(slice(*wav_range))

    last = wav_slices[-1]
    coverage = (n_samples - last.start) / (last.stop - last.start)
    if coverage < min_coverage and len(mel_slices) > 1:
        mel_slices = mel_slices[:-1]
        wav_slices = wav_slices[:-1]
    return wav_slices, mel_slices


def wav_to_mel_spectrogram(wav: np.ndarray) -> np.ndarray:
    """Mel spectrogram (not log-mel), frames x 40 — the encoder's input."""
    import librosa

    frames = librosa.feature.melspectrogram(
        y=wav,
        sr=SAMPLING_RATE,
        n_fft=int(SAMPLING_RATE * MEL_WINDOW_LENGTH_MS / 1000),
        hop_length=int(SAMPLING_RATE * MEL_WINDOW_STEP_MS / 1000),
        n_mels=MEL_N_CHANNELS,
    )
    return frames.astype(np.float32).T


class SpeakerEncoder:
    """Loads the pinned weights once and embeds utterances."""

    def __init__(self, weights_path: Path | str = WEIGHTS_PATH, expected_sha256: str = WEIGHTS_SHA256):
        raw = Path(weights_path).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected_sha256:
            raise RuntimeError("Speaker encoder weights do not match the pinned checksum")
        import io

        with np.load(io.BytesIO(raw), allow_pickle=False) as npz:
            w = {name: np.asarray(npz[name], dtype=np.float32) for name in npz.files}
        self._layers = []
        for layer in range(NUM_LAYERS):
            self._layers.append(
                (
                    np.ascontiguousarray(w[f"lstm__weight_ih_l{layer}"].T),
                    np.ascontiguousarray(w[f"lstm__weight_hh_l{layer}"].T),
                    w[f"lstm__bias_ih_l{layer}"] + w[f"lstm__bias_hh_l{layer}"],
                )
            )
        self._linear_w = np.ascontiguousarray(w["linear__weight"].T)
        self._linear_b = w["linear__bias"]

    def _forward(self, mels: np.ndarray) -> np.ndarray:
        """(batch, frames, 40) -> (batch, 256) unit-length, non-negative embeddings."""
        x = mels.astype(np.float32, copy=False)
        batch, steps, _ = x.shape
        h = np.zeros((batch, HIDDEN_SIZE), dtype=np.float32)
        for w_ih, w_hh, bias in self._layers:
            # The input projection for the whole sequence at once; only the
            # recurrent part has to run step by step.
            projected = x @ w_ih + bias
            h = np.zeros((batch, HIDDEN_SIZE), dtype=np.float32)
            c = np.zeros((batch, HIDDEN_SIZE), dtype=np.float32)
            out = np.empty((batch, steps, HIDDEN_SIZE), dtype=np.float32)
            for t in range(steps):
                gates = projected[:, t, :] + h @ w_hh
                i, f, g, o = np.split(gates, 4, axis=1)  # PyTorch gate order
                c = _sigmoid(f) * c + _sigmoid(i) * np.tanh(g)
                h = _sigmoid(o) * np.tanh(c)
                out[:, t, :] = h
            x = out
        raw = np.maximum(h @ self._linear_w + self._linear_b, 0.0)
        return raw / np.linalg.norm(raw, axis=1, keepdims=True)

    def embed_utterance(self, wav: np.ndarray, rate: float = 1.3, min_coverage: float = 0.75) -> np.ndarray:
        """One L2-normalised 256-d embedding for a waveform (16 kHz float32)."""
        wav_slices, mel_slices = compute_partial_slices(len(wav), rate, min_coverage)
        max_wave_length = wav_slices[-1].stop
        if max_wave_length >= len(wav):
            wav = np.pad(wav, (0, max_wave_length - len(wav)), "constant")
        mel = wav_to_mel_spectrogram(wav)
        mels = np.array([mel[s] for s in mel_slices])
        partial_embeds = self._forward(mels)
        raw_embed = np.mean(partial_embeds, axis=0)
        return (raw_embed / np.linalg.norm(raw_embed, 2)).astype(np.float32)
