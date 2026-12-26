# Sourced by start.sh (Bede's explicit startup path) and nothing else: a
# status check must never launch an application.
#
# bede_ensure_docker makes sure the Docker engine the user has SELECTED is
# usable, launching the existing Docker Desktop application if that is the
# engine and it is not running yet. It installs nothing, keeps nothing
# running of its own, and never changes the Docker context, Docker's sign-in
# setting (start at login), permissions or any container. On success it
# returns 0; otherwise it sets BEDE_DOCKER_PROBLEM to one plain sentence for
# the person installing and returns non-zero:
#   2 Docker is not installed   3 Docker Desktop could not be opened
#   4 the engine did not become usable in time   5 an engine Bede does not
#     open itself (another context, DOCKER_HOST, not a Mac) is not answering
#
# Settings (tests use them; families never need to):
#   BEDE_DOCKER_APP           default /Applications/Docker.app
#   BEDE_DOCKER_WAIT_SECONDS  default 120: the wait after Docker Desktop is
#                             opened, kept to within about 3 s even when a
#                             `docker info` hangs (the check made before
#                             opening it has only BEDE_DOCKER_INFO_SECONDS)
#   BEDE_DOCKER_POLL_SECONDS  default 3
#   BEDE_DOCKER_INFO_SECONDS  default 15 (one `docker info` answer; a
#                             half-started engine can accept the connection
#                             and never reply)
# docker, open, uname and sleep are found on PATH, so tests stand in for them.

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
  local app="${BEDE_DOCKER_APP:-/Applications/Docker.app}"
  local wait="${BEDE_DOCKER_WAIT_SECONDS:-120}" poll="${BEDE_DOCKER_POLL_SECONDS:-3}"
  [[ "$wait" =~ ^[0-9]+$ ]] && wait=$(( 10#$wait )) || wait=120  # "08" is eight
  [[ "$poll" =~ ^[0-9]+$ ]] && poll=$(( 10#$poll ))
  [[ "$poll" =~ ^[0-9]+$ && "$poll" -gt 0 ]] || poll=3

  bede_docker_usable && return 0

  local context=""
  if command -v docker >/dev/null 2>&1; then
    context="$(docker context show 2>/dev/null || true)"
  fi

  if [[ "$(uname -s)" != "Darwin" ]]; then
    if command -v docker >/dev/null 2>&1; then
      BEDE_DOCKER_PROBLEM="Docker is installed but not running. Start Docker, then run Bede Setup again."
      return 5
    fi
    BEDE_DOCKER_PROBLEM="Docker Engine is required. Install Docker, start it, then run Bede Setup again."
    return 2
  fi

  if [[ ! -d "$app" ]]; then
    if command -v docker >/dev/null 2>&1; then
      BEDE_DOCKER_PROBLEM="Docker is not answering (engine: ${context:-unknown}). Start your Docker engine, then choose Install again."
      return 5
    fi
    BEDE_DOCKER_PROBLEM="Docker Desktop is not installed. Install Docker Desktop for Mac from docker.com, open it once, then choose Install again."
    return 2
  fi

  # Only Docker Desktop's own engine is opened. Another engine the user chose
  # (a different context, or DOCKER_HOST) is theirs to start; opening Docker
  # Desktop would not make it answer.
  if [[ -n "${DOCKER_HOST:-}" ]] || [[ -n "$context" && "$context" != "desktop-linux" && "$context" != "default" ]]; then
    BEDE_DOCKER_PROBLEM="Docker is set to use the '${context:-DOCKER_HOST}' engine, which is not answering. Start that engine, then choose Install again."
    return 5
  fi

  bede_docker_note "Opening Docker Desktop"
  if ! open -g -a "$app" >/dev/null 2>&1; then
    BEDE_DOCKER_PROBLEM="Docker Desktop could not be opened. Open Docker Desktop yourself, wait until it says it is running, then choose Install again."
    return 3
  fi

  bede_docker_note "Waiting for Docker Desktop to start (up to ${wait} seconds)"
  # Both the polls and the real clock count, so a `docker info` that hangs
  # until its own limit cannot stretch the promised wait. No pause may run
  # past the deadline: each is cut to the time left. After every pause Docker
  # is asked once, the answer capped at the time left; when the pause used up
  # the last of it, that one last answer gets the shortest cap (1 s), so
  # Docker that came up during the final pause is still seen, and the wait
  # then ends. The wait therefore ends at most about 3 s after
  # BEDE_DOCKER_WAIT_SECONDS (bash's SECONDS counts whole seconds, the last
  # answer has 1 s, and a stopped `docker info` gets 1 s to exit).
  local waited=0 left deadline=$(( SECONDS + wait ))
  while (( waited < wait )); do
    left=$(( deadline - SECONDS ))
    (( left > 0 )) || break
    sleep $(( poll < left ? poll : left ))
    waited=$(( waited + poll ))
    hash -r 2>/dev/null || true  # Docker Desktop may install its command on first start
    left=$(( deadline - SECONDS ))
    if (( left > 0 )); then
      bede_docker_usable "$left" && return 0
    else
      bede_docker_usable 1 && return 0  # the last answer, after the last pause
      break
    fi
  done
  BEDE_DOCKER_PROBLEM="Docker Desktop did not finish starting within ${wait} seconds. Open Docker Desktop, wait until it says it is running (it may be asking you to sign in or accept its terms), then choose Install again."
  return 4
}
