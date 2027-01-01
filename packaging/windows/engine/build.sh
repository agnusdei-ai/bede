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
# What is inside it and under which license, for the installers to carry.
{
  cat "$here/THIRD_PARTY.txt"
  docker run --rm --platform linux/amd64 --entrypoint awk bede-windows-engine -F: \
    '/^P:/{p=$2} /^V:/{v=$2} /^L:/{l=$2} /^U:/{sub(/^U:/,""); u=$0} /^c:/{c=$2} /^$/{print p " " v " | " l " | " u " | aports " c; p=v=l=u=c=""}' \
    /lib/apk/db/installed | sort
} > "$out/engine-licenses.txt"
grep -q '^busybox .*GPL' "$out/engine-licenses.txt"
(cd "$out" && sha256sum bede-engine.tar.gz | cut -d' ' -f1 > bede-engine.sha256)
ls -l "$out"
