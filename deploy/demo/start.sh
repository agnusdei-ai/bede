#!/bin/sh
# The public demo's start command (deploy/demo/Dockerfile): Bede's local
# voice as a background process on 127.0.0.1:5000, then the API in the
# foreground with exactly the uvicorn flags homeschool-api/Dockerfile uses
# (tests/test_demo_voice_image.py compares them).
#
# The voice is best-effort: if it cannot start, or dies later, the API still
# runs and its /tutor/voice health check reports the voice unavailable, so
# the demo is text-first rather than down. The API never waits for it.
#
# CPU sharing on one Render instance: the voice runs at a lower priority
# (nice 10) so a tutoring turn is never starved by a line being spoken, and
# BEDE_VOICE_THREADS (render.yaml) caps its threads. The voice logs only
# method and path, never what it speaks (voice-service/server.py).
set -u

if [ -x /opt/voice-venv/bin/python ] && [ -f /opt/voice/server.py ]; then
  BEDE_VOICE_HOST=127.0.0.1 BEDE_VOICE_PORT=5000 BEDE_VOICE_DIR=/opt/voice/voices \
    nice -n 10 /opt/voice-venv/bin/python -I /opt/voice/server.py &
else
  echo "demo: Bede's voice is not installed in this image; the demo is text-first" >&2
fi

cd /app
exec uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log --proxy-headers --forwarded-allow-ips=* --timeout-graceful-shutdown 120
