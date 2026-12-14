"""Diagnostic: how well plain signal processing hears the test clips (no model). usage: pitchcheck.py"""
import glob, json, os, time, warnings
warnings.filterwarnings("ignore")
import librosa, numpy as np
base = os.path.expanduser("~/Bede-Acceptance/vision-audio")
out = {}
for path in sorted(glob.glob(base + "/inputs/*.wav")):
    if path.endswith("speech.wav"):
        continue
    t = time.monotonic()
    y, sr = librosa.load(path, sr=22050, mono=True)
    f0, voiced, _ = librosa.pyin(y, sr=sr, fmin=librosa.note_to_hz("C2"), fmax=librosa.note_to_hz("C7"), hop_length=256)
    # A note ends where the sound drops away or the pitch moves to another semitone.
    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=256)[0][:len(f0)]
    heard = voiced[:len(rms)] & (rms > 0.25 * rms.max())
    midi = np.where(heard, np.round(librosa.hz_to_midi(np.nan_to_num(f0[:len(rms)], nan=1.0))), -1)
    notes, start = [], 0
    for i in range(1, len(midi) + 1):
        if i == len(midi) or midi[i] != midi[start]:
            if midi[start] >= 0 and i - start >= 8:
                notes.append(librosa.midi_to_note(int(midi[start]), unicode=False))
            start = i
    out[os.path.basename(path)] = {"notes": notes, "seconds": round(time.monotonic() - t, 2)}
    print(os.path.basename(path), out[os.path.basename(path)])
json.dump(out, open(base + "/pitch-code.json", "w"), indent=1)
