#!/usr/bin/env bash
# Bede Homeschool Tutor — first-run setup wizard
# Usage: bash setup.sh   (or: make setup)
#        bash setup.sh --accept-consent-notice   (unattended; see below)
#
# Parental consent comes first. The parent reads the Notice and consents
# BEFORE anything is collected, written or started. Declining exits non-zero
# with no .env written. --accept-consent-notice is the explicit
# non-interactive form of that consent, for automation run by (or on behalf
# of) the parent; an unattended run without it stops rather than skipping.
set -euo pipefail

ACCEPT_CONSENT_FLAG=0
for arg in "$@"; do
  case "$arg" in
    --accept-consent-notice) ACCEPT_CONSENT_FLAG=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

BOLD='\033[1m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
CYAN='\033[0;36m'
RESET='\033[0m'

info()    { echo -e "${CYAN}▶  $*${RESET}"; }
success() { echo -e "${GREEN}✓  $*${RESET}"; }
warn()    { echo -e "${YELLOW}⚠  $*${RESET}"; }
error()   { echo -e "${RED}✗  $*${RESET}"; exit 1; }
blank()   { echo ""; }

# At least 6 digits and not an easily-guessable pattern: no sequential run —
# ascending or descending, wraparound included (123456, 654321, 789012) — no
# repeated block (111111, 123123, 121212), and not a palindrome (669966).
# Repeated digits are otherwise fine. No concrete example is given here on
# purpose: printing one publishes it, which is exactly how 602656 became a
# PIN the app now refuses to start with.
is_sequential_pin() {
  local pin="$1" prev="" d="" diff="" first_diff="" all_same=1
  for ((i = 0; i < ${#pin}; i++)); do
    d="${pin:i:1}"
    if [[ -n "$prev" ]]; then
      diff=$(( (10#$d - 10#$prev + 10) % 10 ))
      if [[ -z "$first_diff" ]]; then
        first_diff="$diff"
      elif [[ "$diff" != "$first_diff" ]]; then
        all_same=0
      fi
    fi
    prev="$d"
  done
  [[ "$all_same" -eq 1 && ( "$first_diff" == "1" || "$first_diff" == "9" ) ]]
}

is_repeating_block_pin() {
  local pin="$1" n=${#pin} block_len block reps candidate r
  for ((block_len = 1; block_len <= n / 2; block_len++)); do
    if (( n % block_len == 0 )); then
      block="${pin:0:block_len}"
      reps=$(( n / block_len ))
      candidate=""
      for ((r = 0; r < reps; r++)); do candidate+="$block"; done
      [[ "$candidate" == "$pin" ]] && return 0
    fi
  done
  return 1
}

is_palindrome_pin() {
  local pin="$1" rev="" i
  for ((i = ${#pin} - 1; i >= 0; i--)); do rev+="${pin:i:1}"; done
  [[ "$pin" == "$rev" ]]
}

# Values this repository publishes as examples. Rejected however well-formed
# they are, matching PUBLISHED_EXAMPLE_PINS in homeschool-api/core/pin_policy.py
# — a PIN printed on GitHub is not a secret. Kept in step by hand because
# this is the bash copy of a policy that necessarily exists in three
# languages; the API refuses to boot on these, so accepting one here would
# hand a family an .env that cannot start.
PUBLISHED_EXAMPLE_PINS=("602656")

is_published_pin() {
  local pin="$1" published=""
  for published in "${PUBLISHED_EXAMPLE_PINS[@]}"; do
    [[ "$pin" == "$published" ]] && return 0
  done
  return 1
}

is_strong_pin() {
  local pin="$1"
  [[ "$pin" =~ ^[0-9]{6,}$ ]] || return 1
  is_sequential_pin "$pin" && return 1
  is_repeating_block_pin "$pin" && return 1
  is_palindrome_pin "$pin" && return 1
  is_published_pin "$pin" && return 1
  return 0
}

# A fresh suggestion to offer instead of naming a literal, which is what made
# 602656 unusable in the first place. Generated per run and never committed.
suggest_pin() {
  local pin=""
  while true; do
    pin=$(printf '%06d' $(( (RANDOM * 32768 + RANDOM) % 1000000 )))
    is_strong_pin "$pin" && { printf '%s' "$pin"; return 0; }
  done
}

# ── Banner ────────────────────────────────────────────────────────────────────
blank
echo -e "${BOLD}╔══════════════════════════════════════════╗${RESET}"
echo -e "${BOLD}║      Bede Homeschool Tutor — Setup       ║${RESET}"
echo -e "${BOLD}╚══════════════════════════════════════════╝${RESET}"
blank

# ── Parental Notice and Consent (before anything is collected or written) ────
SETUP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONSENT_NOTICE_FILE="${SETUP_DIR}/homeschool-api/data/consent_notice.txt"
[[ -f "$CONSENT_NOTICE_FILE" ]] || error "The consent notice (homeschool-api/data/consent_notice.txt) is missing. Nothing was installed."

# The API accepts the acknowledgement only when this equals the SHA-256 of the
# notice file's exact bytes, so it is always computed from the file itself.
consent_notice_hash() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$CONSENT_NOTICE_FILE" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$CONSENT_NOTICE_FILE" | awk '{print $1}'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 "$CONSENT_NOTICE_FILE" | awk '{print $NF}'
  else
    error "No SHA-256 tool found (sha256sum, shasum or openssl). Nothing was installed."
  fi
}

echo -e "${BOLD}Parental Notice and Consent${RESET}"
blank
echo "A self-hosted installation does not transmit a child's personal information to the Provider. Personal information is held on equipment under your control."
blank
cat "$CONSENT_NOTICE_FILE"
blank
if [[ "$ACCEPT_CONSENT_FLAG" -eq 1 ]]; then
  info "Consent given via --accept-consent-notice."
else
  echo "I am the parent or legal guardian of each child who will use Bede. I have read this Notice, I consent to the collection, use and maintenance of the child's personal information as described in it, and I accept the responsibilities of custodian set out in Section 2." >&2
  printf "Do you consent? [y/N] " >&2
  if ! read -r CONSENT_ANSWER; then
    blank
    error "Installation not completed. No one was present to read the Notice (no input), so consent was not given. Bede has not been configured or started, and no personal information has been collected. Re-run interactively, or pass --accept-consent-notice if you have read the Notice and consent."
  fi
  case "$CONSENT_ANSWER" in
    y|Y|yes|YES|Yes) ;;
    *)
      blank
      warn "Installation not completed. Consent was not given. Bede has not been configured or started, and no personal information has been collected."
      exit 1
      ;;
  esac
fi
CONSENT_ACK_HASH="$(consent_notice_hash)"
CONSENT_ACK_AT="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

# ── Prerequisites ─────────────────────────────────────────────────────────────
info "Checking prerequisites..."
command -v docker >/dev/null 2>&1     || error "Docker is not installed. Visit https://docs.docker.com/get-docker/"
command -v openssl >/dev/null 2>&1    || error "openssl is not installed."
docker compose version >/dev/null 2>&1 || error "Docker Compose v2 is required. Update Docker Desktop or install the plugin."
success "Docker and Compose found"

# ── Existing .env ─────────────────────────────────────────────────────────────
if [[ -f .env ]]; then
  warn ".env already exists."
  echo "   You can re-run setup to change your settings. Your encryption keys and"
  echo "   database password are kept, so the family's existing data stays readable."
  read -rp "   Replace your settings? [y/N] " OVERWRITE
  [[ "${OVERWRITE,,}" == "y" ]] || { info "Keeping existing .env. Run 'make start' to launch."; exit 0; }
  cp .env .env.backup
  success "Existing .env backed up to .env.backup"
fi

# ── Optional features: start from what this installation already chose ──────
# Re-running setup (or upgrading through it) must not silently undo a choice
# someone made (issue #763). A value the API would not read as a clear yes is
# treated as off, matching scripts/setup_wizard/wizard.py's existing_choices().
# Only a .env being replaced in this run counts (.env.backup was just written
# from it above); a stale .env.backup from an earlier run is ignored.
PRIOR_ENV=""
[[ "${OVERWRITE:-}" == "y" || "${OVERWRITE:-}" == "Y" ]] && PRIOR_ENV=".env.backup"
prior_value() {
  [[ -n "$2" && -f "$2" ]] || return 0
  sed -n "s/^$1=//p" "$2" | tail -n1 | tr -d "\"'" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]'
}
# The value exactly as written (secrets and keys are case-sensitive).
prior_raw() {
  [[ -n "$2" && -f "$2" ]] || return 0
  sed -n "s/^$1=//p" "$2" | tail -n1 | tr -d "\"'" | tr -d '[:space:]'
}
COACH_DEFAULT="y"
CURRICULUM_DEFAULT="n"
if [[ -n "$PRIOR_ENV" ]] && grep -q '^PRACTICE_COACH_ENABLED=' "$PRIOR_ENV"; then
  case "$(prior_value PRACTICE_COACH_ENABLED "$PRIOR_ENV")" in
    1|true|yes|on|t|y) COACH_DEFAULT="y" ;;
    *) COACH_DEFAULT="n" ;;
  esac
fi
case "$(prior_value CURRICULUM_ENGINE_ENABLED "$PRIOR_ENV")" in
  1|true|yes|on) CURRICULUM_DEFAULT="y" ;;
esac

# ask_yes_no VAR DEFAULT PROMPT: y or n into VAR. End of input keeps DEFAULT.
ask_yes_no() {
  local __var="$1" __default="$2" __prompt="$3" __answer
  while true; do
    if ! read -rp "$__prompt" __answer; then
      printf -v "$__var" '%s' "$__default"
      return 0
    fi
    __answer="${__answer,,}"
    case "${__answer:-$__default}" in
      y|yes) printf -v "$__var" 'y'; return 0 ;;
      n|no)  printf -v "$__var" 'n'; return 0 ;;
    esac
    warn "Please answer y or n."
  done
}

blank
echo -e "${BOLD}Let's collect the required values.${RESET}"
echo -e "Press Enter to skip optional fields."
blank

# ── Bede's AI: a qualified private configuration only ─────────────────────────
# Owner ruling 2026-12-06: Bede's family and school releases require a
# qualified local AI configuration, and an unqualified one is never rescued by
# sending lessons to an online AI provider. The same rules as the browser setup
# (homeschool-api/core/private_inference.py) decide, run inside the setup
# wizard's small image so both setups answer the same question the same way.
LOCAL_LLM_BASE_URL=""
LOCAL_LLM_MODEL=""
BEDE_ADAPTER_ORDER="local"
QUALIFIED_ENTRY=""
QUALIFIED_WHERE=""

private_ai_check() { # "check", or "server ADDRESS"; prints KEY=VALUE lines
  docker build -q -t bede-setup-wizard -f scripts/setup_wizard/Dockerfile . >/dev/null 2>&1 || true
  docker run --rm --env-file "$AI_ENV" -e BEDE_INSTALL_CONTEXT="${BEDE_INSTALL_CONTEXT:-homeschool}" \
    bede-setup-wizard python3 /app/homeschool-api/core/private_inference.py "$@" 2>/dev/null || true
}
field() { sed -n "s/^$1=//p" <<<"$2" | head -1; }

show_paused() { # reason detail
  blank
  echo -e "${BOLD}Setup paused${RESET}"
  echo "     Bede does not yet have a verified private AI configuration for this computer."
  echo "     To protect learner privacy, setup will not continue by switching to a cloud"
  echo "     AI provider."
  if [[ -z "$PRIOR_ENV" ]]; then
    echo "     No learner content has been sent to an AI provider during this check."
  fi
  echo "     You can connect to a qualified Bede server on your home or school network,"
  echo "     or use a computer with a qualified local AI configuration."
  blank
  echo "     Why setup stopped: This configuration has not yet been qualified. That does"
  echo "     not necessarily mean your computer is incapable of running Bede. Eligibility"
  echo "     depends on the hardware, AI model, and runtime, not memory alone."
  [[ -n "$2" ]] && echo "     $2"
  [[ -n "${3:-}" ]] && echo "     Error code: $3 (see docs/SETUP_ERROR_CODES.md)"
  if [[ -n "${4:-}" ]]; then
    blank
    echo "     For a Bede engineer (nothing personal; safe to copy into an email):"
    echo "     $4"
  fi
  return 0
}

# A paused setup keeps a small record (when and why; no password, key or
# answer) so the next run checks again where it stopped. It is deleted when
# setup completes or Bede setup is removed. Waiting for an answer ends after
# 24 hours (PAUSE_WAIT_SECONDS), keeping the record. Exit codes match the
# browser setup: 4 kept for later, 5 closed after the wait, 0 removed.
PAUSE_STATE=.bede-setup-paused.json
PAUSE_WAIT_SECONDS=${PAUSE_WAIT_SECONDS:-86400}
record_pause() { # reason code
  local now since checks
  now=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
  since=""; checks=""
  if [[ -f "$PAUSE_STATE" ]]; then
    since=$(sed -n 's/.*"paused_at": *"\([^"]*\)".*/\1/p' "$PAUSE_STATE" | head -1) || since=""
    checks=$(sed -n 's/.*"checks": *\([0-9]*\).*/\1/p' "$PAUSE_STATE" | head -1) || checks=""
  fi
  [[ -L "$PAUSE_STATE" ]] && return 0
  printf '{"schema": 1, "paused_at": "%s", "last_checked_at": "%s", "checks": %s, "reason": "%s", "code": "%s"}\n' \
    "${since:-$now}" "$now" "$(( ${checks:-0} + 1 ))" "$1" "${2:-}" > "$PAUSE_STATE" 2>/dev/null || true
}

info "1/6  Bede's AI"
if [[ -f "$PAUSE_STATE" ]]; then
  info "Setup was paused before. Checking again from where it stopped..."
fi
AI_ENV=$(mktemp)
trap 'rm -f "$AI_ENV"' EXIT   # removed however setup ends, Ctrl-C included
bash scripts/setup_wizard/detect-ai.sh > "$AI_ENV" 2>/dev/null || true
AI_RESULT=$(private_ai_check check)
if [[ "$(field ELIGIBLE "$AI_RESULT")" != "yes" ]]; then
  show_paused "$(field REASON "$AI_RESULT")" "$(field DETAIL "$AI_RESULT")" "$(field CODE "$AI_RESULT")" "$(field SUMMARY "$AI_RESULT")"
  record_pause "$(field REASON "$AI_RESULT")" "$(field CODE "$AI_RESULT")"
  while true; do
    blank
    echo "     What would you like to do?"
    echo "       - type a Bede server's address on your network to connect to it"
    echo "       - type r to remove Bede setup (the paused record and the setup program)"
    echo "       - or press Enter to keep your place and exit; run setup again any time"
    SERVER_ADDRESS=""
    READ_STATUS=0
    read -t "$PAUSE_WAIT_SECONDS" -rp "     Your choice: " SERVER_ADDRESS || READ_STATUS=$?
    if [[ "$READ_STATUS" -gt 128 ]]; then
      rm -f "$AI_ENV"; echo ""
      info "Setup was paused for 24 hours with no answer, so it closed. Nothing was saved or started; your place is kept."
      exit 5
    elif [[ "$READ_STATUS" -ne 0 ]]; then
      rm -f "$AI_ENV"; echo ""
      info "Setup is paused. Nothing was saved or started; your place is kept."
      exit 4
    fi
    if [[ -z "$SERVER_ADDRESS" ]]; then
      rm -f "$AI_ENV"
      info "Setup is paused. Nothing was saved or started. Run setup again any time; it checks again where it stopped."
      exit 4
    fi
    if [[ "$SERVER_ADDRESS" == "r" || "$SERVER_ADDRESS" == "R" ]]; then
      rm -f "$AI_ENV" "$PAUSE_STATE"
      docker image rm bede-setup-wizard >/dev/null 2>&1 || true
      success "Bede setup removed: the paused record and the setup program. Docker, any AI software and this folder were left as they were."
      exit 0
    fi
    AI_RESULT=$(private_ai_check server "$SERVER_ADDRESS")
    [[ "$(field ELIGIBLE "$AI_RESULT")" == "yes" ]] && break
    warn "That server is not a qualified configuration. $(field DETAIL "$AI_RESULT") (Error code $(field CODE "$AI_RESULT"))"
  done
  QUALIFIED_WHERE="the Bede server at ${SERVER_ADDRESS}"
else
  QUALIFIED_WHERE="this computer"
fi
rm -f "$AI_ENV"
LOCAL_LLM_BASE_URL=$(field BASE_URL "$AI_RESULT")
LOCAL_LLM_MODEL=$(field MODEL "$AI_RESULT")
QUALIFIED_ENTRY=$(field ENTRY "$AI_RESULT")
success "Bede's AI: ${LOCAL_LLM_MODEL} on ${QUALIFIED_WHERE} (qualified configuration ${QUALIFIED_ENTRY})."
echo "     Nothing a child writes or says is sent to an online AI service."

# ── Bede's voice ──────────────────────────────────────────────────────────────
# An installed Bede is local-only for voice (owner ruling 2026-11-30,
# docs/DECISIONS.md entry 46): nothing Bede says is ever sent to a cloud
# voice, so this step asks for no key. Bede's local voice (the `voice`
# service, Kokoro-82M) runs by default and docker-compose.yml names it, so
# Bede reads aloud with nothing to set here (owner ruling 2026-11-30). An
# OpenAI key from an earlier setup is kept, because it may still serve the
# text model (for example as a backup the parent picked in the app), but it
# never voices Bede. A deliberate "speech off" (TTS_PROVIDER=none) and a
# local voice (TTS_PROVIDER=local) from an earlier setup are both kept, never
# undone; TTS_PROVIDER=openai is not carried forward, since an installed Bede
# refuses it at boot. Transcription is likewise kept only as "local":
# TRANSCRIPTION_PROVIDER=openai would stop Bede from starting.
KEPT_OPENAI_KEY=""
KEPT_VOICE_SETTING=""
VOICE_STATE="local"
blank
echo "     Bede's voice"
case "$(prior_value TTS_PROVIDER "$PRIOR_ENV")" in
  none)  KEPT_VOICE_SETTING="none" ;;
  local) KEPT_VOICE_SETTING="local" ;;
