# SPDX-License-Identifier: GPL-3.0-or-later
"""
Bede's local voice: a small HTTP server that speaks a line with Kokoro-82M.

Owner ruling 2026-11-30 (docs/DECISIONS.md entry 46): Bede's provisional
local voice is Kokoro-82M (Apache-2.0) through kokoro-onnx (MIT), voice
`bm_fable` at speed 0.7, for English (lang `en-gb`) and for Spanish (lang
`es`, the same voice). kokoro-onnx turns text into phonemes with espeak-ng
through phonemizer (both GPL-3.0-or-later), so this program is distributed
under the GPL as its own program in its own container (`voice-service/`).
Bede's API talks to it only over HTTP and links none of its code. See
voice-service/README.md.

- POST /synthesize {"text": ..., "locale": "en"|"es"} -> audio/wav (16-bit
  PCM, mono, 24 kHz).
- GET /health -> {"voices": [locales that have a voice]}.
- Nothing else. No text is logged or kept once the response is sent: the
  request body, the text and the audio are local to one request and released
  when it returns. (Python cannot scrub freed memory; nothing here holds a
  reference to it.) kokoro-onnx and phonemizer log the phonemes of the line at
  DEBUG and parts of it in some errors, so their loggers keep only errors,
  and a failure is reported by its type alone.
- Greek is never spoken: Greek-script text is left out of what is spoken (it
  stays on screen), so the voice never reads out letter names or character
  codes. A line that is only Greek is answered 422 `nothing_to_speak`, which
  the API treats as a silent line. Latin is spoken like any other text.
- The voice is read from the image (fetch_voice.py, from bede-voice.json,
  kept only if every hash matched) or from BEDE_VOICE_DIR, and never
  downloaded at run time.
- With no voice at all it still runs and reports none, so Bede is
  text-first rather than a container that restarts forever.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, Optional

log = logging.getLogger("bede.voice")

MAX_TEXT_CHARS = 2000          # the API's own SpeakRequest limit
MAX_BODY_BYTES = 16 * 1024     # comfortably above 2000 characters of JSON
LOCALES = ("en", "es")
SAMPLE_RATE = 24000            # Kokoro's output rate

# A synthesizer takes text and returns WAV bytes. The real ones wrap one
# shared Kokoro model; tests pass fakes, so this module never needs Kokoro to
# be tested.
Synthesizer = Callable[[str], bytes]

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN_DIR = os.path.join(HERE, "voices")
MANIFEST = os.path.join(HERE, "bede-voice.json")

# Greek and Coptic, Greek Extended, and any combining marks riding on them.
_GREEK_RUN = re.compile(r"[Ͱ-Ͽἀ-῿][Ͱ-Ͽἀ-῿̀-ͯ]*")
_EMPTY_BRACKETS = re.compile(r"[(\[]\s*[,;:]?\s*[)\]]")
_BRACKET_LEAD = re.compile(r"([(\[])\s*[,;:]\s*")
_SPACE_BEFORE_MARK = re.compile(r"\s+([,.;:!?)\]])")
_ANYTHING_TO_SAY = re.compile(r"[^\W_]", re.UNICODE)


def speakable(text: str) -> str:
    """The part of a line the voice speaks: everything but Greek-script text,
    which stays on screen and is never read aloud. Tidies the punctuation the
    removal leaves behind ("love (ἀγάπη)" -> "love")."""
    out = _GREEK_RUN.sub("", text)
    out = _EMPTY_BRACKETS.sub("", out)
    out = _BRACKET_LEAD.sub(r"\1", out)
    out = _SPACE_BEFORE_MARK.sub(r"\1", out)
    out = " ".join(out.split())
    return out if _ANYTHING_TO_SAY.search(out) else ""


_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")
PIECE_CHARS = 240           # the longest piece of a line synthesized at once
PAUSE_SECONDS = 0.25        # Kokoro's own pause between sentences


def pieces(text: str, limit: int = PIECE_CHARS) -> list:
    """A line split into sentence-sized pieces of at most `limit` characters
    (at sentence ends, then commas, then spaces). Kokoro's memory grows with
    the length of what it is given at once: a whole 2000-character line peaked
    near 1.9 GB where a sentence at a time stays near the short-line figure
    (README.md, "Memory"), so a long line is spoken a piece at a time."""
    out = []
    for sentence in _SENTENCE_END.split(text.strip()):
        while len(sentence) > limit:
            cut = max(sentence.rfind(", ", 0, limit), sentence.rfind(" ", 0, limit))
            cut = cut + 1 if cut > 0 else limit
            out.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence.strip():
            out.append(sentence.strip())
    return out


def quiet_engine() -> None:
    """kokoro-onnx logs the phonemes of every line at DEBUG (and its logger
    follows a LOG_LEVEL environment variable), and phonemizer can log pieces
    of the text. Only their errors are kept, which this server never lets
    carry the text."""
    for name in ("kokoro_onnx", "phonemizer"):
        logging.getLogger(name).setLevel(logging.ERROR)


def to_wav(samples, rate: int = SAMPLE_RATE) -> bytes:
    """Float samples in [-1, 1] -> 16-bit PCM mono WAV bytes."""
    import numpy as np

    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")
    with io.BytesIO() as out:
        with wave.open(out, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(pcm.tobytes())
        return out.getvalue()


def read_manifest(path: str = MANIFEST) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def voice_files(manifest: dict, directory: str) -> Optional[Dict[str, str]]:
    """{name: path} for every file the manifest names, when all are present in
    `directory`; None otherwise (the voice was not kept, or not mounted)."""
    files = manifest.get("files") or {}
    if not files:
        return None
    paths = {name: os.path.join(directory, os.path.basename(spec.get("path", ""))) for name, spec in files.items()}
    return paths if all(os.path.isfile(p) for p in paths.values()) else None


def kokoro_voices(files: Dict[str, str], manifest: dict) -> Dict[str, Synthesizer]:
    """One Kokoro model, loaded once, speaking every language in the
    manifest with the same voice and speed."""
    # onnxruntime carries a telemetry client (its binary names a Microsoft
    # collector). The voice's network has no route out anyway; this turns it
    # off as well, before the first session is made.
    os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
    import onnxruntime  # imported here so tests need no Kokoro
    from kokoro_onnx import Kokoro

    onnxruntime.disable_telemetry_events()
    quiet_engine()
    # BEDE_VOICE_THREADS caps how many CPU threads one line may use, for a
    # machine where the voice shares the CPU with the API in one container
    # (the public demo). Unset or 0: onnxruntime's default, every core.
    threads = int(os.environ.get("BEDE_VOICE_THREADS", "0") or 0)
    if threads > 0:
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        session = onnxruntime.InferenceSession(files["model"], sess_options=options,
                                               providers=["CPUExecutionProvider"])
        model = Kokoro.from_session(session, files["voices"])
    else:
        model = Kokoro(files["model"], files["voices"])
    quiet_engine()  # kokoro_onnx sets its logger level when imported
    voice, speed = manifest["voice"], float(manifest["speed"])
    if voice not in model.voices:
        raise ValueError(f"voice {voice!r} is not in the voices file")
    lock = threading.Lock()  # one line at a time: memory, and espeak-ng is process-global

    def make(lang: str) -> Synthesizer:
        def speak(text: str) -> bytes:
            import numpy as np

            parts, rate = [], SAMPLE_RATE
            with lock:
                for piece in pieces(text):
                    samples, rate = model.create(piece, voice=voice, speed=speed, lang=lang)
                    if parts:
                        parts.append(np.zeros(int(PAUSE_SECONDS * rate), dtype=np.float32))
                    parts.append(np.asarray(samples, dtype=np.float32))
            return to_wav(np.concatenate(parts), rate)
        return speak

    return {locale: make(lang) for locale, lang in manifest["languages"].items() if locale in LOCALES}


def load_voices(env: Dict[str, str],
                factory: Callable[[Dict[str, str], dict], Dict[str, Synthesizer]] = kokoro_voices,
                manifest_path: str = MANIFEST) -> Dict[str, Synthesizer]:
    manifest = read_manifest(manifest_path)
    directory = env.get("BEDE_VOICE_DIR", "").strip() or BUILTIN_DIR
    files = voice_files(manifest, directory)
    if files is None:
        return {}
    try:
        return factory(files, manifest)
    except Exception as exc:  # noqa: BLE001 - a broken voice means text-first, not a restart loop
        log.error("the voice could not be loaded: %s", type(exc).__name__)
        return {}


def make_handler(voices: Dict[str, Synthesizer]) -> type:
    class Handler(BaseHTTPRequestHandler):
        server_version = "bede-voice"
        sys_version = ""

        def log_message(self, fmt: str, *args) -> None:  # never the body
            log.info("%s %s", self.command, self.path.split("?", 1)[0])

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _error(self, status: int, reason: str) -> None:
            self._send(status, json.dumps({"error": reason}).encode(), "application/json")

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send(200, json.dumps({"voices": sorted(voices)}).encode(), "application/json")
            else:
                self._error(404, "not_found")

        def do_POST(self) -> None:
            if self.path != "/synthesize":
                self._error(404, "not_found")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_BODY_BYTES:
                self._error(413 if length > MAX_BODY_BYTES else 400, "bad_length")
                return
            try:
                data = json.loads(self.rfile.read(length))
                text = data.get("text") if isinstance(data, dict) else None
                locale = data.get("locale", "en") if isinstance(data, dict) else None
            except (ValueError, UnicodeDecodeError):
                self._error(400, "bad_json")
                return
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
                self._error(400, "bad_text")
                return
            if not isinstance(locale, str):
                self._error(400, "bad_locale")
                return
            speak = voices.get(locale.split("-", 1)[0].lower())
            if speak is None:
                # No voice for this language: silence, never another language's voice.
                self._error(404, "no_voice_for_locale")
                return
            line = speakable(text)
            if not line:
                # Only Greek (or only punctuation): nothing is read aloud.
                self._error(422, "nothing_to_speak")
                return
            try:
                audio = speak(line)
            except Exception as exc:  # noqa: BLE001 - report the type, never the text
                log.error("synthesis failed: %s", type(exc).__name__)
                self._error(500, "synthesis_failed")
                return
            self._send(200, audio, "audio/wav")

    return Handler


def serve(host: str, port: int, voices: Dict[str, Synthesizer]) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(voices))


def main(env: Optional[Dict[str, str]] = None) -> None:
    env = dict(os.environ if env is None else env)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    quiet_engine()
    voices = load_voices(env)
    if not voices:
        # Not an error to exit on: the API reads an empty /health as "no
        # voice" and lessons are text-first.
        log.warning("No voice installed; Bede will be text-first. See bede-voice.json.")
    host = env.get("BEDE_VOICE_HOST", "0.0.0.0")
    port = int(env.get("BEDE_VOICE_PORT", "5000"))
    log.info("Bede's voice listening on %s:%d with voices %s", host, port, ", ".join(sorted(voices)) or "none")
    serve(host, port, voices).serve_forever()


if __name__ == "__main__":
    main()
