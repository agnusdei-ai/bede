#!/usr/bin/env bash
# Bede installer for Linux and macOS — see docs/UNIX_INSTALLER.md.
#
# This is the Linux/macOS counterpart to packaging/windows/Setup-Bede.ps1.
# Same shape, same philosophy: get a family from "nothing installed" to the
# existing browser setup wizard (setup-gui.sh) without a manual Docker
# install or a manual `git clone` first — this script does NOT reimplement
# the wizard itself. One script covers both OSes (Linux x86_64/arm64 and
# macOS Apple Silicon/Intel) rather than two nearly-identical ones, since
# unlike Windows, both share the same shell/curl ecosystem — the only real
# differences are which package manager or official installer to reach for.
#
# Verify before you run, don't just curl | bash blind — see
# docs/UNIX_INSTALLER.md's "Verifying this script" section for the
# download-then-check-then-run pattern this repo publishes a SHA-256
# checksum for.
set -euo pipefail

REPO_URL="https://github.com/agnusdei-ai/bede.git"
INSTALL_ROOT="$HOME/Bede"
APP_DIR="$INSTALL_ROOT/app"
LOCAL_AI_MARKER_NAME="local-ai.json"  # read by scripts/setup_wizard/wizard.py — keep this name in sync
OLLAMA_READY_TIMEOUT_SECS=120
DOCKER_READY_TIMEOUT_SECS=300

# ── Small helpers ────────────────────────────────────────────────────────────

step() { printf '\n\033[1;36m==>\033[0m %s\n' "$1"; }
warn() { printf '    \033[1;33m%s\033[0m\n' "$1"; }
die()  { printf '    \033[1;31m%s\033[0m\n' "$1" >&2; exit 1; }

have() { command -v "$1" >/dev/null 2>&1; }

# ── Which local AI model to install ─────────────────────────────────────────
# docs/DECISIONS.md entry 63: one model per hardware size, no model families.
# A computer with room for it (24 GB or more on Apple silicon, or a 20 GB+
# graphics card) gets gpt-oss:20b; smaller ones keep a smaller model.
# Everything between the two "region" lines below is pure (no I/O beyond
# reading a file it is handed) so homeschool-api/tests/test_local_model_default.py
# can run it on its own. Keep it that way.

# region local-model-tiers
hardware_tier() {  # <vram_mb, empty if no NVIDIA GPU> <ram_gb>
  if [ -n "$1" ]; then
    if [ "$1" -ge 20000 ]; then echo "gpu20"; return; fi
    if [ "$1" -ge 10000 ]; then echo "gpu10"; return; fi
    if [ "$1" -ge 5000 ];  then echo "gpu5";  return; fi
    echo "gpu_small"  # a GPU was found but it's small
    return
  fi
  if [ "$2" -ge 16 ]; then echo "ram16"; else echo "ram_small"; fi
}

apple_silicon_tier() {  # <ram_gb> — a Mac with Apple silicon, whose memory is shared with its GPU
  # nvidia-smi finds nothing on a Mac, so hardware_tier alone put every one of
  # them on the RAM tiers: a 64 GB Mac Studio got the same 3B model as a 16 GB
  # Mac mini. Sized for each model's weights PLUS its 32K context (Bede's
  # first turn is about 19,000 tokens, services/adapters/ollama_context.py),
  # inside the share of memory macOS lets the GPU use (about two thirds up to
  # 36 GB, three quarters above), with room left for macOS and Bede's own
  # containers. Same tier names as a graphics card: from 24 GB up, gpu20.
  if [ "$1" -ge 24 ]; then echo "gpu20"; return; fi
  if [ "$1" -ge 16 ]; then echo "ram16"; else echo "ram_small"; fi
}

ollama_model_for_tier() {  # <tier> — same table as Setup-Bede.ps1's $OllamaModelTiers
  case "$1" in
    gpu20)     echo "gpt-oss:20b" ;;
    gpu10)     echo "ministral-3:14b" ;;
    gpu5)      echo "granite3.3:8b" ;;
    gpu_small) echo "ministral-3:3b" ;;
    ram16)     echo "ministral-3:3b" ;;
    ram_small) echo "granite3.3:2b" ;;
    *) return 1 ;;
  esac
}

picture_model_for() {  # <apple silicon: 1 or 0> <ram_gb> <tutor model>
  # docs/DECISIONS.md entry 63: gpt-oss takes text only, so beside it goes a
  # model that can see. The two loaded took 27.5 GB, measured on a 48 GB Mac;
  # nothing smaller, and no graphics card, has been measured.
  if [ "$1" = "1" ] && [ "$2" -ge 48 ] && [ "$3" = "gpt-oss:20b" ]; then echo "gemma4:12b"; fi
}

