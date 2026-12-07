#!/usr/bin/env bash
# Double-click: checks that this copy of Bede is a separate sample copy that
# cannot touch a real Bede's records, settings or backups. Prints PASS or
# BLOCKED. Changes nothing: it never stops, removes or edits any container,
# volume, setting or record. Run it before the first backup and again before
# the first restore. See docs/release/BACKUP_RECOVERY_MAC_ACCEPTANCE.md.
set -uo pipefail
cd "$(dirname "$0")/../../.."
FOLDER="$(pwd -P)"
FACTS="$(mktemp -d)"
trap 'rm -rf "$FACTS"' EXIT

say_blocked() {
  echo ""; echo "  BLOCKED"; echo "  $*"; echo ""
  read -rp "Press Enter to close this window..." || true
  exit 1
}

command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 \
  || say_blocked "Docker Desktop is not running. Open it, wait for it to start, then double-click this again."
[[ -f .env ]] || say_blocked "This copy has not been set up yet. Double-click setup-gui in this folder first."

if stat -f %m .env >/dev/null 2>&1; then setup=$(stat -f %m .env); else setup=$(stat -c %Y .env); fi
printf '%s\n%s\n' "$FOLDER" "$setup" > "$FACTS/folder.txt"
COMPOSE_PROFILES=local-db,backup,locuto docker compose config --format json > "$FACTS/compose.json" 2>/dev/null \
  || say_blocked "Docker could not read this copy's settings."
docker ps -a --format '{{json .}}' > "$FACTS/ps.txt"
docker volume ls --format '{{.Name}}' > "$FACTS/volumes.txt"

digest() { # the MASTER_SECRET line of a .env, as a SHA-256; the secret itself is never copied
  local line; line=$(grep -E '^MASTER_SECRET=' "$1" 2>/dev/null | head -n1)
  [[ -n "$line" ]] || return 0
  if command -v shasum >/dev/null 2>&1; then printf '%s' "$line" | shasum -a 256 | awk '{print $1}'
  else printf '%s' "$line" | sha256sum | awk '{print $1}'; fi
}
{
  printf '%s\t%s\n' "$FOLDER" "$(digest .env)"
  docker ps -a --format '{{.Label "com.docker.compose.project.working_dir"}}' | sort -u | while read -r dir; do
    [[ -n "$dir" && "$dir" != "$FOLDER" && -f "$dir/.env" ]] && printf '%s\t%s\n' "$dir" "$(digest "$dir/.env")"
  done
} > "$FACTS/digests.txt"

: > "$FACTS/drives.txt"
for drive in /Volumes/* /media/* /media/*/* /run/media/*/*; do
  [[ -d "$drive/Bede backups" ]] || continue
  for f in "$drive/Bede backups"/bede-backup-*.enc; do
    name=$(basename "$f")
    [[ "$name" == *.settings.enc || ! -e "$f" ]] && continue
    stamp=$(echo "$name" | sed -n 's/^bede-backup-\([0-9]\{8\}-[0-9]\{6\}\).*/\1/p')
    [[ -n "$stamp" ]] && printf '%s\t%s\n' "$(basename "$drive")" "$stamp" >> "$FACTS/drives.txt"
  done
done

cp scripts/backup_wizard/acceptance/preflight.py "$FACTS/preflight.py"
echo ""
echo "  Checking this sample copy of Bede..."
# Run in this copy's own Bede image (which has Python), with the facts read-only.
docker compose run --rm --no-deps -T -v "$FACTS:/in:ro" --entrypoint python3 api /in/preflight.py /in \
  | tee acceptance-preflight.txt
status=${PIPESTATUS[0]}
echo ""
echo "  (Saved in acceptance-preflight.txt in this folder.)"
read -rp "Press Enter to close this window..." || true
exit "$status"
