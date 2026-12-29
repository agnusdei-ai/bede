#!/usr/bin/env bash
# Scan every container image an installer will download for known malware.
#   scan_images.sh IMAGE_DIGESTS ARCH
# Each image is fetched by its exact digest, as a family's Mac does, and its
# files are unpacked but never run. Fails if anything is found, if a file is too
# big to scan, or if the scanner does not catch the standard harmless test file.
# It finds known malware only. It is not a proof that software is safe.
set -euo pipefail
[[ $# -eq 2 && -s "$1" && ( "$2" == arm64 || "$2" == amd64 ) ]] || { echo "Usage: scan_images.sh IMAGE_DIGESTS ARCH" >&2; exit 2; }
list="$1"; arch="$2"
work="$(mktemp -d)"
trap 'sudo rm -rf -- "$work"' EXIT
scan() { sudo clamscan --recursive --infected --no-summary --alert-exceeds-max=yes --alert-encrypted-archive=yes --cross-fs=no \
  --max-filesize=2000M --max-scansize=4000M --max-scantime=0 --max-files=0 --max-recursion=30 "$1"; }

# The EICAR test text, put together here so the repository never holds it.
mkdir "$work/check"
printf '%s%s' 'X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-' 'ANTIVIRUS-TEST-FILE!$H+H*' > "$work/check/test.txt"
status=0; scan "$work/check" >/dev/null || status=$?
[[ "$status" == 1 ]] || { echo "::error::The malware scanner did not catch its own test file (exit $status)"; exit 1; }

count=0
while read -r image digest extra || [[ -n "${image:-}" ]]; do
  [[ -z "${extra:-}" && "$digest" =~ ^sha256:[0-9a-f]{64}$ && "$image" =~ ^[a-z0-9./:_-]+$ ]] || { echo "::error::Unreadable image line"; exit 1; }
  exact="${image%:*}@$digest"
  echo "Scanning $exact"
  docker pull --quiet --platform "linux/$arch" "$exact" >/dev/null
  box="$(docker create --platform "linux/$arch" "$exact" none)"
  mkdir "$work/files"
  docker export "$box" | sudo tar -x -C "$work/files" --no-same-permissions
  docker rm "$box" >/dev/null
  status=0; scan "$work/files" || status=$?
  [[ "$status" == 0 ]] || { echo "::error::Malware scan failed for $exact (exit $status)"; exit 1; }
  sudo rm -rf -- "$work/files"
  docker image rm --force "$exact" >/dev/null 2>&1 || true
  count=$((count + 1))
done < "$list"
[[ "$count" == 7 ]] || { echo "::error::Expected 7 images, scanned $count"; exit 1; }
echo "No known malware found in $count images."
