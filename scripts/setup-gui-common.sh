#!/usr/bin/env bash
# Shared logic for Bede's browser-based setup — called by the double-click
# launchers at the repo root (setup-gui.command for macOS, setup-gui.sh for
# Linux). Builds and runs a tiny wizard container that serves a form in your
# browser instead of terminal prompts, waits for it to finish, then starts
# Bede the same way setup.sh does.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."   # repo root, regardless of caller's cwd

BOLD='\033[1m'; GREEN='\033[0;32m'; CYAN='\033[0;36m'; RED='\033[0;31m'; RESET='\033[0m'
info()    { echo -e "${CYAN}▶  $*${RESET}"; }
success() { echo -e "${GREEN}✓  $*${RESET}"; }
error()   { echo -e "${RED}✗  $*${RESET}"; read -rp "Press Enter to close this window..."; exit 1; }

echo ""
echo -e "${BOLD}Bede — Setup${RESET}"
echo ""

command -v docker >/dev/null 2>&1 || error "Docker is not installed. Get Docker Desktop from https://docker.com/products/docker-desktop, then run this again."
docker compose version >/dev/null 2>&1 || error "Docker Compose v2 is required — update Docker Desktop."
docker info >/dev/null 2>&1 || error "Docker doesn't seem to be running yet. Open Docker Desktop, wait for it to finish starting, then run this again."

# Same portable detection as setup.sh — see that file for why `hostname -I`
# alone isn't enough (it's Linux-only; macOS needs ipconfig instead).
detect_lan_ip() {
  if command -v ip >/dev/null 2>&1; then
    ip route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") print $(i+1)}'
  elif [[ "$(uname)" == "Darwin" ]]; then
    ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null
  else
    hostname -I 2>/dev/null | awk '{print $1}'
  fi
}
LAN_IP=$(detect_lan_ip)

# What this computer knows about its network (address, router, DHCP, DNS,
# domain), for the wizard to prefill and check. Read only; nothing is sent.
NET_ENV=$(mktemp)
trap 'rm -f "$NET_ENV"' EXIT
bash scripts/setup_wizard/detect-network.sh > "$NET_ENV" 2>/dev/null || true
# This computer's kind and the AI software running on it, which the wizard
# compares with Bede's qualified configurations; without a match setup pauses
# rather than send lessons to an online AI service.
bash scripts/setup_wizard/detect-ai.sh >> "$NET_ENV" 2>/dev/null || true
if grep -q '^HOST_LAN_IP=.' "$NET_ENV"; then
  LAN_IP=$(sed -n 's/^HOST_LAN_IP=//p' "$NET_ENV")
else
  sed -i.bak "s/^HOST_LAN_IP=.*/HOST_LAN_IP=${LAN_IP}/" "$NET_ENV" && rm -f "$NET_ENV.bak"
fi

# A paused setup left a small record (no passwords, keys or answers); this run
# checks again from where it stopped.
if [[ -f .bede-setup-paused.json ]]; then
  PAUSED_SINCE=$(sed -n 's/.*"paused_at": *"\([0-9-]*\)T.*/\1/p' .bede-setup-paused.json)
  info "Setup was paused${PAUSED_SINCE:+ on $PAUSED_SINCE}. Checking again from where it stopped..."
fi

info "Preparing the setup wizard (first run only takes a minute)..."
docker build -q -t bede-setup-wizard -f scripts/setup_wizard/Dockerfile . >/dev/null

info "Opening the setup wizard in your browser..."
(
  sleep 1.5
  if command -v open >/dev/null 2>&1; then open "http://localhost:8765"
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "http://localhost:8765"
  else echo "  Open this yourself: http://localhost:8765"
  fi
) &