configured_local_model() {  # <.env path> — the LOCAL_LLM_MODEL an earlier setup wrote, if any
  [ -f "$1" ] || return 0
  sed -n 's/^LOCAL_LLM_MODEL=//p' "$1" | tail -n 1 \
    | grep -E '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$' || true
}

valid_ollama_model_name() {  # <name> — any model Ollama can pull; same rule the wizard applies
  printf '%s' "$1" | grep -qE '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'
}

model_to_keep() {  # <configured model> <installed model names, one per line>
  # An existing installation keeps the model it already uses, so long as
  # Ollama still has it: an update never re-pulls, switches or deletes it.
  [ -n "$1" ] || return 0
  if printf '%s\n' "$2" | grep -qxF "$1"; then echo "$1"; fi
}
# endregion local-model-tiers

MODEL_CUSTOM="${BEDE_MODEL:-}"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --model)
      [ "$#" -ge 2 ] || die "--model needs an Ollama model name (for example llama3.1:8b)."
      MODEL_CUSTOM="$2"; shift 2 ;;
    --model=*) MODEL_CUSTOM="${1#*=}"; shift ;;
    *) die "Unknown option: $1 (options: --model <ollama model name>)." ;;
  esac
done
if [ -n "$MODEL_CUSTOM" ]; then
  valid_ollama_model_name "$MODEL_CUSTOM" \
    || die "'$MODEL_CUSTOM' is not a model name Ollama can pull (letters, digits and . _ : / - only)."
fi

# ── OS / distro / architecture detection ────────────────────────────────────
# Only used to pick which official installer command to run — never to
# change what Bede itself does once installed. See docs/UNIX_INSTALLER.md's
# "Why a single script, not native per-distro packages" for the reasoning.

OS_KERNEL="$(uname -s)"   # Linux or Darwin
ARCH_RAW="$(uname -m)"    # x86_64, arm64, aarch64, ...

case "$OS_KERNEL" in
  Linux)  OS="linux" ;;
  Darwin) OS="macos" ;;
  *) die "This installer supports Linux and macOS only (detected: $OS_KERNEL). See docs/PARENT_SETUP.md for other options." ;;
esac

case "$ARCH_RAW" in
  x86_64|amd64)  ARCH="x86_64" ;;
  arm64|aarch64) ARCH="arm64" ;;
  *) die "Unrecognized CPU architecture: $ARCH_RAW. Bede needs x86_64 or arm64/aarch64." ;;
esac

LINUX_DISTRO_FAMILY=""   # debian | arch | unknown — Linux only, set below
if [ "$OS" = "linux" ] && [ -r /etc/os-release ]; then
  # shellcheck source=/dev/null
  . /etc/os-release
  case "${ID:-}${ID_LIKE:-}" in
    *debian*|*ubuntu*) LINUX_DISTRO_FAMILY="debian" ;;
    *arch*)            LINUX_DISTRO_FAMILY="arch" ;;
    *)                  LINUX_DISTRO_FAMILY="unknown" ;;
  esac
fi

# ── Docker ───────────────────────────────────────────────────────────────────

docker_installed() { have docker && docker info >/dev/null 2>&1; }

install_docker_linux() {
  case "$LINUX_DISTRO_FAMILY" in
    debian)
      step "Installing Docker (Docker's official convenience script — covers Ubuntu/Debian on x86_64 and arm64)"
      curl -fsSL https://get.docker.com | sh
      ;;
    arch)
      step "Installing Docker (pacman — Arch ships Docker in its own official repos, no third-party script needed)"
      sudo pacman -Sy --noconfirm docker docker-compose
      sudo systemctl enable --now docker
      ;;
    *)
      die "Couldn't detect your Linux distro automatically. Install Docker Engine + the Compose plugin yourself (https://docs.docker.com/engine/install/), then run this script again."
      ;;
  esac

  if ! id -nG "$USER" | grep -qw docker; then
    step "Adding $USER to the docker group (lets you run docker without sudo)"
    sudo usermod -aG docker "$USER"
    warn "You've been added to the 'docker' group. This needs a fresh login to take effect."
    warn "Log out and back in (or reboot), then run this script again to continue."
    exit 0
  fi
}

require_signed_app() {  # <app bundle>
  # A download that was tampered with is how ransomware arrives. Only an app
  # that is intact and notarized by Apple for its maker reaches /Applications.
  if ! { codesign --verify --deep --strict "$1" >/dev/null 2>&1 && spctl --assess --type execute "$1" >/dev/null 2>&1; }; then
    die "The downloaded $(basename "$1") is not signed and notarized, so it was not installed."
  fi
}

