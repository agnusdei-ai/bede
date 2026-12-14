#!/usr/bin/env bash
# Double-click this in Finder if you cannot sign in to Bede.
cd "$(dirname "$0")" || exit 1
bash scripts/sign_in_help.sh
echo ""
read -rp "Press Enter to close this window..."
