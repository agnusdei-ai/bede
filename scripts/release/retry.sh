# shellcheck shell=bash
# retry COMMAND...: hdiutil sometimes answers "Resource temporarily unavailable".
retry() {
  local try
  for try in 1 2 3 4 5; do
    "$@" && return 0
    [[ "$try" == 5 ]] || sleep "${RETRY_WAIT:-5}"
  done
  echo "::error::Still failing after 5 tries: $1 ${2:-}" >&2
  return 1
}
