#!/usr/bin/env bash
# Fetch one exact Mac build and unpack "Bede Installer.app" into a new folder.
#   ARTIFACT_ID=.. ARTIFACT_SHA256=.. SOURCE_SHA=.. SOURCE_ARCH=.. fetch_mac_build.sh FOLDER
# The file must match the digest GitHub recorded when the build uploaded it. The
# checksum packed beside the installer is not used as proof: whoever could change
# one could change both.
set -euo pipefail
out="$1"
source "$(dirname "$0")/retry.sh"
[[ "$ARTIFACT_ID" =~ ^[0-9]+$ && "$ARTIFACT_SHA256" =~ ^[0-9a-f]{64}$ && "$SOURCE_SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::Missing build identity"; exit 1; }
work="$(mktemp -d)"; mounted="$(mktemp -d)"
mkdir "$out"
gh api "repos/$GITHUB_REPOSITORY/actions/artifacts/$ARTIFACT_ID/zip" > "$work/build.zip"
[[ "$(shasum -a 256 "$work/build.zip" | cut -d' ' -f1)" == "$ARTIFACT_SHA256" ]] || { echo "::error::The build is not the file GitHub recorded"; exit 1; }
unzip -q "$work/build.zip" "Bede-Engineering-Mac-$SOURCE_ARCH.dmg" -d "$work"
retry hdiutil attach -readonly -nobrowse -mountpoint "$mounted" "$work/Bede-Engineering-Mac-$SOURCE_ARCH.dmg" >/dev/null
ditto "$mounted/Bede Installer.app" "$out/Bede Installer.app"
retry hdiutil detach "$mounted" >/dev/null
app="$out/Bede Installer.app"
test "$(cat "$app/Contents/Resources/bede-operator/RELEASE")" = "$SOURCE_SHA"
test "$(cat "$app/Contents/Resources/bede-operator/ARCH")" = "$SOURCE_ARCH"
case "$SOURCE_ARCH" in arm64) want=arm64 ;; amd64) want=x86_64 ;; *) exit 1 ;; esac
[[ "$(lipo -archs "$app/Contents/MacOS/BedeInstaller")" == "$want" ]] || { echo "::error::Wrong processor type"; exit 1; }
python3 - "$app/Contents/Resources/bede-operator/RELEASE_PROVENANCE.json" "$SOURCE_SHA" "$SOURCE_ARCH" <<'PY'
import json, sys
p = json.load(open(sys.argv[1]))
if p['source_sha'] != sys.argv[2] or p['architecture'] != sys.argv[3]:
    raise SystemExit('::error::The build record does not match')
PY
