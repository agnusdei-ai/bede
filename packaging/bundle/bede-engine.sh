#!/usr/bin/env bash
# Bede's own container engine on a Mac: Docker Engine in a small Linux
# virtual machine that belongs to Bede alone, and the only one Bede uses on a
# Mac. Linux computers run Docker Engine directly.
#
#   bede-engine.sh start    download it once if needed, then start it
#   bede-engine.sh stop | status | remove
#   bede-engine.sh fetch <folder> <arm64|amd64>   only download and check
#
# Other scripts source this file and call bede_engine_env <Bede's folder>.
# That points `docker` at this engine when the folder holds the file
# .bede-engine, which setup writes, and at nothing when it does not, so no
# other Docker on the Mac is ever asked. A Bede set up by an older version has
# no such file (bede_older_bede), and its records are not in this engine.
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

# True, with docker pointed at Bede's engine, when <folder> uses it. On a Mac
# without it, docker is pointed at a socket that is never there.
bede_engine_env() {
  [[ "$(uname -s)" == Darwin ]] || return 1
  if [[ ! -f "$1/.bede-engine" ]]; then
    unset DOCKER_CONTEXT
    export DOCKER_HOST="unix://$BEDE_ENGINE_HOME/not-set-up"
    return 1
  fi
  _bede_engine_export
}

# True for a Bede set up before it had its own engine: anything a finished setup
# or a backup leaves in <folder>, without the engine's mark. Only Bede's own files
# are read. An older one in the other place Bede is installed counts too: a new,
# empty Bede beside it would hide its records. BedeEngine.ps1's Test-OlderBede
# has the same list.
BEDE_OLDER_EN="An older version of Bede was set up on this computer, and its records are not in this one yet. Nothing was changed. Do not delete anything and do not uninstall any programs. Keep your backups and your Recovery Kit, and write to bede@agnusdei.ai. We will help you move your records."
BEDE_OLDER_ES="En esta computadora se configuró una versión anterior de Bede, y sus registros todavía no están en esta. No se cambió nada. No borre nada ni desinstale ningún programa. Guarde sus copias y su Kit de recuperación, y escriba a bede@agnusdei.ai. Le ayudaremos a pasar sus registros."
bede_older_bede() {
  local folder left
  [[ "$(uname -s)" == Darwin && ! -f "$1/.bede-engine" ]] || return 1
  for folder in "$1" "$HOME/Bede/app"; do
    [[ ! -f "$folder/.bede-engine" ]] || continue
    [[ ! -s "$folder/.env" ]] || return 0
    for left in "$folder"/.env.before-* "$folder"/.env.replaced-* "$folder"/.env.kept-* "$folder/bede-root-ca.crt" \
      "$folder"/snapshot-{status,key.pub,undo,interrupted,opened,folder}; do
      [[ ! -e "$left" ]] || return 0
    done
  done
  return 1
}

