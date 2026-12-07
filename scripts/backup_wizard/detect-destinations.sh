#!/usr/bin/env bash
# Lists the places on this computer a backup could go to, one per line as
# "kind|label|path|same_disk", for backup-setup.sh. Reads only.
#
#   kind       network (a mounted NAS or file share) or cloud_folder (a folder
#              the person's own cloud app syncs: iCloud Drive, Google Drive
#              and the like); "exclude" lines name folders under /Volumes or
#              /media that are not removable drives (the startup disk, network
#              shares), so the setup program leaves them out of its live list
#
# Removable drives are not listed here: the setup program looks for them
# itself while its pages are open, so a drive plugged in then appears too.
#   label      the drive's or folder's own name
#   same_disk  1 when it sits on the same disk as the Bede folder
#
# Nothing here signs in to, links or turns on any cloud service: a cloud
# folder is listed only if the person's own app already put it on this
# computer, and Bede only ever writes encrypted files into it.
set -u
BEDE_DIR=${1:-$(pwd)}

device_of() { df -P "$1" 2>/dev/null | awk 'NR==2 {print $1}'; }
bede_dev=$(device_of "$BEDE_DIR")
clean() { printf '%s' "$1" | tr '|;\n' '   '; }
emit() { # kind label path
  local same=0
  [[ "$(device_of "$3")" == "$bede_dev" ]] && same=1
  printf '%s|%s|%s|%s\n' "$1" "$(clean "$2")" "$3" "$same"
}

if [[ "$(uname)" == "Darwin" ]]; then
  root_dev=$(device_of /)
  for vol in /Volumes/*; do
    [[ -d "$vol" ]] || continue
    if [[ "$(device_of "$vol")" == "$root_dev" ]]; then
      printf 'exclude|%s\n' "$(clean "${vol##*/}")"; continue
    fi
    fstype=$(mount | awk -v m="$vol" '$3 == m {print $4}' | tr -d '(,')
    case "$fstype" in
      smbfs|afpfs|nfs|webdav)
        emit network "${vol##*/}" "$vol"
        printf 'exclude|%s\n' "$(clean "${vol##*/}")" ;;
    esac
  done
  icloud="$HOME/Library/Mobile Documents/com~apple~CloudDocs"
  [[ -d "$icloud" ]] && emit cloud_folder "iCloud Drive" "$icloud"
  for d in "$HOME"/Library/CloudStorage/*; do
    [[ -d "$d" ]] && emit cloud_folder "${d##*/}" "$d"
  done
else
  while read -r target fstype; do
    target=$(printf '%b' "$target")
    case "$fstype" in
      cifs|smb3|nfs|nfs4|fuse.sshfs)
        emit network "${target##*/}" "$target"
        printf 'exclude|%s\n' "$(clean "${target##*/}")" ;;
    esac
  done < <(findmnt -rn -o TARGET,FSTYPE 2>/dev/null)
fi