install_docker_macos() {
  local dmg_arch dmg_url mount_point work_dir dmg_path
  dmg_arch="$([ "$ARCH" = "arm64" ] && echo arm64 || echo amd64)"
  dmg_url="https://desktop.docker.com/mac/main/${dmg_arch}/Docker.dmg"

  # Download into a fresh private directory (mktemp -d, 0700, unguessable
  # name) rather than a fixed /tmp/Docker.dmg.
  #
  # /tmp is world-writable. A fixed filename there lets any other local
  # account pre-create that path — as a real file it may be writable
  # through, as a symlink it redirects our write somewhere else entirely —
  # and whatever ends up at that path is then mounted and copied into
  # /Applications as a trusted app. mktemp -d removes the predictability
  # the attack depends on; the trap makes sure the directory does not
  # outlive this function even on a failed download or a mount error.
  work_dir="$(mktemp -d)" || die "Could not create a temporary download directory."
  # shellcheck disable=SC2064  # expand work_dir now, not at trap time
  trap "rm -rf '$work_dir'" RETURN
  dmg_path="$work_dir/Docker.dmg"

  step "Downloading Docker Desktop for Mac (this can take a few minutes)"
  curl -fsSL -o "$dmg_path" "$dmg_url"

  step "Installing Docker Desktop (you may see a macOS permission prompt — approve it)"
  mount_point="$(hdiutil attach "$dmg_path" -nobrowse | tail -1 | awk -F'\t' '{print $NF}')"
  [ -d "$mount_point/Docker.app" ] || die "The downloaded Docker disk image did not contain Docker.app — not installing it."
  require_signed_app "$mount_point/Docker.app"
  cp -R "$mount_point/Docker.app" /Applications/
  hdiutil detach "$mount_point" >/dev/null

  step "Starting Docker Desktop for the first time — finish any prompts it shows you"
  open -a Docker
}

wait_for_docker() {
  step "Waiting for Docker to be ready"
  local deadline=$((SECONDS + DOCKER_READY_TIMEOUT_SECS))
  while [ "$SECONDS" -lt "$deadline" ]; do
    docker info >/dev/null 2>&1 && return 0
    sleep 5
  done
  die "Docker did not become ready within $((DOCKER_READY_TIMEOUT_SECS / 60)) minutes. Start it manually, wait for it to finish, then run this again."
}

# ── The app itself ───────────────────────────────────────────────────────────

sync_bede_app() {
  if [ -d "$APP_DIR/.git" ]; then
    step "Updating Bede ($APP_DIR)"
    git -C "$APP_DIR" pull --ff-only
    return
  fi

  have git || die "Git is required to download Bede. Install it (${LINUX_DISTRO_FAMILY:-your package manager}, or 'xcode-select --install' on macOS), then run this again."

  step "Downloading Bede to $APP_DIR"
  mkdir -p "$INSTALL_ROOT"
  git clone --depth 1 "$REPO_URL" "$APP_DIR"
}

# ── Local AI (Ollama) — same hardware tiers as Setup-Bede.ps1, kept in sync
# deliberately (see that script's Get-RecommendedOllamaModel). Falls back to
# system RAM when there's no usable NVIDIA GPU — the right proxy on Apple
# Silicon too, where memory is unified rather than discrete VRAM.

ollama_installed() { have ollama; }

# The first Ollama with the security fixes Bede expects. Kept the same as
# homeschool-api/services/ollama_version.py (tests/test_ollama_version.py).
OLLAMA_MINIMUM="0.35.0"

# region ollama-version
ollama_outdated() {  # <version> <minimum> — true only for a released version older than the minimum
  printf '%s' "$1" | grep -qE '^v?[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}([-+].*)?$' || return 1
  local have="${1#v}" a b c x y z
  have="${have%%[-+]*}"
  IFS=. read -r a b c <<< "$have"
  IFS=. read -r x y z <<< "$2"
  [ "$a.$b.$c" != "0.0.0" ] || return 1
  [ "$a" -eq "$x" ] || { [ "$a" -lt "$x" ]; return; }
  [ "$b" -eq "$y" ] || { [ "$b" -lt "$y" ]; return; }
  [ "$c" -eq "$z" ] || { [ "$c" -lt "$z" ]; return; }
  case "$1" in *-rc*) return 0 ;; *) return 1 ;; esac
}
# endregion ollama-version

