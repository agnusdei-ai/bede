#!/usr/bin/env bash
# Replay a plain-SQL dump (on stdin) into the local Postgres database as the
# database owner. Used by `make db-restore` and scripts/campus_backup.py; any
# arguments are passed on to psql. Run from the directory that holds
# docker-compose.yml. The caller runs the migrator afterwards, which puts back
# every grant this install's own database users need.
#
# A dump carries the grants of the install it came from: `GRANT ... TO
# bede_backup`, `ALTER DEFAULT PRIVILEGES ... TO bede_app`, and so on. On an
# install that has no such user (an older one, one whose .env the conversion
# leaves alone, or one that names its users differently) each of those lines
# is an error, and a restore run with ON_ERROR_STOP in one transaction
# (campus_backup.py) aborts completely. So those lines are left out here, and
# only those: a grant, revoke or default-privilege line naming a role this
# database does not have. Nothing is lost by it. A grant cannot be held by a
# role that does not exist, and the migrator that runs next grants the
# install's own users what they need. Table data (between `COPY ... FROM
# stdin;` and `\.`) is passed through untouched, whatever it contains.
set -euo pipefail

roles="$(docker compose exec -T db psql -X -U sage -d bede -At \
  -c 'SELECT rolname FROM pg_roles' </dev/null)"

BEDE_RESTORE_ROLES="$roles" awk '
BEGIN {
  n = split(ENVIRON["BEDE_RESTORE_ROLES"], list, "\n")
  for (i = 1; i <= n; i++) if (list[i] != "") have[list[i]] = 1
  have["PUBLIC"] = 1   # unquoted PUBLIC is the pseudo-role, never a missing user
  skipped = 0
}
# An identifier as pg_dump writes it: bare, or "double quoted" with "" inside.
function unquote(id) {
  if (substr(id, 1, 1) == "\"") {
    id = substr(id, 2, length(id) - 2)
    gsub(/""/, "\"", id)
  }
  return id
}
function missing(id) { return !(unquote(id) in have) }
in_copy {
  print
  if ($0 == "\\.") in_copy = 0
  next
}
/^COPY .* FROM stdin;$/ { in_copy = 1; print; next }
/^(GRANT|REVOKE|ALTER DEFAULT PRIVILEGES) .*;$/ {
  line = $0
  sub(/ WITH GRANT OPTION;$/, ";", line)
  drop = 0
  # The grantee: the last word, after TO (grant) or FROM (revoke).
  if (match(line, / (TO|FROM) ("([^"]|"")+"|[^ ";]+);$/)) {
    who = substr(line, RSTART, RLENGTH - 1)
    sub(/^ (TO|FROM) /, "", who)
    if (missing(who)) drop = 1
  }
  # ALTER DEFAULT PRIVILEGES FOR ROLE <owner> names a second role.
  if (match(line, /^ALTER DEFAULT PRIVILEGES FOR ROLE ("([^"]|"")+"|[^ ";]+) /)) {
    who = substr(line, 35, RLENGTH - 35)
    if (missing(who)) drop = 1
  }
  if (drop) { skipped++; next }
}
{ print }
END {
  if (skipped > 0)
    printf "db-restore: left out %d grant line(s) for database users this install does not have; the migrator sets the grants this install needs\n", skipped > "/dev/stderr"
}
' | docker compose exec -T db psql -U sage -d bede "$@"
