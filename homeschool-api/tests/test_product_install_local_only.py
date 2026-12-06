"""
Product installs are local-only for Bede's voice and for transcription.

Owner ruling 2026-11-30 (docs/DECISIONS.md entry 46): no product install
sends a line Bede speaks to a cloud voice, or a child's audio to a cloud
transcription service, whether or not BEDE_FORCE_ADAPTER is set. The public
demo, which runs until its beta ends on December 31, 2026
(docs/marketing/PUBLIC_DEMO_CLOSURE.md), is the only exception, and it is
marked explicitly: BEDE_DEPLOYMENT=public_demo, set in render.yaml and
nowhere else.

Four groups:
1. The marker: render.yaml sets it; nothing a family installs from ever does.
2. Boot: a cloud voice or cloud transcription is refused on a product
   install, wherever the local model is forced, and an unknown marker is
   refused; an OPENAI_API_KEY alone never stops a product install booting.
3. The demo is unchanged: Settings built from render.yaml's own values keep
   OpenAI for voice and transcription.
4. The real routes over HTTP (/tutor/speak, /tutor/voice, /voice/transcribe,
   /voice/stream/*) on a product install with an OpenAI key set, with every
   outbound request to OpenAI recorded and failed. A positive control on the
   demo proves the recorder sees a real call.
"""
from __future__ import annotations

import asyncio
import io
import math
import re
import struct
import wave
from pathlib import Path

import httpx
import pytest
import yaml

import services.transcription as tr
import services.voice_synthesis as vs
from core.config import Settings, settings
from core.security import create_access_token

REPO = Path(__file__).resolve().parents[2]
MARKER = "BEDE_DEPLOYMENT"


# ── 1. The marker ─────────────────────────────────────────────────────────

def _demo_env() -> dict:
    blueprint = yaml.safe_load((REPO / "render.yaml").read_text())
    service = next(s for s in blueprint["services"] if s["name"] == "bede-demo-api")
    return {e["key"]: e.get("value") for e in service["envVars"] if "key" in e}


def test_render_yaml_marks_the_public_demo():
    env = _demo_env()
    assert env[MARKER] == "public_demo"
    # The demo never forces the local model, so the force pin cannot take its
    # cloud transcription or text model away by accident.
    for absent in ("BEDE_FORCE_ADAPTER", "BEDE_OFFLINE_INSTALLATION"):
        assert absent not in env, absent
    # Its voice is Bede's local voice on its own loopback (owner direction
    # 2026-11-30). (This test used to require TTS_PROVIDER to be absent, when
    # the demo spoke in OpenAI's voice on auto.)
    assert (env["TTS_PROVIDER"], env["LOCAL_TTS_URL"]) == ("local", "http://127.0.0.1:5000")


def _install_surfaces() -> list[Path]:
    """Every file a family installs or configures Bede from."""
    files = [
        REPO / "docker-compose.yml",
        REPO / ".env.example",
        REPO / "homeschool-api/.env.example",
        REPO / "setup.sh",
        REPO / "scripts/setup_wizard/wizard.py",
    ]
    files += sorted(REPO.glob("setup-gui.*"))
    files += sorted(REPO.glob("docker-compose*.y*ml"))
    for path in sorted((REPO / "packaging/").rglob("*")):
        if path.is_file() and path.suffix in {
            ".sh", ".ps1", ".command", ".py", ".iss", ".yml", ".yaml", ".swift", ".bat", ".json", ""}:
            files.append(path)
    return [f for f in dict.fromkeys(files) if f.exists()]


def test_the_install_surfaces_are_found():
    names = {p.name for p in _install_surfaces()}
    for expected in ("docker-compose.yml", ".env.example", "setup.sh", "wizard.py",
                     "install.sh", "Setup-Bede.ps1", "compose.lan.yaml"):
        assert expected in names, expected


@pytest.mark.parametrize("path", _install_surfaces(), ids=lambda p: str(p.relative_to(REPO)))
def test_no_install_surface_sets_the_demo_marker(path):
    """No install surface assigns the marker or names the demo's value. The
    bare name may appear only where an installer lists it to DROP it on a
    re-run (setup.sh's carry-over list, the wizard's decided set)."""
    text = path.read_text(errors="replace")
    assert MARKER + "=" not in text
    assert "public_demo" not in text
    if MARKER in text:
        assert path.name in ("setup.sh", "wizard.py"), path


