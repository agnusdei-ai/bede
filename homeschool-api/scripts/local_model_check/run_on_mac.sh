#!/usr/bin/env bash
# How local AI models run Bede's real lesson turn on this Mac.
#
#   bash homeschool-api/scripts/local_model_check/run_on_mac.sh
#   bash homeschool-api/scripts/local_model_check/run_on_mac.sh --models ministral-3:3b gemma4:12b
#
# 1. Installs Ollama if this Mac does not have it, the way packaging/unix/
#    install.sh does (Ollama's own Mac download, checked before it is copied
#    to /Applications), and starts it.
# 2. Picks the model install.sh would pick for this Mac (its own tier
#    functions are read from install.sh, so the two cannot disagree), unless
#    --models names others.
# 3. Runs check.py, which downloads any missing model, makes the 32K-context
#    copy Bede makes, and measures Bede's real first lesson turn and a
#    follow-up (see check.py). The report lands in ./bede-local-model-check/.
#
# Downloads are several GB per model. Nothing is sent anywhere but this Mac's
# own Ollama; the learner in the prompt is the sample "Sam". Remove a model
# afterwards with `ollama rm <name>` (and its `-bede-ctx32k` copy).
# bash 3.2 compatible (macOS /bin/bash).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
OLLAMA_URL="http://127.0.0.1:11434"

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || die "This check is for a Mac. On Linux, use check.py directly with your own Ollama."
command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || die "Python 3.9 or later is needed. Run: xcode-select --install   (then run this again)"

ollama_up() { curl -fsS --max-time 3 "$OLLAMA_URL/api/tags" >/dev/null 2>&1; }

if ! ollama_up; then
  if [ -d /Applications/Ollama.app ]; then
    say "Starting Ollama"
    open -a Ollama
  else
    say "Installing Ollama (Ollama's own Mac download)"
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    curl -fsSL -o "$work/Ollama-darwin.zip" "https://ollama.com/download/Ollama-darwin.zip"
    unzip -oq "$work/Ollama-darwin.zip" -d "$work/extracted"
    [ -d "$work/extracted/Ollama.app" ] || die "The download did not contain Ollama.app; not installing it."
    cp -R "$work/extracted/Ollama.app" /Applications/
    open -a Ollama
  fi
  for _ in $(seq 1 60); do ollama_up && break; sleep 3; done
  ollama_up || die "Ollama did not start within 3 minutes. Open it from Applications and run this again."
fi

models=()
if [ "${1:-}" = "--models" ]; then
  shift
  [ "$#" -gt 0 ] || die "--models needs at least one Ollama model name."
  models=("$@")
else
  # install.sh's own tier functions, so this picks exactly what it would.
  region="$(sed -n '/^# region local-model-tiers/,/^# endregion local-model-tiers/p' "$REPO/packaging/unix/install.sh")"
  [ -n "$region" ] || die "Could not read the model tiers from packaging/unix/install.sh."
  eval "$region"
  ram_gb=$(( ($(sysctl -n hw.memsize) + 536870912) / 1073741824 ))
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then
    tier="$(apple_silicon_tier "$ram_gb")"
  else
    tier="$(hardware_tier "" "$ram_gb")"
  fi
  models=("$(ollama_model_for_tier default "$tier")")
  say "This Mac has ${ram_gb} GB; Bede's installer would use ${models[0]} (tier $tier)"
fi

say "Checking ${models[*]} (each first turn is measured cold, so expect a few minutes per model)"
python3 "$HERE/check.py" --url "$OLLAMA_URL" --models "${models[@]}" --out "$PWD/bede-local-model-check"
