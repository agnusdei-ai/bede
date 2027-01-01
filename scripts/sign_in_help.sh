#!/usr/bin/env bash
# "Help me sign in": opens the one-time page where the parent or school
# administrator sets up, or gets back into, their sign-in. Runs on the computer
# that runs Bede. Asks and answers in dialogs, never in commands.
#   --first-time   only if nobody has set up sign-in yet (used after setup)
#   <folder>       the installation to help with; otherwise the one this file
#                  is in. The Mac app passes it, so its own copy of this file
#                  also helps an installation that came without one.
folder="$(dirname "${BASH_SOURCE[0]}")/.."
first_time=false
for arg in "$@"; do
  case "$arg" in
    --first-time) first_time=true ;;
    *) folder="$arg" ;;
  esac
done
cd "$folder" || exit 1
folder="$(pwd)"
engine_wait="${BEDE_ENGINE_WAIT:-180}"

language="${LC_ALL:-${LANG:-}}"
if [ -z "${language}" ] || [ "${language}" = "C.UTF-8" ]; then
  # A double-clicked file on a Mac can carry no locale at all.
  language="$(defaults read -g AppleLocale 2>/dev/null || true)"
fi
case "$language" in
  es*)
    question="Esto permite a la persona adulta a cargo de Bede elegir un PIN y un acceso nuevos. ¿Es usted?"
    yes_button="Sí"; no_button="No"
    nothing="No se cambió nada."
    no_engine="El motor en el que funciona Bede no inició. Reinicie esta computadora e inténtelo de nuevo."
    not_running="Bede no inició. Reinicie la computadora e inténtelo de nuevo."
    too_old="Bede está funcionando, pero esta versión es demasiado antigua para esta ayuda. Escriba a bede@agnusdei.ai y le ayudaremos."
    opening="Abriendo la página de acceso en su navegador. Funciona una sola vez, durante 30 minutos."
    set_up="El acceso ya está configurado."
    not_installed="Bede todavía no está configurado en esta computadora. Termine primero la instalación."
    address="Abra esta dirección en esta computadora:" ;;
  *)
    question="This lets the grown-up in charge of Bede choose a new PIN and sign-in. Is that you?"
    yes_button="Yes"; no_button="No"
    nothing="Nothing was changed."
    no_engine="The engine Bede runs on didn't start. Restart this computer, then try again."
    not_running="Bede did not start. Restart your computer and try again."
    too_old="Bede is running, but this version is too old for this help. Write to bede@agnusdei.ai and we will help."
    opening="Opening the sign-in page in your browser. It works once, for 30 minutes."
    set_up="Sign-in is already set up."
    not_installed="Bede is not set up on this computer yet. Finish installing it first."
    address="Open this address on this computer:" ;;
esac

# Which kind of dialog this computer has; "none" means talk in the window.
dialogs=none
if [ -z "${BEDE_NO_DIALOGS:-}" ]; then
  if command -v osascript >/dev/null 2>&1; then dialogs=mac
  elif command -v zenity >/dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then dialogs=zenity
  fi
fi

say() {
  printf '%s\n' "$1"
  case "$dialogs" in
    mac) osascript -e 'on run argv' -e 'display dialog (item 1 of argv) with title "Bede" buttons {"OK"} default button 1' -e 'end run' "$1" >/dev/null 2>&1 ;;
    zenity) zenity --info --title=Bede --no-markup --text="$1" >/dev/null 2>&1 ;;
  esac
}

confirmed() {
  case "$dialogs" in
    mac)
      osascript -e 'on run argv' -e 'set r to display dialog (item 1 of argv) with title "Bede" buttons {item 2 of argv, item 3 of argv} default button 1' -e 'if button returned of r is not item 3 of argv then error number -128' -e 'end run' "$question" "$no_button" "$yes_button" >/dev/null 2>&1 ;;
    zenity) zenity --question --title=Bede --no-markup --text="$question" >/dev/null 2>&1 ;;
    *)
      printf '%s [%s/%s] ' "$question" "$yes_button" "$no_button"
      read -r answer
      case "$answer" in y|Y|yes|Yes|YES|s|S|si|Si|sí|Sí) return 0 ;; *) return 1 ;; esac ;;
  esac
}