warn_if_ollama_outdated() {
  # Only says so. An older Ollama still runs Bede, and this script does not
  # replace software the family installed themselves.
  local version
  version="$(curl -fsS --max-time 5 http://localhost:11434/api/version 2>/dev/null \
    | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')" || version=""
  if ollama_outdated "$version" "$OLLAMA_MINIMUM"; then
    warn "Ollama on this computer is version $version. Version $OLLAMA_MINIMUM fixes security problems."
    warn "Bede will work, but please update Ollama from https://ollama.com/download. Your models stay."
  fi
}

install_ollama_linux() {
  step "Downloading and installing Ollama (official installer — covers x86_64 and arm64)"
  curl -fsSL https://ollama.com/install.sh | sh
}

install_ollama_macos() {
  # Same predictable-/tmp-path reasoning as install_docker_macos above —
  # and it matters more here, because the payload is extracted straight
  # into /Applications with -o (overwrite). An attacker-supplied archive
  # at a guessable path would be unpacked over whatever it names.
  local work_dir zip_path
  work_dir="$(mktemp -d)" || die "Could not create a temporary download directory."
  # shellcheck disable=SC2064  # expand work_dir now, not at trap time
  trap "rm -rf '$work_dir'" RETURN
  zip_path="$work_dir/Ollama-darwin.zip"

  step "Downloading Ollama for Mac"
  curl -fsSL -o "$zip_path" "https://ollama.com/download/Ollama-darwin.zip"

  # Unpack into the private directory first and check what we actually got
  # before anything reaches /Applications, rather than extracting an
  # unverified archive directly over it.
  step "Installing Ollama"
  unzip -oq "$zip_path" -d "$work_dir/extracted"
  [ -d "$work_dir/extracted/Ollama.app" ] || die "The downloaded Ollama archive did not contain Ollama.app — not installing it."
  require_signed_app "$work_dir/extracted/Ollama.app"
  rm -rf /Applications/Ollama.app
  cp -R "$work_dir/extracted/Ollama.app" /Applications/

  open -a Ollama
}

wait_for_ollama() {
  local deadline=$((SECONDS + OLLAMA_READY_TIMEOUT_SECS))
  while [ "$SECONDS" -lt "$deadline" ]; do
    curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1 && return 0
    sleep 3
  done
  die "Ollama did not become ready within $((OLLAMA_READY_TIMEOUT_SECS / 60)) minutes. Start it manually and try again."
}

recommended_ollama_model() {
  local vram_mb=""
  if have nvidia-smi; then
    vram_mb="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d '[:space:]')"
  fi

  # Rounds to the nearest GB (+ half a GB, then floor-divide) rather than
  # truncating — a machine marketed/expected as "16GB" commonly reports
  # something like 15.7GB to the OS once firmware/reserved memory is
  # subtracted, and should still land in the 16GB+ tier here, matching
  # Setup-Bede.ps1's [math]::Round behavior for the same case.
  local ram_bytes ram_gb
  if [ "$OS" = "macos" ]; then
    ram_bytes="$(sysctl -n hw.memsize)"
  else
    ram_bytes=$(( $(grep MemTotal /proc/meminfo | awk '{print $2}') * 1024 ))
  fi
  ram_gb=$(( (ram_bytes + 536870912) / 1073741824 ))
  # Apple silicon, asked of the hardware rather than of `uname -m`, which
  # says x86_64 in a terminal running under Rosetta.
  if [ "$OS" = "macos" ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then
    ollama_model_for_tier "$(apple_silicon_tier "$ram_gb")"
    return
  fi
  ollama_model_for_tier "$(hardware_tier "$vram_mb" "$ram_gb")"
}

installed_ollama_models() {
  curl -fsS --max-time 5 http://localhost:11434/api/tags 2>/dev/null \
    | grep -oE '"name"[[:space:]]*:[[:space:]]*"[^"]*"' \
    | sed -E 's/^"name"[[:space:]]*:[[:space:]]*"([^"]*)"$/\1/' || true
}

choose_model_interactively() {
  # BEDE_PROMPT_INPUT lets automation (and the tests) answer the menu from a file.
  local tty="${BEDE_PROMPT_INPUT:-}"
  if [ -n "$tty" ]; then :
  elif [ -t 0 ]; then tty=/dev/stdin; elif [ -r /dev/tty ] && (: </dev/tty) 2>/dev/null; then tty=/dev/tty; fi
  [ -n "$tty" ] || return 0
  local rec
  rec="$(recommended_ollama_model)"
  echo "" >&2
  echo "  Which open-weight model should run Bede on this computer?" >&2
  echo "    1) Recommended for this computer: $rec   [default]" >&2
  echo "    2) Another open-weight model, advanced: you name it (for example llama3.1:8b, gemma3:12b, phi4)" >&2
  echo "  Bede needs a model that supports tool calling; if unsure, choose 1." >&2
  local pick name
  exec 3< "$tty"
  printf '  Choose 1 or 2 [1]: ' >&2
  read -r -u 3 pick || pick=""
  case "$pick" in
    2)
      printf '  Ollama model name: ' >&2
      read -r -u 3 name || name=""
      if valid_ollama_model_name "$name"; then MODEL_CUSTOM="$name"
      else echo "  That is not a model name Ollama can pull; using the recommended model." >&2; fi ;;
    *) ;;
  esac
  exec 3<&-
}

