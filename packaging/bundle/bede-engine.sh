#!/usr/bin/env bash
# Bede's own container engine on a Mac: Docker Engine in a small Linux
# virtual machine that belongs to Bede alone. Docker Desktop is not used,
# opened or needed. Linux computers run Docker Engine directly.
#
#   bede-engine.sh start    download it once if needed, then start it
#   bede-engine.sh stop | status | remove
#   bede-engine.sh fetch <folder> <arm64|amd64>   only download and check
#
# Other scripts source this file and call bede_engine_env <Bede's folder>.
# That points `docker` at this engine only when the folder holds the file
# .bede-engine, which setup writes for a new Bede. A Bede set up earlier on
# Docker Desktop has no such file and keeps the engine its records are in.
#
# Everything lives in ~/.bede-engine. The path is short on purpose: macOS
# refuses a socket path over 104 characters, which rules out
# ~/Library/Application Support. The virtual machine can see Bede's own
# folder and nothing else on the Mac.
BEDE_ENGINE_HOME="${BEDE_ENGINE_HOME:-$HOME/.bede-engine}"
BEDE_ENGINE_LABEL="ai.agnusdei.bede.engine"
_bede_engine_here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

_bede_engine_export() {
  export COLIMA_HOME="$BEDE_ENGINE_HOME/vm" COLIMA_CACHE_HOME="$BEDE_ENGINE_HOME/cache"
  export DOCKER_CONFIG="$BEDE_ENGINE_HOME/docker"
  export DOCKER_HOST="unix://$BEDE_ENGINE_HOME/vm/bede/docker.sock"
  # Inside the engine Bede is always published on loopback, whatever address
  # .env names. bede_engine_classroom opens that address on the Mac itself.
  export BEDE_LAN_BIND_IP=127.0.0.1
  unset DOCKER_CONTEXT LIMA_HOME COLIMA_PROFILE
  case ":$PATH:" in
    *":$BEDE_ENGINE_HOME/tools/bin:"*) ;;
    *) export PATH="$BEDE_ENGINE_HOME/tools/bin:$PATH" ;;
  esac
}

# True, with docker pointed at Bede's engine, when <folder> uses it.
bede_engine_env() {
  [[ "$(uname -s)" == Darwin && -f "$1/.bede-engine" ]] || return 1
  _bede_engine_export
}

