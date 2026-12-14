#!/usr/bin/env bash
# Opens the one-time page where the parent or school administrator sets up, or
# gets back into, their sign-in. Runs on the computer that runs Bede.
#   --first-time   only if nobody has set up sign-in yet (used after setup)
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

first_time=false
[ "${1:-}" = "--first-time" ] && first_time=true

say() { printf '%s\n' "$*"; }
if ! docker info >/dev/null 2>&1; then
  say "Docker is not running. Open Docker Desktop, wait until it has started, then try again."
  exit 1
fi

if [ "$first_time" = false ]; then
  say "This lets the grown-up in charge of Bede choose a new PIN and sign-in."
  printf 'Is that you? Type yes and press Enter: '
  read -r answer
  case "$answer" in y|Y|yes|Yes|YES) ;; *) say "Nothing was changed."; exit 0 ;; esac
fi

if [ "$first_time" = true ]; then
  out="$(docker compose exec -T api python -m scripts.adult_enrol_link --if-needed 2>/dev/null)"; status=$?
else
  out="$(docker compose exec -T api python -m scripts.adult_enrol_link 2>/dev/null)"; status=$?
fi
if [ "$status" -ne 0 ]; then
  say "Bede is not running yet. Start Bede, wait a minute, then try again."
  exit 1
fi
url="$(printf '%s\n' "$out" | grep -Eo 'https?://[^ ]+/adult-enroll#[^ ]+' | tail -1)"
[ -n "$url" ] || exit 0

say "Opening the sign-in page in your browser. It works once, for 30 minutes."
if command -v open >/dev/null 2>&1; then open "$url"
elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$url" >/dev/null 2>&1
else say "Open this address on this computer: $url"
fi
