#!/usr/bin/env bash
# Switch a local-Postgres install's .env to the no-DDL runtime role.
#
# Before this release the API connected to the local database as `sage`, the
# PostgreSQL image's bootstrap user, which owns the schema. Now only the
# `migrate` service (homeschool-api/core/db_migrate.py) uses `sage`, and the
# API connects as bede_app, which cannot create, alter or drop anything.
#
# This script makes that change to an existing .env, once:
#   - keeps POSTGRES_PASSWORD (the database volume was created with it),
#   - adds BEDE_APP_DB_PASSWORD (generated here, kept on every later run),
#   - adds MIGRATOR_DATABASE_URL (the `sage` connection, for `migrate` only),
#   - points DATABASE_URL (what the API receives) at bede_app.
# No data is touched: the migrator creates the role and its grants on the next
# `docker compose up`, before the API starts.
#
# It changes nothing unless the .env is the standard local-Postgres shape that
# setup.sh and the browser wizard write (COMPOSE_PROFILES=local-db and
# DATABASE_URL=postgresql+asyncpg://sage:<POSTGRES_PASSWORD>@db:5432/bede).
# A managed database, a hand-edited URL, or an .env already switched over is
# left exactly as it is. Safe to run any number of times. Called by
# `make update` and `make db-runtime-role`.
set -euo pipefail

ENV_FILE="${1:-.env}"
[[ -f "$ENV_FILE" ]] || { echo "db-runtime-role: no $ENV_FILE, nothing to do"; exit 0; }

value() {
  # The last assignment wins, as it does for docker compose.
  local line
  line="$(grep -E "^$1=" "$ENV_FILE" | tail -n 1 || true)"
  printf '%s' "${line#*=}"
}

profiles="$(value COMPOSE_PROFILES)"
pg_password="$(value POSTGRES_PASSWORD)"
database_url="$(value DATABASE_URL)"
app_user="$(value BEDE_APP_DB_USER)"
app_user="${app_user:-bede_app}"
app_password="$(value BEDE_APP_DB_PASSWORD)"

case ",$profiles," in
  *,local-db,*) ;;
  *) echo "db-runtime-role: not using local Postgres, $ENV_FILE left unchanged"; exit 0 ;;
esac
[[ -n "$pg_password" ]] || { echo "db-runtime-role: POSTGRES_PASSWORD is empty, $ENV_FILE left unchanged"; exit 0; }

owner_url="postgresql+asyncpg://sage:${pg_password}@db:5432/bede"
if [[ "$database_url" == "postgresql+asyncpg://${app_user}:"*"@db:5432/bede" && -n "$app_password" ]]; then
  echo "db-runtime-role: already using ${app_user}"
  exit 0
fi
if [[ "$database_url" != "$owner_url" ]]; then
  echo "db-runtime-role: DATABASE_URL is not the standard local one, $ENV_FILE left unchanged"
  exit 0
fi

if [[ -z "$app_password" ]]; then
  app_password="$(openssl rand -hex 24)"
fi

tmp="$(mktemp "${ENV_FILE}.XXXXXX")"
chmod 600 "$tmp"
grep -vE '^(DATABASE_URL|MIGRATOR_DATABASE_URL|BEDE_APP_DB_PASSWORD)=' "$ENV_FILE" > "$tmp" || true
{
  echo ""
  echo "# Database roles (scripts/db_runtime_role_env.sh): the API connects as"
  echo "# ${app_user}, which cannot change the schema; only the migrate service uses sage."
  echo "BEDE_APP_DB_PASSWORD=${app_password}"
  echo "MIGRATOR_DATABASE_URL=${owner_url}"
  echo "DATABASE_URL=postgresql+asyncpg://${app_user}:${app_password}@db:5432/bede"
} >> "$tmp"
mv "$tmp" "$ENV_FILE"
chmod 600 "$ENV_FILE"
echo "db-runtime-role: the API now connects as ${app_user}; the migrate service creates it on the next start"
