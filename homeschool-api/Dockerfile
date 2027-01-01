# Pinned by digest so the base (and its OpenSSL, which supplies the hybrid
# post-quantum TLS groups to outbound calls) cannot change under a rebuild.
# Refresh deliberately: docker buildx imagetools inspect python:3.12-slim
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# libsndfile: soundfile audio I/O (all audio decoding in this service goes
# through soundfile directly — see services/transcription.py and
# services/voice_auth.py — so no ffmpeg binary is needed here). No compiler is
# installed: every dependency is a prebuilt wheel.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 curl \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --no-create-home --shell /bin/false sage

WORKDIR /app
# The hash-locked list CI tests and audits, not requirements.in's minimum
# versions, so a family runs exactly the packages that passed. --require-hashes
# also refuses a package whose file was swapped after it was locked.
# requirements.in stays the human-edited source the lock is made from.
# tests/test_image_dependencies_locked.py pins this for every shipped image.
#
# There is no PyTorch here. Voice sign-in's speaker encoder runs in NumPy
# (services/speaker_encoder.py) from weights stored in third_party/, and the
# Whisper fallback uses CTranslate2, which has no torch dependency.
COPY requirements.lock.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock.txt

# Pre-download the faster-whisper fallback-STT model weights into the image
# at build time. The api container below runs read_only:true in production
# (docker-compose.yml) with no writable volume outside a 64MB /tmp tmpfs, so
# a first-use runtime download (faster-whisper's normal behavior otherwise)
# has nowhere to write and fails — silently, since services/transcription.py
# treats any load failure as "fallback STT unavailable" and degrades rather
# than crashing. Baking the model in here makes it a plain read-only file
# the running container only ever reads. Must stay in sync with
# transcription.py's MODEL_DIR/model-size constants.
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8', download_root='/app/models/whisper')"

# The application files are copied already owned by sage, rather than copied
# as root and then recursively chowned. That writes a second copy of
# every file it touches into a new layer, which here meant the baked Whisper
# weights and data/ twice (about 170 MB). The Whisper weights downloaded just
# above stay owned by root: the service only ever reads them, and in
# production the container is read_only anyway. .dockerignore keeps a local
# models/whisper/ (and a developer's .env) out of this copy.
COPY --chown=sage:sage . .

USER sage

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -sf http://localhost:8000/health || exit 1

# --proxy-headers with forwarded-allow-ips='*' is required on every hosting
# platform that fronts this container with its own reverse proxy (Render,
# Fly.io, Heroku, etc.): the container is never reached directly, so the only
# peer uvicorn ever sees is that platform's proxy, and uvicorn's own default
# (forwarded_allow_ips=127.0.0.1) would silently ignore X-Forwarded-For in
# that setup — collapsing every real visitor's IP into one, which broke the
# per-IP rate limiter (core/middleware.py) and audit log IP attribution
# (core/audit.py) for anyone not running this literally on localhost.
#
# --timeout-graceful-shutdown 120: on redeploy, the hosting platform sends
# SIGTERM to this container before replacing it. uvicorn's default response
# to SIGTERM is to stop accepting new connections but only wait a short,
# unspecified window for requests already in flight before killing them —
# nowhere near long enough for a real Socratic turn's own SSE stream
# (multiple tool calls, then OpenAI TTS synthesis afterward can easily
# run several seconds to over a minute end to end). 120s gives any
# in-flight request genuine room to finish naturally instead of being cut
# off mid-response the moment a deploy starts — this does NOT by itself
# solve session continuity across a full container replacement (in-memory
# demo state — core/demo_code_session.py, core/diagnostic_preview_quota.py
# — still doesn't survive one; that's a separate, larger decision, not
# something this flag can fix), only that whatever's actively streaming
# when the deploy begins gets to complete.
#
# --workers 1: this API keeps state that only works in ONE process — voice
# stream sessions (services/streaming_transcription.py), the demo diagnostic
# store, Practice Coach progress, the per-IP rate limiter and the anomaly
# window are all in-memory dicts. Without the flag, uvicorn reads its worker
# count from WEB_CONCURRENCY when that variable is set, so a host that sets
# it silently splits those dicts across processes: a voice session opened on
# one worker answers "unknown or expired session" when its chunk or events
# request reaches another, under the same instance id. That is exactly what
# a phone on the public demo reported on 2026-11-10. Scale with more
# instances behind sticky routing or a shared store, never with workers.
# tests/test_single_worker.py fails if this flag goes.
# onnxruntime's telemetry client off for every process in this image (the
# api, the migrator and the locuto-ipc listener). See main.py.
ENV ORT_DISABLE_TELEMETRY=1
# librosa (mel spectrograms for voice sign-in) compiles helper functions with
# numba and caches them. The production container is read_only with no home
# directory, so numba finds no cache location and voice sign-in fails closed
# ("cannot cache function ... no locator available"). /tmp is the one writable
# tmpfs in docker-compose.yml.
ENV NUMBA_CACHE_DIR=/tmp/numba
# The API runs under an out-of-process liveness watchdog
# (scripts/api_watchdog.py). HEALTHCHECK above only marks the container
# unhealthy and never restarts one that is still running; the watchdog asks
# /health from outside uvicorn and, when the API stops answering at all (any
# HTTP status, a dependency 503 included, counts as an answer), stops it and
# starts it again itself, at most twice in a rolling 15 minutes; after that it
# stays up without an API until Bede is restarted. Only this CMD is wrapped:
# migrate, backup and locuto-ipc override it.
# tests/test_api_watchdog.py and tests/test_single_worker.py pin it.
CMD ["python3", "-I", "/app/scripts/api_watchdog.py", "--", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*", "--timeout-graceful-shutdown", "120"]