# ── 1b. Re-running an installer leaves an .env that boots ─────────────────

_WIZARD_PATH = REPO / "scripts/setup_wizard/wizard.py"


def _load_wizard():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bede_setup_wizard_local_only", _WIZARD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wizard_rerun(tmp_path, monkeypatch, prior_lines: str) -> dict:
    """Build the .env the wizard writes when re-run over a prior .env holding
    `prior_lines`, through its real build_env_file, and parse it."""
    import base64
    import json
    from core.pin_policy import suggest_pin

    wiz = _load_wizard()
    import sys as _sys
    _sys.path.insert(0, str(REPO / "scripts" / "setup_wizard"))
    import qualified_for_tests
    qualified_for_tests.qualify(wiz)
    env_path = tmp_path / ".env"
    env_path.write_text(prior_lines)
    monkeypatch.setattr(wiz, "ENV_PATH", str(env_path))
    fields = {
        "db_choice": "local",
        "parent_password": "a-real-parent-password", "child_pin": suggest_pin(),
        "license_key": base64.urlsafe_b64encode(json.dumps({"stub": True}).encode()).decode(),
    }
    env = {}
    for line in wiz.build_env_file(fields).splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value
    return env


def _boots(env: dict) -> Settings:
    kwargs = {k.lower(): v for k, v in env.items() if k.lower() in Settings.model_fields}
    return Settings(**kwargs)  # raises if the installer produced an unbootable .env


def test_a_wizard_rerun_drops_cloud_transcription_and_boots(tmp_path, monkeypatch):
    env = _wizard_rerun(tmp_path, monkeypatch, "TRANSCRIPTION_PROVIDER=openai\nOPENAI_API_KEY=sk-test\n")
    assert "TRANSCRIPTION_PROVIDER" not in env
    assert _boots(env).transcription_provider == "local"


def test_a_wizard_rerun_keeps_local_transcription(tmp_path, monkeypatch):
    env = _wizard_rerun(tmp_path, monkeypatch, "TRANSCRIPTION_PROVIDER=local\n")
    assert env["TRANSCRIPTION_PROVIDER"] == "local"
    _boots(env)


def test_a_wizard_rerun_drops_a_cloud_voice_and_boots(tmp_path, monkeypatch):
    env = _wizard_rerun(tmp_path, monkeypatch, "TTS_PROVIDER=openai\nOPENAI_API_KEY=sk-test\n")
    assert "TTS_PROVIDER" not in env
    _boots(env)


def test_a_wizard_rerun_keeps_a_local_voice(tmp_path, monkeypatch):
    env = _wizard_rerun(tmp_path, monkeypatch, "TTS_PROVIDER=local\nLOCAL_TTS_URL=http://voice:5000\n")
    assert env["TTS_PROVIDER"] == "local"
    assert env["LOCAL_TTS_URL"] == "http://voice:5000"
    assert _boots(env).tts_provider == "local"


def test_a_wizard_rerun_never_carries_a_deployment_marker(tmp_path, monkeypatch):
    env = _wizard_rerun(tmp_path, monkeypatch, f"{MARKER}=public_demo\nTRANSCRIPTION_PROVIDER=openai\n")
    assert MARKER not in env and "TRANSCRIPTION_PROVIDER" not in env
    assert _boots(env).cloud_audio_permitted is False


# ── 2. Boot ───────────────────────────────────────────────────────────────

def _settings(**kw) -> Settings:
    base = {"bede_deployment": "", "bede_force_adapter": "", "bede_offline_installation": False}
    return Settings(**{**base, **kw})


def test_a_product_install_refuses_a_cloud_voice_at_boot():
    with pytest.raises(ValueError, match="TTS_PROVIDER=openai is not allowed on an installed Bede"):
        _settings(tts_provider="openai", openai_api_key="sk-test")


def test_a_product_install_refuses_cloud_transcription_at_boot():
    with pytest.raises(ValueError, match="TRANSCRIPTION_PROVIDER=openai is not allowed on an installed Bede"):
        _settings(transcription_provider="openai", openai_api_key="sk-test")


