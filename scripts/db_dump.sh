#!/usr/bin/env bash
# Write a dump of the local Postgres database to stdout. Used by `make
# db-backup` and scripts/campus_backup.py; any arguments are passed on to
# pg_dump. Run from the directory that holds docker-compose.yml and .env.
#
# Normally the dump runs in docker-compose.yml's one-shot `backup` service,
# connected as the read-only backup user (bede_backup, which can read every
# table and change none). First this script brings an older .env up to date
# (scripts/db_runtime_role_env.sh) and runs the migrator, so that user exists
# even on an install that has not been started since the update that added
# it.
#
# A backup that worked before must keep working, so when the read-only user
# cannot be used the dump is taken the way every backup was taken before it
# existed, as the database owner inside the `db` container, with one plain
# note on stderr. That happens when:
#   - there is no BEDE_BACKUP_DB_PASSWORD (an install the conversion leaves
#     alone: a hand-edited DATABASE_URL or MIGRATOR_DATABASE_URL), or
#   - the migrator could not run or refused, so the user may not be set up.
# A dump that fails as the read-only user is NOT retried as the owner: by then
# part of it may already be written, and the caller discards it.
#
# Only the dump reaches stdout; everything else goes to stderr.
set -euo pipefail

ENV_FILE="${BEDE_ENV_FILE:-.env}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

owner_dump() {
  echo "Note: $1 This backup is taken as the database owner, as backups were before." >&2
  shift
  exec docker compose exec -T db pg_dump -U sage -d bede "$@"
}

# A conversion that fails leaves .env as it was, which the check below sees.
bash "$here/db_runtime_role_env.sh" "$ENV_FILE" >&2 </dev/null \
  || echo "db-backup: could not update $ENV_FILE; continuing with it as it is" >&2

env_value() {
  # The last assignment wins, as it does for docker compose.
  local line=""
  [[ -f "$ENV_FILE" ]] && line="$(grep -E "^$1=" "$ENV_FILE" | tail -n 1 || true)"
  printf '%s' "${line#*=}"
}

# docker compose prefers a variable set in the shell over the one in .env.
backup_password="${BEDE_BACKUP_DB_PASSWORD:-$(env_value BEDE_BACKUP_DB_PASSWORD)}"

if [[ -z "$backup_password" ]]; then
  owner_dump "this install has no read-only backup user (no BEDE_BACKUP_DB_PASSWORD)." "$@"
fi
if ! docker compose run --rm -T migrate >&2 </dev/null; then
  owner_dump "the read-only backup user could not be set up (the migrator did not finish)." "$@"
fi
exec docker compose run --rm -T backup "$@"
