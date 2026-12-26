#!/usr/bin/env bash
# Stores PARENT_PASSWORD, CHILD_PIN and SANDBOX_PIN in .env as one-way hashes.
# Never stops a start: an .env it cannot convert is reported and left as it was.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="${1:-.env}"
[ -f "$env_file" ] || exit 0
if python3 -c '' >/dev/null 2>&1 && python3 "$here/../homeschool-api/core/env_secret.py" "$env_file"; then
  exit 0
fi
echo "⚠️  Sign-in secrets in $env_file are still readable: they could not be stored as hashes (Python 3 is needed)." >&2