bede_engine_arch() {
  # The hardware, not `uname -m`, which says x86_64 to a program under Rosetta.
  if [[ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" == 1 ]]; then echo arm64; else echo amd64; fi
}

_bede_sha256() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1
}

# Download every pinned part for one CPU into <folder>; keep only exact files.
bede_engine_fetch() {
  local to="$1" arch="$2" name cpu url sha got count=0
  mkdir -p "$to" || return 1
  while read -r name cpu url sha; do
    [[ -n "$name" && "$name" != \#* && "$cpu" == "$arch" ]] || continue
    [[ "$url" == https://* && "$sha" =~ ^[0-9a-f]{64}$ ]] || { echo "engine.lock: unreadable line for $name" >&2; return 1; }
    count=$((count + 1))
    [[ -f "$to/$name" && "$(_bede_sha256 "$to/$name")" == "$sha" ]] && continue
    rm -f "$to/$name" "$to/$name.part"
    curl -fsSL --proto '=https' --retry 3 --retry-delay 2 --connect-timeout 30 \
      -o "$to/$name.part" "$url" || { rm -f "$to/$name.part"; echo "Could not download $name" >&2; return 1; }
    got="$(_bede_sha256 "$to/$name.part")"
    [[ "$got" == "$sha" ]] || { rm -f "$to/$name.part"; echo "$name is not the expected file (got $got)" >&2; return 1; }
    mv "$to/$name.part" "$to/$name" || return 1
  done < "$_bede_engine_here/engine.lock"
  [[ "$count" == 5 ]] || { echo "engine.lock: expected 5 parts for $arch, found $count" >&2; return 1; }
}

bede_engine_lock_id() { _bede_sha256 "$_bede_engine_here/engine.lock"; }

bede_engine_install() {
  local id downloads="$BEDE_ENGINE_HOME/downloads" new="$BEDE_ENGINE_HOME/tools.new"
  id="$(bede_engine_lock_id)" || return 1
  [[ -f "$BEDE_ENGINE_HOME/tools/installed" && "$(cat "$BEDE_ENGINE_HOME/tools/installed")" == "$id" ]] && return 0
  # A running engine is never changed under a lesson.
  if [[ -d "$BEDE_ENGINE_HOME/tools" ]] && docker info >/dev/null 2>&1; then return 0; fi
  mkdir -p "$BEDE_ENGINE_HOME" && chmod 700 "$BEDE_ENGINE_HOME" || return 1
  bede_engine_fetch "$downloads" "$(bede_engine_arch)" || return 1
  rm -rf "$new"; mkdir -p "$new/bin" || return 1
  tar -xzf "$downloads/lima" -C "$new" || return 1
  tar -xzf "$downloads/docker" -C "$new" docker/docker || return 1
  mv "$new/docker/docker" "$new/bin/docker" && rmdir "$new/docker" || return 1
  cp "$downloads/colima" "$new/bin/colima" || return 1
  mkdir -p "$DOCKER_CONFIG/cli-plugins" || return 1
  cp "$downloads/compose" "$DOCKER_CONFIG/cli-plugins/docker-compose" || return 1
  chmod 755 "$new/bin/colima" "$new/bin/docker" "$DOCKER_CONFIG/cli-plugins/docker-compose" || return 1
  echo "$id" > "$new/installed" || return 1
  rm -rf "$BEDE_ENGINE_HOME/tools" && mv "$new" "$BEDE_ENGINE_HOME/tools"
}

# Start the engine with this Mac again after a restart, once its owner signs in.
_bede_engine_login_item() {
  local list="$HOME/Library/LaunchAgents/$BEDE_ENGINE_LABEL.plist" home script
  script="$BEDE_ENGINE_HOME/bede-engine.sh"
  if [[ "$_bede_engine_here" != "$BEDE_ENGINE_HOME" ]]; then
    cp "$_bede_engine_here/bede-engine.sh" "$_bede_engine_here/engine.lock" "$BEDE_ENGINE_HOME/" || return 1
  fi
  mkdir -p "$HOME/Library/LaunchAgents" || return 1
  home="${script//&/&amp;}"; home="${home//</&lt;}"
  # AbandonProcessGroup: launchd would otherwise stop the engine the moment
  # this starter finishes.
  cat > "$list" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$BEDE_ENGINE_LABEL</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>$home</string><string>start</string></array>
<key>RunAtLoad</key><true/>
<key>AbandonProcessGroup</key><true/>
<key>ProcessType</key><string>Interactive</string>
</dict></plist>
PLIST
}

# One start at a time: the sign-in starter and the Mac app can meet. A lock left
# by a power cut names a process that is gone.
bede_engine_start() {
  local lock="$BEDE_ENGINE_HOME/starting" tries=0 rc=0 holder
  mkdir -p "$BEDE_ENGINE_HOME" && chmod 700 "$BEDE_ENGINE_HOME" || return 3
  until mkdir "$lock" 2>/dev/null; do
    holder="$(cat "$lock/pid" 2>/dev/null || true)"
    if [[ -n "$holder" ]] && ! ps -ww -o command= -p "$holder" 2>/dev/null | grep -E 'bede-engine|start\.sh|snapshot|sign_in|install|Uninstall|uninstall|erase' >/dev/null; then
      rm -rf "$lock"; continue
    fi
    if [[ -z "$holder" ]] && (( tries >= 30 )); then rm -rf "$lock"; continue; fi
    tries=$((tries + 1)); (( tries <= 900 )) || return 3
    /bin/sleep 1
  done
  echo $$ > "$lock/pid"
  _bede_engine_start || rc=$?
  rm -rf "$lock"
  return "$rc"
}

_bede_engine_start() {
  local cpus memory shared log="$BEDE_ENGINE_HOME/engine.log" args
  _bede_engine_export
  bede_engine_install || return 2
  _bede_engine_login_item || return 3
  docker info >/dev/null 2>&1 && return 0
  shared="$HOME/Library/Application Support/Bede"
  # Colima ignores COLIMA_HOME, and uses ~/.colima, unless the folder exists.
  mkdir -p "$shared" "$COLIMA_HOME" || return 3
  cpus="$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"
  cpus=$(( cpus >= 8 ? 4 : 2 ))
  memory=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1073741824 ))
  memory=$(( memory >= 24 ? 8 : 6 ))
  args=(start bede --runtime docker --vm-type vz --mount-type virtiofs --cpus "$cpus" --memory "$memory"
    --disk 60 --mount "$shared:w" --activate=false --ssh-config=false --binfmt=false)
  # A Bede installed from its source code (packaging/unix/install.sh) keeps
  # its files elsewhere and names that folder here.
  if [[ -s "$BEDE_ENGINE_HOME/shared-folder" ]]; then args+=(--mount "$(cat "$BEDE_ENGINE_HOME/shared-folder"):w"); fi
  # The image is needed only to make the virtual machine the first time.
  if [[ ! -d "$COLIMA_HOME/_lima/colima-bede" ]]; then
    [[ -f "$BEDE_ENGINE_HOME/downloads/image.raw.gz" ]] || bede_engine_fetch "$BEDE_ENGINE_HOME/downloads" "$(bede_engine_arch)" || return 2
    args+=(--disk-image "$BEDE_ENGINE_HOME/downloads/image.raw.gz")
  fi
  # The engine outlives this script, so it must not hold its output open.
  if ! "$BEDE_ENGINE_HOME/tools/bin/colima" "${args[@]}" > "$log" 2>&1 < /dev/null || ! docker info >/dev/null 2>&1; then
    # A Mac that lost power can leave the engine half stopped. Stop it fully,
    # which keeps its records, and try once more.
    "$BEDE_ENGINE_HOME/tools/bin/colima" stop bede --force >> "$log" 2>&1 < /dev/null || true
    "$BEDE_ENGINE_HOME/tools/bin/colima" "${args[@]}" >> "$log" 2>&1 < /dev/null || return 3
    docker info >/dev/null 2>&1 || return 3
  fi
  rm -rf "$BEDE_ENGINE_HOME/downloads"
}

bede_engine_stop() {
  _bede_engine_export
  [[ -x "$BEDE_ENGINE_HOME/tools/bin/colima" ]] || return 0
  "$BEDE_ENGINE_HOME/tools/bin/colima" stop bede >> "$BEDE_ENGINE_HOME/engine.log" 2>&1 < /dev/null
}

# Classroom access: other devices reach Bede on one private address of this
# Mac, never on every address. macOS does not let an ordinary program take
# port 443 on a single address, but launchd may, so launchd listens there and
# hands each connection to Bede on loopback. No administrator password.
_bede_classroom_listening() {
  local open
  open="$(netstat -anL 2>/dev/null | awk '{print $2}')"
  grep -xF "$1.80" <<< "$open" >/dev/null && grep -xF "$1.443" <<< "$open" >/dev/null
}

_bede_classroom_close() {
  local port
  for port in 80 443; do
    launchctl bootout "gui/$(id -u)/$BEDE_ENGINE_LABEL.classroom$port" >/dev/null 2>&1 || true
    rm -f "$BEDE_ENGINE_HOME/classroom$port.plist"
  done
}

# _bede_classroom_open <address> <seconds to wait for the network>
_bede_classroom_open() {
  local ip="$1" wait="$2" port list have
  while have="$(ifconfig 2>/dev/null)"; ! grep -F "inet $ip " <<< "$have" >/dev/null; do
    (( wait > 0 )) || { echo "This Mac does not have the address $ip now" >&2; return 1; }
    wait=$((wait - 2)); /bin/sleep 2
  done
  _bede_classroom_listening "$ip" && [[ -f "$BEDE_ENGINE_HOME/classroom443.plist" ]] && return 0
  _bede_classroom_close
  for port in 80 443; do
    list="$BEDE_ENGINE_HOME/classroom$port.plist"
    cat > "$list" <<PLIST || return 1
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$BEDE_ENGINE_LABEL.classroom$port</string>
<key>ProgramArguments</key><array><string>/usr/bin/nc</string><string>127.0.0.1</string><string>$port</string></array>
<key>inetdCompatibility</key><dict><key>Wait</key><false/></dict>
<key>Sockets</key><dict><key>Listeners</key><dict>
<key>SockNodeName</key><string>$ip</string>
<key>SockServiceName</key><string>$port</string>
<key>SockFamily</key><string>IPv4</string>
</dict></dict>
</dict></plist>
PLIST
  done
  # launchd finishes closing an old listener a moment after it says so.
  for (( wait = 0; wait < 10; wait++ )); do
    for port in 80 443; do
      launchctl bootstrap "gui/$(id -u)" "$BEDE_ENGINE_HOME/classroom$port.plist" >/dev/null 2>&1 || true
    done
    _bede_classroom_listening "$ip" && return 0
    /bin/sleep 1
  done
  _bede_classroom_close
  return 1
}

# bede_engine_classroom <address>|off
bede_engine_classroom() {
  if [[ "$1" == off ]]; then
    [[ -f "$BEDE_ENGINE_HOME/classroom" ]] || return 0
    rm -f "$BEDE_ENGINE_HOME/classroom"; _bede_classroom_close; return 0
  fi
  [[ "$1" =~ ^[0-9]+(\.[0-9]+){3}$ && "$1" != 0.0.0.0 ]] || return 1
  _bede_classroom_open "$1" 10 && echo "$1" > "$BEDE_ENGINE_HOME/classroom"
}

# At sign-in: the engine, then classroom access if it was on. The network can
# take a while to come back after a restart.
bede_engine_sign_in() {
  bede_engine_start || return
  [[ -s "$BEDE_ENGINE_HOME/classroom" ]] || return 0
  _bede_engine_export
  _bede_classroom_open "$(cat "$BEDE_ENGINE_HOME/classroom")" 900
}

# A family removed Bede but kept its records: nothing runs, so the engine
# stops and no longer starts with the Mac. Installing again brings it back.
bede_engine_rest() {
  local running
  running="$(docker ps -q)" || return 1
  [[ -z "$running" ]] || return 0
  rm -f "$HOME/Library/LaunchAgents/$BEDE_ENGINE_LABEL.plist"
  bede_engine_classroom off
  bede_engine_stop
}

# Take the engine off this Mac. Refuses while any Bede still has records in it.
bede_engine_remove() {
  local left
  _bede_engine_export
  [[ -d "$BEDE_ENGINE_HOME" ]] || return 0
  if [[ -d "$COLIMA_HOME/_lima/colima-bede" ]]; then
    docker info >/dev/null 2>&1 || bede_engine_start || return 3
    left="$(docker volume ls -q)" || return 3
    [[ -z "$left" ]] || return 4
    "$BEDE_ENGINE_HOME/tools/bin/colima" delete bede --force --data >> "$BEDE_ENGINE_HOME/engine.log" 2>&1 < /dev/null || return 3
  fi
  rm -f "$HOME/Library/LaunchAgents/$BEDE_ENGINE_LABEL.plist"
  _bede_classroom_close
  rm -rf "$BEDE_ENGINE_HOME"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  set -uo pipefail
  umask 077
  case "${1:-}" in
    start) bede_engine_sign_in ;;
    stop) bede_engine_stop ;;
    status) _bede_engine_export; docker info >/dev/null 2>&1 ;;
    remove) bede_engine_remove ;;
    fetch) [[ $# -eq 3 && ( "$3" == arm64 || "$3" == amd64 ) ]] || exit 2; bede_engine_fetch "$2" "$3" ;;
    *) echo "Usage: bede-engine.sh start|stop|status|remove|fetch <folder> <arm64|amd64>" >&2; exit 2 ;;
  esac
fi
