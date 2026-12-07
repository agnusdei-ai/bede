#!/usr/bin/env python3
"""
Bede's browser-based setup wizard — the non-technical alternative to
setup.sh's terminal prompts. Runs inside a small Docker container (see
Dockerfile in this directory); a launcher script on the host (setup-gui.command
/ setup-gui.sh / setup-gui.bat, repo root) starts this container, opens the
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
import urllib.request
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
# The setup guide's help links (scripts/user_guide/guide_help.py; the image
# copies it beside this file).
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "user_guide"))
import guide_help  # noqa: E402
from core.pin_policy import (  # noqa: E402
    is_published_credential,
    pin_is_strong,
    suggest_pin,
)
# The same rules the API applies at boot to "keep everything on this
# computer", so the wizard never writes a .env the API refuses to start on.
from core.offline_boundary import offline_problems  # noqa: E402
# Whether a qualified private AI configuration is available (owner ruling
# 2026-12-06): setup pauses rather than fall back to an online AI provider.
from core import private_inference  # noqa: E402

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
REPO_DIR = "/repo"
ENV_PATH = os.path.join(REPO_DIR, ".env")
PORT = int(os.environ.get("WIZARD_PORT", "8765"))
LAN_IP = os.environ.get("HOST_LAN_IP", "").strip()

# Written by packaging/windows/Setup-Bede.ps1 BEFORE this container starts,
# when the family chose "run AI on this computer" at its own prompt and the
# launcher already installed Ollama + pulled a model on the host — see
# docs/WINDOWS_INSTALLER.md. Absent for every other launch path
# (setup.sh/setup-gui.command/.sh, or the .bat/.ps1 flow when the family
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
  /* Bede's portrait as agnusdei.ai shows it (site/assets/site.css,
     img.bede-portrait): a circle with a gilt rim, up to 112px (7rem), and
     scaling smoothly with the screen instead of jumping between two sizes. */
  .bede-brand img { width: clamp(3.5rem, 6vw + 2rem, 7rem); height: auto; aspect-ratio: 1; flex-shrink: 0;
                    border-radius: 50%; object-fit: cover; border: 3px solid #b8860b;
                    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.12); }
  /* agnusdei.ai's and the Bede app's own fonts (site/assets/site.css,
     homeschool-tutor/tailwind.config.js): Georgia for text, Palatino for
     headings. Both are already on the computer, so nothing is downloaded.
     test_installer_fonts.py keeps the three in step. */
  .bede-brand h1 { margin:0; }
  h1, h2 { font-family: 'Palatino Linotype', Palatino, serif; }
  input, button, select, textarea { font: inherit; }
  .bede-brand p { margin:0.25rem 0 0; color:#4d4a42; }
  body { font-family: Georgia, Cambria, 'Times New Roman', serif; -webkit-font-smoothing: antialiased;
         background: #faf6ec; color: #1c2438; max-width: 42rem; margin: 0 auto;
         padding: 2rem 1.25rem; line-height: 1.5; overflow-wrap: anywhere; }
  h1 { font-size: 1.5rem; margin-bottom: 0.25rem; }
  .sub { color: #4d4a42; margin-top: 0; margin-bottom: 1.75rem; }
  label { display: block; font-weight: 600; margin-top: 1.25rem; margin-bottom: 0.375rem; }
  .hint { font-weight: 400; color: #4d4a42; font-size: 0.8125rem; margin-top: 0.125rem; }
  /* 1rem (16px) keeps a phone from zooming the page when a field is tapped. */
  input[type=text], input[type=password] {
    width: 100%; min-height: 2.75rem; padding: 0.625rem 0.75rem; font-size: 1rem;
    border: 1px solid #c9c2b0; border-radius: 0.5rem;
  }
  input[type=radio], input[type=checkbox] { width: 1.125rem; height: 1.125rem; vertical-align: -0.125rem; accent-color: #1c2438; }
  .choice { border: 2px solid #ddd5c4; border-radius: 0.625rem; padding: 0.875rem 1rem;
            margin-top: 0.625rem; cursor: pointer; }
  .choice.selected { border-color: #1c2438; background: #eceef4; }
  .choice input { margin-right: 0.5rem; }
  .choice-title { font-weight: 600; }
  .choice-desc { color: #4d4a42; font-size: 0.8125rem; margin-top: 0.125rem; }
  button { margin-top: 1.75rem; width: 100%; min-height: 2.75rem; padding: 0.875rem; font-size: 1rem;
           font-weight: 600; color: #faf6ec; background: #1c2438; border: none;
           border-radius: 999px; cursor: pointer; }
  button:hover { background: #3a4358; }
  .cancel-setup { margin-top: 0.75rem; background: transparent; color: #1c2438;
                  border: 1px solid #a9aebb; }
  .cancel-setup:hover { background: #eceef4; }
  .error { background: #f8ece8; border: 1px solid #e3c3bb; color: #6f2b20;
           padding: 0.75rem 1rem; border-radius: 0.5rem; margin-bottom: 1rem; }
  .success { text-align: center; padding: 2.5rem 1.25rem; }
  a { color: #1c2438; }
  /* Keyboard focus: a navy ring with a light-gilt halo, clear on any ground. */
  :focus-visible { outline: 3px solid #1c2438; outline-offset: 2px; box-shadow: 0 0 0 5px #e0b84a; }
  pre { white-space: pre-wrap; max-width: 100%; }
  #consent-notice { max-height: min(21rem, 55vh); }
  .narration-bar { display: none; align-items: center; gap: 0.625rem; flex-wrap: wrap;
                    background: #eceef4; border-radius: 0.625rem; padding: 0.625rem 0.875rem;
                    margin-bottom: 1.25rem; }
  .narration-btn, .mic-btn { width: auto; min-height: 2.75rem; margin-top: 0;
    padding: 0.5rem 0.875rem; font-size: 0.875rem; font-weight: 600;
    border: 1px solid #1c2438; border-radius: 1.25rem; background: #faf6ec;
    color: #1c2438; cursor: pointer; }
  .narration-btn:hover, .mic-btn:hover { background: #dfe2ec; }
  .mic-btn.on { background: #1c2438; color: #faf6ec; }
  .mic-status { font-size: 0.8125rem; color: #4d4a42; flex-basis: 100%; }
  .voice-hint { font-size: 0.75rem; color: #4d4a42; flex-basis: 100%; }
  /* A phone: less padding around the page, a smaller emblem. */
  @media (max-width: 30rem) {
    body { padding: 1.25rem 1rem; }
    .bede-brand { gap: 0.75rem; }
    .success { padding: 1.5rem 0.25rem; }
  }
  /* A phone turned sideways: little height, so less space above and below. */
  @media (max-height: 30rem) {
    body { padding-top: 1rem; padding-bottom: 1rem; }
    .bede-brand { margin-bottom: 1rem; }
    .bede-brand img { width: 3rem; height: 3rem; }
  }
details.more-options { margin: 1.5rem 0 0.5rem; border: 1px solid #d9d4c7; border-radius: 0.75rem; padding: 0 1rem 0.75rem; }
details.more-options > summary { min-height: 44px; display: flex; align-items: center; cursor: pointer; font-weight: 600; }
.steps { padding-left: 1.25rem; } .steps li { margin: 0.5rem 0; }
.note { background: #eceef4; border: 1px solid #c3c8d6; color: #1c2438; border-radius: 0.75rem; padding: 0.75rem 1rem; margin: 1rem 0; }
.error-code { display: inline-block; margin-left: 0.5rem; font-weight: 400; font-size: 0.875rem; color: #4d4a42; white-space: nowrap; }
details.engineer { margin: 1rem 0; }
details.engineer > summary { min-height: 44px; display: flex; align-items: center; cursor: pointer; }
details.engineer pre { white-space: pre-wrap; overflow-wrap: anywhere; background: #f1e7d2; padding: 0.75rem; border-radius: 0.5rem; font-size: 0.8125rem; }
table.review { width: 100%; border-collapse: collapse; margin: 1rem 0; }
table.review th, table.review td { text-align: left; padding: 0.5rem 0.25rem; border-bottom: 1px solid #e6e1d4; vertical-align: top; overflow-wrap: anywhere; }
table.review th { width: 40%; font-weight: 600; }
ul.checks { list-style: none; padding: 0; }
ul.checks li { padding: 0.4rem 0; }
.check-fail { color: #6f2b20; font-weight: 600; }
.check-warn { color: #5e4708; }
.paused-actions { display: flex; flex-wrap: wrap; gap: 0.75rem; margin-top: 1rem; }
.paused-actions a { display: inline-flex; align-items: center; min-height: 44px; padding: 0 1rem; border-radius: 0.6rem; border: 1px solid #d9d4c7; text-decoration: none; }
/* Buttons and links in an action row: one height, one line, side by side
   (each wraps onto its own line when the screen is narrow). */
.paused-actions { align-items: stretch; }
.paused-actions form { margin: 0; display: flex; }
.paused-actions button { margin: 0; width: auto; min-height: 44px; padding: 0 1.25rem; }
</style>
</head>
<body>
"""
_PAGE_TAIL = "</body></html>"
_PAGE_HEAD = _PAGE_HEAD.replace("</style>", guide_help.CSS + "\n</style>", 1)

