#!/usr/bin/env bash
# Erase a leased Mac before it goes back, after Bede has been removed.
#
# Bede does not write its own disk wipe. A multi-pass overwrite (the old
# DoD 5220.22-M method) was made for spinning disks and can miss data on an
# SSD. Macs with Apple silicon or a T2 chip encrypt the internal disk in
# hardware, and macOS's own Erase All Content and Settings destroys those
# keys: a cryptographic erase, which NIST SP 800-88 Rev. 2 counts as Purge.
# This tool checks that the Mac can do that and that Bede is gone, writes an
# erasure record to a drive that leaves with the school, then opens Apple's
# Erase Assistant (or, for a managed Mac, tells IT to send EraseDevice).
#
# It erases nothing itself and never takes an administrator password: the
# final step is Apple's, and an administrator approves it there.
#
# Double-click "Erase This Mac for Lease Return.command", or run with:
#   --mode local|mdm   --record-dir DIR   --operator NAME   --confirm SERIAL
# (all four make it ask nothing; used by tests and by IT scripts).
set -euo pipefail
umask 077

mode=""; record_dir=""; operator=""; confirm=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode) mode="${2:-}"; shift 2 ;;
    --record-dir) record_dir="${2:-}"; shift 2 ;;
    --operator) operator="${2:-}"; shift 2 ;;
    --confirm) confirm="${2:-}"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

ui=terminal
if [[ -z "${BEDE_NO_DIALOGS:-}" && -z "$confirm" ]] && command -v osascript >/dev/null 2>&1; then ui=mac; fi
# Text goes to osascript as an argument, never as part of the script.
mac() { local script="$1"; shift; osascript -e 'on run argv' -e "$script" -e 'end run' -- "$@"; }
say() {
  if [[ "$ui" == mac ]]; then
    mac 'display dialog (item 1 of argv) with title "Bede" buttons {"OK"} default button "OK"' "$1" >/dev/null || true
  else
    printf '%s\n' "$1"
  fi
}
stop() { say "$1"; exit "${2:-1}"; }
ask() {
  local answer=""
  if [[ "$ui" == mac ]]; then
    mac 'text returned of (display dialog (item 1 of argv) with title "Bede" default answer "")' "$1" 2>/dev/null || true
  else
    printf '%s ' "$1" >&2; read -r answer || true; printf '%s' "$answer"
  fi
}
pick() {
  # pick PROMPT A B: prints A or B, or nothing if cancelled.
  if [[ "$ui" == mac ]]; then
    mac 'button returned of (display dialog (item 1 of argv) with title "Bede" buttons {"Cancel", item 2 of argv, item 3 of argv} cancel button "Cancel")' "$1" "$2" "$3" 2>/dev/null || true
  else
    local answer=""; printf '%s [%s/%s] ' "$1" "$2" "$3" >&2; read -r answer || true; printf '%s' "$answer"
  fi
}
choose_folder() {
  if [[ "$ui" == mac ]]; then
    mac 'POSIX path of (choose folder with prompt (item 1 of argv))' "$1" 2>/dev/null || true
  else
    local answer=""; printf '%s ' "$1" >&2; read -r answer || true; printf '%s' "$answer"
  fi
}

# 1. This Mac can be cryptographically erased.
[[ "$(uname -s)" == Darwin ]] || stop "This tool only runs on a Mac. Nothing was changed." 2
os_version="$(sw_vers -productVersion)"
[[ "${os_version%%.*}" -ge 12 ]] 2>/dev/null || stop "This Mac runs macOS $os_version. Erase All Content and Settings needs macOS 12 or later. Update macOS, then run this again. Nothing was changed." 2
chip=""
if [[ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" == 1 ]]; then
  chip="Apple silicon"
elif system_profiler SPiBridgeDataType 2>/dev/null | grep -q 'T2'; then
  chip="Intel with Apple T2 Security Chip"
else
  stop "This Mac has neither Apple silicon nor a T2 chip, so macOS cannot erase it by destroying its encryption keys. Ask your IT team to erase it under NIST SP 800-88 before it goes back. Nothing was changed." 2
fi
serial="$(ioreg -rd1 -c IOPlatformExpertDevice 2>/dev/null | sed -n 's/.*"IOPlatformSerialNumber" = "\(.*\)".*/\1/p' | head -n1)"
[[ -n "$serial" ]] || stop "Bede couldn't read this Mac's serial number, so it stopped. Nothing was changed." 1
model="$(sysctl -n hw.model 2>/dev/null || echo unknown)"

# 2. Bede has already been removed.
support="$HOME/Library/Application Support/Bede"
installs=""
if [[ -d "$support" ]]; then
  installs="$(find "$support" -maxdepth 4 -type d -name bede-operator 2>/dev/null | head -n1 || true)"
fi
[[ -z "$installs" ]] || stop "Bede is still installed on this Mac. Remove it first with the Bede installer's Remove button, then run this again. Nothing was changed." 2
# Bede's own engine holds its records; removing the last Bede removes it.
[[ ! -e "${BEDE_ENGINE_HOME:-$HOME/.bede-engine}" ]] || stop "The engine Bede runs on, and any records in it, are still on this Mac. Remove Bede first with the Bede installer's Remove button, then run this again. Nothing was changed." 2
docker_check="Docker not installed"
if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    left="$( { docker ps -a --filter 'label=com.docker.compose.project' --format '{{.Label "com.docker.compose.project"}}'; \
               docker volume ls --filter 'label=com.docker.compose.project' --format '{{.Label "com.docker.compose.project"}}'; } 2>/dev/null \
             | grep -E '^bede' | head -n1 || true)"
    [[ -z "$left" ]] || stop "Some of Bede's containers or stored records are still in Docker. Remove Bede first with the Bede installer's Remove button, then run this again. Nothing was changed." 2
    docker_check="No Bede containers or volumes found"
  else
    docker_check="Docker not running; the erase removes its data regardless"
  fi
fi

# 3. How this Mac will be erased.
if [[ -z "$mode" ]]; then
  choice="$(pick "Bede has been removed from this Mac ($serial). Next, macOS erases everything on it: every account, file and app, including all school and learner data. This can't be undone.

Is this Mac erased by hand here, or by your school's device management (MDM)?" "Erase here" "Managed by MDM")"
  case "$choice" in
    "Erase here") mode=local ;;
    "Managed by MDM") mode=mdm ;;
    *) stop "Nothing was changed." 0 ;;
  esac