# Never on records that a cut-off restore left in place, nor without the settings
# they need: snapshot.sh knows, and says so in the family's language.
stop_if_restore_is_needed() {
  [ -f compose.yaml ] && grep -q '== check' snapshot.sh 2>/dev/null || return 0
  records="$(LC_ALL="$language" bash ./snapshot.sh check "$folder" 2>/dev/null)" && return 0
  say "${records:-$not_running}"
  exit 1
}

# An installed release (compose.yaml, no source code) has its own project name
# and files, the same ones start.sh and uninstall.sh use. The optional parts,
# such as the local database, come from COMPOSE_PROFILES in its .env.
compose=(docker compose)
up=(up -d)
if [ -f compose.yaml ] && [ -f RELEASE ]; then
  if [ ! -s .env ]; then
    stop_if_restore_is_needed
    [ "$first_time" = true ] || say "$not_installed"
    exit 0
  fi
  # A family that signs in with a password already has a sign-in.
  if [ "$first_time" = true ] && ! grep -qx 'BEDE_PASSWORDLESS_SETUP=true' .env; then exit 0; fi
  project=bede_homeschool_local
  if [[ "$folder" =~ /Campus/([^/]+)/bede-operator$ ]]; then
    project="bede_campus_${BASH_REMATCH[1]//-/_}"
  fi
  compose+=(--project-name "$project" --env-file .env -f compose.yaml)
  if grep -qx 'BEDE_LAN_ENABLED=true' .env; then compose+=(-f compose.lan.yaml); fi
  up+=(--no-build --pull never)
fi

if [ "$first_time" = false ] && ! confirmed; then
  say "$nothing"
  exit 0
fi

# Start what Bede runs on rather than asking the person to.
# Point docker at Bede's own engine on a Mac. An older Bede's folder has no such
# file, so the one that came with this script is used.
came_with="$(cd "$(dirname "$0")/.." && pwd)"
for engine in "$came_with/bede-engine.sh" "$came_with/packaging/bundle/bede-engine.sh" "$folder/bede-engine.sh"; do
  if [ -f "$engine" ]; then . "$engine"; bede_engine_env "$folder" || true; break; fi
done
if declare -F bede_older_bede >/dev/null && bede_older_bede "$folder"; then
  case "$language" in es*) say "$BEDE_OLDER_ES" ;; *) say "$BEDE_OLDER_EN" ;; esac
  exit 1
fi
# One bounded question, so an engine that accepts the connection and never
# replies is not waited for without end.
docker_answers() { if declare -F bede_docker_usable >/dev/null; then bede_docker_usable; else docker info >/dev/null 2>&1; fi; }
if ! docker_answers; then
  if [ -f "$folder/.bede-engine" ] && [ "$(uname)" = "Darwin" ]; then bede_engine_start; fi
  waited=0
  until docker_answers; do
    if [ "$waited" -ge "$engine_wait" ]; then say "$no_engine"; exit 1; fi
    sleep 2; waited=$((waited + 2))
  done
fi

stop_if_restore_is_needed  # asked before anything is started

link_command() {
  if [ "$first_time" = true ]; then
    "${compose[@]}" exec -T api python -m scripts.adult_enrol_link --if-needed 2>/dev/null
  else
    "${compose[@]}" exec -T api python -m scripts.adult_enrol_link 2>/dev/null
  fi
}

# Bede is running, but its version came out before the sign-in page did.
# Waiting or restarting cannot help, so say so and stop.
stop_if_too_old() {
  "${compose[@]}" exec -T api sh -c 'test -f scripts/adult_enrol_link.py || exit 3' >/dev/null 2>&1 </dev/null
  if [ $? -eq 3 ]; then say "$too_old"; exit 1; fi
}

if ! out="$(link_command)"; then
  stop_if_too_old
  # Bede was not running: start it, then try once more.
  "${compose[@]}" "${up[@]}" >/dev/null 2>&1
  waited=0
  until out="$(link_command)"; do
    stop_if_too_old
    if [ "$waited" -ge "$engine_wait" ]; then say "$not_running"; exit 1; fi
    sleep 3; waited=$((waited + 3))
  done
fi
url="$(printf '%s\n' "$out" | grep -Eo 'https?://[^ ]+/adult-enroll#[^ ]+' | tail -1)"
if [ -z "$url" ]; then
  [ "$first_time" = true ] || say "$set_up"
  exit 0
fi

printf '%s\n' "$opening"
if command -v open >/dev/null 2>&1; then open "$url"
elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$url" >/dev/null 2>&1
else say "$address $url"
fi
