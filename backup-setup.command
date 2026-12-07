#!/usr/bin/env bash
# Set up Bede's backups: makes a recovery key, saves an encrypted backup to a
# drive or folder you choose, then checks it restores. Opens in your browser.
# (Double-click this in Finder.) Add --folder /path/to/folder to offer a particular folder.
cd "$(dirname "$0")"
exec bash scripts/backup_wizard/launch.sh "$@"
