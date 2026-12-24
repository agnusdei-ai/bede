# Tiny, short-lived container that serves the browser-based setup wizard,
# then exits once wizard.py's form has been submitted successfully — the
# launcher script (setup-gui.command / .sh at the repo root, or
# packaging/windows/BedeControl.ps1) waits for this
# container to exit as its signal to proceed with `docker compose up`.
#
# Build context is the REPO ROOT (not this directory) so this can copy
# core/pin_policy.py and core/offline_boundary.py (the API's own rules, so
# the wizard never writes a .env the API refuses) — see setup-gui.* for the
# exact build command.
FROM python:3.12-alpine

WORKDIR /app
COPY homeschool-api/core/pin_policy.py homeschool-api/core/offline_boundary.py homeschool-api/core/env_secret.py homeschool-api/core/__init__.py /app/homeschool-api/core/
COPY homeschool-api/core/family_profile.py homeschool-api/core/licensing.py /app/homeschool-api/core/
RUN PYTHONPATH=/app/homeschool-api python -c 'from core.family_profile import STAGING_SPKI; import subprocess, sys; STAGING_SPKI and subprocess.check_call([sys.executable,"-m","pip","install","--no-cache-dir","pycryptodome==3.23.0"])'
COPY scripts/setup_wizard/wizard.py scripts/setup_wizard/pairing.py /app/
# Parental-consent notice shown first; its hash is written to .env. wizard.py
# refuses to start without it.
COPY homeschool-api/data/consent_notice.txt /app/consent_notice.txt
COPY site/assets/bede-portrait.png /app/BedeIcon.png
# Optional spoken narration (see generate_narration.py) — copies whatever's
# committed there, even if empty; wizard.py degrades gracefully either way.
COPY scripts/setup_wizard/audio/ /app/audio/

EXPOSE 8765
CMD ["python3", "wizard.py"]