bede_engine_arch() {
  # The hardware, not `uname -m`, which says x86_64 to a program under Rosetta.
  if [[ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" == 1 ]]; then echo arm64; else echo amd64; fi
}

_bede_sha256() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1
}

# Is Docker answering? A half-started engine can accept the connection and never
# reply, so one answer has BEDE_DOCKER_INFO_SECONDS (default 15).
bede_docker_usable() {
  local out pid rc=0 tenths=0 limit="${BEDE_DOCKER_INFO_SECONDS:-15}"
  [[ "$limit" =~ ^[0-9]+$ ]] && limit=$(( 10#$limit ))  # "08" is eight, not bad octal
  [[ "$limit" =~ ^[0-9]+$ && "$limit" -gt 0 ]] || limit=15
  command -v docker >/dev/null 2>&1 || return 1
  out="$(mktemp "${TMPDIR:-/tmp}/bede-docker-info.XXXXXX")" || return 1
  docker info --format '{{.ServerVersion}}' >"$out" 2>/dev/null &
  pid=$!
  # macOS has no `timeout`: wait for the answer, and stop asking at the limit.
  # /bin/sleep, not sleep, so this deadline never counts as a startup poll.
  while kill -0 "$pid" 2>/dev/null; do
    if (( tenths >= limit * 10 )); then
      kill "$pid" 2>/dev/null || true
      /bin/sleep 1
      kill -0 "$pid" 2>/dev/null && { kill -9 "$pid" 2>/dev/null || true; }
      wait "$pid" 2>/dev/null || true
      rm -f "$out"
      return 1
    fi
    /bin/sleep 0.1
    tenths=$(( tenths + 1 ))
  done
  wait "$pid" || rc=$?
  if [[ "$rc" -eq 0 && -s "$out" ]]; then rc=0; else rc=1; fi
  rm -f "$out"
  return "$rc"
}

# Download every pinned part for one CPU into <folder>; keep only exact files.
# <except> names one part that is not needed.
bede_engine_fetch() {
  local to="$1" arch="$2" except="${3:-}" name cpu url sha got count=0
  mkdir -p "$to" || return 1
  while read -r name cpu url sha; do
    [[ -n "$name" && "$name" != \#* && "$cpu" == "$arch" ]] || continue
    [[ "$url" == https://* && "$sha" =~ ^[0-9a-f]{64}$ ]] || { echo "engine.lock: unreadable line for $name" >&2; return 1; }
    count=$((count + 1))
    [[ "$name" == "$except" ]] && continue
    [[ -f "$to/$name" && "$(_bede_sha256 "$to/$name")" == "$sha" ]] && continue
    rm -f "$to/$name" "$to/$name.part"
    # A download that stops moving for a minute is tried again, not waited for.
    curl -fsSL --proto '=https' --retry 3 --retry-delay 2 --retry-connrefused --connect-timeout 30 \
      --speed-limit 1024 --speed-time 60 \
      -o "$to/$name.part" "$url" || { rm -f "$to/$name.part"; echo "Could not download $name" >&2; return 1; }
    got="$(_bede_sha256 "$to/$name.part")"
    [[ "$got" == "$sha" ]] || { rm -f "$to/$name.part"; echo "$name is not the expected file (got $got)" >&2; return 1; }
    mv "$to/$name.part" "$to/$name" || return 1
  done < "$_bede_engine_here/engine.lock"
  [[ "$count" == 5 ]] || { echo "engine.lock: expected 5 parts for $arch, found $count" >&2; return 1; }
}

bede_engine_lock_id() { _bede_sha256 "$_bede_engine_here/engine.lock"; }

bede_engine_install() {
  local id downloads="$BEDE_ENGINE_HOME/downloads" new="$BEDE_ENGINE_HOME/tools.new" except="" compose="$DOCKER_CONFIG/cli-plugins/docker-compose"
  id="$(bede_engine_lock_id)" || return 1
  [[ -f "$BEDE_ENGINE_HOME/tools/installed" && "$(cat "$BEDE_ENGINE_HOME/tools/installed")" == "$id" ]] && return 0
  # A running engine is never changed under a lesson.
  if [[ -d "$BEDE_ENGINE_HOME/tools" ]] && bede_docker_usable; then return 0; fi
  mkdir -p "$BEDE_ENGINE_HOME" && chmod 700 "$BEDE_ENGINE_HOME" || return 1
  # The disk image only ever makes a new virtual machine.
  [[ ! -d "$COLIMA_HOME/_lima/colima-bede" ]] || except=image.raw.gz
  bede_engine_fetch "$downloads" "$(bede_engine_arch)" "$except" || return 1
  rm -rf "$new"; mkdir -p "$new/bin" || return 1
  tar -xzf "$downloads/lima" -C "$new" || return 1
  tar -xzf "$downloads/docker" -C "$new" docker/docker || return 1
  mv "$new/docker/docker" "$new/bin/docker" && rmdir "$new/docker" || return 1
  cp "$downloads/colima" "$new/bin/colima" || return 1
  mkdir -p "$DOCKER_CONFIG/cli-plugins" || return 1
  cp "$downloads/compose" "$compose.new" || return 1
  chmod 755 "$new/bin/colima" "$new/bin/docker" "$compose.new" || return 1
  echo "$id" > "$new/installed" || return 1
  mv -f "$compose.new" "$compose" && rm -rf "$BEDE_ENGINE_HOME/tools" && mv "$new" "$BEDE_ENGINE_HOME/tools"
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

# When a process began, or nothing if it is gone. With its number this names
# one process for good: a number alone is given out again after a restart.
_bede_process_began() { LC_ALL=C TZ=UTC ps -ww -o lstart= -p "$1" 2>/dev/null || true; }

# One start at a time: the sign-in starter and the Mac app can meet. A lock left
# by a power cut names a process that is gone.
bede_engine_start() {
  local lock="$BEDE_ENGINE_HOME/starting" tries=0 rc=0 holder pid began old
  mkdir -p "$BEDE_ENGINE_HOME" && chmod 700 "$BEDE_ENGINE_HOME" || return 3
  until mkdir "$lock" 2>/dev/null; do
    holder="$(cat "$lock/pid" 2>/dev/null || true)"
    pid="${holder%%|*}"; began=""
    if [[ "$pid" =~ ^[0-9]+$ ]]; then began="$(_bede_process_began "$pid")"; fi
    # Stale at once when that process is gone; after 30 seconds when the lock
    # does not say who holds it.
    if [[ -n "$pid" && ( -z "$began" || ( "$holder" == *"|"* && "$holder" != "$pid|$began" ) ) ]] ||
       { [[ "$holder" != *"|"* ]] && (( tries >= 30 )); }; then
      # Moved aside first, so that of two waiters only one clears it, and
      # neither clears the other's new lock.
      old="$lock.old.$$"
      rm -rf "$old"
      if mv "$lock" "$old" 2>/dev/null; then
        if [[ "$(cat "$old/pid" 2>/dev/null || true)" != "$holder" && ! -e "$lock" ]]; then mv "$old" "$lock"; else rm -rf "$old"; fi
      fi
      tries=$((tries + 1)); (( tries <= 900 )) || return 3
      continue
    fi
    tries=$((tries + 1)); (( tries <= 900 )) || return 3
    /bin/sleep 1
  done
  echo "$$|$(_bede_process_began $$)" > "$lock/pid"
  _bede_engine_start || rc=$?
  rm -rf "$lock"
  return "$rc"
}

_bede_engine_start() {
  local cpus memory shared log="$BEDE_ENGINE_HOME/engine.log" args
  _bede_engine_export
  if ! bede_engine_install; then
    # An update that can't be downloaded now (no network yet after a restart)
    # waits for the next start. The engine already here still works.
    [[ -f "$BEDE_ENGINE_HOME/tools/installed" && -x "$BEDE_ENGINE_HOME/tools/bin/colima" && -x "$BEDE_ENGINE_HOME/tools/bin/docker" ]] || return 2
    echo "Starting the engine already on this Mac; its update is tried again next time." >&2
  fi
  _bede_engine_login_item || return 3
  bede_docker_usable && return 0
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
  if ! "$BEDE_ENGINE_HOME/tools/bin/colima" "${args[@]}" > "$log" 2>&1 < /dev/null || ! bede_docker_usable; then
    # A Mac that lost power can leave the engine half stopped. Stop it fully,
    # which keeps its records, and try once more.
    "$BEDE_ENGINE_HOME/tools/bin/colima" stop bede --force >> "$log" 2>&1 < /dev/null || true
    "$BEDE_ENGINE_HOME/tools/bin/colima" "${args[@]}" >> "$log" 2>&1 < /dev/null || return 3
    bede_docker_usable || return 3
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

# _bede_classroom_open <address> <seconds to wait for the network> [remembered]
# With "remembered", only while the address is still the one to be opened.
_bede_classroom_wanted() { [[ "${2:-}" != remembered || "$(cat "$BEDE_ENGINE_HOME/classroom" 2>/dev/null || true)" == "$1" ]]; }
_bede_classroom_open() {
  local ip="$1" wait="$2" port list have remembered="${3:-}"
  while _bede_classroom_wanted "$ip" "$remembered" || return 0; have="$(ifconfig 2>/dev/null)"; ! grep -F "inet $ip " <<< "$have" >/dev/null; do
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
    if _bede_classroom_listening "$ip"; then
      _bede_classroom_wanted "$ip" "$remembered" || _bede_classroom_close
      return 0
    fi
    /bin/sleep 1
  done
  _bede_classroom_close
  return 1
}

# bede_engine_classroom <address>|off
bede_engine_classroom() {
  if [[ "$1" == off ]]; then
    # Closed even with nothing remembered: the sign-in item may be opening it.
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
  _bede_classroom_open "$(cat "$BEDE_ENGINE_HOME/classroom")" 900 remembered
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
    bede_docker_usable || bede_engine_start || return 3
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
    status) _bede_engine_export; bede_docker_usable ;;
    remove) bede_engine_remove ;;
    fetch) [[ $# -eq 3 && ( "$3" == arm64 || "$3" == amd64 ) ]] || exit 2; bede_engine_fetch "$2" "$3" ;;
    *) echo "Usage: bede-engine.sh start|stop|status|remove|fetch <folder> <arm64|amd64>" >&2; exit 2 ;;
  esac
fi