@pytest.mark.parametrize("deployment", ["", "public_demo"])
@pytest.mark.parametrize("forced", [{"bede_force_adapter": "local"}, {"bede_offline_installation": True}])
def test_forcing_the_local_model_refuses_a_cloud_voice_everywhere(deployment, forced):
    with pytest.raises(ValueError, match="TTS_PROVIDER=openai"):
        _settings(bede_deployment=deployment, tts_provider="openai", openai_api_key="sk-test", **forced)


def test_an_unknown_deployment_marker_is_refused():
    with pytest.raises(ValueError, match="BEDE_DEPLOYMENT"):
        _settings(bede_deployment="demo")


def test_an_openai_key_alone_never_stops_a_product_install_booting():
    """An existing family with OPENAI_API_KEY (for the text model, or from
    the old voice step) must still boot: Bede just goes text-first."""
    s = _settings(openai_api_key="sk-test")
    assert s.cloud_audio_permitted is False
    assert s.transcription_provider == "local"


def test_a_local_voice_still_boots_on_a_product_install():
    s = _settings(tts_provider="local", local_tts_url="http://voice:5000", openai_api_key="sk-test")
    assert s.tts_provider == "local"


# ── 3. The demo is unchanged ──────────────────────────────────────────────

def _demo_settings(monkeypatch, **overrides):
    """Settings built from render.yaml's own demo values, applied."""
    env = _demo_env()
    s = _settings(**{
        "bede_deployment": env[MARKER],
        "transcription_provider": env["TRANSCRIPTION_PROVIDER"],
        "bede_adapter_order": env["BEDE_ADAPTER_ORDER"],
        "tts_provider": env["TTS_PROVIDER"],
        "local_tts_url": env["LOCAL_TTS_URL"],
        "openai_api_key": "sk-test",
        **overrides,
    })
    for name in ("bede_deployment", "transcription_provider", "tts_provider", "local_tts_url",
                 "openai_api_key", "bede_force_adapter", "bede_offline_installation"):
        monkeypatch.setattr(settings, name, getattr(s, name))
    return s


def test_the_demo_speaks_in_the_local_voice_and_keeps_openai_transcription(monkeypatch):
    s = _demo_settings(monkeypatch)
    assert s.cloud_audio_permitted is True
    assert vs.active_provider() == "local"
    assert tr.uses_local_model() is False


def test_reverting_the_demo_voice_is_one_setting(monkeypatch):
    """Owner direction 2026-11-30: going back to OpenAI's voice on the demo
    is TTS_PROVIDER=openai and nothing else; the OpenAI path stays in code."""
    _demo_settings(monkeypatch, tts_provider="openai")
    assert vs.active_provider() == "openai"


@pytest.mark.parametrize("pilot", [{}, {"bede_location_id": "campus-sample"}])
def test_a_product_install_can_never_resolve_to_the_openai_voice(monkeypatch, pilot):
    """The same one setting on a product install or a school pilot is
    refused at boot, and no runtime value of TTS_PROVIDER, LOCAL_TTS_URL or a
    key makes active_provider() answer OpenAI there."""
    with pytest.raises(ValueError, match="TTS_PROVIDER=openai"):
        _settings(tts_provider="openai", openai_api_key="sk-test", **pilot)
    monkeypatch.setattr(settings, "bede_deployment", "")
    monkeypatch.setattr(settings, "bede_force_adapter", "")
    monkeypatch.setattr(settings, "bede_offline_installation", False)
    monkeypatch.setattr(settings, "bede_location_id", pilot.get("bede_location_id", ""))
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    for provider in ("", "openai", "local", "none"):
        for url in ("", "http://127.0.0.1:5000"):
            monkeypatch.setattr(settings, "tts_provider", provider)
            monkeypatch.setattr(settings, "local_tts_url", url)
            assert vs.active_provider() != "openai", (provider, url)


def test_without_the_marker_behaviour_on_the_demo_shape_is_local(monkeypatch):
    """The same values with the marker taken away are a product install."""
    monkeypatch.setattr(settings, "bede_deployment", "")
    monkeypatch.setattr(settings, "tts_provider", "")
    monkeypatch.setattr(settings, "transcription_provider", "openai")  # bypasses boot on purpose
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(settings, "bede_force_adapter", "")
    monkeypatch.setattr(settings, "bede_offline_installation", False)
    assert vs.active_provider() is None
    assert tr.uses_local_model() is True


# ── 4. The real routes over HTTP ──────────────────────────────────────────

