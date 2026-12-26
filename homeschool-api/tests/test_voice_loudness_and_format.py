"""
Bede's local voice is loud enough, never clips, and is small on the wire
where it crosses the internet (owner report 2026-11-30: on the public demo
Bede was "barely audible or decipherable"; Kokoro's raw output measured about
-24 dBFS RMS with peaks at 0 dBFS, and every line went out as WAV).

1. Every line is levelled to TARGET_DBFS (gated RMS) and held under
   CEILING_DBFS, on the real to_wav path, and the synthesizer the server
   builds really calls it after joining a line's parts.
2. The public demo asks the voice for AAC; a product install never does; a
   voice without the encoder (or one that fails) answers WAV, never silence.
"""
from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import re
import sys
import threading
import types
import urllib.request
import wave
from pathlib import Path

import pytest

import services.voice_synthesis as vs
from core.config import settings

np = pytest.importorskip("numpy")

REPO = Path(__file__).resolve().parents[2]
SERVER_PY = REPO / "voice-service" / "server.py"
MANIFEST = REPO / "voice-service" / "bede-voice.json"
RATE = 24000


def _load_server():
    spec = importlib.util.spec_from_file_location("bede_voice_server_level", SERVER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _speechlike(seconds: float, rms_dbfs: float, spikes: int = 40, seed: int = 1):
    """Syllable-like bursts with pauses between phrases, scaled to an RMS, plus
    a few full-scale spikes like the peaks Kokoro produces."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    env = (np.sin(2 * np.pi * 3 * t) > 0) * np.abs(np.sin(2 * np.pi * 1.5 * t)) * ((t % 2.0) < 1.6)
    x = (rng.standard_normal(t.size) * 0.3 + np.sin(2 * np.pi * 180 * t) * 0.3) * env
    x = x / np.sqrt(np.mean(x ** 2)) * 10 ** (rms_dbfs / 20)
    idx = rng.choice(t.size, spikes, replace=False)
    x[idx] = np.where(x[idx] >= 0, 1.0, -1.0)
    return np.clip(x, -1, 1).astype(np.float32)


def _decode(wav_bytes: bytes):
    with wave.open(io.BytesIO(wav_bytes)) as w:
        assert (w.getnchannels(), w.getsampwidth()) == (1, 2)
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32767.0


def _peak_dbfs(x) -> float:
    return 20 * np.log10(float(np.max(np.abs(x))))


# ── 1. Loudness ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("label,rms_in", [("quiet", -36.0), ("kokoro-like", -24.0), ("hot", -8.0)])
def test_every_line_lands_at_the_target_loudness_with_no_peak_over_the_ceiling(label, rms_in):
    mod = _load_server()
    raw = _speechlike(9.0, rms_in)
    assert _peak_dbfs(raw) > -0.1, "the input must reach full scale, as Kokoro's did"
    out = _decode(mod.to_wav(mod.level(raw, RATE), RATE))
    assert abs(mod.loudness_dbfs(out, RATE) - mod.TARGET_DBFS) <= 1.5, label
    # A 16-bit sample rounds to within one step of the float it came from.
    assert _peak_dbfs(out) <= mod.CEILING_DBFS + 0.01, label
    assert out.size == raw.size


def test_the_targets_are_typical_speech_loudness_and_a_safe_ceiling():
    mod = _load_server()
    assert mod.TARGET_DBFS == -18.0 and mod.CEILING_DBFS == -1.0


def test_silence_is_left_silent_not_raised_into_noise():
    mod = _load_server()
    hiss = (np.random.default_rng(2).standard_normal(RATE) * 1e-4).astype(np.float32)
    assert np.max(np.abs(mod.level(hiss, RATE))) < 1e-3


def test_the_server_s_synthesizer_levels_the_whole_joined_line():
    """Driven through kokoro_voices with a stand-in Kokoro whose output is
    quiet and has one full-scale peak: what the server returns is levelled,
    which only happens if the speak() it builds calls level() on the line."""
    mod = _load_server()

    class FakeKokoro:
        def __init__(self, model, voices):
            self.voices = {"bm_fable": object()}

        def create(self, text, voice, speed, lang):
            return _speechlike(2.0, -32.0, spikes=3, seed=len(text)), RATE

    fake_kokoro = types.ModuleType("kokoro_onnx")
    fake_kokoro.Kokoro = FakeKokoro
    fake_ort = types.ModuleType("onnxruntime")
    fake_ort.disable_telemetry_events = lambda: None
    saved = {k: sys.modules.get(k) for k in ("kokoro_onnx", "onnxruntime")}
    sys.modules.update(kokoro_onnx=fake_kokoro, onnxruntime=fake_ort)
    try:
        voices = mod.kokoro_voices({"model": "m", "voices": "v"}, json.loads(MANIFEST.read_text()))
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    out = _decode(voices["en"]("First sentence here. And a second one."))
    assert abs(mod.loudness_dbfs(out, RATE) - mod.TARGET_DBFS) <= 1.5
    assert _peak_dbfs(out) <= mod.CEILING_DBFS + 0.01


# ── 2. AAC on the demo, WAV everywhere else ────────────────────────────────

class _Tone:
    """A synthesizer returning a real WAV of `seconds` of tone."""

    def __init__(self, mod, seconds: float = 2.0):
        t = np.arange(int(seconds * RATE)) / RATE
        self.wav = mod.to_wav((0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32))
        self.calls = 0

    def __call__(self, text: str) -> bytes:
        self.calls += 1
        return self.wav


@pytest.fixture
def served():
    started = []

    def start(mod, voices):
        httpd = mod.serve("127.0.0.1", 0, voices)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield start
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def _post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("Content-Type"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read()


def _use_local_voice(monkeypatch, base, deployment):
    monkeypatch.setattr(settings, "tts_provider", "local")
    monkeypatch.setattr(settings, "local_tts_url", base)
    monkeypatch.setattr(settings, "bede_deployment", deployment)
    vs._http_client = None


def _speak_route(locale="en"):
    from models.schemas import SpeakRequest
    from routers.tutor import speak

    try:
        return asyncio.run(speak(SpeakRequest(text="Good morning."), auth={"role": "child", "locale": locale}))
    finally:
        asyncio.run(vs.aclose_http_client())


def test_the_demo_asks_for_aac_and_a_product_install_never_does(monkeypatch):
    monkeypatch.setattr(settings, "bede_deployment", "public_demo")
    assert vs._local_audio_format() == "aac"
    monkeypatch.setattr(settings, "bede_deployment", "")
    assert vs._local_audio_format() == "wav"


def test_on_the_demo_the_speak_route_returns_the_voice_s_aac(monkeypatch, served):
    mod = _load_server()
    asked = []
    monkeypatch.setattr(mod, "to_aac", lambda wav: asked.append(len(wav)) or b"\xff\xf1AAC")
    base = served(mod, {"en": _Tone(mod)})
    _use_local_voice(monkeypatch, base, "public_demo")
    resp = _speak_route()
    assert (resp.status_code, resp.media_type, resp.body) == (200, "audio/aac", b"\xff\xf1AAC")
    assert len(asked) == 1


def test_on_a_product_install_the_speak_route_is_unchanged_wav(monkeypatch, served):
    mod = _load_server()
    monkeypatch.setattr(mod, "to_aac", lambda wav: pytest.fail("a product install asked for AAC"))
    tone = _Tone(mod)
    base = served(mod, {"en": tone})
    _use_local_voice(monkeypatch, base, "")
    resp = _speak_route()
    assert (resp.status_code, resp.media_type, resp.body) == (200, "audio/wav", tone.wav)


def test_on_the_demo_a_voice_without_the_encoder_answers_wav_not_silence(monkeypatch, served):
    mod = _load_server()
    monkeypatch.setitem(sys.modules, "av", None)  # `import av` raises ImportError
    tone = _Tone(mod)
    base = served(mod, {"en": tone})
    _use_local_voice(monkeypatch, base, "public_demo")
    resp = _speak_route()
    assert (resp.status_code, resp.media_type, resp.body) == (200, "audio/wav", tone.wav)


def test_an_encoder_that_fails_answers_wav_too(monkeypatch, served):
    mod = _load_server()
    broken = types.ModuleType("av")
    broken.open = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("encoder exploded"))
    monkeypatch.setitem(sys.modules, "av", broken)
    tone = _Tone(mod)
    base = served(mod, {"en": tone})
    status, ctype, body = _post(base + "/synthesize", {"text": "Hello", "locale": "en", "format": "aac"})
    assert (status, ctype, body) == (200, "audio/wav", tone.wav)


def test_an_unknown_format_is_refused_without_speaking(served):
    mod = _load_server()
    tone = _Tone(mod)
    base = served(mod, {"en": tone})
    assert _post(base + "/synthesize", {"text": "Hello", "locale": "en", "format": "mp3"})[0] == 400
    assert tone.calls == 0


def test_the_real_encoder_makes_aac_that_decodes_to_the_right_length(served):
    """Needs PyAV, which only the demo image's voice installs
    (voice-service/requirements-demo.lock.txt); skipped where it is absent."""
    av = pytest.importorskip("av")
    mod = _load_server()
    tone = _Tone(mod, seconds=3.0)
    base = served(mod, {"en": tone})
    status, ctype, body = _post(base + "/synthesize", {"text": "Hello", "locale": "en", "format": "aac"})
    assert (status, ctype) == (200, "audio/aac")
    assert body[:2] in (b"\xff\xf1", b"\xff\xf9"), "ADTS sync word"
    assert len(body) < len(tone.wav) / 4
    with av.open(io.BytesIO(body)) as c:
        frames = list(c.decode(audio=0))
    assert frames[0].layout.nb_channels == 1 and frames[0].sample_rate == RATE
    seconds = sum(f.samples for f in frames) / RATE
    assert abs(seconds - 3.0) < 0.15  # AAC adds one frame of priming


def test_only_the_demo_image_installs_the_encoder():
    demo = (REPO / "deploy" / "demo" / "Dockerfile").read_text()
    stages = re.split(r"^FROM ", demo, flags=re.M)[1:]
    assert len(stages) == 2, "the demo image has a voice stage and an API stage"
    voice_stage, api_stage = stages
    assert "requirements-demo" not in api_stage
    assert "--require-hashes -r /opt/voice/requirements-demo.lock.txt" in voice_stage
    assert "requirements-demo" not in (REPO / "voice-service" / "Dockerfile").read_text()
    lock = (REPO / "voice-service" / "requirements-demo.lock.txt").read_text()
    assert "av==" in lock and "--hash=sha256:" in lock
    # The product voice image's own lockfile does not carry it.
    assert "\nav==" not in (REPO / "voice-service" / "requirements.lock.txt").read_text()
