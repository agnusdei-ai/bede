#!/usr/bin/env bash
# Boot Bede's real engine on a real Mac and check what Bede depends on.
# Run by .github/workflows/mac-engine.yml on a throwaway machine only: it ends
# by removing the engine. Refuses if one is already here.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
engine="$root/packaging/bundle/bede-engine.sh"
[[ "$(uname -s)" == Darwin && ! -e "$HOME/.bede-engine" ]] || { echo "Needs a Mac with no Bede engine on it" >&2; exit 2; }
trap 'echo "FAILED at line $LINENO"; docker ps -a || true; tail -n 60 "$HOME/.bede-engine/engine.log" 2>/dev/null || true; tail -n 30 "$HOME/.bede-engine/vm/_lima/colima-bede/ha.stderr.log" 2>/dev/null || true' ERR
ok() { echo "PASS  $*"; }
source "$engine"
time bede_engine_start
[[ "$(docker info --format '{{.OperatingSystem}}')" != *Desktop* ]]
docker compose version
ok "the engine downloads, starts and has Compose, without Docker Desktop"

folder="$HOME/Library/Application Support/Bede/check"
mkdir -p "$folder" "$HOME/outside-bede"
echo secret > "$HOME/outside-bede/file"
image=public.ecr.aws/docker/library/caddy:2-alpine
cat > "$folder/compose.yaml" <<Y
name: bede_check
services:
  web:
    image: $image
    restart: unless-stopped
    # Not :443 inside: Caddy turns on HTTPS by itself there.
    command: ["caddy", "respond", "--listen", ":8080", "bede answers"]
    ports: ["127.0.0.1:443:8080"]
    extra_hosts: ["host.docker.internal:host-gateway"]
    volumes: ["pgdata:/records", "$folder:/folder"]
volumes: {pgdata: {}}
Y
docker compose -f "$folder/compose.yaml" up -d
answers() { for _ in $(seq 150); do [[ "$(curl -s --max-time 3 "$1" || true)" == "$2" ]] && return 0; sleep 2; done; return 1; }
answers http://127.0.0.1:443/ "bede answers"; ok "the Mac opens Bede on its own port 443, with no administrator password"
web=(docker compose -f "$folder/compose.yaml" exec -T web)

mkdir -p "$folder/model"; echo "model answers" > "$folder/model/index.html"
python3 -m http.server 11434 --bind 127.0.0.1 --directory "$folder/model" >/dev/null 2>&1 & model=$!
for _ in $(seq 30); do "${web[@]}" wget -qO- http://host.docker.internal:11434/ 2>/dev/null | grep "model answers" >/dev/null && reached=1 && break; sleep 1; done
[[ "${reached:-}" == 1 ]]; ok "Bede reaches a model that listens only on this Mac"
kill "$model"

"${web[@]}" sh -c 'echo from-bede > /folder/written && echo kept > /records/row'
[[ "$(cat "$folder/written")" == from-bede ]]; ok "Bede writes to its own folder"
# The container must really run, or an engine that failed would pass here.
seen="$(docker run --rm -v "$HOME/outside-bede:/x" "$image" sh -c 'cat /x/file 2>/dev/null; echo ran')"
[[ "$seen" == ran ]]
ok "the engine cannot see the rest of the home folder"

bede_engine_stop
if docker info >/dev/null 2>&1; then echo "the engine is still running"; false; fi
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$BEDE_ENGINE_LABEL.plist"
answers http://127.0.0.1:443/ "bede answers"
sleep 20
answers http://127.0.0.1:443/ "bede answers"
[[ "$("${web[@]}" cat /records/row)" == kept ]]
ok "the sign-in item brings the engine, Bede and its records back, and they stay up"

