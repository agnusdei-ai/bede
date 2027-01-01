# SPDX-License-Identifier: GPL-3.0-or-later
# Bede's local voice (server.py + Kokoro-82M through kokoro-onnx, with
# espeak-ng/phonemizer for phonemes). Its own image and its own process:
# Bede's API reaches it only over HTTP. See README.md.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Debian already has a "voice" group (gid 22), so make the user without a
# group of its own; it needs no audio-device access.
RUN useradd --no-create-home --shell /bin/false --no-user-group --gid nogroup voice

WORKDIR /app
# Hash-locked, like the API's CI install (requirements.in is the intent).
COPY requirements.lock.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock.txt

# Bede's voice (bede-voice.json), fetched now and kept only if every pinned
# SHA-256 matches. With no network or a mismatch, no voice is kept and Bede
# is text-first; this step never fails the build. Before server.py is copied,
# so an edit to the server does not download the 350 MB voice again.
COPY bede-voice.json fetch_voice.py ./
RUN python -I fetch_voice.py bede-voice.json /app/voices

COPY server.py lexicon.json COPYING README.md ./

# onnxruntime telemetry off (server.py also turns it off in code).
ENV ORT_DISABLE_TELEMETRY=1
USER voice
EXPOSE 5000
# The built-in voice is /app/voices; BEDE_VOICE_DIR may name another
# directory holding the same two files. Nothing is downloaded at run time.
CMD ["python", "-I", "server.py"]
