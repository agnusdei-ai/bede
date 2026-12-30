#!/usr/bin/env bash
# Build Bede's engine for Windows into <folder>/bede-engine.tar.gz, with its
# SHA-256 beside it. Needs Docker; run by the installer workflows.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:?Usage: build.sh <folder>}"
mkdir -p "$out"
docker build --platform linux/amd64 -t bede-windows-engine "$here"
id="$(docker create --platform linux/amd64 bede-windows-engine)"
trap 'docker rm -f "$id" >/dev/null' EXIT
docker export "$id" | gzip -9 > "$out/bede-engine.tar.gz"
(cd "$out" && sha256sum bede-engine.tar.gz | cut -d' ' -f1 > bede-engine.sha256)
ls -l "$out"