esac
KEPT_TRANSCRIPTION_PROVIDER=""
if [[ "$(prior_value TRANSCRIPTION_PROVIDER "$PRIOR_ENV")" == "local" ]]; then
  KEPT_TRANSCRIPTION_PROVIDER="local"
fi
if [[ "$KEPT_VOICE_SETTING" == "none" ]]; then
  VOICE_STATE="off"
  info "     Speaking is off (kept from your last setup)."
  echo "     To turn it back on, remove the TTS_PROVIDER=none line from .env and run 'make restart'."
elif [[ "$KEPT_VOICE_SETTING" == "local" ]]; then
  VOICE_STATE="local"
  info "     Bede's local voice is kept from your last setup."
  echo "     It runs on this computer; nothing Bede says is sent to a cloud voice."
else
  echo "     Bede reads aloud in its local voice, which runs on this computer, and"
  echo "     never sends what it says to a cloud voice. There is nothing to set here."
  echo "     If the voice is ever unavailable, lessons are text-first: everything"
  echo "     appears on screen (see docs/VOICE_SETUP.md)."
fi
# An online AI key from an earlier setup is not carried forward: lessons never
# go to an online provider now (the earlier file is kept as .env.backup).

# ── Database ──────────────────────────────────────────────────────────────────
blank
info "2/6  Database"
echo "     1) Local Postgres (recommended) — runs alongside Bede in Docker."
echo "        No external account, nothing leaves this machine. You're"
echo "        responsible for backups — see 'make db-backup' after setup."
echo "     2) Managed Postgres (Neon, Supabase, Railway, Render, etc.) —"
echo "        automatic backups, but an extra account and your encrypted"
echo "        data leaves this machine for their cloud."
read -rp "     Use local Postgres? [Y/n] " USE_LOCAL_DB
if [[ "${USE_LOCAL_DB,,}" != "n" ]]; then
  COMPOSE_PROFILES="local-db"
  # A re-run keeps the database password: the existing database volume was
  # created with it and would refuse a new one.
  POSTGRES_PASSWORD="$(prior_raw POSTGRES_PASSWORD "$PRIOR_ENV")"
  [[ -n "$POSTGRES_PASSWORD" ]] || POSTGRES_PASSWORD=$(openssl rand -hex 24)
  # Three database users: `sage` owns the schema and is used only by the
  # migrate service; the API connects as bede_app, which cannot change the
  # schema; backups connect as bede_backup, which can only read
  # (homeschool-api/core/db_migrate.py creates both). A re-run keeps every
  # password.
  BEDE_APP_DB_PASSWORD="$(prior_raw BEDE_APP_DB_PASSWORD "$PRIOR_ENV")"
  [[ -n "$BEDE_APP_DB_PASSWORD" ]] || BEDE_APP_DB_PASSWORD=$(openssl rand -hex 24)
  BEDE_BACKUP_DB_PASSWORD="$(prior_raw BEDE_BACKUP_DB_PASSWORD "$PRIOR_ENV")"
  [[ -n "$BEDE_BACKUP_DB_PASSWORD" ]] || BEDE_BACKUP_DB_PASSWORD=$(openssl rand -hex 24)
  MIGRATOR_DATABASE_URL="postgresql+asyncpg://sage:${POSTGRES_PASSWORD}@db:5432/bede"
  DATABASE_URL="postgresql+asyncpg://bede_app:${BEDE_APP_DB_PASSWORD}@db:5432/bede"
  success "Will run a local Postgres container — remember 'make db-backup' regularly."
