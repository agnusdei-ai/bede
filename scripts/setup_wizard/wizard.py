#!/usr/bin/env python3
"""
Bede's browser-based setup wizard — the non-technical alternative to
setup.sh's terminal prompts. Runs inside a small Docker container (see
Dockerfile in this directory); a launcher script on the host (setup-gui.command
/ setup-gui.sh, or packaging/windows/BedeControl.ps1) starts this container, opens the
parent's browser to it, waits for it to exit, then runs the actual
`docker compose up -d --build` on the host — this container's only job is to
collect answers and write a correct .env file to the mounted repo directory.

Deliberately pure standard library — no Flask/FastAPI — so the Docker image
stays tiny and there's nothing to explain about extra dependencies for what
is, functionally, one short-lived form.
"""
import html
import base64
import hashlib
from datetime import date, datetime, timezone
import ipaddress
import re
import json
import os
import secrets
import socket
import sys
import threading
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

# Inside the real Docker image (see Dockerfile in this directory), the
# Dockerfile COPYs core/pin_policy.py to /app/homeschool-api/core/. For
# tests running directly against this file (no Docker), fall back to the
# actual repo layout (../../homeschool-api relative to this file) instead
# of requiring a fake /app directory to exist on the test machine.
_CONTAINER_PATH = "/app/homeschool-api"
_REPO_PATH = str(Path(__file__).resolve().parent.parent.parent / "homeschool-api")
sys.path.insert(0, _CONTAINER_PATH if os.path.isdir(_CONTAINER_PATH) else _REPO_PATH)
from core.env_secret import hash_env_secret, matches_env_secret  # noqa: E402,F401
from core.pin_policy import (  # noqa: E402
    is_published_credential,
    pin_is_strong,
    suggest_pin,
)
# The same rules the API applies at boot to "keep everything on this
# computer", so the wizard never writes a .env the API refuses to start on.
from core.offline_boundary import offline_problems  # noqa: E402
from core.family_profile import STAGING_SPKI, STAGING_ORIGIN  # noqa: E402
if STAGING_SPKI:
    from pairing import Pairing, SetupError

# The parental-consent notice shown before anything else. The single source of
# truth is homeschool-api/data/consent_notice.txt: inside the image the
# Dockerfile copies it to /app/consent_notice.txt, and for tests running
# against this file directly it is read from the repo. The API treats the
# acknowledgement written to .env as valid only when its hash equals the hash
# of that file's exact bytes, so the hash is always computed from the bytes
# actually shown, never typed in.
_CONSENT_NOTICE_CANDIDATES = (
    Path("/app/consent_notice.txt"),
    Path(__file__).resolve().parent.parent.parent / "homeschool-api" / "data" / "consent_notice.txt",
)


def consent_notice_bytes() -> bytes:
    for candidate in _CONSENT_NOTICE_CANDIDATES:
        if candidate.is_file():
            return candidate.read_bytes()
    raise FileNotFoundError(
        "consent_notice.txt is missing from the setup wizard image; "
        "refusing to continue without the notice"
    )


def consent_notice_hash() -> str:
    return hashlib.sha256(consent_notice_bytes()).hexdigest()


# Recorded only by an explicit, ticked acceptance. Nothing is written to .env
# and /submit is refused until this is set.
_consent: dict = {}

# Generated once per wizard process, so a parent sees a stable suggestion
# across a re-render after a validation error rather than a new one each
# time. Per install and never committed, which is the whole point: naming a
# fixed PIN here is what made 602656 unusable, since a value printed in this
# repository stops being a secret the moment it ships. See
# homeschool-api/core/pin_policy.py.
SUGGESTED_CHILD_PIN = suggest_pin()
# The wizard uses only standard-library preflight checks on license metadata.
# The backend remains the authority for signature and entitlement validation.
# Never represent decoded, unsigned metadata as a verified license.

DEPLOYMENT_CONTEXT = os.environ.get("BEDE_INSTALL_CONTEXT", "homeschool").strip()
APPROVED_CAMPUS_ID = os.environ.get("BEDE_CAMPUS_ID", "").strip()
_pair = Pairing() if STAGING_SPKI else None
_pair_lock = threading.Lock()

# Where a family without a license key gets one: the license server's trial
# page, which emails a key automatically (no one has to issue it by hand).
# test_wizard.py fails if it is ever emptied or pointed at a test host.
CUSTOMER_ONBOARDING_URL = "https://licensing.agnusdei.ai/"
# What a family reads: the same address without the scheme or the query.
CUSTOMER_ONBOARDING_LABEL = "licensing.agnusdei.ai"
LICENSE_KEY_PREFIX = "LICENSE_KEY="


def normalize_license_key(text: str) -> str:
    """The key as a family pastes it: trimmed, without a leading LICENSE_KEY=.

    Welcome emails before 1.0 told families to paste the whole line, prefix
    included, and this form then refused it as unreadable. Both forms are the
    same key, so both are accepted; routers/admin.py does the same for a key
    pasted in Parent Setup."""
    key = text.strip()
    if key.startswith(LICENSE_KEY_PREFIX):
        key = key[len(LICENSE_KEY_PREFIX):].strip()
    return key
REPO_DIR = "/repo"
ENV_PATH = os.path.join(REPO_DIR, ".env")
PORT = int(os.environ.get("WIZARD_PORT", "8765"))
LAN_IP = os.environ.get("HOST_LAN_IP", "").strip()

# Written by packaging/windows/Setup-Bede.ps1 BEFORE this container starts,
# when the family chose "run AI on this computer" at its own prompt and the
# launcher already installed Ollama + pulled a model on the host — see
# docs/WINDOWS_INSTALLER.md. Absent for every other launch path
# (setup.sh/setup-gui.command/.sh, or the Windows window when the family
# chose a cloud provider instead), so this is purely additive: nothing here
# changes for anyone who never touches the Windows installer's local-AI path.
LOCAL_AI_MARKER_NAME = "local-ai.json"


