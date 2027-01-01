#!/usr/bin/env bash
# Does Bede open from the installed Linux package, and do Back up and Restore
# work? The real package, images, database and web server, with a sample family.
# Run by build-bede-operator.yml on a throwaway computer only, as an ordinary
# person, after the package is installed. Nothing else checks this: a package that
# installs cleanly once never opened, and a stand-in docker once let every backup
# pass while the real one failed.
set -euo pipefail
home="${XDG_DATA_HOME:-$HOME/.local/share}/Bede/Homeschool/local/bede-operator"
[[ "$(id -u)" -ne 0 && ! -e "$home" ]] || { echo "Needs an ordinary account with no Bede on it" >&2; exit 2; }
unset DISPLAY WAYLAND_DISPLAY  # questions in the terminal, so they can be answered here
log="$(mktemp -d)"
trap 'echo "FAILED at line $LINENO"; tail -n 40 "$log"/* "$home/snapshot.log" 2>/dev/null || true; docker ps -a || true; docker logs --tail 20 bede_homeschool_local-caddy-1 || true' ERR
ok() { echo "PASS  $*"; }
bede() { docker exec -i "bede_homeschool_local-$1-1" "${@:2}"; }
opens() { curl -fsS --max-time 8 --cacert "$home/bede-root-ca.crt" https://localhost/api/health >/dev/null; }
row() { bede db psql -U sage -d bede -qtAc "$1"; }

# What a parent types on the setup page. The license is a sample no key signed:
# Bede starts locked with it, which is enough for everything here.
fill_in() {
  local page=http://127.0.0.1:8765 pin license
  for _ in $(seq 300); do curl -fsS --max-time 2 "$page/" >/dev/null 2>&1 && break; sleep 1; done
  curl -fsS -X POST "$page/consent" --data-urlencode agree=yes -o /dev/null
  pin="$(curl -fsS "$page/" | grep -o 'name="child_pin"[^>]*' | grep -oE '[0-9]{6,}' | tail -n 1)"
  license="$(printf '{"id":"sample","licensee":"Sample family","tier":"trial","seats":6,"issued":"2026-01-01","expires":"2099-01-01"}' | base64 -w0 | tr '+/' '-_' | tr -d '=').c2FtcGxl"
  curl -sS -X POST "$page/submit" --data-urlencode provider=anthropic --data-urlencode anthropic_key=sk-ant-sample \
    --data-urlencode db_choice=local --data-urlencode parent_password=Sample-Orchard-4471 --data-urlencode passwordless=yes \
    --data-urlencode "child_pin=$pin" --data-urlencode "license_key=$license" --data-urlencode private=no -o "$log/page" || true
}
fill_in & filling=$!
printf '1\n' | timeout 900 bede-installer > "$log/first" 2>&1
wait "$filling"
opens; ok "Bede opens the first time, over a checked secure connection"
[[ "$(stat -c %a "$home")" == 700 && "$(stat -c %a "$home/.env")" == 600 ]]; ok "its folder and settings are this person's alone"
timeout 300 bede-installer > "$log/again" 2>&1 < /dev/null
opens; ok "it opens again"

kit="$(bede api python -c '
import json
from core import recovery_kit
from routers.adult_signin import _hashed
kit = recovery_kit.new_kit()
print(kit + "\t" + json.dumps({**_hashed(kit), "public": recovery_kit.public_hex(kit)}))' | tail -n 1)"
bede api python -m scripts.kit_state import <<< "${kit#*$'\t'}"
kit="${kit%%$'\t'*}"
row "create table sample_row (v text); insert into sample_row values ('kept')"
mkdir "$log/drive"
printf '%s\n%s\ny\ny\n' "$kit" "$log/drive" | timeout 600 bede-installer --backup > "$log/backup" 2>&1
backup="$(find "$log/drive" -name '*.bedesnapshot' | head -n 1)"
[[ -s "$backup" ]]; ok "Back up Bede writes a sealed backup"
row "update sample_row set v = 'changed later'"
printf '%s\n%s\ny\ny\n%s\n' "$backup" "$kit" "$kit" | timeout 900 bede-installer --restore > "$log/restore" 2>&1
[[ "$(row 'select v from sample_row')" == kept ]]; ok "Restore Bede brings the records back"
opens; ok "and Bede opens on them"
