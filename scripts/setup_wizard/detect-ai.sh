#!/usr/bin/env bash
# Prints this computer's kind and the AI software running on it, one
# KEY=VALUE per line, for `docker run --env-file`. The setup wizard compares
# them with Bede's qualified configurations (core/private_inference.py).
#
#   HOST_PLATFORM    macos, linux or windows
#   HOST_ARCH        arm64 or x86_64
#   HOST_MEMORY_GB   installed memory, whole GB
#   HOST_AI_RUNTIME  ollama when it answers on this computer, else empty
#   HOST_AI_VERSION  its version
#   HOST_AI_MODELS   installed models, "name@sha256,name@sha256"
#
# Reads only, and only from this computer (127.0.0.1, never through a web
# proxy, which would answer for it). Nothing is sent
# anywhere, nothing is downloaded, and no AI model is run.
set -u
OLLAMA=${BEDE_OLLAMA_URL:-http://127.0.0.1:11434}
out() { printf '%s=%s\n' "$1" "$2"; }

platform="" arch="" mem=""
case "$(uname)" in
  Darwin) platform=macos
          bytes=$(sysctl -n hw.memsize 2>/dev/null || true);;
  Linux)  platform=linux
          kb=$(awk '/^MemTotal:/{print $2}' /proc/meminfo 2>/dev/null || true)
          [[ -n "$kb" ]] && bytes=$(( kb * 1024 )) || bytes="";;
  *)      bytes="";;
esac
[[ "${bytes:-}" =~ ^[0-9]+$ ]] && mem=$(( (bytes + 536870912) / 1073741824 ))
case "$(uname -m)" in
  arm64|aarch64) arch=arm64;;
  x86_64|amd64) arch=x86_64;;
esac

runtime="" version="" models=""
ver_json=$(curl -s --noproxy "*" --max-time 3 "$OLLAMA/api/version" 2>/dev/null || true)
# Any JSON spacing is accepted ("version": "x" as well as "version":"x").
if [[ "$ver_json" =~ \"version\"[[:space:]]*:[[:space:]]*\"([^\"]+)\" ]]; then
  runtime=ollama; version=${BASH_REMATCH[1]}
  tags=$(curl -s --noproxy "*" --max-time 5 "$OLLAMA/api/tags" 2>/dev/null | tr -d '\n ' || true)
  # Each model object holds its "name" and later its "digest".
  models=$(grep -oE '"name":"[^"]+"[^{}]*"digest":"[0-9a-f]{64}"' <<<"$tags" \
    | sed -E 's/^"name":"([^"]+)".*"digest":"([0-9a-f]{64})"$/\1@\2/' | paste -sd, -)
fi

out HOST_PLATFORM "$platform"
out HOST_ARCH "$arch"
out HOST_MEMORY_GB "$mem"
out HOST_AI_RUNTIME "$runtime"
out HOST_AI_VERSION "$version"
out HOST_AI_MODELS "$models"
