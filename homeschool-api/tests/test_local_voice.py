"""
Bede's local voice (owner decisions 2026-11-18 and 2026-11-30,
docs/DECISIONS.md entry 46): Kokoro-82M with the bm_fable voice at speed 0.8,
on by default for an installed Bede.

Four properties, each verified by breaking it:

1. The voice server (`voice-service/server.py`) speaks only in the voice for
   the requested language, keeps and logs no text, never speaks Greek, and
   has no route but /synthesize and /health.
2. LOCAL_TTS_URL is held to this machine or its private network, and bad
   voice settings are refused at boot.
3. With a local voice configured, a cloud voice is never used: not by
   default, and not when a local line fails.
4. /tutor/speak speaks in the session's own language and serves the local
   voice's WAV with its own media type.

The server is driven over real HTTP with a stand-in synthesizer, so no Kokoro
model is needed here; the real voice was checked by hand (docs/VOICE_SETUP.md).
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import services.voice_synthesis as vs
from core.config import Settings, settings
from core.voice_url import VoiceUrlRefused, parse_voice_url

REPO = Path(__file__).resolve().parents[2]
SERVER_PY = REPO / "voice-service" / "server.py"
SECRET_LINE = "Remember the seven gifts, Wren"


def _load_server():
    spec = importlib.util.spec_from_file_location("bede_voice_server", SERVER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Fake:
    def __init__(self, tag: bytes, fail: bool = False):
        self.tag, self.fail, self.calls = tag, fail, 0

    def __call__(self, text: str) -> bytes:
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        return b"RIFF" + self.tag


@pytest.fixture
def voice_server():
    mod = _load_server()
    started = []

    def start(voices):
        httpd = mod.serve("127.0.0.1", 0, voices)
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        started.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield start
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def _post(url, body, raw=None):
    data = raw if raw is not None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers.get("Content-Type"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read()


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


# ── 1. The voice server ─────────────────────────────────────────────────────

def test_it_speaks_in_the_voice_for_the_requested_language(voice_server):
    en, es = _Fake(b"en"), _Fake(b"es")
    base = voice_server({"en": en, "es": es})
    status, ctype, body = _post(base + "/synthesize", {"text": "Hola", "locale": "es-MX"})
    assert (status, ctype, body) == (200, "audio/wav", b"RIFFes")
    assert (en.calls, es.calls) == (0, 1)


def test_a_language_with_no_voice_is_silent_never_another_languages_voice(voice_server):
    en = _Fake(b"en")
    base = voice_server({"en": en})
    status, _, body = _post(base + "/synthesize", {"text": "Hola", "locale": "es"})
    assert status == 404 and json.loads(body)["error"] == "no_voice_for_locale"
    assert en.calls == 0


def test_it_has_no_route_that_could_show_a_past_line_or_fetch_a_voice(voice_server):
    base = voice_server({"en": _Fake(b"en")})
    _post(base + "/synthesize", {"text": SECRET_LINE, "locale": "en"})
    for path in ("/", "/info", "/voices", "/all-voices"):
        status, body = _get(base + path)
        assert status == 404 and SECRET_LINE.encode() not in body
    assert _post(base + "/download", {"voice": "en_US-x"})[0] == 404
    assert json.loads(_get(base + "/health")[1]) == {"voices": ["en"]}


def test_no_text_is_logged_even_when_synthesis_fails(voice_server, caplog, capfd):
    base = voice_server({"en": _Fake(b"en", fail=True)})
    with caplog.at_level(logging.DEBUG):
        status, _, body = _post(base + "/synthesize", {"text": SECRET_LINE, "locale": "en"})
    assert status == 500 and json.loads(body)["error"] == "synthesis_failed"
    out, err = capfd.readouterr()
    assert SECRET_LINE not in caplog.text + out + err
    assert "RuntimeError" in caplog.text


def test_it_serves_nothing_that_could_fetch_a_voice_and_uses_no_piper():
    src = SERVER_PY.read_text()
    assert "download" not in src.split("def make_handler", 1)[1].lower()
    # Piper and its en_GB-alan-medium voice are retired (owner ruling
    # 2026-11-30): nothing in the voice image imports or names them.
    for path in (REPO / "voice-service").iterdir():
        if path.name == "COPYING" or not path.is_file():
            continue
        text = path.read_text(errors="ignore").lower()
        assert "import piper" not in text and "from piper" not in text and "piper-tts" not in text, path.name
        assert "alan-medium" not in text, path.name


# Greek is never spoken (owner ruling 2026-11-30): Greek-script text stays on
# screen and is left out of what the voice says, so it never reads out letter
# names or character codes. Latin is spoken like any other text.
@pytest.mark.parametrize("text,expected", [
    ("In Greek, love is agape (ἀγάπη), and the Word is λόγος.", "In Greek, love is agape, and the Word is."),
    ("love (ἀγάπη, agápē) here", "love (agápē) here"),
    ("Alpha and Omega: Α and Ω.", "Alpha and Omega: and."),
    ("Ora et labora. Fides, spes, caritas.", "Ora et labora. Fides, spes, caritas."),
    ("Buenos días, ¿cómo estás?", "Buenos días, ¿cómo estás?"),
    ("ἐν ἀρχῇ ἦν ὁ λόγος", ""),
    ("ἀγάπη.", ""),
])
def test_greek_script_is_left_out_of_what_is_spoken(text, expected):
    assert _load_server().speakable(text) == expected


def test_a_line_that_is_only_greek_is_not_spoken_at_all(voice_server):
    fake = _Fake(b"en")
    base = voice_server({"en": fake})
    status, _, body = _post(base + "/synthesize", {"text": "ἐν ἀρχῇ ἦν ὁ λόγος", "locale": "en"})
    assert status == 422 and json.loads(body)["error"] == "nothing_to_speak"
    assert fake.calls == 0


def test_greek_never_reaches_the_synthesizer(voice_server):
    heard = []
    base = voice_server({"en": lambda t: heard.append(t) or b"RIFF"})
    assert _post(base + "/synthesize", {"text": "The Word is λόγος, logos.", "locale": "en"})[0] == 200
    assert heard == ["The Word is, logos."]


def test_a_long_line_is_spoken_a_sentence_at_a_time():
    """Kokoro's memory grows with what it is given at once: a whole
    2000-character line peaked near 1.9 GB where sentence-sized pieces stayed
    under 1 GB (docs/PRODUCTION_SETUP.md), which is what VOICE_MEM_LIMIT is
    sized for."""
    mod = _load_server()
    line = ("Charlotte Mason believed that children are born persons, and that "
            "education is an atmosphere, a discipline, a life. ") * 17
    parts = mod.pieces(line[:2000])
    assert len(parts) > 10 and max(map(len, parts)) <= mod.PIECE_CHARS
    assert " ".join(parts).split() == line[:2000].split()
    assert all(len(p) <= mod.PIECE_CHARS for p in mod.pieces("x" * 1000 + " " + "word " * 200))
    src = SERVER_PY.read_text()
    speak = src.split("def speak(text: str", 1)[1].split("return {locale: make(lang)", 1)[0]
    # The real synthesizer hands the normalized line to speak_line, which makes it a piece at a time.
    assert "speak_line(normalize(text, lang)" in speak and "synthesize_piece(model, piece," in speak
    assert "for piece in pieces(text):" in src.split("def speak_line(", 1)[1].split("def kokoro_voices", 1)[0]


def test_the_engine_s_text_bearing_logs_are_kept_out():
    """kokoro-onnx logs every line's phonemes at DEBUG (and follows a
    LOG_LEVEL environment variable); phonemizer can log pieces of the text.
    The server keeps only their errors, and reports a failure by its type."""
    mod = _load_server()
    for name in ("kokoro_onnx", "phonemizer"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    mod.quiet_engine()
    for name in ("kokoro_onnx", "phonemizer", "phonemizer.backend"):
        assert logging.getLogger(name).getEffectiveLevel() == logging.ERROR, name
    src = SERVER_PY.read_text()
    loader = src.split("def kokoro_voices", 1)[1].split("def make(", 1)[0]
    assert loader.index("quiet_engine()") < loader.index("Kokoro(files")
    assert "    quiet_engine()\n    voices = load_voices(env)" in src


def test_onnxruntime_telemetry_is_turned_off():
    src = SERVER_PY.read_text()
    loader = src.split("def kokoro_voices", 1)[1].split("def make(", 1)[0]
    assert loader.index("disable_telemetry_events()") < loader.index("Kokoro(files")
    assert 'os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")' in loader
    assert "ENV ORT_DISABLE_TELEMETRY=1" in (REPO / "voice-service" / "Dockerfile").read_text()


def test_the_audio_is_16_bit_mono_wav_the_app_can_play():
    import io
    import struct
    import wave

    np = pytest.importorskip("numpy")
    audio = _load_server().to_wav(np.array([0.0, 0.5, -0.5, 2.0, -2.0], dtype=np.float32))
    with wave.open(io.BytesIO(audio)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 24000, 5)
        assert struct.unpack("<5h", w.readframes(5)) == (0, 16383, -16383, 32767, -32767)


@pytest.mark.parametrize("body,raw,status", [
    ({"text": "", "locale": "en"}, None, 400),
    ({"text": "x" * 2001, "locale": "en"}, None, 400),
    ({"locale": "en"}, None, 400),
    ({"text": "hi", "locale": 7}, None, 400),
    (None, b"{not json", 400),
    (None, b"x" * (17 * 1024), 413),
])
def test_bad_requests_are_refused_without_speaking(voice_server, body, raw, status):
    fake = _Fake(b"en")
    base = voice_server({"en": fake})
    assert _post(base + "/synthesize", body, raw=raw)[0] == status
    assert fake.calls == 0


def test_the_voice_comes_only_from_the_image_or_the_named_directory(tmp_path):
    mod = _load_server()
    for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
        (tmp_path / name).write_bytes(b"x")
    loaded = []
    voices = mod.load_voices({"BEDE_VOICE_DIR": str(tmp_path)},
                             factory=lambda files, manifest: loaded.append(files) or {"en": _Fake(b"x")})
    assert loaded == [{"model": str(tmp_path / "kokoro-v1.0.onnx"), "voices": str(tmp_path / "voices-v1.0.bin")}]
    assert sorted(voices) == ["en"]
    # A directory missing either file is no voice, never a partial one.
    (tmp_path / "voices-v1.0.bin").unlink()
    assert mod.load_voices({"BEDE_VOICE_DIR": str(tmp_path)}, factory=lambda f, m: {"en": _Fake(b"x")}) == {}


def test_a_voice_that_will_not_load_leaves_the_server_running_with_none(tmp_path):
    mod = _load_server()
    for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
        (tmp_path / name).write_bytes(b"x")

    def broken(files, manifest):
        raise RuntimeError("corrupt model")

    assert mod.load_voices({"BEDE_VOICE_DIR": str(tmp_path)}, factory=broken) == {}


# ── 2. Where the voice may live, refused at boot ────────────────────────────

@pytest.mark.parametrize("url", ["http://voice:5000", "http://localhost:5000", "http://host.docker.internal:5000",
                                 "http://127.0.0.1:5000", "http://192.168.1.20:5000", "http://[::1]:5000"])
def test_local_addresses_are_accepted(url):
    assert parse_voice_url(url + "/") == url


@pytest.mark.parametrize("url", ["http://tts.example.com", "https://api.openai.com", "http://8.8.8.8:5000",
                                 "http://169.254.169.254", "http://0.0.0.0:5000", "ftp://voice",
                                 "http://u:p@voice:5000", "http://voice:5000?x=1", "voice:5000"])
def test_anything_that_could_leave_the_family_s_network_is_refused(url):
    with pytest.raises(VoiceUrlRefused):
        parse_voice_url(url)


@pytest.mark.parametrize("env,message", [
    ({"TTS_PROVIDER": "browser"}, "TTS_PROVIDER"),
    ({"LOCAL_TTS_URL": "https://tts.example.com"}, "LOCAL_TTS_URL"),
])
def test_bad_voice_settings_are_refused_at_boot(monkeypatch, env, message):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(ValueError, match=message):
        Settings()


def test_installed_bede_with_no_voice_set_up_boots_and_is_silent(monkeypatch):
    # TTS_PROVIDER=local with no LOCAL_TTS_URL must start and stay silent
    # rather than refuse to boot or reach for another voice.
    monkeypatch.setenv("TTS_PROVIDER", "local")
    monkeypatch.delenv("LOCAL_TTS_URL", raising=False)
    assert Settings().tts_provider == "local"


# ── 3. Which voice speaks: the local voice by default, never the cloud ─────

# Owner rulings 2026-11-30 (docs/DECISIONS.md entry 46): a product install
# is local-only, so the cloud voice answers only on the public demo, and the
# provisional local voice is on by default, so auto picks it wherever a cloud
# voice may not be used and a LOCAL_TTS_URL is named (docker-compose.yml names
# its own `voice` service). Each row gives the answer on a product install,
# on a school pilot, then on the public demo. (The first two rows answered
# None on a product install while the local voice was optional development.)
@pytest.mark.parametrize("provider,local,key,product,demo", [
    ("", "http://voice:5000", "sk-test", "local", "openai"),  # auto: the local voice, even with a key
    ("", "http://voice:5000", "", "local", None),              # the demo is unchanged: auto never picks it there
    ("", "", "sk-test", None, "openai"),                       # a key is never a voice on a product install
    ("", "", "", None, None),                                  # no voice: text-first
    ("local", "http://voice:5000", "sk-test", "local", "local"),
    ("local", "", "sk-test", None, None),                      # asked for but not set up: silence, never OpenAI
    ("openai", "http://voice:5000", "sk-test", None, "openai"),  # the demo's explicit opt-in; never local instead
    ("openai", "", "", None, None),
    ("none", "http://voice:5000", "sk-test", None, None),
])
@pytest.mark.parametrize("deployment", ["", "school_pilot", "public_demo"])
def test_which_voice_speaks(monkeypatch, provider, local, key, product, demo, deployment):
    monkeypatch.setattr(settings, "bede_deployment", "public_demo" if deployment == "public_demo" else "")
    monkeypatch.setattr(settings, "bede_location_id", "campus-sample" if deployment == "school_pilot" else "")
    monkeypatch.setattr(settings, "bede_force_adapter", "")
    monkeypatch.setattr(settings, "bede_offline_installation", False)
    monkeypatch.setattr(settings, "tts_provider", provider)
    monkeypatch.setattr(settings, "local_tts_url", local)
    monkeypatch.setattr(settings, "openai_api_key", key)
    assert settings.deployment_profile == (deployment or "product")
    expected = demo if deployment == "public_demo" else product
    assert vs.active_provider() == expected
    assert vs.synthesis_configured() is (expected is not None)


@pytest.fixture
def local_voice(monkeypatch, voice_server):
    """A real voice server, LOCAL_TTS_URL pointing at it, TTS_PROVIDER=local
    asked for explicitly, an OpenAI key set, and OpenAI's path rigged to fail
    the test if it is ever reached."""
    def use(voices):
        base = voice_server(voices)
        monkeypatch.setattr(settings, "tts_provider", "local")
        monkeypatch.setattr(settings, "local_tts_url", base)
        monkeypatch.setattr(settings, "openai_api_key", "sk-test")

        async def _never(text):
            raise AssertionError("a cloud voice was used while a local voice is configured")

        async def _no_sleep(_):
            return None

        monkeypatch.setattr(vs, "_synthesize_openai", _never)
        monkeypatch.setattr(vs.asyncio, "sleep", _no_sleep)
        vs._http_client = None
        return base

    yield use
    asyncio.run(vs.aclose_http_client())


def test_a_line_is_spoken_by_the_local_voice(local_voice):
    local_voice({"en": _Fake(b"en"), "es": _Fake(b"es")})
    spoken = asyncio.run(vs.synthesize_speech("Hola", locale="es"))
    assert spoken == vs.SpokenAudio(b"RIFFes", "audio/wav")


def test_a_failed_local_line_is_silent_and_never_goes_to_the_cloud(local_voice):
    fake = _Fake(b"en", fail=True)
    local_voice({"en": fake})
    assert asyncio.run(vs.synthesize_speech(SECRET_LINE, locale="en")) is None
    assert fake.calls == 2  # retried once, as the OpenAI path does


def test_a_language_with_no_local_voice_is_silent_too(local_voice):
    local_voice({"en": _Fake(b"en")})
    assert asyncio.run(vs.synthesize_speech("Hola", locale="es")) is None


# ── 4. The route a child's tablet calls ─────────────────────────────────────

def test_the_speak_route_uses_the_session_s_language_and_the_local_media_type(local_voice):
    from models.schemas import SpeakRequest
    from routers.tutor import speak

    local_voice({"en": _Fake(b"en"), "es": _Fake(b"es")})
    resp = asyncio.run(speak(SpeakRequest(text="Hola"), auth={"role": "child", "locale": "es"}))
    assert (resp.status_code, resp.media_type, resp.body) == (200, "audio/wav", b"RIFFes")
    assert resp.headers["X-TTS-Configured"] == "True"


def test_the_speak_route_is_silent_with_no_voice(monkeypatch):
    from models.schemas import SpeakRequest
    from routers.tutor import speak

    monkeypatch.setattr(settings, "tts_provider", "")
    monkeypatch.setattr(settings, "local_tts_url", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    resp = asyncio.run(speak(SpeakRequest(text="Hello"), auth={"role": "child", "locale": "en"}))
    assert resp.status_code == 204 and resp.headers["X-TTS-Configured"] == "False"


# ── 5. The container: on by default, no internet, no published port ───────

def test_the_voice_container_runs_by_default_and_is_isolated():
    import yaml

    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text())
    voice = compose["services"]["voice"]
    # On by default (owner ruling 2026-11-30): a family keeps Bede's voice when
    # they update, with no profile to start and no .env edit.
    assert "profiles" not in voice
    assert "ports" not in voice and voice["networks"] == ["voice"]
    assert compose["networks"]["voice"]["internal"] is True
    assert "voice" in compose["services"]["api"]["networks"]
    assert voice["read_only"] is True and voice["cap_drop"] == ["ALL"]
    assert voice["security_opt"] == ["no-new-privileges:true"]
    assert "volumes" not in voice and "environment" not in voice
    # Only /tmp is writable: phonemizer loads espeak-ng from a copy it makes
    # there, which is why it allows exec (Docker's tmpfs default is noexec).
    assert voice["tmpfs"] == ["/tmp:size=64m,mode=1777,exec"]
    api_env = compose["services"]["api"]["environment"]
    # LOCAL_TTS_URL names the voice service, so auto speaks in it; the
    # provider stays auto, so TTS_PROVIDER=none still turns speech off.
    assert "LOCAL_TTS_URL=${LOCAL_TTS_URL:-http://voice:5000}" in api_env
    assert "TTS_PROVIDER=${TTS_PROVIDER:-}" in api_env


def test_the_operator_bundle_carries_the_voice_like_the_api(tmp_path):
    """The pilot Mac's operator bundle starts with --no-build from release
    images, so it carries Bede's voice as its own release image beside the
    API's, and the API there names it, so the pilot Mac speaks. Runs the real
    bundle builder in a copy."""
    import shutil
    import subprocess
    import sys

    import yaml

    for rel in ("docker-compose.yml", "Caddyfile", "packaging/build_operator_bundle.py",
                "scripts/db_runtime_role_env.sh", "scripts/sign_in_help.sh",
                "bede-sign-in-help.command", "scripts/snapshot/snapshot.sh",
                "scripts/snapshot/bede_snapshot.py", "docs/PROTECTING_YOUR_BEDE.md",
                "docs/LEASED_MAC_ERASURE.md"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, tmp_path / rel)
    for rel in ("packaging/bundle", "packaging/simulation"):
        shutil.copytree(REPO / rel, tmp_path / rel)
    sha = "0" * 40
    env = {"RELEASE_SHA": sha, "RELEASE_ARCH": "arm64", "PATH": "/usr/bin:/bin"}
    subprocess.run([sys.executable, str(tmp_path / "packaging/build_operator_bundle.py")], env=env, check=True,
                   capture_output=True)
    assert (tmp_path / "dist/bede-operator/LEASED_MAC_ERASURE.md").read_bytes() == (
        REPO / "docs/LEASED_MAC_ERASURE.md"
    ).read_bytes()
    bundle = yaml.safe_load((tmp_path / "dist/bede-operator/compose.yaml").read_text())
    voice = bundle["services"]["voice"]
    assert voice["image"] == f"ghcr.io/agnusdei-ai/bede-voice:sha-{sha}-arm64"
    assert "build" not in voice and "profiles" not in voice and "ports" not in voice
    assert voice["read_only"] is True and voice["networks"] == ["voice"]
    assert "LOCAL_TTS_URL=${LOCAL_TTS_URL:-http://voice:5000}" in bundle["services"]["api"]["environment"]
    assert all("build" not in svc for svc in bundle["services"].values() if "image" in svc)
    # Images loaded from a file on a Mac with no internet carry a name and no
    # registry digest, so a digest here would send Docker looking for one.
    for name, plain in {"db": "postgres:16-alpine", "backup": "postgres:16-alpine", "caddy": "caddy:2-alpine"}.items():
        assert bundle["services"][name]["image"] == plain
    assert not [n for n, svc in bundle["services"].items() if "@" in svc["image"]]


def test_the_voice_image_installs_only_hash_locked_packages():
    dockerfile = (REPO / "voice-service" / "Dockerfile").read_text()
    assert "--require-hashes -r requirements.lock.txt" in dockerfile
    lock = (REPO / "voice-service" / "requirements.lock.txt").read_text()
    assert "kokoro-onnx==0.6.1" in lock and "--hash=sha256:" in lock
    assert "piper" not in lock


def test_an_edit_to_the_voice_server_alone_still_runs_these_tests():
    wf = (REPO / ".github" / "workflows" / "test.yml").read_text()
    line = next(l for l in wf.splitlines() if "grep -qE" in l)
    assert "voice-service/" in line.split("'")[1].strip("^()").split("|")


@pytest.mark.parametrize("provider,local,key,expected", [
    # On the public demo a key is the whole setup. (A product install never
    # answers "cloud": see the product-install table just below.)
    ("", "", "sk-test", {"configured": True, "where": "cloud", "reason": None, "available": True}),
    # No credentials: text-first, and the reason says setup is unfinished.
    ("", "", "", {"configured": False, "where": None, "reason": "not_set_up", "available": False}),
    ("", "http://127.0.0.1:9", "", {"configured": False, "where": None, "reason": "not_set_up", "available": False}),  # the demo never picks a local voice on auto
    ("", "http://127.0.0.1:9", "sk-test", {"configured": True, "where": "cloud", "reason": None, "available": True}),
    # An operator turning speech off on purpose is a different state.
    ("none", "", "sk-test", {"configured": False, "where": None, "reason": "off", "available": False}),
])
def test_the_voice_status_route_says_whether_where_and_if_bede_can_speak(monkeypatch, provider, local, key, expected):
    from routers.tutor import voice_status

    monkeypatch.setattr(settings, "bede_deployment", "public_demo")
    monkeypatch.setattr(settings, "bede_force_adapter", "")
    monkeypatch.setattr(settings, "tts_provider", provider)
    monkeypatch.setattr(settings, "local_tts_url", local)
    monkeypatch.setattr(settings, "openai_api_key", key)
    vs._http_client = None
    try:
        assert asyncio.run(voice_status(auth={"role": "parent", "locale": "en"})) == expected
    finally:
        asyncio.run(vs.aclose_http_client())


@pytest.mark.parametrize("provider,local,key,expected", [
    # An OpenAI key never makes a product install speak: text-first, not set up.
    ("", "", "sk-test", {"configured": False, "where": None, "reason": "not_set_up", "available": False}),
    # A named local voice is the voice on auto (owner ruling 2026-11-30); one
    # that is not answering reports where it is and that it is unavailable.
    # (This row answered "not_set_up" while the local voice was optional.)
    ("", "http://127.0.0.1:9", "sk-test", {"configured": True, "where": "local", "reason": None, "available": False}),
    ("", "", "", {"configured": False, "where": None, "reason": "not_set_up", "available": False}),
    ("none", "", "sk-test", {"configured": False, "where": None, "reason": "off", "available": False}),
    ("local", "http://127.0.0.1:9", "sk-test", {"configured": True, "where": "local", "reason": None, "available": False}),
])
def test_on_a_product_install_the_voice_status_route_never_says_cloud(monkeypatch, provider, local, key, expected):
    from routers.tutor import voice_status

    monkeypatch.setattr(settings, "bede_deployment", "")
    monkeypatch.setattr(settings, "tts_provider", provider)
    monkeypatch.setattr(settings, "local_tts_url", local)
    monkeypatch.setattr(settings, "openai_api_key", key)
    vs._http_client = None
    try:
        assert asyncio.run(voice_status(auth={"role": "parent", "locale": "en"})) == expected
    finally:
        asyncio.run(vs.aclose_http_client())


def test_an_asked_for_local_voice_that_is_down_reports_where_it_is_and_unavailable(monkeypatch):
    from routers.tutor import voice_status

    monkeypatch.setattr(settings, "tts_provider", "local")
    monkeypatch.setattr(settings, "local_tts_url", "http://127.0.0.1:9")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    vs._http_client = None
    try:
        assert asyncio.run(voice_status(auth={"role": "parent", "locale": "en"})) == {
            "configured": True, "where": "local", "reason": None, "available": False}
    finally:
        asyncio.run(vs.aclose_http_client())


def test_a_running_local_voice_is_available_only_in_languages_it_has(local_voice):
    from routers.tutor import voice_status

    local_voice({"en": _Fake(b"en")})
    assert asyncio.run(voice_status(auth={"role": "child", "locale": "en"}))["available"] is True
    assert asyncio.run(voice_status(auth={"role": "child", "locale": "es"}))["available"] is False


def test_checking_availability_sends_no_text_and_never_asks_the_cloud(local_voice, monkeypatch):
    calls = []
    real_get = vs._get_http_client().get

    async def spy_get(url, **kw):
        calls.append(url)
        return await real_get(url, **kw)

    local_voice({"en": _Fake(b"en")})
    monkeypatch.setattr(vs._get_http_client(), "get", spy_get)
    asyncio.run(vs.voice_available("en"))
    assert len(calls) == 1 and calls[0].endswith("/health")


def test_a_timed_out_local_line_is_silent_and_not_retried(monkeypatch):
    """The local voice speaks one line at a time, so a line that timed out is
    still being spoken there; a second request would only queue behind it."""
    import httpx

    calls = []

    class _Client:
        async def post(self, url, **kw):
            calls.append(url)
            raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(settings, "local_tts_url", "http://127.0.0.1:9")
    monkeypatch.setattr(vs, "_get_http_client", lambda: _Client())
    assert asyncio.run(vs._synthesize_local(SECRET_LINE, "en")) is None
    assert len(calls) == 1


# ── 6. Bede's voice ships in the image, verified, or not at all ─────────────

FETCH_PY = REPO / "voice-service" / "fetch_voice.py"
MANIFEST = REPO / "voice-service" / "bede-voice.json"


def _load_fetch():
    spec = importlib.util.spec_from_file_location("bede_fetch_voice", FETCH_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Resp:
    def __init__(self, data):
        self.data = data

    def read(self, size=-1):
        if size is None or size < 0:
            size = len(self.data)
        out, self.data = self.data[:size], self.data[size:]
        return out

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _manifest(tmp_path, blobs, pin=True, wrong=None):
    import hashlib
    files = {}
    for name, data in blobs.items():
        digest = hashlib.sha256(data).hexdigest() if pin else ""
        if name == wrong:
            digest = "0" * 64
        files[name] = {"path": f"{name}.bin", "url": f"https://voices.invalid/{name}", "sha256": digest}
    path = tmp_path / "bede-voice.json"
    path.write_text(json.dumps({"name": "sample", "files": files}))
    return path


def _opener(blobs, fail=None):
    def open_(url, timeout=None):
        name = url.rsplit("/", 1)[1]
        if name == fail:
            raise OSError("unreachable")
        return _Resp(blobs[name])
    return open_


# Bigger than one read chunk, so the streamed hash is exercised across chunks.
BLOBS = {"model": b"onnx-bytes" * 300_000, "voices": b"voice-pack"}


def test_the_voice_is_kept_when_every_hash_matches(tmp_path):
    out = tmp_path / "voices"
    assert _load_fetch().fetch(str(_manifest(tmp_path, BLOBS)), str(out), opener=_opener(BLOBS)) is True
    assert sorted(p.name for p in out.iterdir()) == ["model.bin", "voices.bin"]
    assert (out / "model.bin").read_bytes() == BLOBS["model"]


@pytest.mark.parametrize("case", ["unpinned", "mismatch", "mismatch_first", "download_fails"])
def test_otherwise_no_voice_is_kept_and_the_build_goes_on(tmp_path, case, capsys):
    out = tmp_path / "voices"
    wrong = {"mismatch": "voices", "mismatch_first": "model"}.get(case)
    manifest = _manifest(tmp_path, BLOBS, pin=case != "unpinned", wrong=wrong)
    ok = _load_fetch().fetch(str(manifest), str(out),
                             opener=_opener(BLOBS, fail="voices" if case == "download_fails" else None))
    assert ok is False
    # Nothing unverified is left behind, not even a file that did match.
    assert list(out.iterdir()) == []
    assert "text-first" in capsys.readouterr().out


def test_the_fetch_never_fails_the_build():
    text = FETCH_PY.read_text()
    assert "sys.exit(0)" in text
    dockerfile = (REPO / "voice-service" / "Dockerfile").read_text()
    assert "RUN python -I fetch_voice.py bede-voice.json /app/voices" in dockerfile
    assert "COPY bede-voice.json fetch_voice.py ./" in dockerfile


def test_the_manifest_names_the_voice_the_owner_chose():
    """Owner ruling 2026-11-30: Kokoro-82M, voice bm_fable at speed 0.8 (raised from 0.7 the same day), lang
    en-gb for English and es for Spanish, the files from the kokoro-onnx
    release model-files-v1.0, pinned."""
    manifest = json.loads(MANIFEST.read_text())
    assert (manifest["voice"], manifest["speed"]) == ("bm_fable", 0.8)
    assert manifest["languages"] == {"en": "en-gb", "es": "es-419"}  # Latin American Spanish: the app's Spanish is Mexican
    assert manifest["engine"] == "kokoro-onnx==0.6.1"
    release = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
    assert {name: spec["url"] for name, spec in manifest["files"].items()} == {
        "model": release + "kokoro-v1.0.onnx", "voices": release + "voices-v1.0.bin"}
    assert {name: spec["sha256"] for name, spec in manifest["files"].items()} == {
        "model": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
        "voices": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"}


def test_the_voice_is_read_with_the_manifest_s_voice_speed_and_languages():
    """kokoro_voices takes voice, speed and each language from the manifest,
    and Spanish is spoken in the same voice as English. Driven with a stand-in
    Kokoro so the call the real server makes is what is checked."""
    import sys
    import types

    mod = _load_server()
    calls = []

    class FakeKokoro:
        def __init__(self, model, voices):
            self.voices = {"bm_fable": object()}
            self.tokenizer = types.SimpleNamespace(phonemize=lambda text, lang: text)

        def create(self, text, voice, speed, lang, is_phonemes=False):
            calls.append((text, voice, speed, lang))
            return [0.0] * 240, 24000

    fake_kokoro = types.ModuleType("kokoro_onnx")
    fake_kokoro.Kokoro = FakeKokoro
    fake_ort = types.ModuleType("onnxruntime")
    fake_ort.disable_telemetry_events = lambda: calls.append("telemetry_off")
    pytest.importorskip("numpy")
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
    assert sorted(voices) == ["en", "es"]
    voices["en"]("Good morning.")
    voices["es"]("Buenos días.")
    assert calls == ["telemetry_off", ("Good morning.", "bm_fable", 0.8, "en-gb"),
                     ("Buenos días.", "bm_fable", 0.8, "es-419")]


def test_with_no_directory_named_the_built_in_voice_is_used(tmp_path, monkeypatch):
    mod = _load_server()
    for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setattr(mod, "BUILTIN_DIR", str(tmp_path))
    seen = []
    voices = mod.load_voices({}, factory=lambda files, manifest: seen.append(files) or {"en": _Fake(b"x")})
    assert set(voices) == {"en"} and seen[0]["model"] == str(tmp_path / "kokoro-v1.0.onnx")
    monkeypatch.setattr(mod, "BUILTIN_DIR", str(tmp_path / "missing"))
    assert mod.load_voices({}, factory=lambda files, manifest: {"en": _Fake(b"x")}) == {}


def test_with_no_voice_at_all_it_keeps_running_and_reports_none(monkeypatch):
    """Exiting would make a container that restarts forever; an empty
    /health is what makes the API text-first."""
    mod = _load_server()
    served = []
    monkeypatch.setattr(mod, "load_voices", lambda env: {})
    monkeypatch.setattr(mod, "serve", lambda h, p, v: served.append(v) or type("S", (), {"serve_forever": lambda self: None})())
    mod.main({})
    assert served == [{}]


def test_a_pinned_voice_has_its_license_and_provenance_on_record():
    """Shipping a voice means its license, training lineage and
    redistribution terms are recorded (docs/DECISIONS.md entry 46), and the
    owner's provenance caution is kept verbatim, in the manifest and in the
    decision register."""
    manifest = json.loads(MANIFEST.read_text())
    assert all(spec["sha256"] for spec in manifest["files"].values()), "pin every file, not some"
    for field in ("license", "training_lineage", "redistribution"):
        assert manifest[field].strip(), f"bede-voice.json: record {field}"
    for name in ("model", "voices"):
        assert "Apache-2.0" in manifest["files"][name]["license"]
    for words in ("Apache-2.0", "MIT", "GPL-3.0"):
        assert words in manifest["license"]
    caution = ("Kokoro's model card says training included speech generated by closed TTS models from "
               "large providers; bm_fable's name matches an OpenAI preset. Unconfirmed. The owner chose "
               "this voice on 2026-11-30 with that caution stated.")
    assert caution in manifest["training_lineage"]
    assert caution in " ".join((REPO / "docs" / "DECISIONS.md").read_text().split())


# ── 7. Installers need no voice question; Piper is retired ─────────────────

def _live_lines(path):
    """The non-comment lines of a text file."""
    for raw in path.read_text(errors="ignore").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            yield line


def test_no_installer_sets_or_asks_for_a_voice():
    """Owner ruling 2026-11-30 (docs/DECISIONS.md entry 46): the local voice is
    on by default through docker-compose.yml alone, so no installer, packaging
    file or deployment config sets TTS_PROVIDER to a voice, points
    LOCAL_TTS_URL anywhere, or starts a voice profile. The operator bundle may
    only EMPTY LOCAL_TTS_URL (it ships without the voice image). A re-run of
    setup does keep an operator's own TTS_PROVIDER=local by writing back the
    value it read, which this scan does not match and
    test_installer_feature_choices.py covers."""
    import re

    owned = [REPO / "setup.sh", REPO / "Makefile", REPO / "render.yaml",
             REPO / "docker-compose.redteam.yml", REPO / "scripts" / "setup_wizard" / "wizard.py"]
    owned += [p for p in (REPO / "packaging").rglob("*")
              if p.is_file() and p.suffix in {".sh", ".ps1", ".command", ".yaml", ".yml", ".py", ".bat", ".iss"}
              or p.name == ".env.example" and "packaging" in p.parts]
    owned += [p for p in REPO.glob("setup-gui.*")]
    assert len(owned) > 8, "the scan found almost nothing, so it proves nothing"
    pattern = re.compile(
        r"COMPOSE_PROFILES[^\n]*(piper|voice)|--profile[ =](piper|voice)"
        r"|TTS_PROVIDER\s*[=:]\s*[\"']?(local|openai)|LOCAL_TTS_URL\s*[=:]",
        re.IGNORECASE)
    emptied = "LOCAL_TTS_URL=${LOCAL_TTS_URL:-}"  # the bundle's one allowed form
    hits = [f"{p.relative_to(REPO)}: {line}" for p in owned if p.is_file()
            for line in _live_lines(p) if pattern.search(line.replace(emptied, ""))]
    assert hits == [], hits


def test_the_release_workflow_builds_publishes_and_embeds_the_voice_image():
    """build-bede-operator.yml is the workflow that publishes Bede's release
    images and embeds them in the operator bundle. It builds the voice image
    from voice-service/, fails the release if the build kept no voice files,
    publishes it with the others, embeds it in images.tar, and expects it in
    the digest manifest. Read from the parsed YAML, step by step."""
    import yaml

    wf = yaml.safe_load((REPO / ".github" / "workflows" / "build-bede-operator.yml").read_text())
    steps = {s.get("name"): s.get("run", "") for s in wf["jobs"]["package"]["steps"]}
    build = steps["Build versioned application and setup images"]
    image = '"${prefix}-voice:sha-${sha}-${arch}"'
    assert f"docker build -t {image} -f voice-service/Dockerfile voice-service" in build
    check = next(l for l in build.splitlines() if "/app/voices" in l)
    assert image in check and "['kokoro-v1.0.onnx', 'voices-v1.0.bin']" in check and "sys.exit(" in check
    assert "for component in api ui trust voice wizard; do" in steps["Publish application images and capture registry digests"]
    seal = steps["Generate source-free installer and seal embedded images"]
    save = seal.split("docker save", 1)[1].split("docker image inspect", 1)[0]
    assert "ghcr.io/agnusdei-ai/bede-voice:sha-${SOURCE_SHA}-${{ matrix.arch }}" in save
    assert "for name in ('api','ui','trust','locuto-ipc','voice'):" in seal
    mac = next(s.get("run", "") for j in wf["jobs"].values() for s in j.get("steps", [])
               if "Expected five Bede images" in s.get("run", ""))
    assert "assert len(entries) == 7" in mac
    on = wf.get("on", wf.get(True))  # PyYAML reads the bare key `on` as True
    assert "voice-service/**" in on["pull_request"]["paths"] and "voice-service/**" in on["push"]["paths"]
    # Every installer that checks the image list accepts the voice image.
    assert "bede-(api|ui|trust|voice|wizard)" in (REPO / "packaging/bundle/Install-Bede.ps1").read_text()
    linux = (REPO / "packaging/linux/build-native-packages.sh").read_text()
    assert "bede-(api|ui|trust|voice|wizard)" in linux and "len(lines) == 7" in linux
    assert "bede-voice:sha-*" in (REPO / "packaging/macos/uninstall.sh").read_text()


def test_no_other_workflow_builds_the_voice_service():
    for wf in (REPO / ".github" / "workflows").glob("*.yml"):
        if wf.name in ("test.yml", "build-bede-operator.yml"):
            continue
        text = "\n".join(_live_lines(wf))
        assert "voice-service" not in text, f"{wf.name} builds or names the voice service"


def test_no_voice_model_or_piper_tooling_is_tracked():
    import subprocess

    names = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.splitlines()
    assert len(names) > 100, "git ls-files returned almost nothing, so this proves nothing"
    models = [n for n in names if n.endswith((".onnx", ".gguf", ".bin")) and "voice" in n.lower()
              or n.rsplit("/", 1)[-1] == "MODEL_CARD"]
    assert models == []
    # Piper's sample-voice tooling and pinning script are retired with it.
    for gone in ("scripts/voice/pin_bede_voice.py", "scripts/qualification/local_voice/make_sample_voice.py",
                 "voices/.gitignore"):
        assert gone not in names, gone
