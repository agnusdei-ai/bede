#!/usr/bin/env bash
# Bede's backup setup, started by backup-setup.command (macOS) or
# backup-setup.sh (Linux) at the top of the Bede folder. Opens four short
# pages in the browser; see scripts/backup_wizard/wizard.py.
#
#   ./backup-setup.sh                      drives and folders found on this computer
#   ./backup-setup.sh --folder /some/path  also offer this folder
#
# The setup program runs in a short-lived container that can reach Bede's
# database (read-only backup user) and nothing else of Bede's, with the Bede
# folder and each offered drive or folder mounted. It is removed when it ends.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

BOLD='\033[1m'; GREEN='\033[0;32m'; CYAN='\033[0;36m'; RED='\033[0;31m'; RESET='\033[0m'
info() { echo -e "${CYAN}▶  $*${RESET}"; }
fail() { echo -e "${RED}✗  $*${RESET}"; read -rp "Press Enter to close this window..." || true; exit 1; }

echo ""; echo -e "${BOLD}Bede — Backups${RESET}"; echo ""

EXTRA=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --folder) [[ $# -ge 2 ]] || fail "--folder needs a folder"; EXTRA+=("$2"); shift 2 ;;
    *) fail "Unknown option: $1" ;;
  esac
done

command -v docker >/dev/null 2>&1 || fail "Docker is not installed."
docker info >/dev/null 2>&1 || fail "Docker is not running. Open Docker Desktop, wait for it to start, then try again."
[[ -f .env ]] || fail "Bede is not set up on this computer yet. Run Bede Setup first."
if ! grep -Eq '^COMPOSE_PROFILES=.*local-db' .env; then
  fail "Bede keeps its records in your organization's database, whose provider handles backups. There is nothing to set up here."
fi
[[ -n "$(docker compose ps -q --status running db 2>/dev/null)" ]] \
  || fail "Bede's database is not running. Start Bede (make start, or Bede Setup), then try again."

# The read-only backup user and the status table the parent page reads are
# made by Bede's own migrator, as `make db-backup` does first.
bash scripts/db_runtime_role_env.sh .env >/dev/null </dev/null || true
docker compose run --rm -T migrate >/dev/null </dev/null \
  || fail "Bede could not prepare its backup user. Run make start, then try again."

DEST_ENV=""
MOUNTS=()
n=0
add_dest() { # kind label hostpath same_disk
  n=$((n + 1))
  MOUNTS+=(-v "$3:/dest/$n")
  DEST_ENV="${DEST_ENV:+$DEST_ENV;}$1|$2|/dest/$n|$4"
}
EXCLUDE=""
while IFS='|' read -r kind label path same; do
  if [[ "$kind" == "exclude" ]]; then EXCLUDE="${EXCLUDE:+$EXCLUDE|}$label"; continue; fi
  [[ -n "$path" ]] && add_dest "$kind" "$label" "$path" "$same"
done < <(bash scripts/backup_wizard/detect-destinations.sh "$(pwd)")

# Where removable drives appear, shared with the setup program so it sees a
# drive plugged in while its pages are open. On Linux the share is "rslave",
# so a drive mounted later shows through; Docker Desktop on a Mac shares
# /Volumes as it changes.
ROOTS=""
if [[ "$(uname)" == "Darwin" ]]; then
  MOUNTS+=(-v /Volumes:/removable/volumes)
  ROOTS="/removable/volumes|volumes"
else
  for dir in /media /run/media; do
    [[ -d "$dir" ]] || continue
    name=$(basename "$dir")
    MOUNTS+=(--mount "type=bind,source=$dir,target=/removable/$name,bind-propagation=rslave")
    ROOTS="${ROOTS:+$ROOTS;}/removable/$name|mounts"
  done
fi
for folder in "${EXTRA[@]+"${EXTRA[@]}"}"; do
  [[ -d "$folder" ]] || fail "Not a folder: $folder"
  same=0
  [[ "$(df -P "$folder" | awk 'NR==2{print $1}')" == "$(df -P . | awk 'NR==2{print $1}')" ]] && same=1
  add_dest folder "$(basename "$folder" | tr '|;' '  ')" "$(cd "$folder" && pwd)" "$same"
done

info "Preparing backup setup (the first time takes a minute)..."
docker build -q -t bede-backup-wizard -f scripts/backup_wizard/Dockerfile . >/dev/null

DB_CONTAINER=$(docker compose ps -q db)
NETWORK=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$DB_CONTAINER" | awk '{print $1}')
NAME="bede-backup-setup-$$"
docker create --name "$NAME" --rm -p 127.0.0.1:8766:8766 \
  --read-only --tmpfs /tmp:size=64m --tmpfs /run:size=8m -v /work \
  --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" \
  -e BEDE_DESTINATIONS="$DEST_ENV" -e BEDE_LIVE_PGHOST=db \
  -e BEDE_REMOVABLE_ROOTS="$ROOTS" -e BEDE_REMOVABLE_EXCLUDE="$EXCLUDE" \
  -v "$(pwd)":/bede "${MOUNTS[@]+"${MOUNTS[@]}"}" \
  bede-backup-wizard >/dev/null
docker network connect "$NETWORK" "$NAME"

(
  sleep 2
  if command -v open >/dev/null 2>&1; then open "http://localhost:8766"
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "http://localhost:8766"
  else echo "  Open this yourself: http://localhost:8766"; fi
) &

STATUS=0
docker start -a "$NAME" || STATUS=$?
docker image rm bede-backup-wizard >/dev/null 2>&1 || true

case "$STATUS" in
  0) echo -e "${GREEN}✓  Backup setup finished.${RESET}" ;;
  3) info "Backup setup incomplete. Run backup-setup again when you're ready." ;;
  *) fail "Backup setup stopped unexpectedly (code $STATUS)." ;;
esac
read -rp "Press Enter to close this window..." || true