lan="$(ipconfig getifaddr en0)"
[[ -z "$(curl -s --max-time 5 "http://$lan:443/" || true)" ]]; ok "other devices cannot reach Bede while classroom access is off"
bede_engine_classroom "$lan"
answers "http://$lan:443/" "bede answers"; ok "classroom access answers on the one address it was given"
answers http://127.0.0.1:443/ "bede answers"
bede_engine_stop
launchctl bootout "gui/$(id -u)/$BEDE_ENGINE_LABEL" 2>/dev/null || true
for port in 80 443; do launchctl bootout "gui/$(id -u)/$BEDE_ENGINE_LABEL.classroom$port"; done
sleep 3
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$BEDE_ENGINE_LABEL.plist"
answers "http://$lan:443/" "bede answers"; ok "the sign-in item brings classroom access back too"
[[ "$("${web[@]}" cat /records/row)" == kept ]]
bede_engine_classroom off; sleep 2
[[ -z "$(curl -s --max-time 5 "http://$lan:443/" || true)" ]]; ok "classroom access closes again"
# A source install (packaging/unix/install.sh) publishes to the home network.
sed -i '' "s/127.0.0.1:443:8080/0.0.0.0:443:8080/" "$folder/compose.yaml"
docker compose -f "$folder/compose.yaml" up -d
answers "http://$lan:443/" "bede answers"; ok "a home install answers the family's tablets"

docker compose -f "$folder/compose.yaml" stop

# Bede's real compose file, networks, gate, database and web server, with
# stand-ins for the images Bede builds (engine_layout/stand-ins.yaml).
layout="$HOME/Library/Application Support/Bede/layout"
mkdir -p "$layout/page"; printf 'bede answers' > "$layout/page/index.html"
cp "$root/docker-compose.yml" "$root/Caddyfile" "$root/packaging/tests/engine_layout/"{stand-ins.yaml,checks.py} "$layout"
cp "$root/packaging/tests/engine_layout/sample.env" "$layout/.env"
cp -R "$root/homeschool-api/core" "$layout/core"
real() { (cd "$layout" && docker compose -p bede_layout -f docker-compose.yml -f stand-ins.yaml "$@"); }
python3 -m http.server 11434 --bind 127.0.0.1 --directory "$folder/model" >/dev/null 2>&1 & model=$!
# The public registry limits how often it answers.
for _ in $(seq 15); do real pull --quiet && break; sleep 20; done
real up -d
secure() { for _ in $(seq 150); do [[ "$(curl -sk --max-time 3 "https://$1/" || true)" == "bede answers" ]] && return 0; sleep 2; done; return 1; }
secure 127.0.0.1; ok "Bede's real web server answers this Mac over HTTPS"
secure "$lan"; ok "and a home device's address"
real exec -T api python /checks.py; ok "Bede's network walls hold on this engine"
real exec -T db psql -U sage -d bede -qc "create table kept (v text); insert into kept values ('a record')"
bede_engine_stop
launchctl bootout "gui/$(id -u)/$BEDE_ENGINE_LABEL" 2>/dev/null || true; sleep 3
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$BEDE_ENGINE_LABEL.plist"
began=$SECONDS
secure 127.0.0.1 || { curl -skv --max-time 10 https://127.0.0.1/ || true; real logs --tail 30 caddy ui; false; }
secure "$lan"; ok "Bede's own services come back after a restart ($((SECONDS - began)) s)"
row="$(for _ in $(seq 30); do real exec -T db psql -U sage -d bede -tAc 'select v from kept' 2>/dev/null && break; sleep 2; done)"
[[ "$row" == "a record" ]]; ok "and the database still has its record"
real exec -T api python /checks.py; ok "and the walls still hold"
kill "$model"; real down --volumes

docker compose -f "$folder/compose.yaml" down
rc=0; bede_engine_remove || rc=$?
[[ "$rc" == 4 && -d "$HOME/.bede-engine" ]]; ok "the engine is not removed while it holds records"
docker compose -f "$folder/compose.yaml" down --volumes
bede_engine_remove
[[ ! -e "$HOME/.bede-engine" ]]; ok "the engine is removed once nothing is in it"
