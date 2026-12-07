# Tiny, short-lived container that serves the browser-based setup wizard,
# then exits once wizard.py's form has been submitted successfully — the
# launcher script (setup-gui.command / .sh / .bat, repo root) waits for this
# container to exit as its signal to proceed with `docker compose up`.
#
# Build context is the REPO ROOT (not this directory) so this can copy
# core/pin_policy.py and core/offline_boundary.py (the API's own rules, so
# the wizard never writes a .env the API refuses) — see setup-gui.* for the
# exact build command.
FROM python:3.12-alpine

WORKDIR /app
COPY homeschool-api/core/pin_policy.py homeschool-api/core/offline_boundary.py homeschool-api/core/private_inference.py homeschool-api/core/__init__.py /app/homeschool-api/core/
# The qualified private AI configurations: setup pauses without a match.
COPY packaging/local-ai/qualified-configurations.json /app/qualified-configurations.json
COPY scripts/setup_wizard/wizard.py /app/wizard.py
# Parental-consent notice shown first; its hash is written to .env. wizard.py
# refuses to start without it.
COPY homeschool-api/data/consent_notice.txt /app/consent_notice.txt
COPY site/assets/bede-portrait.png /app/BedeIcon.png
# The setup guide each page links to ("Help with this page"), served at /guide.
COPY scripts/user_guide/guide_help.py /app/guide_help.py
COPY docs/user-guide/bede-setup-guide.html docs/user-guide/Bede-Setup-Guide.pdf /app/guide/
# Optional spoken narration (see generate_narration.py) — copies whatever's
# committed there, even if empty; wizard.py degrades gracefully either way.
COPY scripts/setup_wizard/audio/ /app/audio/

EXPOSE 8765
CMD ["python3", "wizard.py"]
