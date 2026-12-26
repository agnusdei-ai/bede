#!/usr/bin/env bash
# Is the disk that holds Bede's secrets encrypted? Records the answer in .env
# (the admin status page shows it). When it is not, a person at a terminal must
# either turn encryption on or sign a waiver to continue. Where no one can
# answer (no terminal), it warns and records that no waiver was signed.
env_file="${1:-.env}"
[ -f "$env_file" ] || exit 0
folder="$(cd "$(dirname "$env_file")" && pwd)"
waivers="$folder/waivers"

state=unknown
case "$(uname -s)" in
  Darwin)
    case "$(fdesetup isactive 2>/dev/null)" in true) state=on ;; false) state=off ;; esac ;;
  Linux)
    source_dev="$(findmnt -no SOURCE -T "$folder" 2>/dev/null | sed 's/\[.*//')"
    if [ -n "$source_dev" ]; then
      types="$(lsblk -nso TYPE "$source_dev" 2>/dev/null)"
      if printf '%s\n' "$types" | grep -q crypt; then state=on; elif [ -n "$types" ]; then state=off; fi
    fi ;;
esac

record() {  # key value: replace that line only, keeping the file's permissions
  local rest
  rest="$(grep -v "^$1=" "$env_file" || true)"
  printf '%s\n%s=%s\n' "$rest" "$1" "$2" > "$env_file"
}

waiver_at=""
latest="$(ls -1 "$waivers"/encryption-waiver-*.txt 2>/dev/null | tail -1)"
[ -n "$latest" ] && waiver_at="$(sed -n 's/^Signed at: //p' "$latest")"

if [ "$state" != on ] && [ -z "$waiver_at" ]; then
  echo "" >&2
  if [ "$state" = off ]; then
    echo "⚠️  This computer's disk is NOT encrypted." >&2
  else
    echo "⚠️  Bede could not confirm that this computer's disk is encrypted." >&2
  fi
  echo "    Bede keeps sign-in hashes and encryption keys here. Turn on FileVault (Mac)," >&2
  echo "    BitLocker (Windows) or LUKS (Linux), then start Bede again." >&2
  if [ -t 0 ]; then
    echo "    To continue without it you must sign a waiver (docs/ENCRYPTION_WAIVER.md)." >&2
    printf '\n    Sign the waiver now? Type WAIVE to continue, anything else to stop: ' >&2
    read -r answer
    [ "$answer" = WAIVE ] || exit 1
    printf '    Your full name: ' >&2; read -r name
    printf '    Organization or family: ' >&2; read -r org
    printf '    Why this computer does not need an encrypted disk: ' >&2; read -r reason
    if [ -z "$name" ] || [ "${#reason}" -lt 20 ]; then
      echo "    A name and a reason of at least 20 characters are needed." >&2
      exit 1
    fi
    waiver_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    mkdir -p "$waivers" && chmod 700 "$waivers"
    file="$waivers/encryption-waiver-$(date -u +%Y%m%d-%H%M%S).txt"
    {
      echo "Bede disk encryption waiver (draft wording, pending legal review)"
      echo "Signed at: $waiver_at"
      echo "Name: $name"
      echo "Organization: $org"
      echo "Disk encryption found: $state"
      echo "Reason: $reason"
      echo "I understand that anyone who obtains this computer or its disk could read"
      echo "Bede's configuration, and I accept that risk for this installation."
    } > "$file"
    chmod 600 "$file"
    echo "    Saved: $file — send a copy to Bede. Nothing is sent automatically." >&2
  else
    echo "    No waiver has been signed." >&2
  fi
fi

record BEDE_DISK_ENCRYPTION "$state"
record BEDE_ENCRYPTION_WAIVER_AT "$waiver_at"