else
  COMPOSE_PROFILES=""
  POSTGRES_PASSWORD=""
  BEDE_APP_DB_PASSWORD=""
  BEDE_BACKUP_DB_PASSWORD=""
  MIGRATOR_DATABASE_URL=""
  blank
  echo "     Format: postgresql+asyncpg://user:pass@host/dbname?ssl=require"
  while true; do
    read -rp "     DATABASE_URL: " DATABASE_URL
    [[ -n "$DATABASE_URL" ]] && break
    warn "This field is required."
  done
fi

# ── Access credentials ────────────────────────────────────────────────────────
blank
info "3/6  Parent password (admin login)"
while true; do
  read -rsp "     PARENT_PASSWORD: " PARENT_PASSWORD; echo
  [[ ${#PARENT_PASSWORD} -ge 8 ]] && break
  warn "Must be at least 8 characters."
done

blank
SUGGESTED_PIN=$(suggest_pin)
info "4/6  Child PIN (student login, 6+ digits, no easily-guessable pattern)"
info "     Not sure? ${SUGGESTED_PIN} was just generated for you and works."
while true; do
  read -rp "     CHILD_PIN: " CHILD_PIN
  is_strong_pin "$CHILD_PIN" && break
  warn "Must be 6+ digits, not a sequential run, repeated block, or palindrome (not 111111, 123123, 121212, 123456, 654321, or 669966), and not one of Bede's own published examples. ${SUGGESTED_PIN} works."
done

# ── License ───────────────────────────────────────────────────────────────────
blank
info "5/6  License key"
echo "     Paste the LICENSE_KEY you received when you purchased or started a"
echo "     trial of Bede — it's the line printed by scripts/issue_license.py."
echo "     No internet connection is needed to verify it; nothing is sent"
echo "     anywhere. See docs/PRODUCTION_SETUP.md#licensing if you don't have one yet."
while true; do
  read -rp "     LICENSE_KEY: " LICENSE_KEY
  [[ -n "$LICENSE_KEY" ]] && break
  warn "This field is required — Bede will not start in production without a valid license."
done

# ── Optional features ─────────────────────────────────────────────────────────
blank
info "Optional features (run setup again to change these later)"
echo "     Practice Coach: photograph a graded quiz and Bede suggests practice."
echo "     A parent or teacher approves everything before a learner sees it."
if [[ "$COACH_DEFAULT" == "y" ]]; then COACH_HINT="[Y/n]"; else COACH_HINT="[y/N]"; fi
ask_yes_no PRACTICE_COACH "$COACH_DEFAULT" "     Turn on Practice Coach? ${COACH_HINT} "
echo "     Curriculum Intelligence: Bede's newer curriculum tools, still in testing."
echo "     It approves no content on its own. Off is recommended."
if [[ "$CURRICULUM_DEFAULT" == "y" ]]; then CURRICULUM_HINT="[Y/n]"; else CURRICULUM_HINT="[y/N]"; fi
ask_yes_no CURRICULUM "$CURRICULUM_DEFAULT" "     Turn on Curriculum Intelligence? ${CURRICULUM_HINT} "

# ── Keep everything on this computer ──────────────────────────────────────────
# BEDE_OFFLINE_INSTALLATION (homeschool-api/core/offline_boundary.py). The
# same rules as the browser wizard and the API: yes needs the database on this
# computer, the AI model on this computer or another computer in the home, and
# nothing kept from the old .env that reaches outside. A host is "on this
# computer" when it is localhost, a loopback address, host.docker.internal, or
# a compose service name with no dots. The model may also be a private
# home-network address, or a name that resolves only to such addresses.
is_local_host() {
  case "$1" in
    localhost|host.docker.internal|::1|127.*) return 0 ;;
  esac
  [[ "$1" =~ ^[a-z0-9]([a-z0-9_-]{0,61}[a-z0-9])?$ ]] && ! [[ "$1" =~ ^[0-9]+$ ]]
}
# 10/8, 172.16/12, 192.168/16, 169.254/16, fc00::/7, fe80::/10.
is_home_address() {
  [[ "$1" =~ ^(10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2[0-9]|3[01])\.)[0-9.]+$ ]] && return 0
  [[ "$1" == *:* ]] && [[ "${1,,}" =~ ^(f[cd][0-9a-f]{0,2}|fe[89ab][0-9a-f]?): ]]
}
is_ip_literal() { [[ "$1" =~ ^[0-9.]+$ || "$1" == *:* ]]; }
is_home_model_host() {
  is_local_host "$1" && return 0
  if is_ip_literal "$1"; then is_home_address "$1"; return; fi
  [[ "$1" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$ ]]
}
# Prints the first address a model host name resolves to outside the home
# network, if this system can resolve it here (getent). Nothing printed, or no
# getent, leaves it to the API's own check at boot.
model_host_outside_address() {
  local addr
  is_ip_literal "$1" && return 0
  is_local_host "$1" && return 0
  command -v getent >/dev/null 2>&1 || return 0
  for addr in $(getent ahosts "$1" 2>/dev/null | awk '{print $1}' | sort -u); do
    if ! is_home_address "$addr" && ! [[ "$addr" == 127.* || "$addr" == ::1 ]]; then
      printf '%s' "$addr"; return 0
    fi
  done
}
url_host() {
  printf '%s' "$1" | sed -E 's#^[A-Za-z][A-Za-z0-9+.-]*://##; s#[/?].*$##; s#^.*@##; s#^([^]:]*):[0-9]*$#\1#; s#^\[([^]]*)\].*$#\1#' | tr '[:upper:]' '[:lower:]'
}
PRIVATE_DEFAULT="n"
if [[ -n "$PRIOR_ENV" ]] && grep -q '^BEDE_OFFLINE_INSTALLATION=' "$PRIOR_ENV"; then
  case "$(prior_value BEDE_OFFLINE_INSTALLATION "$PRIOR_ENV")" in
    1|true|yes|on|t|y) PRIVATE_DEFAULT="y" ;;
  esac
