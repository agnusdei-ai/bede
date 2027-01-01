# The public demo's image (render.yaml, service bede-demo-api): Bede's API
# plus Bede's local voice, run as two processes in the one Render service
# (owner direction 2026-11-30, docs/DECISIONS.md entry 46; docs/DEMO_HOSTING.md).
#
# Built with the REPOSITORY ROOT as context (render.yaml: dockerContext .),
# so it can take both homeschool-api/ and voice-service/; Dockerfile.dockerignore
# beside this file keeps the context to those two directories and this one.
#
# The two programs stay separate, as they are in docker-compose.yml: the
# voice (GPL-3.0-or-later, because it phonemizes with espeak-ng/phonemizer)
# is installed into its own virtual environment, /opt/voice-venv, from its
# own hash-locked lockfile, and the API's Python environment never gains
# any of it. The product API image (homeschool-api/Dockerfile) is unchanged
# and carries no voice at all. tests/test_demo_voice_image.py.

# ── Stage 1: Bede's voice, built exactly as voice-service/Dockerfile builds it
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS voice
RUN python -m venv /opt/voice-venv
COPY voice-service/requirements.lock.txt /opt/voice/requirements.lock.txt
RUN /opt/voice-venv/bin/pip install --no-cache-dir --require-hashes -r /opt/voice/requirements.lock.txt
# The demo's one addition to the voice: the AAC encoder (PyAV, hash-locked),
# so a line crosses the internet at about 7.7 KB a second of speech instead of
# WAV's 48 (voice-service/server.py's to_aac; about 127 MB installed). The
# product voice image does not install it and answers in WAV.
COPY voice-service/requirements-demo.lock.txt /opt/voice/requirements-demo.lock.txt
RUN /opt/voice-venv/bin/pip install --no-cache-dir --require-hashes -r /opt/voice/requirements-demo.lock.txt
COPY voice-service/bede-voice.json voice-service/fetch_voice.py /opt/voice/
# The same hash gate: the voice files are kept only if every pinned SHA-256
# matches, otherwise none and the demo is text-first. Never fails the build.
RUN /opt/voice-venv/bin/python -I /opt/voice/fetch_voice.py /opt/voice/bede-voice.json /opt/voice/voices
COPY voice-service/server.py voice-service/lexicon.json voice-service/COPYING voice-service/README.md /opt/voice/

# ── Stage 2: the API, the same steps as homeschool-api/Dockerfile ──────────
# (test_demo_voice_image.py checks every instruction of that file appears here)
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 curl \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --no-create-home --shell /bin/false sage
WORKDIR /app
COPY homeschool-api/requirements.lock.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock.txt
# Demo only: its database lives in memory (core/database.py).
COPY deploy/demo/requirements.lock.txt /opt/demo/requirements.lock.txt
RUN pip install --no-cache-dir --require-hashes -r /opt/demo/requirements.lock.txt
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8', download_root='/app/models/whisper')"
COPY --chown=sage:sage homeschool-api/ .

# The voice, in its own environment and directory, owned by root and only
# read by the service user.
COPY --from=voice /opt/voice-venv /opt/voice-venv
COPY --from=voice /opt/voice /opt/voice
COPY deploy/demo/start.sh /opt/demo/start.sh
RUN chmod 0755 /opt/demo/start.sh

USER sage
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -sf http://localhost:8000/health || exit 1
# onnxruntime's telemetry client off for both processes (see homeschool-api/main.py).
ENV ORT_DISABLE_TELEMETRY=1
ENV NUMBA_CACHE_DIR=/tmp/numba
CMD ["/opt/demo/start.sh"]
