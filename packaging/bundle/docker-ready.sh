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
# docker, uname and sleep are found on PATH, so tests stand in for them.

# bede_docker_usable, the one bounded question "is Docker answering?".
# shellcheck source=bede-engine.sh
source "$(dirname "${BASH_SOURCE[0]}")/bede-engine.sh"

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
