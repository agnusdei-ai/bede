#!/usr/bin/env bash
# Scan every part of Bede's own Mac engine (packaging/bundle/engine.lock) for
# known malware, the exact files a Mac downloads. Same scanner and limits as
# scan_images.sh. It finds known malware only.
set -euo pipefail
[[ $# -eq 1 && ( "$1" == arm64 || "$1" == amd64 ) ]] || { echo "Usage: scan_engine.sh ARCH" >&2; exit 2; }
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"; loop=""
trap 'sudo umount "$work/disk" 2>/dev/null || true; [[ -z "$loop" ]] || sudo losetup -d "$loop"; sudo rm -rf -- "$work"' EXIT
scan() { sudo clamscan --recursive --infected --no-summary --alert-exceeds-max=yes --alert-encrypted-archive=yes --cross-fs=no \
  --max-filesize=2000M --max-scansize=4000M --max-scantime=0 --max-files=0 --max-recursion=30 "$1"; }
mkdir "$work/check" "$work/disk"
printf '%s%s' 'X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-' 'ANTIVIRUS-TEST-FILE!$H+H*' > "$work/check/test.txt"
status=0; scan "$work/check" >/dev/null || status=$?
[[ "$status" == 1 ]] || { echo "::error::The malware scanner did not catch its own test file (exit $status)"; exit 1; }
bash "$root/packaging/bundle/bede-engine.sh" fetch "$work/parts" "$1"
# The disk image is unpacked and its files scanned one by one, never run.
gunzip -c "$work/parts/image.raw.gz" > "$work/disk.raw"
rm "$work/parts/image.raw.gz"
scan "$work/parts" || { echo "::error::Malware scan failed for the engine's programs"; exit 1; }
loop="$(sudo losetup --find --show --partscan --read-only "$work/disk.raw")"
sudo udevadm settle
found=0
for part in "$loop"p*; do
  sudo mount -o ro,noload "$part" "$work/disk" 2>/dev/null || sudo mount -o ro "$part" "$work/disk" 2>/dev/null || continue
  found=$((found + 1))
  scan "$work/disk" || { echo "::error::Malware scan failed for $part of the engine's disk image"; exit 1; }
  [[ ! -x "$work/disk/usr/bin/dockerd" ]] || engine=yes
  sudo umount "$work/disk"
done
[[ "$found" -ge 1 && "${engine:-}" == yes ]] || { echo "::error::Docker Engine was not found in the disk image, so it was not scanned"; exit 1; }
echo "No known malware found in the engine's five parts ($1)."
