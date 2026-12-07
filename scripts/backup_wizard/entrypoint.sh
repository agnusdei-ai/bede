#!/bin/sh
# The container runs as the person's own user id (backup-setup.sh passes
# --user), so the backup files are theirs. Postgres's initdb, used for the
# restore check, refuses an id with no account name; nss_wrapper (shipped in
# the postgres image for exactly this) supplies one without touching /etc.
set -e
if ! getent passwd "$(id -u)" >/dev/null 2>&1; then
  wrapper=$(find /usr/lib -name 'libnss_wrapper.so' 2>/dev/null | head -n 1)
  if [ -n "$wrapper" ]; then
    echo "bede:x:$(id -u):$(id -g):Bede backups:/tmp:/bin/false" > /tmp/passwd
    echo "bede:x:$(id -g):" > /tmp/group
    export LD_PRELOAD="$wrapper" NSS_WRAPPER_PASSWD=/tmp/passwd NSS_WRAPPER_GROUP=/tmp/group
  fi
fi
export HOME=/tmp
# Any arguments run instead of the wizard (CI checks initdb works this way).
if [ "$#" -gt 0 ]; then exec "$@"; fi
exec python3 /app/scripts/backup_wizard/wizard.py