setup_local_ai() {
  if ollama_installed; then
    wait_for_ollama
  elif [ "$OS" = "linux" ]; then
    install_ollama_linux
    wait_for_ollama
  else
    install_ollama_macos
    wait_for_ollama
  fi
  warn_if_ollama_outdated

  local model=""
  # Re-running this on an existing installation keeps the model that
  # installation already uses, unless a model was asked for
  # explicitly. Nothing here re-pulls, switches or deletes a family's model.
  if [ -z "$MODEL_CUSTOM" ]; then
    model="$(model_to_keep "$(configured_local_model "$APP_DIR/.env")" "$(installed_ollama_models)")"
  fi
  # Nothing asked for and nothing to keep: someone is at the keyboard, so
  # let them choose. Without a terminal (curl | bash with no tty, CI) the
  # recommended model is used.
  if [ -z "$model" ] && [ -z "$MODEL_CUSTOM" ]; then
    choose_model_interactively
  fi
  if [ -n "$model" ]; then
    step "Keeping the local AI model this computer already uses ($model)"
  else
    if [ -n "$MODEL_CUSTOM" ]; then model="$MODEL_CUSTOM"; else model="$(recommended_ollama_model)"; fi
    step "Downloading the $model AI model (first time only — can take a while, several GB)"
    ollama pull "$model" \
      || die "Downloading the $model model failed. Check your internet connection; if Ollama says it needs a newer version, update Ollama (https://ollama.com/download), then run this again."
  fi

  # host.docker.internal is Docker Desktop's own DNS name for the host
  # machine on Windows/Mac; on Linux the api container gets the same
  # mapping via docker-compose.yml's extra_hosts (host-gateway) — see that
  # file's own comment. Same URL works everywhere either way.
  local picture="" apple=0 ram_gb=0
  if [ "$OS" = "macos" ]; then
    apple="$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)"
    ram_gb=$(( ($(sysctl -n hw.memsize 2>/dev/null || echo 0) + 536870912) / 1073741824 ))
    picture="$(picture_model_for "$apple" "$ram_gb" "$model")"
  fi
  if [ -n "$picture" ]; then
    step "Downloading the $picture AI model, which reads photos and drawings (several GB)"
    ollama pull "$picture" \
      || die "Downloading the $picture model failed. Check your internet connection, then run this again."
  fi

  local marker="$APP_DIR/$LOCAL_AI_MARKER_NAME"
  printf '{"base_url":"http://host.docker.internal:11434/v1","model":"%s","picture_model":"%s"}' \
    "$model" "$picture" > "$marker"
  step "Local AI ready ($model)"
}

# ── 1. Docker ────────────────────────────────────────────────────────────────
if ! docker_installed; then
  if [ "$OS" = "linux" ]; then install_docker_linux; else install_docker_macos; fi
fi
wait_for_docker

# ── 2. The app itself ─────────────────────────────────────────────────────────
sync_bede_app

# ── 3. The one decision this installer asks: where should Bede's AI run? ─────
# Everything past this point (which model, installing Ollama, cleaning up
# afterward) is automatic — see this file's own header comment.
LOCAL_AI_MARKER="$APP_DIR/$LOCAL_AI_MARKER_NAME"
step "How should Bede get its AI?"
echo "  [1] Run AI on this computer (free, private, no account needed — recommended)"
echo "  [2] Use a cloud AI service you already have an account with (Anthropic, OpenAI, or Mistral)"
read -r -p "Choose 1 or 2: " AI_CHOICE
if [ "$AI_CHOICE" = "1" ]; then
  setup_local_ai
else
  # A family that changes their mind on a re-run shouldn't have a stale
  # local-AI marker steer the wizard back to it.
  rm -f "$LOCAL_AI_MARKER"
fi

# ── 4. Hand off to the already-shipped browser setup wizard ──────────────────
step "Handing off to the Bede setup wizard"
cd "$APP_DIR"
trap 'rm -f "$LOCAL_AI_MARKER"' EXIT
bash setup-gui.sh
