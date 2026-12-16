#!/usr/bin/env bash
# Double-click in Finder. Asks its questions in dialogs.
exec bash "$(dirname "$0")/snapshot.sh" restore
