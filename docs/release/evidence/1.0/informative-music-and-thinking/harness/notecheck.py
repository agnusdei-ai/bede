"""Basic Pitch against plain pitch detection on generated performances with known notes. usage: notecheck.py"""
import json, os, pathlib, time, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import numpy as np, soundfile as sf, librosa, basic_pitch
from basic_pitch.inference import predict

OUT = pathlib.Path.home() / "Bede-Acceptance/music"
SR = 22050
N = {"C": 60, "D": 62, "E": 64, "F": 65, "G": 67, "A": 69, "B": 71, "c": 72}
PIECES = {"twinkle": "CCGGAAG", "ode": "EEFGGFEDCCDEEDD", "scale": "CDEFGABc"}

def tone(midis, dur, style, rng, cents=0):
    t = np.arange(int(SR * dur)) / SR
    y = np.zeros_like(t)
    for m in midis:
        f = 440 * 2 ** ((m - 69 + cents / 100) / 12)
        if style == "recorder":   # vibrato, soft attack
            ph = 2 * np.pi * f * t + 0.6 * np.sin(2 * np.pi * 5.5 * t) * f / 200
            y += (np.sin(ph) + 0.25 * np.sin(2 * ph) + 0.08 * np.sin(3 * ph)) * np.minimum(1, t / 0.05) * np.minimum(1, (dur - t) / 0.04)
        else:                     # piano-like: harmonics that die away
            y += sum(a * np.sin(2 * np.pi * f * k * t) * np.exp(-t * (2.5 + k)) for k, a in enumerate((1, .6, .35, .2, .1), 1)) * np.minimum(1, t / 0.005)
    return 0.3 * y / len(midis)

def play(events, style, rng, noise=0.0, cents=0, gap=0.04):
    parts = [np.zeros(SR // 4)]
    for midis in events:
        dur = 0.45 * rng.uniform(0.85, 1.15)
        parts += [tone(midis, dur, style, rng, cents), np.zeros(int(SR * gap * rng.uniform(0.5, 1.5)))]
    y = np.concatenate(parts + [np.zeros(SR // 4)])
    return y + noise * rng.standard_normal(len(y))

def cases():
    for piece, letters in PIECES.items():
        asked = [N[c] for c in letters]
        wrong = asked.copy(); wrong[len(asked) // 2] += 2
        missing = asked[:2] + asked[3:]
        extra = asked[:3] + [asked[2] + 1] + asked[3:]
        for style in ("piano", "recorder"):
            yield piece, style, "right", asked, asked, {}
            yield piece, style, "wrong_note", asked, wrong, {}
            yield piece, style, "missing_note", asked, missing, {}
            yield piece, style, "extra_note", asked, extra, {}
            yield piece, style, "right_noisy", asked, asked, {"noise": 0.02}
            yield piece, style, "right_flat_30c", asked, asked, {"cents": -30}
    for style in ("piano",):
        C, F, G = (60, 64, 67), (65, 69, 72), (67, 71, 74)
        yield "chords", style, "chords", [C, F, G, C], [C, F, G, C], {}

def pyin_notes(path):
    y, sr = librosa.load(path, sr=SR, mono=True)
    f0, voiced, _ = librosa.pyin(y, sr=sr, fmin=librosa.note_to_hz("C2"), fmax=librosa.note_to_hz("C7"), hop_length=256)
    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=256)[0][:len(f0)]
    heard = voiced[:len(rms)] & (rms > 0.25 * rms.max())
    midi = np.where(heard, np.round(librosa.hz_to_midi(np.nan_to_num(f0[:len(rms)], nan=1.0))), -1)
    notes, start = [], 0
    for i in range(1, len(midi) + 1):
        if i == len(midi) or midi[i] != midi[start]:
            if midi[start] >= 0 and i - start >= 8:
                notes.append(int(midi[start]))
            start = i
    return notes

def basic_notes(path, model):
    _, _, ev = predict(str(path), model, onset_threshold=0.7, frame_threshold=0.5)
    groups = []                      # notes that start together are one chord
    for start, end, pitch, *_ in sorted(ev, key=lambda e: (e[0], e[2])):
        if groups and start - groups[-1][0] < 0.08:
            groups[-1][1].add(int(pitch))
        else:
            groups.append((start, {int(pitch)}))
    return [sorted(g) for _, g in groups]

model = pathlib.Path(basic_pitch.__file__).parent / "saved_models/icassp_2022/nmp.onnx"
rows = []
rng = np.random.default_rng(7)
for piece, style, kind, asked, played, kw in cases():
    events = [list(n) if isinstance(n, tuple) else [n] for n in played]
    path = OUT / "inputs" / f"{piece}-{style}-{kind}.wav"
    sf.write(path, play(events, style, rng, **kw), SR)
    row = dict(piece=piece, style=style, kind=kind, asked=[list(n) if isinstance(n, tuple) else [n] for n in asked], played=events)
    for name, fn in (("basic_pitch", lambda: basic_notes(path, model)), ("pyin", lambda: [[n] for n in pyin_notes(path)])):
        t = time.monotonic(); got = fn()
        row[name] = got; row[name + "_s"] = round(time.monotonic() - t, 2); row[name + "_exact"] = got == events
    rows.append(row)
json.dump(rows, open(OUT / "detectors.json", "w"))
for name in ("basic_pitch", "pyin"):
    print(name, f"exact {sum(r[name + '_exact'] for r in rows)}/{len(rows)}", "median s", float(np.median([r[name + '_s'] for r in rows])))
    for k in dict.fromkeys(r["kind"] for r in rows):
        rs = [r for r in rows if r["kind"] == k]
        print("   ", k, f"{sum(r[name + '_exact'] for r in rs)}/{len(rs)}", "| piano", sum(r[name + '_exact'] for r in rs if r['style'] == 'piano'), "recorder", sum(r[name + '_exact'] for r in rs if r['style'] == 'recorder'))