@pytest.fixture
def openai_calls(monkeypatch):
    """Records, and fails, every outbound request this process makes to
    OpenAI, by patching httpx.AsyncClient.send (what both the voice and the
    transcription clients go through). Requests elsewhere pass untouched."""
    calls: list[str] = []
    real_send = httpx.AsyncClient.send

    async def guarded(self, request, *args, **kwargs):
        if (request.url.host or "").endswith("openai.com"):
            calls.append(str(request.url))
            raise httpx.ConnectError("test: outbound OpenAI request refused", request=request)
        return await real_send(self, request, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", guarded)
    vs._http_client = None
    tr._openai_http_client = None
    yield calls
    vs._http_client = None
    tr._openai_http_client = None


@pytest.fixture
def product_install(monkeypatch):
    """A product install with an OpenAI key set and the cloud settings forced
    at runtime past the boot validator, the worst case."""
    def use(**overrides):
        values = {"bede_deployment": "", "bede_force_adapter": "", "bede_offline_installation": False,
                  "openai_api_key": "sk-test", "tts_provider": "", "local_tts_url": "",
                  "transcription_provider": "local", **overrides}
        for name, value in values.items():
            monkeypatch.setattr(settings, name, value)
    use()
    return use


@pytest.fixture
def local_transcriber(monkeypatch):
    heard: list[int] = []

    def fake(audio_bytes, language):
        heard.append(len(audio_bytes))
        return {"text": "the words, heard here", "language": language}

    monkeypatch.setattr(tr, "_transcribe_sync", fake)
    tr._inference_semaphore = None
    return heard


class _NoEngine:
    async def dispose(self):
        return None


@pytest.fixture
def http(monkeypatch, test_client_with_database_context):
    """The real assembled app, kept on one live loop for the whole test (a
    streaming session's worker task must outlive a single request), with the
    lifespan skipped and no database: none of these routes reads one."""
    import main
    from core.database import get_db
    from core.middleware import reset_rate_limiter

    async def _no_db():
        yield None

    reset_rate_limiter()
    main.app.dependency_overrides[get_db] = _no_db
    try:
        with test_client_with_database_context(main.app, _NoEngine()) as client:
            yield client
    finally:
        main.app.dependency_overrides.pop(get_db, None)
        reset_rate_limiter()


_REAL_SLEEP = asyncio.sleep


async def _no_sleep(_seconds):
    await _REAL_SLEEP(0)


def _headers(role="child") -> dict:
    return {"Authorization": f"Bearer {create_access_token({'sub': role, 'role': role})}"}


def _wav(seconds=0.5) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(_pcm(seconds))
    return buf.getvalue()


def _pcm(seconds=0.5) -> bytes:
    n = int(16000 * seconds)
    return b"".join(struct.pack("<h", int(8000 * math.sin(i / 7.0))) for i in range(n))


@pytest.mark.parametrize("tts", ["", "openai"])
def test_speak_sends_nothing_to_openai_on_a_product_install(http, openai_calls, product_install, tts):
    product_install(tts_provider=tts)
    resp = http.post("/tutor/speak", json={"text": "Good morning."}, headers=_headers())
    assert resp.status_code == 204
    assert resp.headers["X-TTS-Configured"] == "False"
    assert openai_calls == []


def test_speak_sends_nothing_to_openai_when_the_local_model_is_forced_even_on_the_demo(
        http, openai_calls, product_install):
    product_install(bede_deployment="public_demo", bede_force_adapter="local")
    resp = http.post("/tutor/speak", json={"text": "Good morning."}, headers=_headers())
    assert resp.status_code == 204
    assert openai_calls == []


def test_a_failed_local_voice_never_falls_back_to_openai(http, openai_calls, product_install):
    product_install(tts_provider="local", local_tts_url="http://127.0.0.1:9")
    resp = http.post("/tutor/speak", json={"text": "Good morning."}, headers=_headers())
    assert resp.status_code == 204
    assert resp.headers["X-TTS-Configured"] == "True"
    assert openai_calls == []


def test_positive_control_the_demo_does_reach_openai(http, openai_calls, product_install, monkeypatch):
    """Without this, an empty `openai_calls` could mean the recorder never
    saw anything rather than that nothing was sent."""
    product_install(bede_deployment="public_demo", tts_provider="openai")
    monkeypatch.setattr(vs.asyncio, "sleep", _no_sleep)
    resp = http.post("/tutor/speak", json={"text": "Good morning."}, headers=_headers())
    assert resp.status_code == 204  # the recorder refused the call
    assert openai_calls and all("api.openai.com" in u for u in openai_calls)


def test_voice_status_on_a_product_install_is_text_first_and_never_cloud(http, openai_calls, product_install):
    body = http.get("/tutor/voice", headers=_headers("parent")).json()
    assert body == {"configured": False, "where": None, "reason": "not_set_up", "available": False}
    assert openai_calls == []


@pytest.mark.parametrize("stt", ["local", "openai"])
def test_transcribe_route_stays_local_on_a_product_install(http, openai_calls, product_install,
                                                           local_transcriber, stt):
    product_install(transcription_provider=stt)
    resp = http.post("/voice/transcribe", headers=_headers(),
                     files={"audio": ("a.wav", _wav(), "audio/wav")}, data={"language": "en"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["text"] == "the words, heard here"
    assert local_transcriber and openai_calls == []


@pytest.mark.parametrize("stt", ["local", "openai"])
def test_streaming_transcription_stays_local_on_a_product_install(http, openai_calls, product_install,
                                                                  local_transcriber, stt):
    """The path the chat mic and Orator's Studio use (useHybridVoiceInput)."""
    product_install(transcription_provider=stt)
    h = _headers()
    sid = http.post("/voice/stream/start", json={"language": "en"}, headers=h).json()["session_id"]
    chunk = http.post(f"/voice/stream/{sid}/chunk", headers=h,
                      files={"audio": ("c.pcm", _pcm(), "application/octet-stream")})
    assert chunk.status_code == 200, chunk.text
    assert http.post(f"/voice/stream/{sid}/finish", headers=h).status_code == 200
    events = http.get(f"/voice/stream/{sid}/events", headers=h).text
    assert "the words, heard here" in events
    assert local_transcriber and openai_calls == []


def test_transcription_positive_control_the_demo_does_reach_openai(http, openai_calls, product_install,
                                                                  local_transcriber, monkeypatch):
    product_install(bede_deployment="public_demo", transcription_provider="openai")
    monkeypatch.setattr(tr.asyncio, "sleep", _no_sleep)
    resp = http.post("/voice/transcribe", headers=_headers(),
                     files={"audio": ("a.wav", _wav(), "audio/wav")}, data={"language": "en"})
    assert resp.status_code == 200
    assert openai_calls and local_transcriber == []


def test_the_last_gates_refuse_even_when_called_directly(openai_calls, product_install):
    """_synthesize_openai and _transcribe_openai each refuse on a local-only
    install, so no future caller can bypass the provider choice."""
    assert asyncio.run(vs._synthesize_openai("hello")) is None
    assert asyncio.run(tr._transcribe_openai(b"AUDIO", "en"))["text"] == ""
    assert openai_calls == []


# ── Docs say the same thing ───────────────────────────────────────────────

def test_decision_46_records_the_ruling_and_the_demo_exception():
    register = " ".join((REPO / "docs/DECISIONS.md").read_text().split())
    assert re.search(r"Amended \(2026-11-30, owner ruling\): product installs are local-only", register)
    assert "the public demo, which runs until its beta ends on December 31, 2026" in register
    voice = " ".join((REPO / "docs/VOICE_SETUP.md").read_text().split())
    assert "the public demo, which runs until its beta ends on December 31, 2026" in voice
    assert "text-first" in voice


def test_an_edit_to_only_a_file_this_suite_reads_still_runs_it():
    """CI's change filter computes relevant=false for a change outside
    homeschool-api/ unless the path is named, which would skip this guard on
    exactly the edits it exists for (a marker added to compose, an
    installer, or the docs it checks)."""
    workflow = (REPO / ".github/workflows/test.yml").read_text()
    line = next(l for l in workflow.splitlines() if "grep -qE" in l)
    alternatives = line.split("'")[1].strip("^()").split("|")
    for path in ("render\\.yaml", "docker-compose\\.yml", "\\.env\\.example", "setup\\.sh",
                 "scripts/setup_wizard/", "packaging/", "setup-gui\\.",
                 "docs/DECISIONS\\.md", "docs/VOICE_SETUP\\.md"):
        assert path in alternatives, path
