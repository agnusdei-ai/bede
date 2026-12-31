#!/usr/bin/env bash
# Bring a local-Postgres install's .env up to the current database roles.
#
# Three database users, each used by one thing:
#   sage         owns the schema; only the one-shot `migrate` service uses it
#   bede_app     what the API connects as; reads and writes rows, no DDL
#   bede_backup  what backups connect as (the `backup` service); reads only
# The migrator (homeschool-api/core/db_migrate.py) creates bede_app and
# bede_backup on every start, before the API, from the passwords in .env.
#
# This script adds whatever an older .env is missing, once, and is run before
# every start: by `make start`, `make restart`, `make update`, `make
# db-backup`, `make db-restore` and the operator bundle's start.sh. The setup
# wizard and setup.sh write the current shape themselves. It:
#   - keeps POSTGRES_PASSWORD (the database volume was created with it),
#   - keeps BEDE_APP_DB_PASSWORD and BEDE_BACKUP_DB_PASSWORD once they exist,
#     and generates whichever is missing,
#   - writes MIGRATOR_DATABASE_URL (the `sage` connection, for `migrate` only),
#   - points DATABASE_URL (what the API receives) at bede_app.
# No data is touched.
#
# Two older shapes are converted: an install from before the API had its own
# user (DATABASE_URL is the `sage` connection), and one from before the backup
# user existed (DATABASE_URL is already bede_app). Anything else (a managed
# database, a hand-edited URL) is left exactly as it is, except that a hosted
# database gets BEDE_DATABASE_INTERNAL=false, once. Safe to run any
# number of times; an .env that is already current is not rewritten.
set -euo pipefail

ENV_FILE="${1:-.env}"
[[ -f "$ENV_FILE" ]] || { echo "db-roles: no $ENV_FILE, nothing to do"; exit 0; }

value() {
  # The last assignment wins, as it does for docker compose.
  local line
  line="$(grep -E "^$1=" "$ENV_FILE" | tail -n 1 || true)"
  printf '%s' "${line#*=}"
}

profiles="$(value COMPOSE_PROFILES)"
pg_password="$(value POSTGRES_PASSWORD)"
database_url="$(value DATABASE_URL)"
migrator_url="$(value MIGRATOR_DATABASE_URL)"
app_user="$(value BEDE_APP_DB_USER)"
app_user="${app_user:-bede_app}"
app_password="$(value BEDE_APP_DB_PASSWORD)"
backup_user="$(value BEDE_BACKUP_DB_USER)"
backup_user="${backup_user:-bede_backup}"
backup_password="$(value BEDE_BACKUP_DB_PASSWORD)"

case ",$profiles," in
  *,local-db,*) ;;
  *)
    # A hosted database is outside this computer, so the database network
    # needs its way out (docker-compose.yml's `data`). An .env from before the
    # networks were walled off says nothing about it.
    host="${database_url##*@}"; host="${host%%[/?]*}"; host="${host%%:*}"
    if [[ "$database_url" == *@* && "$host" == *.* ]] && ! grep -qE '^BEDE_DATABASE_INTERNAL=' "$ENV_FILE"; then
      [[ -z "$(tail -c1 "$ENV_FILE")" ]] || echo >> "$ENV_FILE"
      echo "BEDE_DATABASE_INTERNAL=false" >> "$ENV_FILE"
      echo "db-roles: the database is hosted elsewhere, so Bede may reach it"
      exit 0
    fi
    echo "db-roles: not using local Postgres, $ENV_FILE left unchanged"; exit 0 ;;
esac
[[ -n "$pg_password" ]] || { echo "db-roles: POSTGRES_PASSWORD is empty, $ENV_FILE left unchanged"; exit 0; }

owner_url="postgresql+asyncpg://sage:${pg_password}@db:5432/bede"
app_url() { printf 'postgresql+asyncpg://%s:%s@db:5432/bede' "$app_user" "$1"; }

if [[ "$database_url" == "$owner_url" ]]; then
  : # The API still connects as sage: give it bede_app.
elif [[ -n "$app_password" && "$database_url" == "$(app_url "$app_password")" \
        && ( -z "$migrator_url" || "$migrator_url" == "$owner_url" ) ]]; then
  if [[ -n "$backup_password" && "$migrator_url" == "$owner_url" ]]; then
    echo "db-roles: already using ${app_user} and ${backup_user}"
    exit 0
  fi
else
  echo "db-roles: DATABASE_URL is not the standard local one, $ENV_FILE left unchanged"
  exit 0
fi

[[ -n "$app_password" ]] || app_password="$(openssl rand -hex 24)"
[[ -n "$backup_password" ]] || backup_password="$(openssl rand -hex 24)"

tmp="$(mktemp "${ENV_FILE}.XXXXXX")"
chmod 600 "$tmp"
grep -vE '^(DATABASE_URL|MIGRATOR_DATABASE_URL|BEDE_APP_DB_PASSWORD|BEDE_BACKUP_DB_PASSWORD)=' \
  "$ENV_FILE" > "$tmp" || true
{
  echo ""
  echo "# Database users (scripts/db_runtime_role_env.sh): the API connects as"
  echo "# ${app_user} (no schema rights), backups as ${backup_user} (read-only), and"
  echo "# only the migrate service uses sage."
  echo "BEDE_APP_DB_PASSWORD=${app_password}"
  echo "BEDE_BACKUP_DB_PASSWORD=${backup_password}"
  echo "MIGRATOR_DATABASE_URL=${owner_url}"
  echo "DATABASE_URL=$(app_url "$app_password")"
} >> "$tmp"
mv "$tmp" "$ENV_FILE"
chmod 600 "$ENV_FILE"
echo "db-roles: the API connects as ${app_user} and backups as ${backup_user}; the migrate service creates them on this start"