def _read_local_ai_marker() -> dict | None:
    """{'base_url': ..., 'model': ...} if Setup-Bede.ps1 already set up a
    local Ollama model on the host, else None. Re-read from disk on every
    call (GET render + POST submit) rather than cached at import time, since
    REPO_DIR itself is only known once the container actually starts."""
    marker = Path(REPO_DIR) / LOCAL_AI_MARKER_NAME
    if marker.is_symlink():
        return None
    try:
        with marker.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    # Only Setup-Bede.ps1 writes this Windows-local Ollama endpoint. Do not
    # permit arbitrary URLs or newline-bearing model names to become .env
    # assignments, even if the transient marker was modified on disk.
    if (isinstance(data, dict)
            and data.get("base_url") == "http://host.docker.internal:11434/v1"
            and isinstance(data.get("model"), str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", data["model"])):
        return data
    return None

# Optional spoken narration, in Bede's own configured voice (OpenAI TTS,
# fable) — generated once by scripts/setup_wizard/generate_narration.py and
# committed as static assets, never called live. If a family never ran that
# script, AUDIO_DIR is empty and _serve_audio() below 404s; the page's JS
# treats that as "no narration available" and just hides the controls —
# the wizard functions identically either way.
AUDIO_DIR = Path(__file__).resolve().parent / "audio"
_AUDIO_FILES = {"welcome.wav", "success.wav"}

_shutdown_event = threading.Event()
_cancel_event = threading.Event()

_PAGE_HEAD = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Welcome to Bede</title>
<link rel="icon" type="image/png" href="/bede-icon.png">
<style>
  /* One page that adapts to the space it has: phone, tablet, laptop or
     desktop. Sizes are in rem so a person's own browser or system text size
     applies, the column stays a readable width on a wide screen, and on a
     narrow or short screen the spacing tightens instead of the page
     scrolling sideways (scripts/adaptive_layout_check.cjs measures it). */
  *, *::before, *::after { box-sizing: border-box; }
  .bede-brand { display:flex; gap:1.125rem; align-items:center; margin:0 0 1.5rem; }
  .bede-brand img { width:4.875rem; height:4.875rem; flex-shrink:0; border-radius:0.8rem; object-fit:cover; }
  .bede-brand h1 { font-family:Georgia,serif; margin:0; }
  .bede-brand p { margin:0.25rem 0 0; color:#65716a; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
         background: #f7f3ec; color: #24382e; max-width: 42rem; margin: 0 auto;
         padding: 2rem 1.25rem; line-height: 1.5; overflow-wrap: anywhere; }
  h1 { font-size: 1.5rem; margin-bottom: 0.25rem; }
  .sub { color: #6b7280; margin-top: 0; margin-bottom: 1.75rem; }
  label { display: block; font-weight: 600; margin-top: 1.25rem; margin-bottom: 0.375rem; }
  .hint { font-weight: 400; color: #6b7280; font-size: 0.8125rem; margin-top: 0.125rem; }
  /* 1rem (16px) keeps a phone from zooming the page when a field is tapped. */
  input[type=text], input[type=password] {
    width: 100%; min-height: 2.75rem; padding: 0.625rem 0.75rem; font-size: 1rem;
    border: 1px solid #d1d5db; border-radius: 0.5rem;
  }
  input[type=radio], input[type=checkbox] { width: 1.125rem; height: 1.125rem; vertical-align: -0.125rem; }
  .choice { border: 2px solid #e5e7eb; border-radius: 0.625rem; padding: 0.875rem 1rem;
            margin-top: 0.625rem; cursor: pointer; }
  .choice.selected { border-color: #4b6555; background: #eef2f8; }
  .choice input { margin-right: 0.5rem; }
  .choice-title { font-weight: 600; }
  .choice-desc { color: #6b7280; font-size: 0.8125rem; margin-top: 0.125rem; }
  button { margin-top: 1.75rem; width: 100%; min-height: 2.75rem; padding: 0.875rem; font-size: 1rem;
           font-weight: 600; color: white; background: #4b6555; border: none;
           border-radius: 0.625rem; cursor: pointer; }
  button:hover { background: #1f3a63; }
  .cancel-setup { margin-top: 0.75rem; background: transparent; color: #4b6555;
                  border: 1px solid #a6b1c1; }
  .cancel-setup:hover { background: #eef2f8; }
  .error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b;
           padding: 0.75rem 1rem; border-radius: 0.5rem; margin-bottom: 1rem; }
  .success { text-align: center; padding: 2.5rem 1.25rem; }
  a { color: #4b6555; }
  pre { white-space: pre-wrap; max-width: 100%; }
  #consent-notice { max-height: min(21rem, 55vh); }
  .narration-bar { display: none; align-items: center; gap: 0.625rem; flex-wrap: wrap;
                    background: #eef2f8; border-radius: 0.625rem; padding: 0.625rem 0.875rem;
                    margin-bottom: 1.25rem; }
  .narration-btn, .mic-btn { width: auto; min-height: 2.75rem; margin-top: 0;
    padding: 0.5rem 0.875rem; font-size: 0.875rem; font-weight: 600;
    border: 1px solid #4b6555; border-radius: 1.25rem; background: white;
    color: #4b6555; cursor: pointer; }
  .narration-btn:hover, .mic-btn:hover { background: #e0e7f2; }
  .mic-btn.on { background: #4b6555; color: white; }
  .mic-status { font-size: 0.8125rem; color: #6b7280; flex-basis: 100%; }
  .voice-hint { font-size: 0.75rem; color: #6b7280; flex-basis: 100%; }
  /* A phone: less padding around the page, a smaller emblem. */
  @media (max-width: 30rem) {
    body { padding: 1.25rem 1rem; }
    .bede-brand { gap: 0.75rem; }
    .bede-brand img { width: 3.5rem; height: 3.5rem; }
    .success { padding: 1.5rem 0.25rem; }
  }
  /* A phone turned sideways: little height, so less space above and below. */
  @media (max-height: 30rem) {
    body { padding-top: 1rem; padding-bottom: 1rem; }
    .bede-brand { margin-bottom: 1rem; }
    .bede-brand img { width: 3rem; height: 3rem; }
  }
</style>
</head>
<body>
"""
_PAGE_TAIL = "</body></html>"


def _narration_block(clip: str, enable_mic: bool) -> str:
    """Spoken narration (bookends only — welcome/success, not every field)
    plus, on the form page, opt-in voice commands for CHOICES and
    NAVIGATION only. Voice input is never wired to the password, PIN, or
    API key fields — those must always be typed, both for privacy (nobody
    wants their password spoken aloud near a listening microphone) and
    because speech recognition mishears exactly the kind of arbitrary
    strings those fields hold.
    """
    mic_markup = ""
    mic_script = ""
    if enable_mic:
        mic_markup = (
            '<button type="button" id="mic-toggle" class="mic-btn" '
            'style="display:none" onclick="toggleVoiceCommands()">'
            '🎤 Voice commands: off</button>'
            '<div class="voice-hint">Voice commands only control choices and '
            'navigation (e.g. "on this computer", "submit") — always type '
            'your password, PIN, and provider credentials.</div>'
        )
        # Deliberately built as a separate string, included only when
        # enable_mic is True — omitted entirely (not just runtime-guarded)
        # on pages like the success screen with nothing left to command.
        mic_script = f"""
      var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      var micBtn = document.getElementById('mic-toggle');
      var micStatus = document.getElementById('mic-status');
      if (Recognition) {{
        micBtn.style.display = 'inline-block';

        var listening = false;
        var recognition = null;

        var handleCommand = function(text) {{
          var t = text.toLowerCase();
          if (/local|this computer/.test(t)) {{
            var el = document.querySelector('input[name=db_choice][value=local]');
            if (el) el.click();
            micStatus.textContent = 'Heard: "' + text + '" — selected "on this computer."';
          }} else if (/cloud|managed|my own database/.test(t)) {{
            var el2 = document.querySelector('input[name=db_choice][value=managed]');
            if (el2) el2.click();
            micStatus.textContent = 'Heard: "' + text + '" — selected "cloud database."';
          }} else if (/replay|repeat|say that again/.test(t)) {{
            micStatus.textContent = 'Heard: "' + text + '" — replaying.';
            playNarration('{clip}');
          }} else if (/submit|set up bede|continue|go ahead/.test(t)) {{
            micStatus.textContent = 'Heard: "' + text + '" — submitting.';
            var form = document.querySelector('form');
            if (form) form.requestSubmit();
          }} else {{
            micStatus.textContent = 'Didn\\'t catch a command in: "' + text + '"';
          }}
        }};

        window.toggleVoiceCommands = function() {{
          listening = !listening;
          if (listening) {{
            recognition = new Recognition();
            recognition.lang = 'en-US';
            recognition.continuous = false;
            recognition.interimResults = false;
            recognition.onresult = function(e) {{ handleCommand(e.results[0][0].transcript); }};
            recognition.onerror = function() {{ micStatus.textContent = "Didn't catch that."; }};
            recognition.onend = function() {{ if (listening) recognition.start(); }};
            recognition.start();
            micBtn.textContent = '🎤 Voice commands: on';
            micBtn.classList.add('on');
            micStatus.textContent = 'Listening for "on this computer", "cloud database", "submit"...';
          }} else {{
            if (recognition) recognition.stop();
            micBtn.textContent = '🎤 Voice commands: off';
            micBtn.classList.remove('on');
            micStatus.textContent = '';
          }}
        }};
      }}
        """

    return f"""
    <audio id="narration-audio" style="display:none"></audio>
    <div class="narration-bar" id="narration-bar">
      <button type="button" id="narration-replay" class="narration-btn"
        onclick="playNarration('{clip}')">🔊 Hear this from Bede</button>
      {mic_markup}
      <div class="mic-status" id="mic-status"></div>
    </div>
    <script>
    (function() {{
      var audio = document.getElementById('narration-audio');
      var bar = document.getElementById('narration-bar');
      var available = true;

      audio.addEventListener('error', function() {{
        available = false;
        bar.style.display = 'none';
      }});
      audio.addEventListener('loadeddata', function() {{
        bar.style.display = 'flex';
      }});

      function playNarration(name) {{
        if (!available) return;
        audio.src = '/audio/' + name + '.wav';
        audio.play().catch(function() {{
          // Autoplay blocked without a prior user gesture — the replay
          // button (shown once loadeddata fires) lets them start it manually.
        }});
      }}
      window.playNarration = playNarration;
      playNarration('{clip}');
      {mic_script}
    }})();
    </script>
    """


# The values each setting's own reader treats as true or false. Coach and
# mastery retention are pydantic booleans; Curriculum Intelligence is read by
# services/curriculum/flag.py, which accepts a narrower set of words.
_PYDANTIC_TRUE = {"1", "true", "yes", "on", "t", "y"}
_PYDANTIC_FALSE = {"0", "false", "no", "off", "f", "n"}
_CURRICULUM_TRUE = {"1", "true", "yes", "on"}


def existing_choices(env_path: str | None = None) -> dict:
    """The optional-feature answers already recorded in an existing .env.

    Running setup again, or upgrading through it, starts from these instead of
    the defaults, so a choice someone made is never silently undone. A value
    the API would not read as a clear yes is shown as off: for Curriculum
    Intelligence that is what the API does with it, and for Practice Coach it
    is the safer reading of a line the API would refuse to start on."""
    path = env_path or ENV_PATH
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    found: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition("=")
        found[key.strip()] = value.strip().strip('"').strip("'").lower()
    choices: dict[str, str] = {}
    if "PRACTICE_COACH_ENABLED" in found:
        choices["practice_coach"] = "yes" if found["PRACTICE_COACH_ENABLED"] in _PYDANTIC_TRUE else "no"
    if "CURRICULUM_ENGINE_ENABLED" in found:
        choices["curriculum"] = "yes" if found["CURRICULUM_ENGINE_ENABLED"] in _CURRICULUM_TRUE else "no"
    if found.get("RETAIN_MASTERY_PROFILES") in _PYDANTIC_FALSE:
        choices["keep_mastery"] = "no"
    if "BEDE_OFFLINE_INSTALLATION" in found:
        choices["private"] = "yes" if found["BEDE_OFFLINE_INSTALLATION"] in _PYDANTIC_TRUE else "no"
    return choices


def _prior_env() -> dict:
    """Settings in the .env being replaced, exactly as written (keys are
    case-sensitive). Used so running setup again keeps the encryption secrets,
    the database password, an OpenAI key kept for the text model and a
    deliberate speech-off."""
    try:
        text = Path(ENV_PATH).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    found: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition("=")
        found[key.strip()] = value.strip().strip('"').strip("'")
    return found


def render_form(error: str = "", banner: str = "", values: dict | None = None) -> str:
    v = values or {}
    if DEPLOYMENT_CONTEXT == "campus" and APPROVED_CAMPUS_ID and not v.get("location_id"):
        v = {**v, "location_id": APPROVED_CAMPUS_ID}
    db_choice = v.get("db_choice", "local")
    local_ai = _read_local_ai_marker()
    provider = v.get("provider", "local_auto" if local_ai else "anthropic")
    body = []
    body.append('<div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Welcome to Bede</h1><p>' + ("Prepare Bede for your pilot." if DEPLOYMENT_CONTEXT == "campus" else "Prepare Bede for your family.") + '</p></div></div>')
    if not _pair:
        body.append(_narration_block("welcome", enable_mic=True))
    body.append('<p class="sub">Choose your settings. Bede will guide you through the rest.</p>')
    if banner:
        body.append(f'<div class="error">{banner}</div>')
    if error:
        body.append(f'<div class="error">{html.escape(error)}</div>')
    body.append('<form method="POST" action="/submit">')

    body.append('<label>How should Bede provide tutoring?</label>')
    body.append('<div class="hint">Choose who will run the tutoring model. Online services require an account and may charge for usage. You can change this later.</div>')
    if local_ai:
        body.append(f"""
        <label class="choice {'selected' if provider == 'local_auto' else ''}">
          <input type="radio" name="provider" value="local_auto" onclick="showProvider('local_auto')" {'checked' if provider == 'local_auto' else ''}>
          <span class="choice-title">Run AI on this computer (recommended)</span>
          <div class="choice-desc">Already set up for you — free, private, no account needed. Using {html.escape(local_ai['model'])}.</div>
        </label>
        """)
    body.append(f"""
    <label class="choice {'selected' if provider == 'anthropic' else ''}">
      <input type="radio" name="provider" value="anthropic" onclick="showProvider('anthropic')" {'checked' if provider == 'anthropic' else ''}>
      <span class="choice-title">Anthropic (Claude)</span>
      <div class="choice-desc">Cloud, pay-as-you-go. Get a key free at console.anthropic.com.</div>
    </label>
    <label class="choice {'selected' if provider == 'openai' else ''}">
      <input type="radio" name="provider" value="openai" onclick="showProvider('openai')" {'checked' if provider == 'openai' else ''}>
      <span class="choice-title">OpenAI</span>
      <div class="choice-desc">Cloud, pay-as-you-go. Get a key at platform.openai.com/api-keys.</div>
    </label>
    <label class="choice {'selected' if provider == 'mistral' else ''}">
      <input type="radio" name="provider" value="mistral" onclick="showProvider('mistral')" {'checked' if provider == 'mistral' else ''}>
      <span class="choice-title">Mistral AI</span>
      <div class="choice-desc">Cloud, pay-as-you-go. Get a key at console.mistral.ai.</div>
    </label>
    <label class="choice {'selected' if provider == 'local' else ''}">
      <input type="radio" name="provider" value="local" onclick="showProvider('local')" {'checked' if provider == 'local' else ''}>
      <span class="choice-title">A tutoring model hosted by my school</span>
      <div class="choice-desc">No per-message provider fee. Requires a separate computer with a suitable GPU and a configured model service.</div>
    </label>
    """)

    def _field_style(name: str) -> str:
        return "" if provider == name else 'style="display:none"'

    body.append(f'<div id="provider_anthropic" {_field_style("anthropic")}>')
    body.append('<label>Anthropic API key</label>')
    body.append(f'<input type="text" name="anthropic_key" value="{html.escape(v.get("anthropic_key", ""))}" placeholder="sk-ant-...">')
    body.append('</div>')

    body.append(f'<div id="provider_openai" {_field_style("openai")}>')
    body.append('<label>OpenAI API key</label>')
    body.append(f'<input type="text" name="openai_key" value="{html.escape(v.get("openai_key", ""))}" placeholder="sk-proj-...">')
    body.append('</div>')

    body.append(f'<div id="provider_mistral" {_field_style("mistral")}>')
    body.append('<label>Mistral API key</label>')
    body.append(f'<input type="text" name="mistral_key" value="{html.escape(v.get("mistral_key", ""))}" placeholder="...">')
    body.append('</div>')

    body.append(f'<div id="provider_local" {_field_style("local")}>')
    body.append('<label>Your model server\'s address</label>')
    body.append('<div class="hint">The OpenAI-compatible /v1 endpoint URL, e.g. http://your-gpu-box.lan:8000/v1</div>')
    body.append(f'<input type="text" name="local_base_url" value="{html.escape(v.get("local_base_url", ""))}" placeholder="http://your-gpu-box.lan:8000/v1">')
    body.append('<label>Model name</label>')
    body.append('<div class="hint">The exact name your model service serves, e.g. ministral-3:3b for Ollama, or mistralai/Mistral-Small-3.2-24B-Instruct-2506 for vLLM. Bede asks for exactly this model, so it must match what the server lists.</div>')
    body.append(f'<input type="text" name="local_model" value="{html.escape(v.get("local_model", ""))}" placeholder="ministral-3:3b">')
    body.append('</div>')

    body.append("""
    <script>
    function showProvider(p) {
      // local_auto has no field div of its own (nothing to fill in) — the
      // guard skips it rather than requiring a stray empty div to exist.
      ['anthropic', 'openai', 'mistral', 'local'].forEach(function(name) {
        var el = document.getElementById('provider_' + name);
        if (el) el.style.display = (name === p) ? 'block' : 'none';
      });
      document.querySelectorAll('input[name=provider]').forEach(function(el) {
        el.closest('.choice').classList.toggle('selected', el.checked);
      });
    }
    </script>
    """)

    prior = _prior_env()
    # An installed Bede is local-only for voice (owner ruling 2026-11-30,
    # docs/DECISIONS.md entry 46): nothing Bede says goes to a cloud voice, so
    # the form asks for no voice key and never suggests one.
    prior_tts = prior.get("TTS_PROVIDER", "").strip().lower()
    voice_off = prior_tts == "none"
    body.append('<label>Bede\'s voice</label>')
    if voice_off:
        body.append('<div class="hint">Speaking is off (kept from your last setup). To turn it back on, remove the TTS_PROVIDER=none line from .env.</div>')
    elif prior_tts == "local":
        body.append('<div class="hint">Bede\'s local voice is kept from your last setup. It runs on this computer; nothing Bede says is sent to a cloud voice.</div>')
    else:
        body.append('<div class="hint">Bede reads aloud in its local voice, which runs on this computer, and never sends what it says to a cloud voice. There is nothing to fill in here. If the voice is ever unavailable, lessons are text-first: everything appears on screen (see docs/VOICE_SETUP.md).</div>')

    if _pair:
        body.append('<p>Staging keeps learning records in a local database on this Mac.</p>')
    else:
        body.append('<label>Where should Bede save learning records?</label>')
        body.append(f"""
        <label class="choice {'selected' if db_choice == 'local' else ''}">
          <input type="radio" name="db_choice" value="local" onclick="showManaged(false)" {'checked' if db_choice == 'local' else ''}>
          <span class="choice-title">Keep records on this Mac (recommended)</span>
          <div class="choice-desc">Nothing to sign up for. Runs alongside Bede — nothing ever leaves this machine. You'll want to back it up occasionally (there's a simple command for that).</div>
        </label>
        <label class="choice {'selected' if db_choice == 'managed' else ''}">
          <input type="radio" name="db_choice" value="managed" onclick="showManaged(true)" {'checked' if db_choice == 'managed' else ''}>
          <span class="choice-title">Use my organization's existing database</span>
          <div class="choice-desc">If you've already signed up for Neon, Supabase, or similar and have a connection string. Gets automatic backups from them, but your (still encrypted) data leaves this machine.</div>
        </label>
        """)
        managed_style = "" if db_choice == "managed" else 'style="display:none"'
        body.append(f'<div id="managed_url" {managed_style}>')
        body.append('<label>Database connection string</label>')
        body.append(f'<input type="text" name="database_url" value="{html.escape(v.get("database_url", ""))}" placeholder="postgresql://user:pass@host/dbname">')
        body.append('</div>')


        lan_selected = v.get("lan_mode") == "yes"
        body.append('<label>Who needs access to Bede?</label>')
        body.append(f"""
        <label class="choice">
          <input type="checkbox" name="lan_mode" value="yes" onchange="toggleLan(this.checked)" {'checked' if lan_selected else ''}>
          <span class="choice-title">Allow approved teachers on our private network</span>
          <div class="choice-desc">Advanced pilot mode: needs a stable private IP, real private DNS, trusted HTTPS and local firewall restrictions. Disabled by default.</div>
        </label>
        <div id="lan_settings" style="display:{'block' if lan_selected else 'none'}">
          <label>Bede computer's private network address (IPv4 or IPv6)</label>
          <input type="text" name="lan_ip" value="{html.escape(v.get('lan_ip', ''))}" placeholder="For example: 192.168.1.50 or fd12:3456::50">
          <div class="hint">Enter the address of the computer running Bede, not the teacher's computer. Find it in System Settings → Network.</div>
          <label>Private DNS hostname for Bede</label>
          <input type="text" name="lan_host" value="{html.escape(v.get('lan_host', ''))}" placeholder="bede-pilot.school.example.org">
          <div class="hint">Must resolve from the teacher's Mac to the Mac mini. The passkey and TLS certificate use this exact hostname. Do not enter .local, an IP, or a nonresolving placeholder.</div>
        </div>
        <script>
          function toggleLan(enabled) {{
            document.getElementById('lan_settings').style.display = enabled ? 'block' : 'none';
          }}
        </script>
        """)

    keep_mastery = v.get("keep_mastery", "yes")
    if DEPLOYMENT_CONTEXT == "campus":
        body.append('<label>Should Bede remember learning progress between sessions?</label>')
    else:
        body.append('<label>Should Bede remember what your child has mastered between sessions?</label>')
    body.append(f"""
    <label class="choice {'selected' if keep_mastery == 'yes' else ''}">
      <input type="radio" name="keep_mastery" value="yes" {'checked' if keep_mastery == 'yes' else ''}>
      <span class="choice-title">Yes, remember progress over time (recommended)</span>
      <div class="choice-desc">Bede's sense of what your child has mastered gets steadier week by week, and the Progress page can show a whole term. The estimate is encrypted and never leaves this machine.</div>
    </label>
    <label class="choice {'selected' if keep_mastery == 'no' else ''}">
      <input type="radio" name="keep_mastery" value="no" {'checked' if keep_mastery == 'no' else ''}>
      <span class="choice-title">No, review each session separately</span>
      <div class="choice-desc">Bede still assesses fully and still reports what it saw at the end of each session, but keeps no lasting estimate of your child anywhere. The trade is real: judgements get steadier with evidence, so with this on you'll see "still getting to know your learner" more often, and the Progress page won't show a term's picture. Your record of the work they actually completed is kept either way.</div>
    </label>
    """)

    if _pair:
        body.append('<p>This test installation connects to the staging service to check membership. '
                    'You can still use a local tutoring model.</p>')
    else:
        # Keep everything on this computer (core/offline_boundary.py). Defaults to
        # yes when a native installer already set up a model on this computer
        # (the local-ai.json marker), no otherwise; a re-run starts from the
        # answer already in .env. Picking a provider above moves the default
        # until the parent answers this question themselves.
        private = v.get("private") or ("yes" if _read_local_ai_marker() else "no")
        body.append('<label>Keep everything on this computer?</label>')
        body.append('<div class="hint">Bede\'s server then talks only to its own parts on this computer: the AI model, the database and Bede\'s voice. Email alerts, if you set them up, still go out, and the tablet still loads lesson pictures from Wikimedia.</div>')
        body.append(f"""
        <label class="choice {'selected' if private == 'yes' else ''}">
          <input type="radio" name="private" value="yes" onclick="privateTouched = true" {'checked' if private == 'yes' else ''}>
          <span class="choice-title">Yes, keep it on this computer</span>
          <div class="choice-desc">Needs the AI model on this computer or another computer in your home; nothing leaves your home network. Bede will not start if a cloud key or another outside service is set.</div>
        </label>
        <label class="choice {'selected' if private == 'no' else ''}">
          <input type="radio" name="private" value="no" onclick="privateTouched = true" {'checked' if private == 'no' else ''}>
          <span class="choice-title">No</span>
          <div class="choice-desc">Needed for a cloud AI provider.</div>
        </label>
        <script>
        var privateTouched = {'true' if v.get('private') else 'false'};
        document.querySelectorAll('input[name=provider]').forEach(function(el) {{
          el.addEventListener('change', function() {{
            if (privateTouched) return;
            var local = (el.value === 'local' || el.value === 'local_auto');
            var pick = document.querySelector('input[name=private][value=' + (local ? 'yes' : 'no') + ']');
            if (pick) pick.checked = true;
          }});
        }});
        </script>
        """)

    practice_coach = v.get("practice_coach", "yes")
    curriculum = v.get("curriculum", "no")
    body.append('<label>Optional features</label>')
    body.append('<div class="hint">You can change either of these later by running setup again.</div>')
    body.append(f"""
    <div class="choice-desc"><strong>Practice Coach</strong></div>
    <label class="choice {'selected' if practice_coach == 'yes' else ''}">
      <input type="radio" name="practice_coach" value="yes" {'checked' if practice_coach == 'yes' else ''}>
      <span class="choice-title">On (recommended)</span>
      <div class="choice-desc">Photograph a graded quiz and Bede suggests practice. A parent or teacher approves everything before a learner sees it, and each upload asks before any photo is sent to an online AI service.</div>
    </label>
    <label class="choice {'selected' if practice_coach == 'no' else ''}">
      <input type="radio" name="practice_coach" value="no" {'checked' if practice_coach == 'no' else ''}>
      <span class="choice-title">Off</span>
      <div class="choice-desc">The Practice Coach and quiz tools are hidden and cannot be used. Nothing already saved is deleted.</div>
    </label>
    <div class="choice-desc"><strong>Curriculum Intelligence</strong></div>
    <label class="choice {'selected' if curriculum == 'no' else ''}">
      <input type="radio" name="curriculum" value="no" {'checked' if curriculum == 'no' else ''}>
      <span class="choice-title">Off (recommended)</span>
      <div class="choice-desc">Bede uses its standard lesson plans.</div>
    </label>
    <label class="choice {'selected' if curriculum == 'yes' else ''}">
      <input type="radio" name="curriculum" value="yes" {'checked' if curriculum == 'yes' else ''}>
      <span class="choice-title">On</span>
      <div class="choice-desc">Turns on Bede's newer curriculum tools, still in testing. It approves no content on its own: material still has to pass its review and rights checks.</div>
    </label>
    """)

    if DEPLOYMENT_CONTEXT == "campus":
        body.append('<label>Administrator sign-in</label>')
        body.append('<div class="hint">No password to create. When Bede starts, a page opens on this computer where you choose a PIN and set up your fingerprint, face or authenticator app. Teachers sign in separately with approved passkeys.</div>')
        body.append(f'<input type="hidden" name="child_pin" value="{SUGGESTED_CHILD_PIN}">')
    else:
        body.append('<label>Your sign-in</label>')
        body.append('<div class="hint">No password to create. When Bede starts, a page opens on this computer where you choose a PIN and set up your fingerprint, face or authenticator app.</div>')
        body.append('<label>Student PIN</label>')
        body.append(f'<div class="hint">At least 6 digits. You can use this randomly generated suggestion: {SUGGESTED_CHILD_PIN}.</div>')
        body.append(f'<input type="text" name="child_pin" value="{html.escape(v.get("child_pin", ""))}" placeholder="{SUGGESTED_CHILD_PIN}">')

    if DEPLOYMENT_CONTEXT == "campus":
        body.append('<label>School or campus code</label>')
        body.append('<div class="hint">This code identifies your approved school or campus and must match your Bede pilot activation.</div>')
        body.append(f'<input type="text" name="location_id" readonly value="{html.escape(v.get("location_id", ""))}">')

    if _pair:
        body.append("<p>Email confirmed. Bede will verify membership before opening lessons.</p>")
    elif DEPLOYMENT_CONTEXT == "campus":
        body.append('<label>Bede activation code</label>')
        body.append('<div class="hint">Enter the activation code provided for your Bede pilot. If you do not have one yet, choose Cancel setup and return when it arrives. The code can be verified without an internet connection.</div>')
    else:
        onboarding = html.escape(CUSTOMER_ONBOARDING_URL, quote=True)
        body.append('<label>Activate Bede</label>')
        body.append(
            '<div class="hint">Enter the license key from your Bede welcome email.</div>'
            f'<div class="hint">Need a license? Visit <a href="{onboarding}" target="_blank" rel="noopener">{html.escape(CUSTOMER_ONBOARDING_LABEL)}</a>.</div>'
            '<div class="hint">Already received your email? Copy the complete license key and paste it below.</div>'
        )
    if not _pair:
        body.append(f'<input type="text" name="license_key" value="{html.escape(v.get("license_key", ""))}" placeholder="eyJ...">')

    body.append('<button type="submit">Set up Bede</button>')
    body.append('</form>')
    # A separate form avoids transmitting passwords, PINs or provider keys
    # when someone cancels before receiving their license.
    body.append('<form action="/cancel" method="post">')
    body.append('<button class="cancel-setup" type="submit">Cancel setup for now</button>')
    body.append('</form>')
    body.append("""
    <script>
    function showManaged(show) {
      document.getElementById('managed_url').style.display = show ? 'block' : 'none';
      document.querySelectorAll('.choice').forEach(function(el) { el.classList.remove('selected'); });
      document.querySelector('input[name=db_choice]:checked')?.closest('.choice').classList.add('selected');
    }
    </script>
    """)
    return _PAGE_HEAD + "".join(body) + _PAGE_TAIL


def render_success(fields: dict | None = None) -> str:
    body = "" if _pair else _narration_block("success", enable_mic=False)
    lan_enabled = (fields or {}).get("lan_mode") == "yes"
    host = (fields or {}).get("lan_host", "").strip().lower()
    if lan_enabled and host:
        access_url = f"https://{html.escape(host)}"
        access_message = (
            "After the installer confirms that the secure connection is ready, "
            "approved teachers can open Bede at:"
        )
        detail = (
            "<p>The private network address identifies the Bede computer; "
            "the secure website name is used for HTTPS and passkeys. "
            "If this link does not work, ask your network administrator to "
            "check the private DNS and HTTPS setup.</p>"
        )
    else:
        access_url = "https://localhost"
        access_message = (
            "After the installer confirms that Bede is ready, "
            "open it on this computer at:"
        )
        detail = "<p>Access from other computers is turned off.</p>"
    body += f"""
    <div class="success">
      <div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Starting Bede</h1></div></div>
      <p>Your settings have been saved. The installer is starting Bede and checking the secure connection.</p>
      <p><strong>{access_message}</strong></p>
      <p><strong>{access_url}</strong> (opens after the native installer verifies certificate trust)</p>
      {detail}
      <p><strong>Return to the Bede Installer window to watch installation checkpoints and complete macOS certificate approval.</strong> This browser page confirms only that settings were saved; Bede is not ready until the installer finishes its checks.</p>
    </div>
    """
    return _PAGE_HEAD + body + _PAGE_TAIL


_PROVIDER_ENV_LINES = {
    "anthropic": lambda f: f"ANTHROPIC_API_KEY={f['anthropic_key']}\n",
    "openai": lambda f: f"OPENAI_API_KEY={f['openai_key']}\n",
    "mistral": lambda f: f"MISTRAL_API_KEY={f['mistral_key']}\n",
    # LOCAL_LLM_MODEL is always written for a local choice, so a later change
    # to how Bede treats an unset name never touches this installation
    # (docs/DECISIONS.md entry 43). _validate refuses a local choice without it.
    "local": lambda f: (
        f"LOCAL_LLM_BASE_URL={f['local_base_url']}\n"
        f"LOCAL_LLM_MODEL={f['local_model'].strip()}\n"
    ),
}

# Same rule _read_local_ai_marker() applies to a marker's model: a model name
# must never be able to carry a newline (another .env assignment) into .env.
_LOCAL_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
_PROVIDER_FIELD_NAMES = {
    "anthropic": "anthropic_key",
    "openai": "openai_key",
    "mistral": "mistral_key",
    "local": "local_base_url",
}


def validate_lan_fields(fields: dict) -> str:
    if fields.get("lan_mode") != "yes":
        return ""
    ip = (fields.get("lan_ip") or "").strip()
    name = (fields.get("lan_host") or "").strip().lower()
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "Enter a valid network address for the computer running Bede (IPv4 or IPv6)."
    private_ipv4 = (
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
    )
    private_ipv6 = ipaddress.ip_network("fc00::/7")
    if address.version == 4 and not any(address in network for network in private_ipv4):
        return "That address is not a private local-network address. Use the address shown in this Mac's Network settings, or turn off access from other computers."
    if address.version == 6 and address not in private_ipv6:
        return "For private IPv6 access, use a stable local-network address beginning with fd. Temporary, public, and link-local addresses are not supported here."
    if not 4 <= len(name) <= 253 or not re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+", name
    ):
        return "Enter a valid fully qualified private DNS hostname without http:// or a port."
    if name.endswith((".local", ".localhost", ".test", ".invalid", ".example")):
        return "Use an organization-controlled hostname with real private DNS, not a placeholder or .local name."
    return ""


CONSENT_HEADING = "Parental Notice and Consent"
CONSENT_ASSURANCE = (
    "A self-hosted installation does not transmit a child's personal information "
    "to the Provider. Personal information is held on equipment under your control."
)
CONSENT_CHECKBOX = (
    "I am the parent or legal guardian of each child who will use Bede. I have read "
    "this Notice, I consent to the collection, use and maintenance of the child's "
    "personal information as described in it, and I accept the responsibilities of "
    "custodian set out in Section 2."
)
CONSENT_DECLINED = (
    "Installation not completed. Consent was not given. Bede has not been "
    "configured or started, and no personal information has been collected."
)


def render_consent(error: str = "") -> str:
    notice = html.escape(consent_notice_bytes().decode("utf-8"))
    err = f'<div class="error">{html.escape(error)}</div>' if error else ""
    return (
        _PAGE_HEAD
        + '<div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div>'
          f"<h1>{CONSENT_HEADING}</h1></div></div>"
        + err
        + f"<p><strong>{html.escape(CONSENT_ASSURANCE)}</strong></p>"
        + '<pre id="consent-notice" style="background:#f6f4ee;'
          f'padding:0.875rem;border-radius:0.5rem;overflow:auto">{notice}</pre>'
        + '<form method="POST" action="/consent">'
          '<label><input type="checkbox" name="agree" value="yes"> '
          f"{html.escape(CONSENT_CHECKBOX)}</label>"
          '<button type="submit">I Consent and Continue</button></form>'
        + '<form method="POST" action="/decline">'
          '<button type="submit">I Do Not Consent</button></form>'
        + _PAGE_TAIL
    )


def render_declined() -> str:
    return (
        _PAGE_HEAD
        + '<div class="success"><div class="bede-brand"><img src="/bede-icon.png" alt="Bede">'
          "<div><h1>Installation not completed</h1></div></div>"
        + f"<p>{html.escape(CONSENT_DECLINED)}</p></div>"
        + _PAGE_TAIL
    )


def consent_env_lines() -> str:
    if not _consent:
        return ""
    return (
        f"CONSENT_INSTALL_ACK_HASH={_consent['hash']}\n"
        f"CONSENT_INSTALL_ACK_AT={_consent['at']}\n"
    )


_DECIDED_BY_THE_WIZARD = frozenset({
    "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "MISTRAL_API_KEY", "BEDE_ADAPTER_ORDER",
    "LOCAL_LLM_BASE_URL", "LOCAL_LLM_MODEL", "COMPOSE_PROFILES", "POSTGRES_PASSWORD",
    "BEDE_APP_DB_PASSWORD", "BEDE_BACKUP_DB_PASSWORD", "MIGRATOR_DATABASE_URL",
    "DATABASE_URL", "TTS_PROVIDER", "PRACTICE_COACH_ENABLED", "CURRICULUM_ENGINE_ENABLED",
    "RETAIN_MASTERY_PROFILES", "SECRET_KEY", "MASTER_SECRET", "PARENT_PASSWORD", "CHILD_PIN",
    "CORS_ORIGINS", "WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN", "WEBAUTHN_RP_NAME",
    "BEDE_LAN_ENABLED", "BEDE_LAN_BIND_IP", "CONSENT_INSTALL_ACK_HASH", "CONSENT_INSTALL_ACK_AT",
    "BEDE_GRADE8_CURRICULUM_ENABLED",
    "DISABLE_API_DOCS", "PRODUCTION", "LICENSE_KEY", "EDUCATOR_PILOT_ENABLED", "BEDE_LOCATION_ID",
    # Decided below: transcription is kept only as "local" (an installed Bede
    # refuses "openai" at boot), and the public demo's deployment marker is
    # never carried into an install (render.yaml alone sets it, entry 46).
    "TRANSCRIPTION_PROVIDER", "BEDE_DEPLOYMENT",
    # Decided by "Keep everything on this computer?": a re-run answering No
    # drops both lines rather than carrying them over.
    "BEDE_OFFLINE_INSTALLATION", "UVICORN_LOOP", "BEDE_PASSWORDLESS_SETUP",
})


def build_env_file(fields: dict) -> str:
    prior = _prior_env()
    # MASTER_SECRET wraps the key that encrypts every child's records and the
    # database volume was created with its password: a re-run keeps all three.
    if len(prior.get("SECRET_KEY", "")) >= 32 and len(prior.get("MASTER_SECRET", "")) >= 32:
        secret_key, master_secret = prior["SECRET_KEY"], prior["MASTER_SECRET"]
    else:
        secret_key = secrets.token_hex(32)
        master_secret = secrets.token_hex(32)

    if fields["db_choice"] == "local":
        postgres_password = prior.get("POSTGRES_PASSWORD") or secrets.token_hex(24)
        # Three database users: `sage` owns the schema and is used only by the
        # migrate service; the API connects as bede_app, which cannot change
        # the schema; backups connect as bede_backup, which can only read
        # (homeschool-api/core/db_migrate.py creates both). A re-run keeps
        # every password, since the database already has them.
        app_password = prior.get("BEDE_APP_DB_PASSWORD") or secrets.token_hex(24)
        backup_password = prior.get("BEDE_BACKUP_DB_PASSWORD") or secrets.token_hex(24)
        database_url = f"postgresql+asyncpg://bede_app:{app_password}@db:5432/bede"
        db_lines = (
            f"COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD={postgres_password}\n"
            f"BEDE_APP_DB_PASSWORD={app_password}\n"
            f"BEDE_BACKUP_DB_PASSWORD={backup_password}\n"
            f"MIGRATOR_DATABASE_URL=postgresql+asyncpg://sage:{postgres_password}@db:5432/bede\n"
        )
    else:
        database_url = fields["database_url"]
        db_lines = ""

    lan_enabled = fields.get("lan_mode") == "yes"
    lan_host = fields.get("lan_host", "").strip().lower() if lan_enabled else ""
    lan_ip = fields.get("lan_ip", "").strip() if lan_enabled else ""
    cors = (f"https://localhost,https://{lan_host},http://ui:80" if lan_enabled
            else f"https://localhost,https://{LAN_IP},http://ui:80" if LAN_IP
            else "https://localhost,http://ui:80")
    lan_lines = (
        f"BEDE_LAN_ENABLED=true\nBEDE_LAN_BIND_IP={lan_ip}\n"
        if lan_enabled else "BEDE_LAN_ENABLED=false\n"
    )
    webauthn_host = lan_host if lan_enabled else "localhost"

    provider = fields.get("provider", "anthropic")
    if provider == "local_auto":
        # BEDE_ADAPTER_ORDER wants the real adapter name (router.py's
        # _KNOWN_ADAPTERS has no "local_auto" — that's a wizard-UI-only
        # label for "local, already configured by Setup-Bede.ps1").
        local_ai = _read_local_ai_marker()
        provider_lines = (
            "BEDE_ADAPTER_ORDER=local\n"
            f"LOCAL_LLM_BASE_URL={local_ai['base_url']}\n"
            f"LOCAL_LLM_MODEL={local_ai['model']}\n"
        )
        picture = local_ai.get("picture_model")
        if isinstance(picture, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", picture):
            provider_lines += f"LOCAL_LLM_PICTURE_MODEL={picture}\n"
    else:
        provider_lines = f"BEDE_ADAPTER_ORDER={provider}\n" + _PROVIDER_ENV_LINES[provider](fields)

    # No voice key is asked for (local-only, owner ruling 2026-11-30). An
    # OpenAI key this installation already has is kept when tutoring runs on
    # another service, since it may still serve the text model (a backup the
    # parent picked in the app); it never voices Bede. The OpenAI tutoring
    # choice writes its own key. A deliberate TTS_PROVIDER=none, or a local
    # voice (TTS_PROVIDER=local), from an earlier setup is kept, never undone;
    # TTS_PROVIDER=openai is dropped, since an installed Bede refuses it at
    # boot. Transcription is kept only as "local" for the same reason.
    voice_lines = ""
    prior_tts = str(prior.get("TTS_PROVIDER", "")).strip().lower()
    if prior_tts in ("none", "local"):
        voice_lines = f"TTS_PROVIDER={prior_tts}\n"
    if str(prior.get("TRANSCRIPTION_PROVIDER", "")).strip().lower() == "local":
        voice_lines += "TRANSCRIPTION_PROVIDER=local\n"
    # Not on "keep everything on this computer", which refuses a cloud key at
    # boot: the key would serve nothing there, so it is dropped the same way
    # TTS_PROVIDER=openai is.
    if provider != "openai" and prior.get("OPENAI_API_KEY") and fields.get("private") != "yes":
        voice_lines += f"OPENAI_API_KEY={prior['OPENAI_API_KEY']}\n"

    # Settings the wizard neither asks about nor writes (an added mail key, a
    # custom port, a sandbox PIN) survive a re-run. Anything this run decides
    # is never carried over, so a changed answer is not undone.
    kept = "".join(
        f"{k}={v}\n" for k, v in prior.items()
        if k not in _DECIDED_BY_THE_WIZARD and "\n" not in v
        and not (_pair and k in {"LICENSE_SERVER_URL", "BEDE_PAIRED_INSTALL_ID"})
    )
    kept_block = f"\n# Kept from your previous .env\n{kept}" if kept else ""

    return (
        "# Generated by Bede's setup wizard\n"
        "# DO NOT commit this file — it contains secrets.\n\n"
        f"{provider_lines}"
        f"{voice_lines}"
        f"SECRET_KEY={secret_key}\n"
        f"MASTER_SECRET={master_secret}\n"
        f"PARENT_PASSWORD={hash_env_secret(fields['parent_password'])}\n"
        + ("BEDE_PASSWORDLESS_SETUP=true\n" if fields.get("passwordless") == "yes" else "")
        +
        f"CHILD_PIN={hash_env_secret(fields['child_pin'])}\n"
        f"DATABASE_URL={database_url}\n"
        f"{db_lines}"
        f"CORS_ORIGINS={cors}\n"
        f"WEBAUTHN_RP_ID={webauthn_host}\n"
        f"WEBAUTHN_ORIGIN=https://{webauthn_host}\n"
        f"WEBAUTHN_RP_NAME=Bede\n"
        f"{lan_lines}"
        f"{consent_env_lines()}"
        "DISABLE_API_DOCS=true\n"
        "PRODUCTION=true\n"
        f"LICENSE_KEY={fields['license_key']}\n"
        + (f"BEDE_PAIRED_INSTALL_ID={_pair.device}\nLICENSE_SERVER_URL={STAGING_ORIGIN}\n" if _pair else "")
        + ("EDUCATOR_PILOT_ENABLED=true\n" if DEPLOYMENT_CONTEXT == "campus" else "")
        + (f"BEDE_LOCATION_ID={fields.get('location_id', '').strip()}\n" if fields.get("location_id", "").strip() else "")
        # Written only when the parent actually chose it. A default install's
        # .env stays free of settings nobody picked, and the code default
        # (True) already means "remember", so silence and "yes" agree.
        + ("RETAIN_MASTERY_PROFILES=false\n" if fields.get("keep_mastery") == "no" else "")
        # Same rule for the two optional features (issue #763): a line only
        # when the choice differs from the code default, so Coach on and
        # Curriculum Intelligence off are what silence means.
        + ("PRACTICE_COACH_ENABLED=false\n" if fields.get("practice_coach") == "no" else "")
        + ("CURRICULUM_ENGINE_ENABLED=true\n" if fields.get("curriculum") == "yes" else "")
        # Written only on yes. UVICORN_LOOP=asyncio travels with it, since the
        # API refuses this setting on uvloop (core/offline_boundary.py).
        + ("BEDE_OFFLINE_INSTALLATION=true\nUVICORN_LOOP=asyncio\n" if fields.get("private") == "yes" else "")
        # Accepted student instruction is available independently of the
        # optional institutional engine. Keep explicit operator overrides.
        + f"BEDE_GRADE8_CURRICULUM_ENABLED={prior.get('BEDE_GRADE8_CURRICULUM_ENABLED', 'true')}\n"
        + kept_block
    )


_PROVIDER_LABELS = {
    "anthropic": "your Anthropic API key",
    "openai": "your OpenAI API key",
    "mistral": "your Mistral API key",
    "local": "your model server's address",
}


def license_preflight_error(license_key: str, context: str, campus_id: str) -> str:
    """Give actionable expiry/context feedback without claiming signature trust."""
    campus = context == "campus"
    parts = normalize_license_key(license_key).split(".")
    if len(parts) != 2 or not all(parts):
        if campus:
            return "Activation code format is invalid. Request a new Bede pilot activation code."
        return ("This license key's format is invalid. Copy the complete license key "
                "from your Bede welcome email and paste it again.")
    try:
        payload_bytes = base64.urlsafe_b64decode(parts[0] + "=" * (-len(parts[0]) % 4))
        if len(payload_bytes) > 8192:
            raise ValueError("oversize")
        payload = json.loads(payload_bytes)
        if not isinstance(payload, dict):
            raise ValueError("not an object")
        expiration = payload.get("expires")
        if expiration is not None:
            expiry = date.fromisoformat(expiration)
            if expiry < date.today():
                if campus:
                    return f"This Bede pilot activation code expired on {expiry.isoformat()}. Request a renewed pilot code."
                return (f"This license key expired on {expiry.isoformat()}. "
                        f"Get a current one at {CUSTOMER_ONBOARDING_LABEL}.")
        if context == "campus":
            if payload.get("tier") != "campus_location":
                return "This activation code is not for a campus installation. Request a campus pilot code."
            if payload.get("location_id") != campus_id:
                return "This activation code belongs to a different campus. Check your approved campus ID."
    except (ValueError, TypeError, KeyError, OverflowError, UnicodeDecodeError):
        if campus:
            return "Activation code could not be read. Request a valid Bede pilot activation code."
        return ("This license key could not be read. Copy the complete license key "
                "from your Bede welcome email and paste it again.")
    return ""


def add_unused_password(fields: dict) -> None:
    """The form asks for no parent password. The API still refuses to start
    without one, so make a random one that nobody is told, and have password
    sign-in closed (BEDE_PASSWORDLESS_SETUP)."""
    if not fields.get("parent_password"):
        fields["parent_password"] = secrets.token_urlsafe(32)
        fields["passwordless"] = "yes"


def validate(fields: dict) -> str:
    """Returns an error message, or empty string if everything's valid."""
    if fields.get("practice_coach", "yes") not in ("yes", "no"):
        return "Please choose whether Practice Coach is on or off."
    if fields.get("curriculum", "no") not in ("yes", "no"):
        return "Please choose whether Curriculum Intelligence is on or off."
    if fields.get("private", "no") not in ("yes", "no"):
        return "Please choose whether to keep everything on this computer."
    if fields.get("private") == "yes" and fields.get("provider", "anthropic") not in ("local", "local_auto"):
        return (
            "Keeping everything on this computer needs the AI model to run on this computer or another computer in your home. "
            "Choose the model on this computer, or answer No to that question."
        )
    lan_error = validate_lan_fields(fields)
    if lan_error:
        return lan_error
    provider = fields.get("provider", "anthropic")
    if provider == "local_auto":
        if _read_local_ai_marker() is None:
            return (
                "Local AI setup wasn't completed — choose a different provider, "
                "or close this and run \"Bede Setup\" again."
            )
    elif provider not in _PROVIDER_FIELD_NAMES:
        return "Please choose an AI provider."
    else:
        field_name = _PROVIDER_FIELD_NAMES[provider]
        if not fields.get(field_name, "").strip():
            return f"Please enter {_PROVIDER_LABELS[provider]}, or choose a different provider instead."
        local_model = fields.get("local_model", "").strip()
        if provider == "local" and not local_model:
            return ("Please enter the model name your model server serves "
                    "(for example ministral-3:3b for Ollama).")
        if provider == "local" and not _LOCAL_MODEL_RE.fullmatch(local_model):
            return "Enter the model name exactly as your model service lists it (letters, numbers, and . _ : / - only)."
    if fields.get("db_choice") == "managed" and not fields.get("database_url", "").strip():
        return "Please enter your database connection string, or choose \"On this computer\" instead."
    if len(fields.get("parent_password", "")) < 12:
        return "Administrator or parent recovery password must be at least 12 characters."
    if fields.get("parent_password", "").casefold() in {"password", "password123", "password1234", "administrator", "administrator123", "bede12345678"}:
        return "That administrator or parent password is too common. Choose a unique recovery password."
    if is_published_credential(fields.get("parent_password", "")):
        return (
            "That password is one of Bede's own published example values, so it's "
            "public. Please pick something else."
        )
    if not pin_is_strong(fields.get("child_pin", "")):
        return (
            f"Student PIN must be 6+ digits and not an obvious pattern (like 111111 "
            f"or 123456). {SUGGESTED_CHILD_PIN} was generated for you and works."
        )
    # Checked separately from shape, and this is the check that used to be
    # missing entirely: 602656 passes every strength rule above, but it was
    # this wizard's own on-screen example for a long time, so the API refuses
    # to boot on it. Without this the wizard accepted it, wrote it to .env,
    # and the parent's stack then failed to start blaming them for using
    # "the default dev value" — for a PIN this screen had recommended.
    if is_published_credential(fields.get("child_pin", "")):
        return (
            f"That PIN is Bede's own published example, so it's public and the app "
            f"won't start with it. {SUGGESTED_CHILD_PIN} was generated for you and works."
        )
    campus = fields.get("location_id", "").strip()
    if DEPLOYMENT_CONTEXT == "campus" and (not APPROVED_CAMPUS_ID or campus != APPROVED_CAMPUS_ID):
        return "The campus ID must match the approved installation."
    if campus and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,63}", campus):
        return "Enter the campus ID from your pilot license."
    if _pair and (not _pair.license or fields.get("license_key") != _pair.license):
        return "Confirm your family membership in Bede."
    if not fields.get("license_key", "").strip():
        return "Please enter your license key."
    # A paired key was already verified against its signature and paid term.
    error = "" if _pair else license_preflight_error(fields["license_key"], DEPLOYMENT_CONTEXT, APPROVED_CAMPUS_ID)
    if error:
        return error
    if fields.get("private") == "yes":
        # The .env this run would write, checked with the API's own rules,
        # so settings kept from an earlier .env count too.
        written = {}
        for line in build_env_file(fields).splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                written[key.strip()] = value.strip()
        # The real resolver, as the API uses at boot: a model name on the
        # home network must resolve only to private addresses.
        problems = offline_problems(written, resolve=lambda host, port: socket.getaddrinfo(host, port))
        if problems:
            return (
                "Bede would not start with \"Keep everything on this computer\" and these "
                "settings: " + "; ".join(problems) + ". Settings kept from your previous .env "
                "count too: remove those lines from .env and run setup again, or answer No."
            )
    return ""



def _save_configuration(fields: dict) -> None:
    """Atomically persist the installer-required .env with 0600 permissions.

    Docker Compose needs the local configuration in this format. Never expose
    a newly created secret file with the process umask, and never follow a
    symlink or allow the configured path outside the mounted repository.
    """
    repo = Path(REPO_DIR).resolve(strict=True)
    env = Path(ENV_PATH)
    backup = Path(ENV_PATH + ".backup")
    if (env.name != ".env" or env.parent.resolve() != repo
            or env.is_symlink() or backup.is_symlink()):
        raise OSError("Unsafe Bede configuration path")

    content = build_env_file(fields)
    fd, temp_name = tempfile.mkstemp(prefix=".env-tmp-", dir=str(repo))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        if env.exists():
            os.chmod(env, 0o600)
            os.replace(env, backup)
        os.replace(temp_name, env)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def pairing_page(error=""):
    if _pair.grant:
        form = ('<p>Email confirmed. We’re still checking your membership. You don’t need to purchase again.</p>'
                '<form method="post" action="/pair/retry"><button>Check membership</button></form>')
    elif _pair.request:
        form = ('<p>Look for your confirmation code from Bede · Agnus Dei Technologies '
                '&lt;bede@agnusdei.ai&gt;. Enter it here within five minutes. No link or reply is needed.</p>'
                '<form method="post" action="/pair/confirm"><label>Confirmation code</label>'
                '<input type="text" name="code" inputmode="numeric" autocomplete="one-time-code" '
                'pattern="[0-9]{8}" required><button>Confirm email</button></form>')
    else:
        form = ('<p>Connect your family membership. We’ll send a code from Bede · Agnus Dei Technologies '
                '&lt;bede@agnusdei.ai&gt;. Return here to enter it. No link or reply is needed.</p>'
                '<form method="post" action="/pair/start"><label>Adult email</label>'
                '<input type="email" name="email" autocomplete="email" required maxlength="254">'
                '<button>Continue</button></form>')
    if _pair.request or _pair.grant:
        form += '<form method="post" action="/pair/reset"><button>Start again</button></form>'
    return (_PAGE_HEAD + '<h1>Welcome to Bede · Staging</h1><p role="alert">' + html.escape(error)
            + '</p>' + form + '<p>Only enter the code in the Bede app where you requested it. '
            'Never give it to anyone, including support.</p><p>Get help at bede@agnusdei.ai'
            '</p><form action="/cancel" method="post"><button>Cancel</button></form>'
            + _PAGE_TAIL)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # keep the parent's terminal quiet — errors still show via 500s

    def _send_html(self, body: str, status: int = 200):
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _serve_audio(self, name: str):
        # Whitelist against a fixed, known set of filenames rather than
        # trusting the path — closes off traversal (`../..`) even though
        # this container is short-lived and localhost-only.
        if name == "welcome.wav":
            path = AUDIO_DIR / "welcome.wav"
        elif name == "success.wav":
            path = AUDIO_DIR / "success.wav"
        else:
            self.send_response(404)
            self.end_headers()
            return
        # Reject symlinked clips that would escape the bundled audio directory.
        if not path.resolve().is_relative_to(AUDIO_DIR.resolve()) or not path.is_file():
            self.send_response(404)
            self.end_headers()
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _local(self):
        return self.headers.get("Host") == f"127.0.0.1:{PORT}"

    def do_GET(self):
        if _pair and not self._local():
            return self.send_error(403)
        if self.path == "/bede-icon.png":
            image = Path("/app/BedeIcon.png")
            if not image.is_file():
                self.send_error(404)
                return
            content = image.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        if self.path.startswith("/audio/"):
            self._serve_audio(self.path[len("/audio/"):])
            return
        if self.path != "/":
            self.send_response(404)
            self.end_headers()
            return
        if not _consent:
            self._send_html(render_consent())
            return
        if _pair and not _pair.license:
            return self._send_html(pairing_page())
        banner = (
            "A configuration already exists. Submitting this form will "
            "overwrite it (the old one is saved as .env.backup first)."
            if os.path.exists(ENV_PATH) else ""
        )
        self._send_html(render_form(banner=banner, values=existing_choices()))

    def do_POST(self):
        if _pair:
            if (not self._local() or self.headers.get("Origin") != f"http://127.0.0.1:{PORT}"
                    or self.headers.get_content_type() != "application/x-www-form-urlencoded"
                    or not re.fullmatch(r"[0-9]{1,5}", self.headers.get("Content-Length", ""))):
                return self.send_error(403)
            with _pair_lock:
                if _cancel_event.is_set() or _shutdown_event.is_set():
                    return self.send_error(409)
                return self._submit()
        return self._submit()

    def _submit(self):
        global _pair
        if _pair and self.path.startswith("/pair/"):
            if not _consent or _pair.license:
                return self.send_error(403)
            data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode(errors="replace"))
            try:
                if self.path == "/pair/reset":
                    _pair = Pairing()
                elif self.path == "/pair/start" and not (_pair.grant or _pair.request):
                    _pair.start(REPO_DIR, data.get("email", [""])[0].strip())
                elif self.path == "/pair/confirm" and not _pair.grant:
                    _pair.confirm(data.get("code", [""])[0].strip())
                    _pair.activate()
                elif self.path == "/pair/retry" and _pair.grant:
                    _pair.activate()
                else:
                    return self.send_error(409)
            except SetupError as exc:
                return self._send_html(pairing_page(str(exc)), 400)
            except (OSError, ValueError):
                return self._send_html(pairing_page("Check your local installation folder."), 400)
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()
            return
        if self.path == "/cancel":
            # Record cancellation before sending a reply; the requesting
            # thread may observe HTTP 200 before this handler resumes.
            # Delay only the server shutdown, not the state transition.
            _cancel_event.set()
            next_step = (
                "Close this tab and reopen Bede Staging when you’re ready."
                if _pair else "Close this tab and return to the Bede installer when you have your license key."
            )
            self._send_html(
                _PAGE_HEAD
                + '<div class="success"><div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Setup stopped</h1></div></div>'
                + f"<p>No new configuration was saved. {next_step}</p></div>"
                + _PAGE_TAIL
            )
            # Let the browser receive the confirmation before signaling exit.
            threading.Timer(0.5, _shutdown_event.set).start()
            return
        if self.path == "/decline":
            _cancel_event.set()
            _consent.clear()
            self._send_html(render_declined())
            threading.Timer(0.5, _shutdown_event.set).start()
            return
        if self.path == "/consent":
            length = int(self.headers.get("Content-Length", 0))
            parsed = parse_qs(self.rfile.read(length).decode("utf-8"))
            if parsed.get("agree", [""])[0] != "yes":
                self._send_html(
                    render_consent("To continue, tick the consent box, or select "
                                   "\u201cI Do Not Consent\u201d."),
                    status=400,
                )
                return
            _consent.update(
                hash=consent_notice_hash(),
                at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()
            return
        if self.path != "/submit":
            self.send_response(404)
            self.end_headers()
            return
        if not _consent:
            # Consent is a precondition for every write. Refuse before even
            # reading the body, so a skipped consent step can never produce .env.
            self._send_html(render_consent("Please read and accept the notice first."), status=403)
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        parsed = parse_qs(raw)
        fields = {k: v[0] for k, v in parsed.items()}
        if _pair:
            if (not _pair.license or "license_key" in fields or os.path.lexists(ENV_PATH)
                    or fields.get("private", "no") != "no" or fields.get("db_choice", "local") != "local"
                    or fields.get("database_url") or fields.get("lan_mode") or fields.get("location_id")
                    or any(re.search(r"[\r\n\x00]", value) for value in fields.values())):
                return self.send_error(403)
            fields["license_key"] = _pair.license
        elif "license_key" in fields:
            fields["license_key"] = normalize_license_key(fields["license_key"])
        add_unused_password(fields)
        fields.setdefault("db_choice", "local")
        fields.setdefault("provider", "anthropic")

        error = validate(fields)
        if error:
            self._send_html(render_form(error=error, values=fields), status=400)
            return

        try:
            _save_configuration(fields)
        except OSError:
            self.send_error(500, "Unable to save Bede configuration securely")
            return

        # Transient install-time state, not something a family should ever
        # see lying around afterward — consumed above (build_env_file reads
        # it for local_auto) regardless of which provider was actually
        # chosen, so it's cleaned up here either way.
        local_ai_marker = os.path.join(REPO_DIR, LOCAL_AI_MARKER_NAME)
        if os.path.exists(local_ai_marker):
            os.remove(local_ai_marker)

        self._send_html(render_success(fields))
        # Give the response time to actually flush to the socket before the
        # process exits — the launcher script is waiting on this container
        # to stop as its signal that the wizard finished successfully.
        threading.Timer(0.5, _shutdown_event.set).start()


def main() -> int:
    if _pair and DEPLOYMENT_CONTEXT != "homeschool":
        raise SystemExit("Staging requires family setup")
    _cancel_event.clear()
    _consent.clear()
    consent_notice_bytes()  # fail at start, not mid-install, if the notice is absent
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    print(f"Wizard listening on http://localhost:{PORT}", flush=True)
    try:
        _shutdown_event.wait()
    except KeyboardInterrupt:
        print("\nBede setup canceled from the terminal. No new configuration was saved.", flush=True)
        return 130
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)
    if _cancel_event.is_set():
        print("Bede setup canceled in the browser. No new configuration was saved.", flush=True)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