fi
[[ "$mode" == local || "$mode" == mdm ]] || stop "Unknown erase mode: $mode. Nothing was changed." 2

# 4. Where the erasure record goes. It must leave with the Mac's records,
# so it cannot be written to the disk that is about to be erased.
[[ -n "$record_dir" ]] || record_dir="$(choose_folder "Choose a USB drive or network folder for the erasure record. It can't go on this Mac, because this Mac is about to be erased.")"
[[ -n "$record_dir" && -d "$record_dir" ]] || stop "No folder was chosen. Nothing was changed." 0
mount_point="$(df -P "$record_dir" | awk 'NR==2 {for (i=6; i<=NF; i++) printf "%s%s", $i, (i<NF ? " " : "")}')"
case "$mount_point" in
  /Volumes/*) ;;
  *) stop "That folder is on this Mac's own disk, which is about to be erased. Choose a USB drive or a network folder instead. Nothing was changed." 2 ;;
esac

[[ -n "$operator" ]] || operator="$(ask "Your name, for the erasure record:")"
[[ -n "${operator// /}" ]] || stop "The erasure record needs a name. Nothing was changed." 0
operator="$(printf '%s' "$operator" | tr -d '\000-\037"\\' | cut -c1-80)"

# 5. Confirm against the serial, so the wrong Mac is never erased.
[[ -n "$confirm" ]] || confirm="$(ask "To erase this Mac, type its serial number: $serial")"
[[ "$(printf '%s' "$confirm" | tr '[:lower:]' '[:upper:]' | tr -d ' ')" == "$serial" ]] || stop "The serial number didn't match, so nothing was erased." 0

# 6. Write the record before the erase, then check it was written.
stamp="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
base="$record_dir/Bede-erasure-record-$serial-$(date -u +%Y%m%dT%H%M%SZ)"
if [[ "$mode" == local ]]; then
  method="Apple Erase All Content and Settings, started on this Mac"
else
  method="Apple MDM EraseDevice command, to be sent by the school's IT team"
fi
cat > "$base.txt" <<RECORD
Bede erasure record

Mac serial number: $serial
Model: $model
Chip: $chip
macOS version: $os_version
Recorded (UTC): $stamp
Recorded by: $operator

Bede removed before erase: yes (no Bede installation found)
Docker check: $docker_check
Erase method: $method
Standard: cryptographic erase, NIST SP 800-88 Rev. 2 Purge. The Mac's
internal disk is encrypted in hardware; erasing destroys the keys, so the
data, including all educator and learner records, can't be read back.

This record is written when the erase is started. The erase is finished
when the Mac restarts to its Hello (Setup Assistant) screen. Note the date
you saw that screen here: ______________
RECORD
cat > "$base.json" <<JSON
{"record":"bede-erasure","version":1,"serial":"$serial","model":"$model","chip":"$chip","macos":"$os_version","recorded_utc":"$stamp","recorded_by":"$operator","bede_removed":true,"docker_check":"$docker_check","mode":"$mode","method":"$method","standard":"NIST SP 800-88 Rev. 2 Purge (cryptographic erase)","status":"erase_started"}
JSON
( cd "$record_dir" && shasum -a 256 "$(basename "$base.txt")" "$(basename "$base.json")" > "$(basename "$base").sha256" )
sync
[[ -s "$base.txt" && -s "$base.json" && -s "$base.sha256" ]] || stop "Bede couldn't write the erasure record to that folder, so it stopped before erasing. Nothing was changed." 1
echo "BEDE_ERASE|record=$base.txt"

# 7. Hand off to Apple.
if [[ "$mode" == mdm ]]; then
  say "The erasure record is saved. Now ask your IT team to send the EraseDevice command to Mac $serial from your device management. When the Mac restarts to its Hello screen, the erase is finished. Note that date on the record."
  exit 0
fi
assistant="/System/Library/CoreServices/Erase Assistant.app"
say "The erasure record is saved. Erase Assistant opens next. An administrator signs in there and confirms, and macOS erases this Mac. When it restarts to its Hello screen, the erase is finished. Note that date on the record."
if [[ -d "$assistant" ]]; then
  open "$assistant"
else
  open "x-apple.systempreferences:com.apple.Transfer-Reset-Settings.extension" || \
    stop "Bede couldn't open Erase Assistant. Open System Settings, then General, Transfer or Reset, Erase All Content and Settings. The erasure record is already saved." 1
fi
echo "BEDE_ERASE|handed_off=erase_assistant"
