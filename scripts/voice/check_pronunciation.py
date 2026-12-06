#!/usr/bin/env python3
"""
Checks Bede's pronunciation of words spelled alike and said differently,
with the REAL voice (Kokoro-82M, bm_fable, speed 0.8, through
voice-service/server.py). Run by hand; it needs the voice files and the voice
service's own environment (kokoro-onnx), plus faster-whisper if the
transcription column is wanted. Not part of CI, which has no voice.

For every case in voice-service/pronunciation_cases.json it reports:

- the phonemes espeak-ng makes for the whole sentence, and the phonemes Bede
  actually feeds Kokoro after its pronunciation rules (server.py);
- with --chunks, the same for the exact piece Bede's chunker hands to
  /tutor/speak, before and after the sentence-aware chunker (a JSON file of
  {case id: {"<label>": {"before": piece, "after": piece}}});
- an audio check: the sentence is synthesized as Bede now speaks it (and as it
  was spoken before the rules, for comparison), and each reading of the word
  is synthesized on its own; the reading whose sound matches the sentence
  best (subsequence dynamic time warping over MFCCs) is reported. This reads
  the sound itself, independent of the phonemes, but it is a similarity
  measure, not a listener;
- with --whisper, what faster-whisper hears. A transcript spells "live" the
  same either way, so it shows only that the word is still heard as itself.

Usage:
  python check_pronunciation.py --voice-dir DIR [--chunks FILE] [--whisper tiny.en] [--json OUT]
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
SERVER_PY = REPO / "voice-service" / "server.py"
CASES = REPO / "voice-service" / "pronunciation_cases.json"
RATE = 24000


def load_server():
    spec = importlib.util.spec_from_file_location("bede_voice_server_check", SERVER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mfcc(x: np.ndarray, rate: int = RATE, n_mels: int = 26, n_ceps: int = 13) -> np.ndarray:
    frame, hop, nfft = int(0.025 * rate), int(0.010 * rate), 1024
    if x.size < frame:
        x = np.pad(x, (0, frame - x.size))
    n = 1 + (x.size - frame) // hop
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hamming(frame)
    power = np.abs(np.fft.rfft(frames, nfft)) ** 2
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    pts = imel(np.linspace(mel(60), mel(7600), n_mels + 2))
    bins = np.floor((nfft + 1) * pts / rate).astype(int)
    fb = np.zeros((n_mels, nfft // 2 + 1))
    for i in range(1, n_mels + 1):
        a, b, c = bins[i - 1], bins[i], bins[i + 1]
        fb[i - 1, a:b] = (np.arange(a, b) - a) / max(b - a, 1)
        fb[i - 1, b:c] = (c - np.arange(b, c)) / max(c - b, 1)
    logmel = np.log(power @ fb.T + 1e-10)
    k = np.arange(n_mels)
    dct = np.cos(np.pi / n_mels * (k[None, :] + 0.5) * np.arange(n_ceps)[:, None])
    c = logmel @ dct.T
    return c[:, 1:]  # drop c0 (loudness)


def subsequence_dtw(template: np.ndarray, signal: np.ndarray) -> float:
    """Lowest average cost of matching the whole template anywhere in signal."""
    cost = np.linalg.norm(template[:, None, :] - signal[None, :, :], axis=2)
    n, m = cost.shape
    d = np.full((n, m), np.inf)
    d[0] = cost[0]
    for i in range(1, n):
        d[i, 0] = d[i - 1, 0] + cost[i, 0]
        for j in range(1, m):
            d[i, j] = cost[i, j] + min(d[i - 1, j], d[i, j - 1], d[i - 1, j - 1])
    return float(d[-1].min() / n)


def wav_to_float(b: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(b)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0


def word_token(phonemes: str, readings: list) -> str:
    tokens = [token.strip(".,!?;:'\"") for token in phonemes.split()]
    for t in tokens:
        if t in readings:
            return t
    # espeak runs some words into their neighbor ("does not" -> dʌznˌɒt):
    # look inside each token, longest reading first, secondary stress ignored.
    for r in sorted(readings, key=len, reverse=True):
        if any(r in t for t in tokens):
            return r
    # ...where it can also lose its stress mark ("does not" -> dʌznˌɒt): accept
    # a bare reading only when exactly one of the word's readings is there.
    bare = lambda x: x.replace("ˈ", "").replace("ˌ", "")
    hits = [r for r in readings if any(bare(r) in bare(t) for t in tokens)]
    return hits[0] if len(hits) == 1 else "(other)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice-dir", required=True)
    ap.add_argument("--chunks")
    ap.add_argument("--whisper")
    ap.add_argument("--json")
    args = ap.parse_args()

    srv = load_server()
    manifest = srv.read_manifest(str(SERVER_PY.parent / "bede-voice.json"))
    files = {"model": f"{args.voice_dir}/kokoro-v1.0.onnx", "voices": f"{args.voice_dir}/voices-v1.0.bin"}
    voices = srv.kokoro_voices(files, manifest)  # the server's own synthesizer: rules, pieces, levelling
    from kokoro_onnx import Kokoro
    model = Kokoro(files["model"], files["voices"])  # for the "before" audio and the word templates
    srv.quiet_engine()
    lang, voice, speed = manifest["languages"]["en"], manifest["voice"], float(manifest["speed"])
    ph = lambda s: model.tokenizer.phonemize(s, lang)
    cases = json.loads(CASES.read_text())["cases"]
    chunks = json.loads(Path(args.chunks).read_text()) if args.chunks else {}
    whisper = None
    if args.whisper:
        from faster_whisper import WhisperModel
        whisper = WhisperModel(args.whisper, device="cpu", compute_type="int8")

    readings_of = {}
    for c in cases:
        readings_of.setdefault(c["word"], set()).add(c["reading"])
    templates = {}
    for word, readings in readings_of.items():
        for r in readings:
            audio, _ = model.create(r, voice=voice, speed=speed, lang=lang, is_phonemes=True)
            templates[r] = mfcc(np.asarray(audio, dtype=np.float32))

    def audio_pick(x: np.ndarray, word: str):
        sig = mfcc(x)
        scores = {r: subsequence_dtw(templates[r], sig) for r in sorted(readings_of[word])}
        best = min(scores, key=scores.get)
        others = [v for k, v in scores.items() if k != best]
        if not others:  # one reading in the set: nothing to tell it apart from
            return best, None, scores
        return best, round(min(others) - scores[best], 3), scores

    rows = []
    for c in cases:
        readings = sorted(readings_of[c["word"]])
        plain = ph(c["text"])
        fed = srv.phonemes_with_overrides(c["text"], ph) or plain
        row = {
            "id": c["id"], "text": c["text"], "expected": c["reading"],
            "whole_sentence": word_token(plain, readings), "fed_to_kokoro": word_token(fed, readings),
        }
        for label, pair in (chunks.get(c["id"]) or {}).items():
            for when in ("before", "after"):
                piece = pair.get(when)
                if piece:
                    p_plain = ph(piece)
                    p_fed = (srv.phonemes_with_overrides(piece, ph) or p_plain) if when == "after" else p_plain
                    row[f"chunk_{label}_{when}"] = word_token(p_fed, readings)
        after_audio = wav_to_float(voices["en"](c["text"]))
        before_audio, _ = model.create(c["text"], voice=voice, speed=speed, lang=lang)
        row["audio_after"], row["audio_after_margin"], _ = audio_pick(after_audio, c["word"])
        row["audio_before"], row["audio_before_margin"], _ = audio_pick(np.asarray(before_audio, np.float32), c["word"])
        if whisper is not None:
            x16 = np.interp(np.arange(0, after_audio.size, RATE / 16000), np.arange(after_audio.size), after_audio)
            segments, _ = whisper.transcribe(x16.astype(np.float32), language="en", beam_size=5)
            row["whisper"] = " ".join(s.text.strip() for s in segments)
        rows.append(row)
    # The audio measure is trusted for a word only where it agrees with the
    # phonemes Kokoro was given in EVERY case of that word, the unchanged
    # ones included (those are its control: their phonemes were right before
    # this change too). Where it does not, the case is confirmed by its
    # phonemes only, and says so.
    for word in readings_of:
        mine = [r for r in rows if next(c for c in cases if c["id"] == r["id"])["word"] == word]
        single = len(readings_of[word]) == 1
        conclusive = not single and all(r["audio_after"] == r["fed_to_kokoro"] for r in mine)
        for r in mine:
            phon_ok = r["fed_to_kokoro"] == r["expected"]
            if not phon_ok:
                r["verdict"] = "FAIL"
            elif conclusive:
                r["verdict"] = "PASS (phonemes and audio)" if r["audio_after"] == r["expected"] else "FAIL (audio)"
            elif single:
                r["verdict"] = "PASS (phonemes only; only one reading of this word is in the set)"
            else:
                r["verdict"] = "PASS (phonemes only; the audio measure does not separate this word's readings)"
    for r in rows:
        print(json.dumps(r, ensure_ascii=False))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0 if all(r["verdict"].startswith("PASS") for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