_BRAND = re.compile(r'(<div class="bede-brand">.*?</div></div>)', re.S)


def _with_help(page_html: str, section: str) -> str:
    """Put the "Help with this page" link just under the page's heading."""
    return _BRAND.sub(lambda m: m.group(1) + guide_help.help_link(section), page_html, count=1)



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


def render_form(error: str = "", banner: str = "", values: dict | None = None, note: str = "") -> str:
    v = values or {}
    if DEPLOYMENT_CONTEXT == "campus" and APPROVED_CAMPUS_ID and not v.get("location_id"):
        v = {**v, "location_id": APPROVED_CAMPUS_ID}
    db_choice = v.get("db_choice", "local")
    local_ai = _read_local_ai_marker()
    provider = v.get("provider", "local_auto" if local_ai else "anthropic")
    body = []
    body.append('<div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Welcome to Bede</h1><p>A few things to fill in, then Bede does the rest.</p></div></div>')
    body.append(_narration_block("welcome", enable_mic=True))
    body.append('<p class="sub">Fill in the boxes below. Everything else already has a safe setting; you can look under More options, but most families never need to.</p>')
    if note:
        body.append(f'<div class="note" role="status">{html.escape(note)}</div>')
    if banner:
        body.append(f'<div class="error">{banner}</div>')
    if error:
        body.append(f'<div class="error">{html.escape(error)}</div>')
    body.append('<form method="POST" action="/submit">')
    # Simple setup: the few things only the adult can answer come first, and
    # every other choice (each already defaulted) sits under More options.
    # It opens by itself when the page comes back with a message, so nothing
    # that needs attention is hidden.
    essentials_at = len(body)
    body.append(f'<details class="more-options" id="more-options"{" open" if (error or banner) else ""}>'
                '<summary>More options (most families can skip this)</summary>')

    # Lessons never go to an online AI service (owner ruling 2026-12-06):
    # there is nothing to choose here, only the qualified configuration this
    # setup found. GET / shows Setup paused instead when there is none.
    ai = private_ai()
    if ai:
        body.append("<label>Bede's AI</label>")
        body.append(f'<div class="hint">Runs on {html.escape(ai["where"])}: <strong>{html.escape(ai["model"])}</strong>, '
                    f'a qualified configuration ({html.escape(ai["entry"])}). Nothing a child writes or says is sent to an online AI service.</div>')
    body.append('<input type="hidden" name="provider" value="private">')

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

    body.append('<label>Where should Bede save learning records?</label>')
    body.append(f"""
    <label class="choice {'selected' if db_choice == 'local' else ''}">
      <input type="radio" name="db_choice" value="local" onclick="showManaged(false)" {'checked' if db_choice == 'local' else ''}>
      <span class="choice-title">Keep records on this computer (recommended)</span>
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
    found = _discovered_network()
    lan_ip_value = v.get("lan_ip") or found["ip"]
    lan_host_value = v.get("lan_host") or found["name"]
    body.append('<label>Who needs access to Bede?</label>')
    body.append(f"""
    <label class="choice">
      <input type="checkbox" name="lan_mode" value="yes" onchange="toggleLan(this.checked)" {'checked' if lan_selected else ''}>
      <span class="choice-title">Let tablets and other computers on this network use Bede</span>
      <div class="choice-desc">Off by default: Bede then works only on this computer. Turn it on to use Bede from a child's tablet or a teacher's computer on the same Wi-Fi.</div>
    </label>
    <div id="lan_settings" style="display:{'block' if lan_selected else 'none'}">
      {_network_summary_html(found)}
      {_link_chooser_html(LINKS, lan_ip_value)}
      <label>This computer's address on your network</label>
      <input type="text" name="lan_ip" value="{html.escape(lan_ip_value)}" placeholder="For example: 192.168.1.50">
      <div class="hint">{'Filled in for you from this computer. ' if found["ip"] and not v.get("lan_ip") else ''}The address of the computer running Bede, not a tablet's.</div>
      <label>This computer's name on your network</label>
      <input type="text" name="lan_host" value="{html.escape(lan_host_value)}" placeholder="For example: family-mac.lan">
      <div class="hint">{'Found in your router and checked: it leads to this computer. ' if found["name"] and not v.get("lan_host") else ''}Tablets open Bede by this name. When you continue, Bede asks your router's DNS that this name leads here, and stops if tablets would not find it.</div>
    </div>
    <script>
      function useLink(ip) {{
        if (ip) document.querySelector('input[name=lan_ip]').value = ip;
      }}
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
      <div class="choice-desc">Bede's AI stays private either way. No only allows outside services you choose, such as a database you manage elsewhere.</div>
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
      <div class="choice-desc">Photograph a graded quiz and Bede suggests practice. A parent or teacher approves everything before a learner sees it. Photos are read by Bede's own AI, not an online service.</div>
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

    body.append('</details>')
    essentials_start = len(body)
    if DEPLOYMENT_CONTEXT == "campus":
        body.append('<label>Create your administrator password</label>')
        body.append('<div class="hint">Set a strong temporary administrator recovery password (12 or more characters) until owner passkey enrollment is available. Teachers sign in separately with approved passkeys.</div>')
        body.append('<input type="password" name="parent_password">')
        if v.get("review_token"):
            body.append('<div class="hint">Leave this blank to keep the password you already typed.</div>')
        body.append(f'<input type="hidden" name="child_pin" value="{SUGGESTED_CHILD_PIN}">')
    else:
        body.append('<label>Parent password</label>')
        body.append('<div class="hint">Use a unique parent recovery password of at least 12 characters. Passwordless parent access is not yet supported.</div>')
        body.append('<input type="password" name="parent_password">')
        if v.get("review_token"):
            body.append('<div class="hint">Leave this blank to keep the password you already typed.</div>')
        body.append('<label>Student PIN</label>')
        body.append('<div class="hint">Your children type this to start a lesson. We made one for you; keep it or type your own (at least 6 digits). Write it down.</div>')
        body.append(f'<input type="text" name="child_pin" value="{html.escape(v.get("child_pin") or SUGGESTED_CHILD_PIN)}" placeholder="{SUGGESTED_CHILD_PIN}">')

    if DEPLOYMENT_CONTEXT == "campus":
        body.append('<label>School or campus code</label>')
        body.append('<div class="hint">This code identifies your approved school or campus and must match your Bede pilot activation.</div>')
        body.append(f'<input type="text" name="location_id" readonly value="{html.escape(v.get("location_id", ""))}">')

    body.append('<label>Bede activation code</label>')
    body.append('<div class="hint">Enter the activation code provided for your Bede pilot. If you do not have one yet, choose Cancel setup and return when it arrives. The code can be verified without an internet connection.</div>')
    body.append(f'<input type="text" name="license_key" value="{html.escape(v.get("license_key", ""))}" placeholder="eyJ...">')
    essentials = body[essentials_start:]
    del body[essentials_start:]
    body[essentials_at:essentials_at] = essentials

    if v.get("review_token"):
        body.append(f'<input type="hidden" name="review_token" value="{html.escape(v["review_token"])}">')
    body.append('<button type="submit">Check my answers</button>')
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
      document.querySelector('input[name=db_choice]:checked').closest('.choice').classList.add('selected');
    }
    </script>
    """)
    return _PAGE_HEAD + "".join(body) + _PAGE_TAIL


# Why setup paused, in words an adult can act on. Never a memory number
# unless qualification evidence establishes one (owner direction 2026-12-06).
# ── The qualified private AI configuration ────────────────────────────────
_QUALIFIED_CANDIDATES = (
    Path("/app/qualified-configurations.json"),
    Path(__file__).resolve().parent.parent.parent / "packaging" / "local-ai" / "qualified-configurations.json",
)
QUALIFIED = private_inference.load(next((p for p in _QUALIFIED_CANDIDATES if p.is_file()), _QUALIFIED_CANDIDATES[-1]))


def _profile() -> str:
    return "school" if DEPLOYMENT_CONTEXT == "campus" else "home"


def _int_or_none(v: str):
    return int(v) if re.fullmatch(r"\d{1,5}", (v or "").strip()) else None


# What the launcher read on this computer (detect-ai.sh / detect-ai.ps1).
HOST = {
    "platform": os.environ.get("HOST_PLATFORM", "").strip(),
    "arch": os.environ.get("HOST_ARCH", "").strip(),
    "memory_gb": _int_or_none(os.environ.get("HOST_MEMORY_GB", "")),
}
AI_RUNTIME = {
    "name": os.environ.get("HOST_AI_RUNTIME", "").strip(),
    "version": os.environ.get("HOST_AI_VERSION", "").strip(),
    "models": private_inference.parse_models(os.environ.get("HOST_AI_MODELS", "")),
}
# Ollama on this computer, as the Bede containers reach it.
HOST_OLLAMA_URL = "http://host.docker.internal:11434/v1"
OLLAMA_PORT = 11434
_SERVER: dict = {}          # a qualified Bede server on the network, once connected


def eligibility() -> "private_inference.Verdict":
    if _SERVER:
        return private_inference.Verdict(True, entry=_SERVER["entry_obj"])
    return private_inference.evaluate(_profile(), HOST, AI_RUNTIME, QUALIFIED)


def private_ai() -> dict | None:
    """The qualified AI Bede will use, or None (setup then pauses)."""
    if _SERVER:
        return {k: _SERVER[k] for k in ("base_url", "model", "entry", "where")}
    v = eligibility()
    if not v.eligible:
        return None
    return {"base_url": HOST_OLLAMA_URL, "model": v.entry["model"], "entry": v.entry["id"], "where": "this computer"}


def _probe_server(address: str) -> dict:
    """Ask a Bede AI server on the network what it runs: version and models.
    Never through a proxy, and only to a private address."""
    return _probe_base(f"http://{address}:{OLLAMA_PORT}")


def _probe_base(base: str) -> dict:
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open(f"{base}/api/version", timeout=3) as r:
            version = json.loads(r.read(4096)).get("version", "")
        with op.open(f"{base}/api/tags", timeout=5) as r:
            tags = json.loads(r.read(1 << 20)).get("models", [])
    except (OSError, ValueError, AttributeError):
        return {"name": "", "version": "", "models": {}}
    models = {m.get("name"): m.get("digest") for m in tags if isinstance(m, dict)}
    return {"name": "ollama", "version": str(version),
            "models": private_inference.parse_models(",".join(f"{n}@{d}" for n, d in models.items() if n and d))}


def connect_server(address: str, net: dict | None = None, probe=None, query=None) -> "private_inference.Verdict":
    """Connect to a Bede AI server on the home or school network, if qualified."""
    address = (address or "").strip().lower()
    ip = address
    if not _is_private(address):
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", address):
            return private_inference.Verdict(False, "lan_server_not_qualified",
                                             "Enter the server's address on your network, such as 192.168.1.40 or bede-server.lan.")
        answers, _ = ask_router(address, 1, NETWORK if net is None else net, query)
        ip = next((a for a in answers if _is_private(a)), "")
        if not ip:
            return private_inference.Verdict(False, "lan_server_not_qualified",
                                             f"Your router's DNS does not find {address} on your network.")
    runtime = (probe or _probe_server)(ip)
    v = private_inference.evaluate_server(_profile(), runtime, QUALIFIED)
    if v.eligible:
        _SERVER.clear()
        _SERVER.update(base_url=f"http://{ip}:{OLLAMA_PORT}/v1", model=v.entry["model"], entry=v.entry["id"],
                       entry_obj=v.entry, where=f"the Bede server at {address}")
    return v


def render_connect(error: str = "", address: str = "") -> str:
    err = f'<div class="error">{html.escape(error)}</div>' if error else ""
    body = f"""
    <div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Connect to a Bede server</h1></div></div>
    <p>If your home or school has a Bede server, a computer running Bede's qualified AI, this computer can use it instead.
    Bede asks the server what AI software and model it runs and continues only if they match a qualified configuration.
    Nothing about a learner is sent to make this check.</p>
    {err}
    <form method="POST" action="/connect-server">
      <label for="server">The server's address on your network</label>
      <input type="text" id="server" name="server" value="{html.escape(address)}" placeholder="For example: 192.168.1.40 or bede-server.lan">
      <div class="paused-actions"><button type="submit">Connect</button></div>
    </form>
    <p><a href="/">Back</a></p>
    """
    return _PAGE_HEAD + body + _PAGE_TAIL


def render_supported() -> str:
    rows = []
    for e in QUALIFIED:
        where = "A Bede server on your network" if e["role"] == "lan_server" else "This computer"
        rows.append(f"<tr><td>{html.escape(e['profile'].title())}</td><td>{where}</td>"
                    f"<td>{html.escape(e['platform'])}, {html.escape(e['arch'])}, {e['min_memory_gb']:g} GB or more</td>"
                    f"<td>{html.escape(e['runtime'])} {html.escape(', '.join(map(str, e['runtime_versions'])))}</td>"
                    f"<td>{html.escape(e['model'])}</td></tr>")
    table = ('<table class="review"><tr><th>For</th><th>Where the AI runs</th><th>Computer</th><th>AI software</th><th>Model</th></tr>'
             + "".join(rows) + "</table>") if rows else (
        "<p><strong>None yet.</strong> Bede is testing its first configurations for home computers and for schools. "
        "Until one is qualified, setup pauses rather than sending lessons to an online AI service.</p>")
    body = f"""
    <div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Supported configurations</h1></div></div>
    <p>Bede runs its AI privately, on your own computer or a Bede server on your network.
    Each configuration below was tested with Bede: the computer, the AI software and the exact AI model together.</p>
    {table}
    <p><a href="/">Back</a></p>
    """
    return _PAGE_HEAD + body + _PAGE_TAIL


# ── A paused setup: what is kept, how it resumes, how it ends ──────────────
#
# Setup pauses when there is no qualified private AI configuration. It never
# waits forever and never leaves anything half done:
#   * A small record, PAUSE_STATE_NAME in the Bede folder, says when setup
#     first paused and why. It holds no password, key, PIN or answer (none is
#     collected before the pause). The next run reads it, checks again, and
#     deletes it once setup completes or the family removes Bede's setup.
#   * On the paused page the person chooses: Check again (after installing or
#     starting the AI software), Connect to a Bede server, Keep for later
#     (exit, record kept), or Remove Bede setup (record deleted; the launcher
#     removes the setup image it built). Removal touches only what Bede's setup
#     itself made: never Docker, an AI model the family installed, or this
#     folder, which the page says how to remove.
#   * Left untouched on the paused page for PAUSE_WAIT_SECONDS (24 hours),
#     setup closes by itself, keeping the record. Any request counts as
#     activity.
# Exit codes, which every launcher reads: 0 set up, 130 cancelled or
# declined, EXIT_PAUSED kept for later, EXIT_PAUSE_TIMEOUT closed after the
# wait, EXIT_REMOVED setup removed.
PAUSE_STATE_NAME = ".bede-setup-paused.json"
PAUSE_WAIT_SECONDS = 24 * 3600
EXIT_PAUSED, EXIT_PAUSE_TIMEOUT, EXIT_REMOVED = 4, 5, 6
_outcome: dict = {}
_pause_clock = {"paused": False, "last_activity": 0.0}


def _pause_state_path() -> Path:
    return Path(REPO_DIR) / PAUSE_STATE_NAME


def read_pause_state() -> dict | None:
    p = _pause_state_path()
    if p.is_symlink():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("paused_at"), str) else None


def record_pause(reason: str, detail: str, code: str = "", summary: str = "") -> dict:
    """Write or refresh the paused record; first paused time is kept."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    prior = read_pause_state() or {}
    state = {"schema": 1, "paused_at": prior.get("paused_at", now), "last_checked_at": now,
             "checks": int(prior.get("checks", 0)) + 1 if str(prior.get("checks", "0")).isdigit() else 1,
             "reason": reason if reason in private_inference.REASONS else "not_yet_tested",
             "detail": " ".join(str(detail).split())[:300],
             "code": code if code in private_inference.CODES else "",
             "summary": " ".join(str(summary).split())[:400]}
    p = _pause_state_path()
    if p.is_symlink():
        return state
    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(dir=REPO_DIR, prefix=".bede-pause-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, p)
    except OSError:
        # The record helps a later run; failing to write it never blocks the
        # page, and never leaves a half-written temporary file behind.
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return state


def clear_pause() -> None:
    try:
        p = _pause_state_path()
        if p.exists() or p.is_symlink():
            p.unlink()
    except OSError:
        pass


def _touch_activity(paused: bool | None = None) -> None:
    import time as _time
    _pause_clock["last_activity"] = _time.monotonic()
    if paused is not None:
        _pause_clock["paused"] = paused


def pause_wait_expired(now: float) -> bool:
    return _pause_clock["paused"] and now - _pause_clock["last_activity"] >= PAUSE_WAIT_SECONDS


PAUSE_CHECK_INTERVAL = 60.0


def _pause_watchdog(stop: threading.Event, interval: float | None = None) -> None:
    import time as _time
    while not stop.wait(PAUSE_CHECK_INTERVAL if interval is None else interval):
        if pause_wait_expired(_time.monotonic()):
            _outcome["code"] = EXIT_PAUSE_TIMEOUT
            print("Setup was paused for 24 hours with no answer, so it closed. Nothing was started.", flush=True)
            _shutdown_event.set()
            return


def recheck_local_ai(bases: tuple = ("http://host.docker.internal:11434", "http://127.0.0.1:11434")) -> None:
    """Check again: ask this computer's AI software once more (the family may
    have installed or started it). The computer itself does not change."""
    for base in bases:
        runtime = _probe_base(base)
        if runtime.get("name"):
            AI_RUNTIME.update(runtime)
            return
    AI_RUNTIME.update({"name": "", "version": "", "models": {}})


def _ended_page(title: str, paragraphs: list) -> str:
    body = (f'<div class="success"><div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>{html.escape(title)}</h1></div></div>'
            + "".join(f"<p>{p}</p>" for p in paragraphs) + "</div>")
    return _PAGE_HEAD + body + _PAGE_TAIL


def render_remove_confirm() -> str:
    body = """
    <div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Remove Bede setup?</h1></div></div>
    <p>This removes what Bede's setup made on this computer and stops setup:</p>
    <ul><li>the record that setup is paused;</li><li>the setup program Bede prepared (its Docker image).</li></ul>
    <p>Nothing else was installed or saved: setup stopped before any settings, learner records or AI model were made.
    These stay, because Bede did not set them up for this pause, or you may use them for other things:</p>
    <ul><li>Docker Desktop;</li><li>any AI software or model on this computer;</li>
    <li>this Bede folder. Delete it yourself if you no longer want it. If Bede's installer added the AI software,
    its own uninstaller removes it (see the Bede folder's docs/UNIX_INSTALLER.md or docs/WINDOWS_INSTALLER.md).</li></ul>
    <form method="POST" action="/remove"><button type="submit">Remove Bede setup</button></form>
    <p><a href="/">Back</a></p>
    """
    return _PAGE_HEAD + body + _PAGE_TAIL


def _engineer_box(summary: str) -> str:
    """The one line a Bede engineer needs (docs/SETUP_ERROR_CODES.md). It holds
    nothing personal, so a family can copy it into an email safely."""
    if not summary:
        return ""
    s = html.escape(summary)
    return f"""<details class="engineer"><summary>For a Bede engineer</summary>
    <p class="hint">If you ask Bede for help, copy this line into your message. It says what setup found on this computer
    and nothing about you or your family.</p>
    <pre id="engineer-line">{s}</pre>
    <button type="button" class="cancel-setup" onclick="navigator.clipboard &amp;&amp; navigator.clipboard.writeText(document.getElementById('engineer-line').textContent).then(function(){{this.textContent='Copied'}}.bind(this))">Copy this line</button>
    </details>"""

PAUSE_REASONS = {
    "not_yet_tested": "This combination of computer, AI model and AI software has not been tested and qualified by Bede yet.",
    "insufficient_memory_for_model": "This computer does not have enough available memory for the AI model qualified for it.",
    "unsupported_runtime": "The AI software on this computer is a version Bede has not been qualified with.",
    "cloud_provider_not_permitted": "Bede's family and school setup does not send lessons to an online AI provider.",
    "lan_server_not_qualified": "The Bede server on your network did not report a qualified configuration.",
}


def render_paused(reason: str, nothing_sent_verified: bool = False, detail: str = "", state: dict | None = None,
                  code: str = "", summary: str = "") -> str:
    """Setup stops here when no qualified private AI configuration is
    available (core/private_inference.py decides; the owner's copy is used
    word for word).
    "No learner content has been sent" appears only when the caller has
    verified it, which on a fresh setup it can (no AI provider set, no
    learner yet) and on an update it cannot."""
    why = html.escape(private_inference.CODES[code][1] if code in private_inference.CODES
                      else PAUSE_REASONS.get(reason, PAUSE_REASONS["not_yet_tested"]))
    since = ""
    if state and state.get("checks", 1) > 1:
        since = (f'<p class="hint">Setup has been paused since {html.escape(state["paused_at"][:10])} '
                 f'and has checked {int(state["checks"])} times.</p>')
    sent = ("<p>No learner content has been sent to an AI provider during this check.</p>"
            if nothing_sent_verified else "")
    body = f"""
    <div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Setup paused</h1></div></div>
    <p>Bede does not yet have a verified private AI configuration for this computer.</p>
    <p>To protect learner privacy, setup will not continue by switching to a cloud AI provider.</p>
    {sent}
    <p>You can connect to a qualified Bede server on your home or school network, or use a computer with a qualified local AI configuration.</p>
    <h2>Why setup stopped</h2>
    <p>This configuration has not yet been qualified. That does not necessarily mean your computer is incapable of running Bede. Eligibility depends on the hardware, AI model, and runtime, not memory alone.</p>
    <p><strong>{why}</strong>{f' <span class="error-code">Error code {html.escape(code)}</span>' if code else ''}</p>
    {f"<p>{html.escape(detail)}</p>" if detail else ""}
    {since}
    {_engineer_box(summary)}
    <div class="paused-actions">
      <a href="/connect-server">Connect to a Bede server</a>
      <a href="/supported">View supported configurations</a>
    </div>
    <h2>What would you like to do?</h2>
    <div class="paused-actions">
      <form action="/check-again" method="post"><button type="submit">Check again</button></form>
      <form action="/pause-exit" method="post"><button class="cancel-setup" type="submit">Exit setup</button></form>
      <a href="/remove">Remove Bede setup</a>
    </div>
    <p class="hint"><strong>Check again</strong> after installing or starting the AI software.
    <strong>Exit setup</strong> keeps your place: run Bede Setup again any time and it checks again where it stopped.
    <strong>Remove Bede setup</strong> removes what setup made. Left open with no answer, setup closes by itself after 24 hours and keeps your place.</p>
    """
    return _PAGE_HEAD + body + _PAGE_TAIL


def render_success(fields: dict | None = None) -> str:
    body = _narration_block("success", enable_mic=False)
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
        detail = ("<p><strong>Tablets:</strong> Bede is set up for this computer only, so tablets "
                  "cannot reach it yet. To use Bede on your children's tablets, run setup again, "
                  "open More options, and turn on access from other devices.</p>")
    tablet = ""
    if lan_enabled and host:
        trust = f"http://{html.escape(host)}/trust"
        tablet = f"""
      <h2>Add a tablet</h2>
      <ol class="steps">
        <li>On the tablet, connect to the same Wi-Fi as this computer.</li>
        <li>Open <strong>{trust}</strong>, or scan the QR code on that page with the tablet's camera.</li>
        <li>Tap the download it offers and allow it. On an iPad or iPhone, also open
          <strong>Settings &rarr; General &rarr; About &rarr; Certificate Trust Settings</strong>
          and turn on Bede.</li>
        <li>Open <strong>{access_url}</strong>, then use Share &rarr; Add to Home Screen so Bede has its own icon.</li>
      </ol>
      <p>Repeat these steps once for each tablet.</p>{_keep_address_note(fields)}"""
    body += f"""
    <div class="success">
      <div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Starting Bede</h1></div></div>
      <p>Your settings have been saved. The installer is starting Bede and checking the secure connection.</p>
      <p><strong>{access_message}</strong></p>
      <p><strong>{access_url}</strong> (opens after the native installer verifies certificate trust)</p>
      {detail}
      {tablet}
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


# ── Finding this computer on the network, and checking tablets can too ─────
#
# The launcher reads the host's network (detect-network.sh / .ps1) and passes
# it in, since this container cannot see it. The wizard then asks the
# ROUTER's own DNS, the one tablets use, two questions: what name it has for
# this computer's address, and whether a name points back at this address.
# Only a DNS server at a private address is ever asked (the router or a
# school's own server); a public resolver is never sent a home's names.

NETWORK = {
    "ip": os.environ.get("HOST_LAN_IP", "").strip(),
    "prefix": os.environ.get("HOST_LAN_PREFIX", "").strip(),
    "gateway": os.environ.get("HOST_GATEWAY", "").strip(),
    "dhcp": os.environ.get("HOST_DHCP", "unknown").strip() or "unknown",
    "dns": os.environ.get("HOST_DNS", "").strip(),
    "search": os.environ.get("HOST_SEARCH_DOMAIN", "").strip().strip(".").lower(),
    "short": os.environ.get("HOST_SHORTNAME", "").strip().lower(),
}

DNS_TIMEOUT_S = 1.5
_PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))


def _is_private(addr: str) -> bool:
    try:
        a = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(a in n for n in _PRIVATE_NETS if n.version == a.version)


def router_dns_servers(net: dict) -> list:
    """The DNS servers worth asking: private addresses only, in order."""
    out = []
    for s in (net.get("dns") or "").split(","):
        s = s.strip()
        if s and _is_private(s) and s not in out:
            out.append(s)
    return out


def _dns_query(name: str, qtype: int, server: str, port: int = 53,
               timeout: float = DNS_TIMEOUT_S) -> list:
    """One plain DNS question over UDP. Returns A (1), AAAA (28) or PTR (12)
    answers as strings; [] when there is no answer. Raises OSError when the
    server cannot be reached."""
    qid = secrets.randbits(16)
    qname = b"".join(bytes([len(p)]) + p.encode("ascii") for p in name.strip(".").split(".")) + b"\0"
    packet = qid.to_bytes(2, "big") + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + qname + qtype.to_bytes(2, "big") + b"\x00\x01"
    family = socket.AF_INET6 if ":" in server else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(packet, (server, port))
        while True:
            data, _ = sock.recvfrom(4096)
            if len(data) >= 12 and int.from_bytes(data[:2], "big") == qid:
                break

    def read_name(pos: int):
        labels, jumped, end = [], False, None
        for _ in range(128):
            n = data[pos]
            if n == 0:
                pos += 1
                break
            if n & 0xC0 == 0xC0:
                if not jumped:
                    end = pos + 2
                jumped = True
                pos = ((n & 0x3F) << 8) | data[pos + 1]
                continue
            labels.append(data[pos + 1:pos + 1 + n].decode("ascii", "replace"))
            pos += 1 + n
        return ".".join(labels), (end if jumped else pos)

    if data[3] & 0x0F:          # an error code, such as "no such name"
        return []
    qd, an = int.from_bytes(data[4:6], "big"), int.from_bytes(data[6:8], "big")
    pos = 12
    for _ in range(qd):
        _, pos = read_name(pos)
        pos += 4
    answers = []
    for _ in range(an):
        _, pos = read_name(pos)
        rtype = int.from_bytes(data[pos:pos + 2], "big")
        rdlen = int.from_bytes(data[pos + 8:pos + 10], "big")
        rdata = pos + 10
        if rtype == qtype == 1 and rdlen == 4:
            answers.append(str(ipaddress.IPv4Address(data[rdata:rdata + 4])))
        elif rtype == qtype == 28 and rdlen == 16:
            answers.append(str(ipaddress.IPv6Address(data[rdata:rdata + 16])))
        elif rtype == qtype == 12:
            answers.append(read_name(rdata)[0].lower())
        pos = rdata + rdlen
    return answers


def ask_router(name: str, qtype: int, net: dict, query=None):
    """Ask each private DNS server in turn. Returns (answers, reached):
    `reached` is False when no server could be asked at all."""
    query = query or _dns_query
    reached = False
    for server in router_dns_servers(net):
        try:
            answers = query(name, qtype, server)
        except (OSError, ValueError, IndexError):
            continue
        reached = True
        if answers:
            return answers, True
    return [], reached


def lan_name_candidates(net: dict, query=None) -> list:
    """Names the router may already have for this computer, best first: the
    one it gives for this address, then short name plus its domain."""
    query = query or _dns_query
    names = []
    ip = net.get("ip", "")
    if ip and router_dns_servers(net):
        try:
            rev = ipaddress.ip_address(ip).reverse_pointer
        except ValueError:
            rev = ""
        if rev:
            names += ask_router(rev, 12, net, query)[0]
    short, search = net.get("short", ""), net.get("search", "")
    if short and search:
        names.append(f"{short.split('.')[0]}.{search}")
    out = []
    for n in names:
        n = n.strip(".").lower()
        if n and n not in out:
            out.append(n)
    return out


def discover_lan_name(net: dict, query=None) -> str:
    """The first candidate the router resolves back to this address and that
    the wizard would accept, or "" if none."""
    query = query or _dns_query
    ip = net.get("ip", "")
    if not ip:
        return ""
    for name in lan_name_candidates(net, query):
        if validate_lan_fields({"lan_mode": "yes", "lan_ip": ip, "lan_host": name}):
            continue
        qtype = 28 if ":" in ip else 1
        if ip in ask_router(name, qtype, net, query)[0]:
            return name
    return ""


def check_lan_network(ip: str, name: str, net: dict, query=None, links: list | None = None) -> list:
    """What the wizard checked, as (status, sentence) pairs: ok, warn, fail
    or unknown. A fail stops setup; the others are shown."""
    query = query or _dns_query
    checks = []
    gw, prefix = net.get("gateway", ""), net.get("prefix", "")
    link = link_for_ip(ip, links or [])
    other_link = link is not None and not link["default"]
    if other_link:
        # The router was found through another connection, so its address
        # says nothing about this one.
        checks.append(("ok", f"{ip} is this computer's own address on {link['iface']}."))
    elif gw and prefix:
        try:
            same = ipaddress.ip_address(gw) in ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
        except ValueError:
            same = None
        if same:
            checks.append(("ok", f"{ip} is on the same network as your router ({gw})."))
        elif same is False:
            checks.append(("fail", f"{ip} is not on the same network as your router ({gw}). Use this computer's own address: {net.get('ip') or 'see Network settings'}."))
    elif gw:
        checks.append(("ok", f"Your router is at {gw}."))
    else:
        checks.append(("unknown", "Bede could not find your router from this computer."))

    if not router_dns_servers(net):
        checks.append(("unknown", "Bede could not ask your router's DNS, so it could not check that tablets will find "
                                  f"{name}. Open https://{name} on a tablet after setup to check."))
    else:
        answers, reached = ask_router(name, 28 if ":" in ip else 1, net, query)
        if not reached:
            checks.append(("unknown", "Your router's DNS did not answer, so Bede could not check the name. "
                                      f"Open https://{name} on a tablet after setup to check."))
        elif ip in answers:
            checks.append(("ok", f"Your router's DNS finds {name} at {ip}, so tablets will too."))
        elif answers:
            checks.append(("fail", f"Your router's DNS sends {name} to {', '.join(answers)}, not to this computer ({ip}). "
                                   "Pick the name Bede suggests, or change it in your router."))
        else:
            found = discover_lan_name(net, query)
            hint = (f" Your router knows this computer as {found}; use that." if found else
                    " In your router's settings, give this computer a name (often under connected devices or DHCP), then check again.")
            checks.append(("fail", f"Your router's DNS does not know {name}, so tablets could not find Bede.{hint}"))

    dhcp = "unknown" if other_link else net.get("dhcp", "unknown")
    where = f" (open http://{gw} to reach your router's settings)" if gw else ""
    if dhcp == "yes":
        checks.append(("warn", f"Your router hands this computer its address and could change it. In your router's settings{where}, "
                               f"reserve {ip} for this computer. Routers call this a DHCP reservation or a fixed address."))
    elif dhcp == "no":
        checks.append(("ok", f"{ip} is set on this computer, so it will not change."))
    return checks


def lan_network_problem(fields: dict, net: dict | None = None, query=None) -> str:
    """The submit-time check: "" unless something tablets depend on fails."""
    query = query or _dns_query
    if fields.get("lan_mode") != "yes":
        return ""
    net = NETWORK if net is None else net
    ip = (fields.get("lan_ip") or "").strip()
    name = (fields.get("lan_host") or "").strip().lower()
    fails = [msg for status, msg in check_lan_network(ip, name, net, query, LINKS) if status == "fail"]
    return " ".join(fails)


# ── Which connection tablets use: wired, Wi-Fi band and generation ─────────
#
# What Bede needs from the network, measured from its own code: while a child
# speaks, the tablet uploads 16 kHz 16-bit audio (useVoiceRecorder.ts), about
# 0.26 Mbit/s; while Bede speaks, it fetches 24 kHz 16-bit audio
# (voice-service/server.py), about 0.38 Mbit/s; text is far less. So ten
# tablets at once need only a few Mbit/s, which every Wi-Fi band and wired
# speed carries. Connection SPEED is therefore not what limits Bede (the AI
# model is), and no Bede setting changes with it. What does matter, and what
# this section acts on: which connection's address Bede listens on and gives
# tablets, a steady signal, and the Bede computer itself being wired.

TABLET_SPEAKING_MBPS = 16_000 * 16 / 1_000_000      # 0.256
BEDE_SPEAKING_MBPS = 24_000 * 16 / 1_000_000        # 0.384

KINDS = ("wired", "wifi", "other")
WIFI_NAMES = {"4": "Wi-Fi 4 (802.11n)", "5": "Wi-Fi 5 (802.11ac)", "6": "Wi-Fi 6 (802.11ax)",
              "6E": "Wi-Fi 6E (802.11ax, 6 GHz)", "7": "Wi-Fi 7 (802.11be)"}
SIGNAL_GOOD_DBM = -67     # the usual floor for steady voice and video calls
SIGNAL_WEAK_DBM = -75


def parse_links(raw: str) -> list:
    """HOST_LINKS from the launcher: iface|kind|ip|prefix|speed|band|gen|signal|default."""
    links = []
    for item in (raw or "").split(";"):
        parts = item.split("|")
        if len(parts) != 9:
            continue
        iface, kind, ip, prefix, speed, band, gen, signal, default = (p.strip() for p in parts)
        if not iface or not _is_private(ip):
            continue
        num = lambda v: int(v) if re.fullmatch(r"-?\d+", v or "") else None
        links.append({
            "iface": iface, "kind": kind if kind in KINDS else "other", "ip": ip,
            "prefix": prefix if re.fullmatch(r"\d{1,3}", prefix) else "",
            "speed_mbps": num(speed), "band": band if band in ("2.4", "5", "6") else "",
            "gen": gen if gen in WIFI_NAMES else "", "signal_dbm": num(signal), "default": default == "1",
        })
    return links


def _speed_words(mbps) -> str:
    if not mbps:
        return ""
    return f"{mbps / 1000:g} Gbit/s" if mbps >= 1000 else f"{mbps} Mbit/s"


def link_label(link: dict) -> str:
    if link["kind"] == "wired":
        sp = _speed_words(link["speed_mbps"])
        what = f"Wired Ethernet, {sp}" if sp else "Wired Ethernet"
    elif link["kind"] == "wifi":
        bits = ["Wi-Fi"]
        if link["band"]:
            bits.append(f"{link['band']} GHz")
        if link["gen"]:
            bits.append(WIFI_NAMES[link["gen"]].split(" (")[0])
        if link["signal_dbm"] is not None:
            s = link["signal_dbm"]
            bits.append("strong signal" if s >= SIGNAL_GOOD_DBM else "fair signal" if s >= SIGNAL_WEAK_DBM else "weak signal")
        what = ", ".join(bits)
    else:
        what = "Other connection"
    return f"{what}: {link['ip']} ({link['iface']})"


def recommended_link(links: list):
    """Wired first (fastest first), then Wi-Fi by band and signal; the
    connection the computer already uses breaks a tie."""
    if not links:
        return None
    band_rank = {"6": 3, "5": 2, "2.4": 1, "": 0}

    def score(l):
        kind = {"wired": 2, "wifi": 1}.get(l["kind"], 0)
        return (kind, l["speed_mbps"] or 0 if l["kind"] == "wired" else band_rank[l["band"]],
                l["signal_dbm"] if l["signal_dbm"] is not None else -100, l["default"])
    return max(links, key=score)


def link_for_ip(ip: str, links: list):
    return next((l for l in links if l["ip"] == ip), None)


def link_advice(link, links: list, tablets: int = 10) -> list:
    """(status, sentence) pairs for the review page."""
    if link is None:
        return [("unknown", "Bede could not tell which connection this address belongs to. "
                            "If tablets cannot reach Bede, choose one of the connections Bede found.")]
    need = tablets * (TABLET_SPEAKING_MBPS + BEDE_SPEAKING_MBPS)
    out = [("ok", f"Tablets will reach Bede over {link_label(link)}.")]
    if link["kind"] == "wired":
        out.append(("ok", "A wired connection is the steadiest choice for the computer running Bede."))
    elif link["kind"] == "wifi":
        wired = [l for l in links if l["kind"] == "wired"]
        if wired:
            out.append(("warn", f"This computer also has a wired connection ({wired[0]['ip']}). "
                                "Choose it instead: tablets then share the Wi-Fi only with each other."))
        else:
            out.append(("warn", "This computer is on Wi-Fi. It works, but a network cable to the router "
                                "makes lessons steadier, because the tablets and Bede then do not share the same Wi-Fi."))
        if link["band"] == "2.4":
            out.append(("warn", "This is the 2.4 GHz band, which neighbours, microwaves and Bluetooth crowd. "
                                "If your router offers 5 GHz (often a second network name ending in 5G), use it for this computer."))
        s = link["signal_dbm"]
        if s is not None and s < SIGNAL_WEAK_DBM:
            out.append(("warn", f"The Wi-Fi signal here is weak ({s} dBm). Move this computer closer to the router, "
                                "or use a cable, or a child may wait for Bede's replies."))
        elif s is not None and s < SIGNAL_GOOD_DBM:
            out.append(("warn", f"The Wi-Fi signal here is fair ({s} dBm). Closer to the router, or a cable, would be steadier."))
        if link["gen"] == "4":
            out.append(("ok", "Wi-Fi 4 is older but still carries Bede's lessons."))
    out.append(("ok", f"Bede needs little network: about {need:.0f} Mbit/s even with {tablets} tablets talking at once, "
                      "so any of these connections is fast enough. Speed is set by the AI model, not the network."))
    return out


LINKS = parse_links(os.environ.get("HOST_LINKS", ""))


_DISCOVERED = None


def _discovered_network(net: dict | None = None, query=None) -> dict:
    """What the launcher found, plus a name the router resolves back here.
    Asked once per wizard run; the router is not asked again on every page."""
    global _DISCOVERED
    if net is None and _DISCOVERED is not None:
        return _DISCOVERED
    n = NETWORK if net is None else net
    best = recommended_link(n.get("links", LINKS) if net is not None else LINKS)
    ip = best["ip"] if best else (n.get("ip", "") if _is_private(n.get("ip", "")) else "")
    name = ""
    if ip:
        try:
            name = discover_lan_name({**n, "ip": ip}, query or _dns_query)
        except Exception:  # discovery helps; it must never stop the page
            name = ""
    # Whether the router hands out the address was read for the connection
    # that reaches the router; it says nothing about another connection.
    dhcp = n.get("dhcp", "unknown") if (not best or best["default"]) else "unknown"
    result = {"ip": ip, "name": name, "gateway": n.get("gateway", ""), "dhcp": dhcp,
              "dns": ", ".join(router_dns_servers(n))}
    if net is None:
        _DISCOVERED = result
    return result


def _link_chooser_html(links: list, chosen_ip: str) -> str:
    """One choice per connection Bede found, the best one marked; picking one
    fills in the address below, which stays editable for anyone who wants to
    type their own."""
    if not links:
        return ""
    best = recommended_link(links)
    rows = ['<label>Which connection should tablets use?</label>']
    for l in links:
        checked = " checked" if l["ip"] == chosen_ip else ""
        tag = " (recommended)" if l is best else ""
        rows.append(f'<label class="choice"><input type="radio" name="lan_link" value="{html.escape(l["ip"])}"{checked} '
                    f'onchange="useLink(this.value)"><span class="choice-title">{html.escape(link_label(l))}{tag}</span></label>')
    rows.append('<label class="choice"><input type="radio" name="lan_link" value=""'
                f'{"" if any(l["ip"] == chosen_ip for l in links) else " checked"} onchange="useLink(\'\')">'
                '<span class="choice-title">Type an address myself</span></label>')
    return "".join(rows)


def _network_summary_html(found: dict) -> str:
    if not (found["ip"] or found["gateway"]):
        return ""
    rows = []
    if found["ip"]:
        rows.append(f"<li>This computer: <strong>{html.escape(found['ip'])}</strong></li>")
    if found["gateway"]:
        rows.append(f"<li>Your router: <strong>{html.escape(found['gateway'])}</strong></li>")
    if found["dns"]:
        rows.append(f"<li>Your router's DNS: <strong>{html.escape(found['dns'])}</strong></li>")
    if found["name"]:
        rows.append(f"<li>Name tablets can use: <strong>{html.escape(found['name'])}</strong> (checked)</li>")
    if found["dhcp"] == "yes":
        rows.append("<li>The router hands out this address; Bede will tell you how to keep it.</li>")
    return '<div class="hint"><strong>Found on your network</strong><ul>' + "".join(rows) + "</ul></div>"


def _keep_address_note(fields: dict | None, net: dict | None = None) -> str:
    """On the success page: keep tablets working after the router restarts."""
    net = NETWORK if net is None else net
    ip = (fields or {}).get("lan_ip", "").strip()
    if not ip or net.get("dhcp") != "yes":
        return ""
    gw = net.get("gateway", "")
    where = f" Open <strong>http://{html.escape(gw)}</strong> to reach your router's settings." if gw else ""
    return ("<p><strong>Keep this address:</strong> your router gave this computer the address "
            f"<strong>{html.escape(ip)}</strong> and could change it after a restart, which would stop tablets "
            f"finding Bede. In your router's settings, reserve this address for this computer (often called a "
            f"DHCP reservation or fixed address).{where}</p>")


# ── Check your answers ─────────────────────────────────────────────────────
# Continue never writes anything. It shows every answer and what Bede checked
# on the network; only Confirm writes .env. The answers wait here, in this
# process's memory, never in the page: the review page shows no password and
# the browser sends back only a random token.
_pending: dict = {}
_pending_lock = threading.Lock()

_PROVIDER_NAMES = {"local_auto": "AI on this computer (set up by the installer)", "local": "AI on this computer or in your home",
                   "anthropic": "Claude (Anthropic)", "openai": "OpenAI", "mistral": "Mistral"}


def hold_for_review(fields: dict) -> str:
    token = secrets.token_urlsafe(24)
    with _pending_lock:
        _pending.clear()
        _pending.update(token=token, fields=dict(fields))
    return token


def take_pending(token: str, consume: bool = False) -> dict | None:
    with _pending_lock:
        held = _pending.get("token", "")
        if not token or not held or not secrets.compare_digest(token, held):
            return None
        fields = dict(_pending["fields"])
        if consume:
            _pending.clear()
        return fields


def _review_rows(fields: dict) -> list:
    yes = lambda k, d="no": "On" if fields.get(k, d) == "yes" else "Off"
    pw = fields.get("parent_password", "")
    rows = [
        ("Parent password" if DEPLOYMENT_CONTEXT != "campus" else "Administrator password",
         f"Set ({len(pw)} characters). Not shown here."),
    ]
    if DEPLOYMENT_CONTEXT != "campus":
        rows.append(("Student PIN", f"{fields.get('child_pin', '')} (write this down)"))
    lic = fields.get("license_key", "").strip()
    rows.append(("Activation code", f"Entered, ending {lic[-6:]}" if len(lic) > 6 else ("Entered" if lic else "None")))
    ai = private_ai()
    rows.append(("AI", f"{ai['model']} on {ai['where']} (qualified configuration {ai['entry']})" if ai else "None qualified"))
    rows.append(("Keep everything on this computer", yes("private")))
    rows.append(("Database", "On this computer" if fields.get("db_choice", "local") == "local" else "A database you manage"))
    rows.append(("Practice Coach", yes("practice_coach", "yes")))
    rows.append(("Curriculum Intelligence", yes("curriculum")))
    if fields.get("lan_mode") == "yes":
        rows.append(("Tablets on this network", "On"))
        rows.append(("This computer's address", fields.get("lan_ip", "")))
        link = link_for_ip(fields.get("lan_ip", "").strip(), LINKS)
        if link:
            rows.append(("Connection", link_label(link)))
        rows.append(("Name tablets use", fields.get("lan_host", "")))
    else:
        rows.append(("Tablets on this network", "Off: Bede works only on this computer"))
    return rows


_CHECK_MARK = {"ok": "✓", "warn": "!", "unknown": "?", "fail": "✗"}


def render_review(fields: dict, token: str, net: dict | None = None, query=None) -> str:
    body = ['<div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Check your answers</h1>'
            '<p>Nothing has been saved yet.</p></div></div>']
    body.append('<table class="review">')
    for label, value in _review_rows(fields):
        body.append(f"<tr><th scope=\"row\">{html.escape(label)}</th><td>{html.escape(str(value))}</td></tr>")
    body.append("</table>")
    if fields.get("lan_mode") == "yes":
        checks = check_lan_network(fields.get("lan_ip", "").strip(), fields.get("lan_host", "").strip().lower(),
                                   NETWORK if net is None else net, query or _dns_query, LINKS)
        if LINKS:
            checks += link_advice(link_for_ip(fields.get("lan_ip", "").strip(), LINKS), LINKS)
        body.append("<h2>Network check</h2><ul class=\"checks\">")
        for status, msg in checks:
            body.append(f'<li class="check-{status}"><span aria-hidden="true">{_CHECK_MARK[status]}</span> {html.escape(msg)}</li>')
        body.append("</ul>")
    t = html.escape(token)
    body.append('<div class="paused-actions">'
                f'<form method="POST" action="/confirm"><input type="hidden" name="review_token" value="{t}">'
                '<button type="submit">Confirm and set up Bede</button></form>'
                f'<form method="POST" action="/edit"><input type="hidden" name="review_token" value="{t}">'
                '<button class="cancel-setup" type="submit">Change my answers</button></form></div>')
    return _PAGE_HEAD + "".join(body) + _PAGE_TAIL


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
        + '<pre id="consent-notice" style="background:#faf6ec;'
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
    "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "MISTRAL_API_KEY", "BEDE_ADAPTER_ORDER", "BEDE_FORCE_ADAPTER",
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
    "BEDE_OFFLINE_INSTALLATION", "UVICORN_LOOP",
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

    # The qualified private AI only: no online provider, no fallback to one.
    ai = private_ai()
    if ai is None:
        raise ValueError("no qualified private AI configuration")
    provider = "local"
    provider_lines = (
        f"# Qualified configuration: {ai['entry']} ({ai['where']})\n"
        "BEDE_ADAPTER_ORDER=local\n"
        "BEDE_FORCE_ADAPTER=local\n"
        f"LOCAL_LLM_BASE_URL={ai['base_url']}\n"
        f"LOCAL_LLM_MODEL={ai['model']}\n"
    )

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
    # An online AI key from an earlier setup is not carried forward: lessons
    # never go to an online provider now. The earlier file is kept as
    # .env.backup, so nothing is lost.

    # Settings the wizard neither asks about nor writes (an added mail key, a
    # custom port, a sandbox PIN) survive a re-run. Anything this run decides
    # is never carried over, so a changed answer is not undone.
    kept = "".join(
        f"{k}={v}\n" for k, v in prior.items()
        if k not in _DECIDED_BY_THE_WIZARD and "\n" not in v
    )
    kept_block = f"\n# Kept from your previous .env\n{kept}" if kept else ""

    return (
        "# Generated by Bede's setup wizard\n"
        "# DO NOT commit this file — it contains secrets.\n\n"
        f"{provider_lines}"
        f"{voice_lines}"
        f"SECRET_KEY={secret_key}\n"
        f"MASTER_SECRET={master_secret}\n"
        f"PARENT_PASSWORD={fields['parent_password']}\n"
        f"CHILD_PIN={fields['child_pin']}\n"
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
    parts = license_key.strip().split(".")
    if len(parts) != 2 or not all(parts):
        return "Activation code format is invalid. Request a new Bede pilot activation code."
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
                return f"This Bede pilot activation code expired on {expiry.isoformat()}. Request a renewed pilot code."
        if context == "campus":
            if payload.get("tier") != "campus_location":
                return "This activation code is not for a campus installation. Request a campus pilot code."
            if payload.get("location_id") != campus_id:
                return "This activation code belongs to a different campus. Check your approved campus ID."
    except (ValueError, TypeError, KeyError, OverflowError, UnicodeDecodeError):
        return "Activation code could not be read. Request a valid Bede pilot activation code."
    return ""


def validate(fields: dict) -> str:
    """Returns an error message, or empty string if everything's valid."""
    if fields.get("practice_coach", "yes") not in ("yes", "no"):
        return "Please choose whether Practice Coach is on or off."
    if fields.get("curriculum", "no") not in ("yes", "no"):
        return "Please choose whether Curriculum Intelligence is on or off."
    if fields.get("private", "no") not in ("yes", "no"):
        return "Please choose whether to keep everything on this computer."
    lan_error = validate_lan_fields(fields) or lan_network_problem(fields)
    if lan_error:
        return lan_error
    if fields.get("provider", "private") in ("anthropic", "openai", "mistral") or any(
            fields.get(k, "").strip() for k in ("anthropic_key", "openai_key", "mistral_key")):
        return PAUSE_REASONS["cloud_provider_not_permitted"]
    if private_ai() is None:
        return "Setup paused: there is no qualified private AI configuration for this computer."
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
    if not fields.get("license_key", "").strip():
        return "Please enter your license key."
    error = license_preflight_error(fields["license_key"], DEPLOYMENT_CONTEXT, APPROVED_CAMPUS_ID)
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


# Each page's section of the guide. A page is wrapped here, once, so a render
# function cannot forget its link; test_user_guide.py checks every section
# exists in the guide and that each page shows its link.
PAGE_HELP = {
    "render_consent": "setup",
    "render_declined": "setup",
    "render_form": "setup",
    "render_review": "review",
    "render_connect": "tablets",
    "render_success": "tablets",
    "render_paused": "paused",
    "render_supported": "paused",
    "render_remove_confirm": "paused",
    "_ended_page": "paused",
}


def _helped(fn, section):
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return _with_help(fn(*args, **kwargs), section)
    return wrapper


for _name, _section in PAGE_HELP.items():
    globals()[_name] = _helped(globals()[_name], _section)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # keep the parent's terminal quiet — errors still show via 500s

    def _send_html(self, body: str, status: int = 200):
        encoded = body.encode("utf-8")
        self.send_response(status)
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

    def _paused(self) -> str:
        v = eligibility()
        # Verifiable only on a fresh setup: no .env means no AI provider was
        # ever configured and no learner record exists yet.
        when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        summary = private_inference.diagnostic_summary(v.code, _profile(), HOST, AI_RUNTIME, QUALIFIED, when)
        state = record_pause(v.reason or "not_yet_tested", v.detail, v.code, summary)
        _touch_activity(paused=True)
        return render_paused(v.reason or "not_yet_tested", nothing_sent_verified=not os.path.exists(ENV_PATH),
                             detail=v.detail, state=state, code=v.code, summary=summary)

    def do_GET(self):
        if self.path == "/bede-icon.png":
            # Every ancestor, not parents[2]: inside the image this file is
            # /app/wizard.py, which has only two, and indexing a third raised.
            here = Path(__file__).resolve()
            image = next((p for p in [Path("/app/BedeIcon.png")]
                          + [d / "site" / "assets" / "bede-portrait.png" for d in here.parents]
                          if p.is_file()), Path("/app/BedeIcon.png"))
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
        guide = guide_help.response_for(self.path.split("?", 1)[0],
                                        guide_help.guide_dirs(Path(__file__).resolve().parent))
        if guide:
            content, ctype, status = guide
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Content-Security-Policy", guide_help.GUIDE_CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)
            return
        if self.path.startswith("/audio/"):
            self._serve_audio(self.path[len("/audio/"):])
            return
        _touch_activity()
        if self.path not in ("/", "/connect-server", "/supported", "/remove"):
            self.send_response(404)
            self.end_headers()
            return
        if not _consent:
            self._send_html(render_consent())
            return
        if self.path == "/supported":
            self._send_html(render_supported())
            return
        if self.path == "/remove":
            self._send_html(render_remove_confirm())
            return
        if self.path == "/connect-server":
            self._send_html(render_connect())
            return
        if private_ai() is None:
            self._send_html(self._paused())
            return
        _touch_activity(paused=False)
        banner = (
            "A configuration already exists. Submitting this form will "
            "overwrite it (the old one is saved as .env.backup first)."
            if os.path.exists(ENV_PATH) else ""
        )
        self._send_html(render_form(banner=banner, values=existing_choices()))

    def do_POST(self):
        if self.path == "/cancel":
            # Record cancellation before sending a reply; the requesting
            # thread may observe HTTP 200 before this handler resumes.
            # Delay only the server shutdown, not the state transition.
            _cancel_event.set()
            self._send_html(
                _PAGE_HEAD
                + '<div class="success"><div class="bede-brand"><img src="/bede-icon.png" alt="Bede"><div><h1>Setup stopped</h1></div></div>'
                + "<p>No new configuration was saved and nothing was started. "
                  "You can close this tab.</p></div>"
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
        _touch_activity()
        if self.path == "/pause-exit" and _consent:
            _outcome["code"] = EXIT_PAUSED
            self._send_html(_ended_page("Setup is paused", [
                "Nothing was saved and nothing was started. Your place is kept.",
                "Run Bede Setup again any time: it checks again where it stopped. You can close this tab."]))
            threading.Timer(0.5, _shutdown_event.set).start()
            return
        if self.path == "/remove" and _consent:
            clear_pause()
            _outcome["code"] = EXIT_REMOVED
            self._send_html(_ended_page("Bede setup removed", [
                "The paused record is deleted, and the setup program is being removed now. Nothing else was changed.",
                "Docker, any AI software, and this Bede folder are still here. Delete the folder yourself if you no longer want it. You can close this tab."]))
            threading.Timer(0.5, _shutdown_event.set).start()
            return
        if self.path == "/check-again" and _consent:
            recheck_local_ai()
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()
            return
        if self.path not in ("/submit", "/edit", "/confirm", "/connect-server"):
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
        token = fields.pop("review_token", "")

        if self.path == "/connect-server":
            v = connect_server(fields.get("server", ""))
            if v.eligible:
                self.send_response(303)
                self.send_header("Location", "/")
                self.end_headers()
            else:
                self._send_html(render_connect(error=f"{private_inference.CODES[v.code][1] if v.code else PAUSE_REASONS[v.reason]} "
                                                     f"{v.detail} (Error code {v.code})".strip(),
                                               address=fields.get("server", "")), status=409)
            return
        if private_ai() is None:
            # Checked on every step, Confirm included: nothing is written
            # without a qualified private AI configuration.
            self._send_html(self._paused(), status=409)
            return

        if self.path == "/edit":
            held = take_pending(token)
            if held is None:
                self._send_html(render_form(error="Those answers have expired. Please fill in the form again."), status=409)
                return
            self._send_html(render_form(
                note="Change anything you need, then press Check my answers again.",
                values={**held, "review_token": token}))
            return

        if self.path == "/confirm":
            held = take_pending(token, consume=True)
            if held is None:
                self._send_html(render_form(error="Those answers have expired. Please fill in the form again."), status=409)
                return
            fields = held
        else:
            # Coming back from Change my answers: a blank password keeps the
            # one already typed, so the parent never has to type it twice.
            held = take_pending(token) if token else None
            if held and not fields.get("parent_password"):
                fields["parent_password"] = held.get("parent_password", "")
            fields.setdefault("db_choice", "local")
            fields.setdefault("provider", "private")

        # Checked again on Confirm: the network may have changed meanwhile.
        error = validate(fields)
        if error:
            values = dict(fields)
            values.pop("parent_password", None)
            self._send_html(render_form(error=error, values=values), status=400)
            return

        if self.path == "/submit":
            self._send_html(render_review(fields, hold_for_review(fields)))
            return

        try:
            _save_configuration(fields)
            clear_pause()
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
    _cancel_event.clear()
    _consent.clear()
    _outcome.clear()
    _touch_activity(paused=False)
    watchdog_stop = threading.Event()
    threading.Thread(target=_pause_watchdog, args=(watchdog_stop,), daemon=True).start()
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
        watchdog_stop.set()
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)
    if _outcome.get("code"):
        return _outcome["code"]
    if _cancel_event.is_set():
        print("Bede setup canceled in the browser. No new configuration was saved.", flush=True)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
