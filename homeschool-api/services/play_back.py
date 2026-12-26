"""Play It Back, grades 3-12: Bede plays a short melody, the child plays or
sings it back, and code says which notes were heard.

No model hears, judges or words anything. The melody is a walk on the C major
scale that never repeats a note straight away, so a held note that wavers, or
a breath in the middle of it, is still one note. Any octave counts.

Nothing is recorded about the child: no work record, no estimate, no count.
Bede does not score musical talent (services/diagnostic/music.py). The
recording is read in memory and dropped.

A first screen on generated tones only: real voices and instruments are
untested, and it hears one note at a time.
"""
from __future__ import annotations

import base64
import io
import random
from typing import Optional

import numpy as np
import soundfile as sf

RATE = 22050
SCALE = (60, 62, 64, 65, 67, 69, 71, 72)          # C4 to C5
NAMES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")
NAMES_ES = ("do", "do♯", "re", "re♯", "mi", "fa", "fa♯", "sol", "sol♯", "la", "la♯", "si")
LENGTH = {"3": 4, "6": 5, "9": 7}                 # notes in a melody, by level
LEAP = {"3": 1, "6": 2, "9": 3}                   # the widest step, in scale degrees
MAX_SECONDS = 15
_HOP = 256
_MIN_FRAMES = 9                                   # about 0.1 s


def melody(level: str, seed: int) -> list[int]:
    rng = random.Random(f"play-back:{level}:{seed}")
    at = rng.choice((0, 2, 4))
    out = [SCALE[at]]
    while len(out) < LENGTH[level]:
        steps = [s for s in range(-LEAP[level], LEAP[level] + 1) if s and 0 <= at + s < len(SCALE)]
        at += rng.choice(steps)
        out.append(SCALE[at])
    return out


def name_of(midi: int, locale: str) -> str:
    return (NAMES_ES if locale == "es" else NAMES)[midi % 12]


def _tone(midi: int, seconds: float) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    f = 440 * 2 ** ((midi - 69) / 12)
    y = sum(a * np.sin(2 * np.pi * f * k * t) * np.exp(-t * (2 + k)) for k, a in enumerate((1, .5, .25, .12), 1))
    return y * np.minimum(1, t / 0.005) * np.minimum(1, (seconds - t) / 0.03)


def _wav(y: np.ndarray) -> str:
    out = io.BytesIO()
    sf.write(out, 0.5 * y / max(1e-9, np.abs(y).max()), RATE, format="WAV", subtype="PCM_16")
    return base64.b64encode(out.getvalue()).decode("ascii")


def melody_sound(notes: list[int]) -> str:
    """The melody as a WAV, base64."""
    gap = np.zeros(int(RATE * 0.05))
    return _wav(np.concatenate([part for n in notes for part in (_tone(n, 0.55), gap)]))


def cheer_sound() -> str:
    """A quick rising arpeggio that rings into a chord."""
    parts = [(0.00, 72), (0.09, 76), (0.18, 79), (0.27, 84), (0.45, 72), (0.45, 76), (0.45, 79), (0.45, 84)]
    out = np.zeros(int(RATE * 1.4))
    for start, midi in parts:
        tone = _tone(midi, 1.4 - start)
        i = int(RATE * start)
        out[i:i + len(tone)] += tone[:len(out) - i]
    return _wav(out)


def hear(raw: bytes) -> Optional[list[int]]:
    """The notes in a WAV recording, one after another, or None when it cannot
    be read or is too long. Blocking: call from a worker thread."""
    import librosa

    try:
        samples, rate = sf.read(io.BytesIO(raw), dtype="float32", always_2d=True)
    except (sf.LibsndfileError, RuntimeError, ValueError):
        return None
    y = samples.mean(axis=1)
    if not rate or len(y) > MAX_SECONDS * rate:
        return None
    if len(y) < rate // 4 or np.abs(y).max() < 0.01:
        return []
    if rate != RATE:
        y = librosa.resample(y, orig_sr=rate, target_sr=RATE)
    f0, voiced, _ = librosa.pyin(y, sr=RATE, fmin=librosa.note_to_hz("C3"),
                                 fmax=librosa.note_to_hz("C7"), hop_length=_HOP)
    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=_HOP)[0][:len(f0)]
    f0, voiced = f0[:len(rms)], voiced[:len(rms)]
    heard = voiced & (rms > 0.2 * rms.max()) & np.isfinite(f0)
    if not heard.any():
        return []
    pitch = librosa.hz_to_midi(np.where(heard, f0, 440.0))
    # An instrument or voice tuned a little flat or sharp is read against
    # itself: take off its usual distance from the nearest semitone first.
    offset = np.angle(np.mean(np.exp(2j * np.pi * pitch[heard]))) / (2 * np.pi)
    midi = np.where(heard, np.round(pitch - offset), -1).astype(int)
    notes: list[int] = []
    start = 0
    for i in range(1, len(midi) + 1):
        if i == len(midi) or midi[i] != midi[start]:
            note = int(midi[start])
            if note >= 0 and i - start >= _MIN_FRAMES and (not notes or notes[-1] % 12 != note % 12):
                notes.append(note)
            start = i
    return notes


def matched(asked: list[int], heard: list[int]) -> int:
    """How many notes from the start were right, in any octave."""
    count = 0
    for a, h in zip(asked, heard, strict=False):
        if a % 12 != h % 12:
            break
        count += 1
    return count
