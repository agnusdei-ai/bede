#!/usr/bin/env bash
# Bede's backup setup, started by backup-setup.command (macOS) or
# backup-setup.sh (Linux) at the top of the Bede folder. Opens four short
# pages in the browser; see scripts/backup_wizard/wizard.py.
#
#   ./backup-setup.sh                      drives and folders found on this computer
#   ./backup-setup.sh --folder /some/path  also offer this folder
#   ./backup-setup.sh --recover            go straight to getting records back
#
# Getting records back stays reachable when Bede's app or database cannot
# start: the tool then opens in recovery mode (BEDE_MODE=recover). While it
# replaces records it asks this script, by its exit code, to stop Bede's app
# (10), to run the migrator and start the app again (11), or to have the
# running app open every saved learner plan (12), then is started
# again and carries on from its journal (backups/.recovery.json).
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
MODE=""
REASON=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --folder) [[ $# -ge 2 ]] || fail "--folder needs a folder"; EXTRA+=("$2"); shift 2 ;;
    --recover) MODE=recover; shift ;;
    *) fail "Unknown option: $1" ;;
  esac
done

command -v docker >/dev/null 2>&1 || fail "Docker is not installed."
docker info >/dev/null 2>&1 || fail "Docker is not running. Open Docker Desktop, wait for it to start, then try again."
[[ -f .env ]] || fail "Bede is not set up on this computer yet. Run Bede Setup first (to get records back onto a new computer, set Bede up there, then run this again)."
if ! grep -Eq '^COMPOSE_PROFILES=.*local-db' .env; then
  fail "Bede keeps its records in your organization's database, whose provider handles backups. There is nothing to set up here."
fi

db_running() { [[ -n "$(docker compose ps -q --status running db 2>/dev/null)" ]]; }
if ! db_running; then
  # Only the database is started, nothing else of Bede's.
  info "Starting Bede's database..."
  docker compose up -d db >/dev/null 2>&1 </dev/null || true
  for _ in $(seq 30); do db_running && break; sleep 2; done
fi
if ! db_running; then
  MODE=recover; REASON=no_database
else
  # The read-only backup user and the status table the parent page reads are
  # made by Bede's own migrator, as `make db-backup` does first.
  bash scripts/db_runtime_role_env.sh .env >/dev/null </dev/null || true
  if ! docker compose run --rm -T migrate >/dev/null </dev/null; then
    MODE=recover; REASON=no_app
  fi
fi

# An earlier attempt to bring records back that stopped part way: Bede's app
# must be stopped before the tool finishes or undoes it.
RESUME=0
if [[ -f backups/.recovery.json ]] && grep -Eq '"state": "(confirmed|swapping|replaced|rollback_needed)"' backups/.recovery.json; then
  info "Finishing an earlier attempt to bring records back..."
  docker compose stop api >/dev/null 2>&1 </dev/null || true
  MODE=recover; RESUME=1
fi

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

run_tool() {
  local name="bede-backup-setup-$$-$1" free="" network=""
  if db_running; then
    # Free space where the database keeps its files, for the recovery check.
    free=$(docker compose exec -T db sh -c 'df -Pk "$PGDATA" | awk "NR==2{print \$4*1024}"' 2>/dev/null </dev/null || true)
    network=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' \
      "$(docker compose ps -q db)" | awk '{print $1}')
  fi
  docker create --name "$name" --rm -p 127.0.0.1:8766:8766 \
    --read-only --tmpfs /tmp:size=64m --tmpfs /run:size=8m -v /work \
    --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" \
    -e BEDE_DESTINATIONS="$DEST_ENV" -e BEDE_LIVE_PGHOST=db \
    -e BEDE_REMOVABLE_ROOTS="$ROOTS" -e BEDE_REMOVABLE_EXCLUDE="$EXCLUDE" \
    -e BEDE_MODE="$MODE" -e BEDE_RECOVER_REASON="$REASON" -e BEDE_RECOVERY_RESUME="$RESUME" \
    -e BEDE_DB_FREE_BYTES="$free" \
    -v "$(pwd)":/bede "${MOUNTS[@]+"${MOUNTS[@]}"}" \
    bede-backup-wizard >/dev/null
  [[ -n "$network" ]] && docker network connect "$network" "$name"
  local status=0
  docker start -a "$name" || status=$?
  return "$status"
}

if [[ "$RESUME" != 1 ]]; then
  (
    sleep 2
    page="http://localhost:8766"
    if command -v open >/dev/null 2>&1; then open "$page"
    elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$page"
    else echo "  Open this yourself: $page"; fi
  ) &
fi

MARK=$(mktemp)
STATUS=0
for round in 1 2 3 4 5 6 7 8 9 10; do
  STATUS=0
  run_tool "$round" || STATUS=$?
  case "$STATUS" in
    10) info "Stopping Bede while your records are replaced..."
        docker compose stop api >/dev/null 2>&1 </dev/null || true
        RESUME=1 ;;
    11) info "Starting Bede again..."
        bash scripts/db_runtime_role_env.sh .env >/dev/null </dev/null || true
        docker compose run --rm -T migrate >/dev/null </dev/null || true
        docker compose up -d api >/dev/null 2>&1 </dev/null || true
        RESUME=1 ;;
    12) info "Checking that Bede opens your records..."
        # Bede's own code, in its running app container, opens every saved
        # learner plan (read-only, counts only). No report means the check fails.
        rm -f backups/.recovery-readback.json backups/.recovery-readback.json.tmp
        for _ in $(seq 30); do
          [[ -n "$(docker compose ps -q --status running api 2>/dev/null)" ]] && break; sleep 2
        done
        if docker compose exec -T api python scripts/recovery_readback.py \
             > backups/.recovery-readback.json.tmp 2>/dev/null </dev/null \
           || grep -q '^BEDE-READBACK ' backups/.recovery-readback.json.tmp 2>/dev/null; then
          mv backups/.recovery-readback.json.tmp backups/.recovery-readback.json
        fi
        rm -f backups/.recovery-readback.json.tmp
        RESUME=1 ;;
    *) break ;;
  esac
done
docker image rm bede-backup-wizard >/dev/null 2>&1 || true

RECOVERED=0
[[ -f backups/.recovery.json && backups/.recovery.json -nt "$MARK" ]] && RECOVERED=1
rm -f "$MARK"
if [[ ( "$MODE" == recover || "$RECOVERED" == 1 ) && ( "$STATUS" == 0 || "$STATUS" == 3 ) ]]; then
  echo -e "${GREEN}✓  Finished. The page in your browser says what happened.${RESET}"
  read -rp "Press Enter to close this window..." || true
  exit 0
fi
case "$STATUS" in
  0) echo -e "${GREEN}✓  Backup setup finished.${RESET}" ;;
  3) info "Backup setup incomplete. Run backup-setup again when you're ready." ;;
  *) fail "Backup setup stopped unexpectedly (code $STATUS)." ;;
esac
read -rp "Press Enter to close this window..." || true