# --user matches the container process to your own account — without it,
# the wizard (which otherwise runs as root inside the container) writes
# .env owned by root, and chmod 600 on a root-owned file then locks YOU
# out of your own .env (caught by production-regression.yml's CI run).
WIZARD_STATUS=0
# host.docker.internal lets "Check again" ask this computer's AI software
# (Docker Desktop provides it; Linux Docker Engine needs the mapping).
docker run --rm -p 127.0.0.1:8765:8765 --env-file "$NET_ENV" -v "$(pwd)":/repo \
  --add-host=host.docker.internal:host-gateway \
  --user "$(id -u):$(id -g)" bede-setup-wizard || WIZARD_STATUS=$?

# A paused setup ends one of three ways, none an error: kept for later (4),
# closed after 24 hours with no answer (5), or removed (6). Nothing was saved
# or started in any of them.
case "$WIZARD_STATUS" in
  4) echo ""; info "Setup is paused. Nothing was saved or started. Run Bede Setup again any time; it checks again where it stopped."
     read -rp "Press Enter to close this window..." || true; exit 4 ;;
  5) echo ""; info "Setup was paused for 24 hours with no answer, so it closed. Nothing was saved or started; your place is kept."
     exit 5 ;;
  6) echo ""; docker image rm bede-setup-wizard >/dev/null 2>&1 || true
     success "Bede setup removed: the paused record and the setup program. Docker, any AI software and this folder were left as they were."
     read -rp "Press Enter to close this window..." || true; exit 0 ;;
esac

# The setup program's own image is not needed after a final answer (set up,
# declined or cancelled); a paused setup above keeps it for the next run.
docker image rm bede-setup-wizard >/dev/null 2>&1 || true

# A non-zero exit means the Parental Notice and Consent was declined or setup
# was cancelled. Stop here even if an older .env is lying around: declining
# must never fall through to starting Bede on a previous configuration.
if [[ "$WIZARD_STATUS" -ne 0 ]]; then
  error "Installation not completed. Consent was not given or setup was cancelled. Nothing was started."
fi

if [[ ! -f .env ]]; then
  error "Setup wasn't completed (no configuration was saved). Run this again when you're ready."
fi

success "Configuration saved. Starting Bede — this can take a few minutes the first time..."
docker compose up -d --build

info "Waiting for the API to become healthy (up to 90s)..."
DEADLINE=$((SECONDS + 90))
until curl -skf https://localhost/api/health >/dev/null 2>&1; do
  if [[ $SECONDS -ge $DEADLINE ]]; then
    echo ""
    echo "Bede did not pass its startup health check."
    echo "Open Docker Desktop > Containers > Bede > api > Logs for details."
    echo "The setup is NOT verified; please do not enter real learner information."
    error "Bede startup health check failed."
  fi
  sleep 2
done

echo ""
echo -e "${BOLD}${GREEN}Bede is running!${RESET}"
echo "  Open in your browser: https://localhost"
LAN_NAME=$(sed -n 's/^WEBAUTHN_RP_ID=//p' .env | head -1)
if grep -q '^BEDE_LAN_ENABLED=true' .env && [[ -n "$LAN_NAME" && "$LAN_NAME" != "localhost" ]]; then
  echo "  From tablets on your network: https://${LAN_NAME}"
  echo "  To add a tablet, open http://${LAN_NAME}/trust on it."
  # Asks for the name the same way a tablet would (through the router's DNS),
  # from this computer. A tablet is still the real test: a firewall on this
  # computer can block other devices while this check passes.
  if curl -sf -o /dev/null --max-time 5 "http://${LAN_NAME}/trust/"; then
    success "Checked: ${LAN_NAME} leads to Bede on this computer."
  else
    echo "  Could not open http://${LAN_NAME}/trust from this computer. Check that the name"
    echo "  still leads here in your router, then try it on a tablet."
  fi
else
  echo "  Tablets: Bede is set up for this computer only. Run setup again and turn on"
  echo "  'Let tablets and other computers on this network use Bede' to add tablets."
fi
echo ""
read -rp "Press Enter to close this window..."
