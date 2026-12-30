# shellcheck shell=bash disable=SC2034,SC2119,SC2120
# Sourced by start.sh (Bede's explicit startup path) and nothing else: a
# status check must never start an engine.
#
# bede_ensure_docker makes sure the Docker engine Bede runs on is usable. On a
# Mac that is Bede's own engine (bede-engine.sh), downloaded once and started
# here; Docker Desktop is never opened or needed. On Linux it is the Docker
# Engine already installed, which Bede does not start. On success it returns 0;
# otherwise it sets BEDE_DOCKER_PROBLEM to one plain sentence and returns:
#   2 the engine is not installed or could not be downloaded
#   3 Bede's engine could not be started   5 an engine Bede does not start
#     is not answering   6 this Bede's records are in Docker Desktop
#
#   BEDE_DOCKER_INFO_SECONDS  default 15 (one `docker info` answer; a
#                             half-started engine can accept the connection
#                             and never reply)
# docker, uname and sleep are found on PATH, so tests stand in for them.

bede_docker_usable() {
  # $1, when given, caps this one answer below BEDE_DOCKER_INFO_SECONDS.
  local out pid rc=0 tenths=0 limit="${BEDE_DOCKER_INFO_SECONDS:-15}"
  [[ "$limit" =~ ^[0-9]+$ ]] && limit=$(( 10#$limit ))  # "08" is eight, not bad octal
  [[ "$limit" =~ ^[0-9]+$ && "$limit" -gt 0 ]] || limit=15
  # The caller never passes 0 or less (it stops asking once no time is left);
  # a 0 is still treated as the shortest answer, never as "no limit".
  if [[ "${1:-}" =~ ^[0-9]+$ ]] && (( $1 < limit )); then limit=$(( $1 > 0 ? $1 : 1 )); fi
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

bede_docker_note() {
  if declare -F progress >/dev/null 2>&1; then
    progress "Checking this Mac" working "$1"
  fi
}

bede_ensure_docker() {
  BEDE_DOCKER_PROBLEM=""
  if [[ "$(uname -s)" != "Darwin" ]]; then
    bede_docker_usable && return 0
    if command -v docker >/dev/null 2>&1; then
      BEDE_DOCKER_PROBLEM="Docker is installed but not running. Start Docker, then run Bede Setup again."
      return 5
    fi
    BEDE_DOCKER_PROBLEM="Docker Engine is required. Install Docker, start it, then run Bede Setup again."
    return 2
  fi

  # A finished setup (.env) without the engine's mark was made on Docker
  # Desktop, and its records are there. An empty new engine must never be put
  # in front of them.
  if [[ -s .env && ! -f .bede-engine ]]; then
    bede_docker_usable && return 0
    BEDE_DOCKER_PROBLEM="This Bede was set up on Docker Desktop and its records are still there. Nothing was changed. Open Docker Desktop, wait until it says it is running, then try again. To move to Bede's own engine, write to bede@agnusdei.ai first."
    return 6
  fi
  # The same, when that Bede's settings file was lost: its records are still
  # in the engine this Mac used before.
  if [[ ! -s .env && ! -f .bede-engine ]] && bede_docker_usable &&
     docker volume ls -q 2>/dev/null | grep -E '^bede_.*_pgdata$' >/dev/null; then
    BEDE_DOCKER_PROBLEM="This Mac already has Bede records in Docker Desktop, so setup stopped. Nothing was changed. Do not delete anything, and write to bede@agnusdei.ai for help."
    return 6
  fi

  local rc=0
  # shellcheck source=bede-engine.sh
  source ./bede-engine.sh
  : > .bede-engine
  bede_engine_env "$PWD"
  if [[ -d "$BEDE_ENGINE_HOME/tools" ]]; then bede_docker_note "Starting Bede's engine"
  else bede_docker_note "Downloading the engine Bede runs on (about 500 MB, free and open source). This happens once."; fi
  bede_engine_start || rc=$?
  if [[ "$rc" -eq 2 ]]; then
    BEDE_DOCKER_PROBLEM="Bede couldn't download the engine it runs on. Check your internet connection, then choose Install again."
    return 2
  elif [[ "$rc" -ne 0 ]] || ! bede_docker_usable; then
    BEDE_DOCKER_PROBLEM="Bede's engine didn't start. Restart this Mac, then choose Install again. If it happens again, write to bede@agnusdei.ai."
    return 3
  fi
}