elif [[ "$BEDE_ADAPTER_ORDER" == "local" ]] && is_home_model_host "$(url_host "$LOCAL_LLM_BASE_URL")"; then
  PRIVATE_DEFAULT="y"
fi
echo "     Keep everything on this computer: Bede's server then talks only to its"
echo "     own parts here (the AI model, the database, Bede's voice). Email alerts,"
echo "     if set up, still go out, and the tablet still loads lesson pictures"
echo "     from Wikimedia. Needs the AI model on this computer or another computer"
echo "     in your home; nothing leaves your home network."
if [[ "$PRIVATE_DEFAULT" == "y" ]]; then PRIVATE_HINT="[Y/n]"; else PRIVATE_HINT="[y/N]"; fi
ask_yes_no PRIVATE "$PRIVATE_DEFAULT" "     Keep everything on this computer? ${PRIVATE_HINT} "
if [[ "$PRIVATE" == "y" ]]; then
  PRIVATE_PROBLEMS=()
  if [[ "$LOCAL_LLM_BASE_URL" == *@* ]] || ! is_home_model_host "$(url_host "$LOCAL_LLM_BASE_URL")"; then
    PRIVATE_PROBLEMS+=("LOCAL_LLM_BASE_URL=${LOCAL_LLM_BASE_URL} is not on this computer or your home network")
  else
    OUTSIDE="$(model_host_outside_address "$(url_host "$LOCAL_LLM_BASE_URL")")"
    if [[ -n "$OUTSIDE" ]]; then
      PRIVATE_PROBLEMS+=("LOCAL_LLM_BASE_URL=${LOCAL_LLM_BASE_URL} resolves to ${OUTSIDE}, outside your home network")
    fi
  fi
  if ! is_local_host "$(url_host "$DATABASE_URL")"; then
    PRIVATE_PROBLEMS+=("the database is not on this computer; choose local Postgres")
  fi
  if [[ -n "$(prior_raw LICENSE_SERVER_URL "$PRIOR_ENV")" ]]; then
    PRIVATE_PROBLEMS+=("LICENSE_SERVER_URL is set in your .env; remove it")
  fi
  case "$(prior_value MCP_EXTERNAL_ENABLED "$PRIOR_ENV")" in
    1|true|yes|on|t|y) PRIVATE_PROBLEMS+=("MCP_EXTERNAL_ENABLED is on in your .env; turn it off") ;;
  esac
  if [[ ${#PRIVATE_PROBLEMS[@]} -gt 0 ]]; then
    for problem in "${PRIVATE_PROBLEMS[@]}"; do warn "$problem"; done
    error "Bede would not start with \"Keep everything on this computer\" and these settings. Nothing was changed. Run setup again and answer n, or fix them first."
  fi
  # A cloud key would serve nothing here, and the API refuses one at boot.
  KEPT_OPENAI_KEY=""
fi

# ── Auto-generate secrets ─────────────────────────────────────────────────────
blank
info "6/6  Encryption secrets"
# MASTER_SECRET wraps the key that encrypts every child's records: replacing it
# would leave the existing data unreadable. A re-run keeps both secrets from
# the .env being replaced; a first install generates them.
SECRET_KEY="$(prior_raw SECRET_KEY "$PRIOR_ENV")"
MASTER_SECRET="$(prior_raw MASTER_SECRET "$PRIOR_ENV")"
if [[ ${#SECRET_KEY} -ge 32 && ${#MASTER_SECRET} -ge 32 ]]; then
  success "Kept your existing encryption secrets, so your data stays readable"
else
  SECRET_KEY=$(openssl rand -hex 32)
  MASTER_SECRET=$(openssl rand -hex 32)
  success "SECRET_KEY and MASTER_SECRET generated (64 hex chars each)"
fi

# ── Detect LAN IP for tablet access ──────────────────────────────────────────
# `hostname -I` is GNU/Linux-only (BSD/macOS's hostname has no -I flag and
# errors out) — this was silently falling through to "could not detect" on
# every Mac, which per docs/PARENT_SETUP.md is a realistic "server" choice
# (Mac mini). Try, in order: modern Linux (ip route), macOS, then the
# original GNU hostname -I as a last resort for older Linux systems.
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
if [[ -n "$LAN_IP" ]]; then
  CORS_ORIGINS="https://localhost,https://${LAN_IP},http://ui:80"
  success "Detected LAN IP: ${LAN_IP} — tablets can reach Bede at https://${LAN_IP}"
else
  CORS_ORIGINS="https://localhost,http://ui:80"
  warn "Could not detect LAN IP. Add it to CORS_ORIGINS in .env if needed."
fi

# ── Write .env ────────────────────────────────────────────────────────────────
blank
info "Writing .env..."
cat > .env <<EOF
# Generated by setup.sh on $(date -u +"%Y-%m-%d %H:%M UTC")
# DO NOT commit this file — it contains secrets.

# Qualified configuration: ${QUALIFIED_ENTRY} (${QUALIFIED_WHERE})
BEDE_ADAPTER_ORDER=local
BEDE_FORCE_ADAPTER=local
LOCAL_LLM_BASE_URL=${LOCAL_LLM_BASE_URL}
LOCAL_LLM_MODEL=${LOCAL_LLM_MODEL}
SECRET_KEY=${SECRET_KEY}
MASTER_SECRET=${MASTER_SECRET}
PARENT_PASSWORD=${PARENT_PASSWORD}
CHILD_PIN=${CHILD_PIN}
DATABASE_URL=${DATABASE_URL}
CORS_ORIGINS=${CORS_ORIGINS}
DISABLE_API_DOCS=true
PRODUCTION=true
LICENSE_KEY=${LICENSE_KEY}
CONSENT_INSTALL_ACK_HASH=${CONSENT_ACK_HASH}
CONSENT_INSTALL_ACK_AT=${CONSENT_ACK_AT}
EOF
if [[ -n "$KEPT_VOICE_SETTING" ]]; then echo "TTS_PROVIDER=${KEPT_VOICE_SETTING}" >> .env; fi
if [[ -n "$KEPT_TRANSCRIPTION_PROVIDER" ]]; then echo "TRANSCRIPTION_PROVIDER=${KEPT_TRANSCRIPTION_PROVIDER}" >> .env; fi
if [[ -n "$COMPOSE_PROFILES" ]]; then
  cat >> .env <<EOF
COMPOSE_PROFILES=${COMPOSE_PROFILES}
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
BEDE_APP_DB_PASSWORD=${BEDE_APP_DB_PASSWORD}
BEDE_BACKUP_DB_PASSWORD=${BEDE_BACKUP_DB_PASSWORD}
MIGRATOR_DATABASE_URL=${MIGRATOR_DATABASE_URL}
EOF
fi
# Written only when the choice differs from the code default, as the browser
# wizard does: silence means Practice Coach on, Curriculum Intelligence off.
if [[ "$PRACTICE_COACH" == "n" ]]; then echo "PRACTICE_COACH_ENABLED=false" >> .env; fi
if [[ "$CURRICULUM" == "y" ]]; then echo "CURRICULUM_ENGINE_ENABLED=true" >> .env; fi
# Written only on yes. The API refuses this setting on uvloop, so the loop
# line travels with it (homeschool-api/core/offline_boundary.py).
if [[ "$PRIVATE" == "y" ]]; then printf 'BEDE_OFFLINE_INSTALLATION=true\nUVICORN_LOOP=asyncio\n' >> .env; fi
# Accepted student instruction is independent of the optional institutional
# engine. Preserve an explicit operator override when running setup again.
GRADE8_CURRICULUM="$(prior_value BEDE_GRADE8_CURRICULUM_ENABLED "$PRIOR_ENV")"
printf 'BEDE_GRADE8_CURRICULUM_ENABLED=%s\n' "${GRADE8_CURRICULUM:-true}" >> .env
# Keep the family's other settings from the .env being replaced (anything the
# installer does not ask about or write itself: an added mail key, a custom
# port, a sandbox PIN). Settings this run decided are never carried over, so a
# changed answer is not undone.
if [[ -n "$PRIOR_ENV" && -f "$PRIOR_ENV" ]]; then
  KEPT=0
  while IFS= read -r line; do
    [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue
    key="${line%%=*}"
    # TRANSCRIPTION_PROVIDER is decided above (only "local" is kept), and the
    # public demo's deployment marker is never carried into an install: it is
    # set in render.yaml alone (docs/DECISIONS.md entry 46).
    case "$key" in
      ANTHROPIC_API_KEY|OPENAI_API_KEY|MISTRAL_API_KEY|BEDE_ADAPTER_ORDER|BEDE_FORCE_ADAPTER|LOCAL_LLM_BASE_URL|LOCAL_LLM_MODEL|\
      COMPOSE_PROFILES|POSTGRES_PASSWORD|BEDE_APP_DB_PASSWORD|BEDE_BACKUP_DB_PASSWORD|MIGRATOR_DATABASE_URL|DATABASE_URL|TTS_PROVIDER|PRACTICE_COACH_ENABLED|\
      CURRICULUM_ENGINE_ENABLED|BEDE_GRADE8_CURRICULUM_ENABLED|RETAIN_MASTERY_PROFILES|CORS_ORIGINS|\
      TRANSCRIPTION_PROVIDER|BEDE_DEPLOYMENT|BEDE_OFFLINE_INSTALLATION|UVICORN_LOOP) continue ;;
    esac
    grep -q "^${key}=" .env && continue
    if [[ "$KEPT" -eq 0 ]]; then printf '\n# Kept from your previous .env\n' >> .env; fi
    printf '%s\n' "$line" >> .env
    KEPT=$((KEPT + 1))
  done < "$PRIOR_ENV"
  [[ "$KEPT" -eq 0 ]] || success "Kept $KEPT other setting(s) from your previous .env"
fi
chmod 600 .env
success ".env written (mode 600 — only readable by you)"
rm -f "$PAUSE_STATE"   # setup completed: the paused record is no longer needed
docker image rm bede-setup-wizard >/dev/null 2>&1 || true   # the setup check's own image; rebuilt if setup runs again

# ── Start services ────────────────────────────────────────────────────────────
blank
echo -e "${BOLD}Starting Bede...${RESET}"
docker compose up -d --build

# ── Wait for health ───────────────────────────────────────────────────────────
blank
info "Waiting for the API to become healthy (up to 90 s)..."
DEADLINE=$((SECONDS + 90))
until curl -skf https://localhost/api/health >/dev/null 2>&1; do
  if [[ $SECONDS -ge $DEADLINE ]]; then
    warn "API did not respond in time. Check logs with: make logs"
    break
  fi
  printf "."
  sleep 2
done
echo ""

BEDE_READY="n"
if curl -skf https://localhost/api/health >/dev/null 2>&1; then
  BEDE_READY="y"
  success "API is healthy!"
fi

# ── Done ──────────────────────────────────────────────────────────────────────
blank
if [[ "$BEDE_READY" == "y" ]]; then
  echo -e "${BOLD}${GREEN}══════════════════════════════════════════${RESET}"
  echo -e "${BOLD}${GREEN}  Bede is running!${RESET}"
  echo -e "${BOLD}${GREEN}══════════════════════════════════════════${RESET}"
else
  echo -e "${BOLD}${YELLOW}══════════════════════════════════════════${RESET}"
  echo -e "${BOLD}${YELLOW}  Bede is installed but not answering yet${RESET}"
  echo -e "${BOLD}${YELLOW}══════════════════════════════════════════${RESET}"
  echo "  The first start can take a few minutes. Run 'make status' to check, and"
  echo "  'make logs' if it does not come up. Your settings are saved in .env."
fi
blank
case "$VOICE_STATE" in
  off)       echo "  Speaking is off. Remove TTS_PROVIDER=none from .env and run 'make restart' to restore it." ;;
  local)     echo "  Bede reads aloud with its local voice, on this computer." ;;
  *)         echo "  Bede reads aloud with its local voice, on this computer." ;;
esac
blank
echo "  Open in your browser:  https://localhost"
if [[ -n "$LAN_IP" ]]; then
  echo "  From tablets on your network: https://${LAN_IP}"
  echo "  (Run 'make caddy-trust' to install the cert on each tablet — no more warnings)"
fi
echo "  Log in as parent with: PARENT_PASSWORD you just set"
blank
echo "  Useful commands:"
echo "    make status    — check container health"
echo "    make logs      — tail live logs"
echo "    make stop      — shut down"
if [[ -n "$COMPOSE_PROFILES" ]]; then
echo "    make db-backup — back up your local database (do this regularly!)"
fi
echo "    make help      — all available commands"
blank
