#!/usr/bin/env bash
# Does Bede open from the installed package, and do Back up and Restore work?
# The real package, images, database and web server, with a sample family.
# Run by build-bede-operator.yml on a throwaway computer only, as an ordinary
# person: on Linux after the package is installed, on a Mac with the app from the
# disk image as its argument. There it runs what the app's buttons run; the
# buttons themselves are not pressed. windows_app_opens.ps1 is the Windows one.
# Nothing else checks this: a package that installs cleanly once never opened,
# and a stand-in docker once let every backup pass while the real one failed.
set -Eeuo pipefail  # -E: report a failure inside a function too
if [[ "$(uname -s)" == Darwin ]]; then
  sealed="${1:?the app from the disk image}/Contents/Resources/bede-operator"
  home="$HOME/Library/Application Support/Bede/Homeschool/local/bede-operator"
  export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.docker/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  start() {
    [[ -d "$home" ]] || { mkdir -p "$(dirname "$home")"; cp -R "$sealed" "$home"; }
    (cd "$home" && BEDE_INSTALL_CONTEXT=homeschool BEDE_GUI_PROGRESS=1 /bin/bash ./start.sh)
  }
  snap() { BEDE_NO_DIALOGS=1 /bin/bash "$sealed/snapshot.sh" "$1" "$home"; }
else
  home="${XDG_DATA_HOME:-$HOME/.local/share}/Bede/Homeschool/local/bede-operator"
  start() { timeout 900 bede-installer; }
  snap() { timeout 900 bede-installer "--$1"; }
fi
[[ "$(id -u)" -ne 0 && ! -e "$home" ]] || { echo "Needs an ordinary account with no Bede on it" >&2; exit 2; }
unset DISPLAY WAYLAND_DISPLAY  # questions in the terminal, so they can be answered here
log="$(mktemp -d)"
# On a failure: the setup page is cancelled first, so nothing waits for a person,
# then what is needed to read it. Said once, by the script itself.
stopped() {
  [[ $BASH_SUBSHELL -eq 0 ]] || return 0
  echo "FAILED at line $1"
  curl -s --max-time 5 -X POST http://127.0.0.1:8765/cancel -o /dev/null || true
  _bede_engine_export 2>/dev/null || true  # a Mac's containers are in Bede's own engine
  tail -n 40 "$log"/* "$home/snapshot.log" "$HOME/.bede-engine/engine.log" 2>/dev/null || true
  docker ps -a || true
  docker logs --tail 20 bede_homeschool_local-caddy-1 || true
}
trap 'stopped "$LINENO"' ERR
ok() { echo "PASS  $*"; }
bede() { docker exec -i "bede_homeschool_local-$1-1" "${@:2}"; }
opens() { curl -fsS --max-time 8 --cacert "$home/bede-root-ca.crt" https://localhost/api/health >/dev/null; }
row() { bede db psql -U sage -d bede -qtAc "$1"; }

# A Mac with an older Bede: setup stops and changes nothing, wherever that Bede is.
if [[ "$(uname -s)" == Darwin ]]; then
  source "$sealed/bede-engine.sh"
  for older in "$home" "$HOME/Bede/app"; do
    mkdir -p "$(dirname "$older")"; cp -R "$sealed" "$older"
    echo 'POSTGRES_PASSWORD=sample-older' > "$older/.env"; echo 'sample record' > "$older/records"
    prints() { find "$older" -type f ! -path '*/bede-support/*' -exec shasum -a 256 {} + | sort; }
    before="$(prints)"
    if start > "$log/older" 2>&1 < /dev/null; then echo "an older Bede was not noticed"; false; fi
    grep -F "$BEDE_OLDER_EN" "$log/older" >/dev/null
    [[ "$(prints)" == "$before" && ! -e "$HOME/.bede-engine" && ! -e "$home/.bede-engine" ]]
    ok "an older Bede in $older is left exactly as it was"
    rm -r "$older"; rm -rf "$home"
  done
fi

# What a parent types on the setup page. The license is a sample no key signed:
# Bede starts locked with it, which is enough for everything here.
# The page appears when setup's downloads are done, however long that takes, so
# it is waited for as long as setup itself is still running.
fill_in() {
  local page=http://127.0.0.1:8765 pin license said
  until curl -fsS --max-time 2 "$page/" >/dev/null 2>&1; do
    kill -0 "$1" 2>/dev/null || { echo "Setup ended before its page answered"; return 1; }
    sleep 1
  done
  curl -fsS -X POST "$page/consent" --data-urlencode agree=yes -o /dev/null
  pin="$(curl -fsS "$page/" | grep -o 'name="child_pin"[^>]*' | grep -oE '[0-9]{6,}' | tail -n 1)"
  license="$(printf '{"id":"sample","licensee":"Sample family","tier":"trial","seats":6,"issued":"2026-01-01","expires":"2099-01-01"}' | base64 | tr '+/' '-_' | tr -d '=\n').c2FtcGxl"
  said="$(curl -sS -o "$log/page" -w '%{http_code}' -X POST "$page/submit" --data-urlencode provider=anthropic --data-urlencode anthropic_key=sk-ant-sample \
    --data-urlencode db_choice=local --data-urlencode parent_password=Sample-Orchard-4471 --data-urlencode passwordless=yes \
    --data-urlencode "child_pin=$pin" --data-urlencode "license_key=$license" --data-urlencode private=no)"
  [[ "$said" == 200 ]] || { echo "The setup page refused the form (HTTP $said)"; return 1; }
}
# What setup says is shown as it happens, so a stopped run still shows how far it got.
# A file, not a pipe: setup leaves services running, and a pipe they held open
# would keep this step from ending.
: > "$log/first"
tail -f "$log/first" & showing=$!
trap 'kill "$showing" 2>/dev/null || true' EXIT
printf '1\n' | start >> "$log/first" 2>&1 &
setting_up=$!
fill_in "$setting_up"
wait "$setting_up"
kill "$showing"
[[ "$(uname -s)" != Darwin ]] || bede_engine_env "$home"
opens; ok "Bede opens the first time, over a checked secure connection"
mode() { ls -ld "$1" | cut -c 1-10; }
[[ "$(mode "$home/.env")" == -rw------- ]]
[[ "$(uname -s)" == Darwin || "$(mode "$home")" == drwx------ ]]; ok "its settings are this person's alone"
start > "$log/again" 2>&1 < /dev/null
opens; ok "it opens again"

kit="$(bede api python -c '
import json
from core import recovery_kit
from routers.adult_signin import _hashed
kit = recovery_kit.new_kit()
print(kit + "\t" + json.dumps({**_hashed(kit), "public": recovery_kit.public_hex(kit)}))' | tail -n 1)"
tab="$(printf '\t')"
bede api python -m scripts.kit_state import <<< "${kit#*$tab}"
kit="${kit%%$tab*}"
row "create table sample_row (v text); insert into sample_row values ('kept')"
mkdir "$log/drive"
printf '%s\n%s\ny\ny\n' "$kit" "$log/drive" | snap backup > "$log/backup" 2>&1
backup="$(find "$log/drive" -name '*.bedesnapshot' | head -n 1)"
[[ -s "$backup" ]]; ok "Back up Bede writes a sealed backup"
row "update sample_row set v = 'changed later'"
printf '%s\n%s\ny\ny\n%s\n' "$backup" "$kit" "$kit" | snap restore > "$log/restore" 2>&1
[[ "$(row 'select v from sample_row')" == kept ]]; ok "Restore Bede brings the records back"
opens; ok "and Bede opens on them"
