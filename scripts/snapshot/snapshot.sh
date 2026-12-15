#!/usr/bin/env bash
# One-click full snapshot and restore of a Bede installation (macOS, Linux).
#   snapshot.sh backup|restore [installation folder]
# Every question is a dialog, in English or Spanish; a terminal is used only
# where there is no desktop. Windows: packaging/windows/BedeControl.ps1.
set -euo pipefail
umask 077
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin"

action="${1:-}"
[[ "$action" == backup || "$action" == restore ]] || { echo "Usage: snapshot.sh backup|restore [folder]" >&2; exit 2; }

lang="${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}"
if [[ "$(uname -s)" == Darwin && -z "${BEDE_NO_DIALOGS:-}" ]]; then
  lang="$(defaults read -g AppleLanguages 2>/dev/null | tr -d '() "\n' | cut -d, -f1 || true)"
fi
case "$lang" in
  es*)
    t_none="Bede todavía no está configurado en esta computadora."
    t_remote="Este Bede guarda sus datos con un proveedor en línea. Use las copias de seguridad de ese proveedor."
    t_engine="Abra Docker, espere a que esté funcionando e inténtelo de nuevo."
    t_code_new="Escriba este CÓDIGO DE RESTAURACIÓN en papel y guárdelo lejos de esta computadora. Sin él nadie puede usar sus copias. No se vuelve a mostrar."
    t_code_check="Para comprobar que lo anotó, escriba el último grupo de 4 caracteres del código."
    t_code_bad="No coincide. No se guardó el código; inténtelo de nuevo."
    t_where="Elija dónde guardar las copias (una memoria USB es lo mejor)."
    t_saving="Guardando la copia. No apague la computadora..."
    t_saved="Copia guardada. Desconecte la memoria y guárdela aparte.\n"
    t_failed="No se pudo hacer. No se perdió ningún dato. Detalles:"
    t_pick="Elija la copia que desea restaurar."
    t_code_ask="Escriba su código de restauración."
    t_wrong="Ese código no abre esta copia, o el archivo está dañado. No se cambió nada."
    t_replace="Restaurar REEMPLAZA todo lo que Bede tiene ahora en esta computadora por lo que hay en la copia. Antes se guarda una copia de lo actual.\n\n¿Continuar?"
    t_other="Esta copia es de otra versión de Bede. ¿Continuar de todos modos?"
    t_nosafety="No se pudo guardar primero lo actual. ¿Restaurar de todos modos?"
    t_restoring="Restaurando. No apague la computadora..."
    t_restored="Bede quedó restaurado."
    t_broken="La restauración no terminó. Lo que había antes está guardado aquí; restáurelo con el mismo código:"
    t_cancel="No se cambió nada." ;;
  *)
    t_none="Bede is not set up on this computer yet."
    t_remote="This Bede keeps its data with an online provider. Use that provider's backups."
    t_engine="Open Docker, wait until it is running, then try again."
    t_code_new="Write this RESTORE CODE on paper and keep it away from this computer. Without it nobody can use your backups. It is not shown again."
    t_code_check="To check that you wrote it down, type the last group of 4 characters."
    t_code_bad="That does not match. The code was not saved; try again."
    t_where="Choose where to keep backups (a USB drive is best)."
    t_saving="Saving the backup. Do not turn off the computer..."
    t_saved="Backup saved. Unplug the drive and keep it somewhere else.\n"
    t_failed="That did not work. No data was lost. Details:"
    t_pick="Choose the backup to restore."
    t_code_ask="Type your restore code."
    t_wrong="That code does not open this backup, or the file is damaged. Nothing was changed."
    t_replace="Restoring REPLACES everything Bede has on this computer now with what is in the backup. A backup of what is here now is made first.\n\nContinue?"
    t_other="This backup is from another version of Bede. Continue anyway?"
    t_nosafety="What is here now could not be saved first. Restore anyway?"
    t_restoring="Restoring. Do not turn off the computer..."
    t_restored="Bede has been restored."
    t_broken="The restore did not finish. What was there before is saved here; restore it with the same code:"
    t_cancel="Nothing was changed." ;;
esac

ui=terminal
if [[ -z "${BEDE_NO_DIALOGS:-}" ]]; then
  if [[ "$(uname -s)" == Darwin ]] && command -v osascript >/dev/null 2>&1; then ui=mac
  elif command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then ui=zenity
  fi
fi
# Text goes to osascript as an argument, never as part of the script.
mac() { local script="$1"; shift; osascript -e 'on run argv' -e "$script" -e 'end run' -- "$@"; }
info() {
  local text; text="$(printf '%b' "$1")"
  case "$ui" in
    mac) mac 'display dialog (item 1 of argv) with title "Bede" buttons {"OK"} default button "OK"' "$text" >/dev/null || true ;;
    zenity) zenity --info --title=Bede --width=460 --no-markup --text="$text" >/dev/null 2>&1 || true ;;
    *) printf '%s\n' "$text" ;;
  esac
}
busy() {
  case "$ui" in
    mac) mac 'display notification (item 1 of argv) with title "Bede"' "$1" >/dev/null 2>&1 || true ;;
    zenity) zenity --notification --text="$1" >/dev/null 2>&1 || true ;;
    *) printf '%s\n' "$1" ;;
  esac
}
confirm() {
  local text answer; text="$(printf '%b' "$1")"
  case "$ui" in
    mac) mac 'display dialog (item 1 of argv) with title "Bede" buttons {"Cancel", "OK"} default button "Cancel" cancel button "Cancel"' "$text" >/dev/null 2>&1 ;;
    zenity) zenity --question --title=Bede --width=460 --no-markup --default-cancel --text="$text" >/dev/null 2>&1 ;;
    *) printf '%s [y/N] ' "$text"; read -r answer || answer=""; [[ "$answer" =~ ^([yY]|[sS]) ]] ;;
  esac
}
ask_text() {
  local answer=""
  case "$ui" in
    mac) mac 'text returned of (display dialog (item 1 of argv) with title "Bede" default answer "")' "$1" 2>/dev/null || true ;;
    zenity) zenity --entry --title=Bede --width=460 --text="$1" 2>/dev/null || true ;;
    *) printf '%s ' "$1" >&2; read -r answer || true; printf '%s' "$answer" ;;
  esac
}
choose_folder() {
  local answer=""
  case "$ui" in
    mac) mac 'POSIX path of (choose folder with prompt (item 1 of argv))' "$1" 2>/dev/null || true ;;
    zenity) zenity --file-selection --directory --title="$1" 2>/dev/null || true ;;
    *) printf '%s ' "$1" >&2; read -r answer || true; printf '%s' "$answer" ;;
  esac
}
choose_file() {  # <prompt> <starting folder>
  local answer=""
  case "$ui" in
    mac) mac 'POSIX path of (choose file with prompt (item 1 of argv) default location (POSIX file (item 2 of argv)))' "$1" "$2" 2>/dev/null || true ;;
    zenity) zenity --file-selection --title="$1" --filename="${2%/}/" 2>/dev/null || true ;;
    *) printf '%s ' "$1" >&2; read -r answer || true; printf '%s' "$answer" ;;
  esac
}

# ── Which installation ──────────────────────────────────────────────────────
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
folder="${2:-}"
if [[ -z "$folder" ]]; then
  if [[ "$(uname -s)" == Darwin ]]; then data="$HOME/Library/Application Support/Bede"
  else data="${XDG_DATA_HOME:-$HOME/.local/share}/Bede"; fi
  for candidate in "$here/../.." "$here" "$data/Homeschool/local/bede-operator" "$data"/Campus/*/bede-operator; do
    [[ -f "$candidate/.env" ]] && { folder="$(cd "$candidate" && pwd)"; break; }
  done
fi
[[ -n "$folder" && -f "$folder/.env" ]] || { info "$t_none"; exit 1; }
cd "$folder"

env_value() { sed -n "s/^$1=//p" .env | tail -n 1; }
[[ ",$(env_value COMPOSE_PROFILES)," == *,local-db,* ]] || { info "$t_remote"; exit 1; }

compose=(docker compose)
if [[ -f compose.yaml ]]; then
  if [[ "$folder" =~ /Campus/([^/]+)/bede-operator$ ]]; then project="bede_campus_${BASH_REMATCH[1]//-/_}"
  else project="bede_homeschool_local"; fi
  export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-$project}"
  compose+=(--env-file .env -f compose.yaml)
  grep -qx 'BEDE_LAN_ENABLED=true' .env && compose+=(-f compose.lan.yaml)
  up=(up -d --no-build --pull never)
else
  up=(up -d)
fi
tool="$here/bede_snapshot.py"
[[ -f "$tool" ]] || tool="$folder/bede_snapshot.py"

log="$folder/snapshot.log"
work="$folder/snapshot-work"
rm -rf "$work"
mkdir -m 700 "$work"
trap 'rm -rf "$work"' EXIT

run() { "$@" >>"$log" 2>&1; }
dc() { run "${compose[@]}" "$@"; }
tool_run() {  # <args for bede_snapshot.py>, in the API image with only $work
  local user=()
  [[ "$(uname -s)" == Linux ]] && user=(--user "$(id -u):$(id -g)")
  cp "$tool" "$work/bede_snapshot.py"
  "${compose[@]}" run --rm --no-deps -T ${user[@]+"${user[@]}"} -e BEDE_SNAPSHOT_CODE \
    -v "$work:/work" --entrypoint python api /work/bede_snapshot.py "$@" 2>>"$log"
}
wait_db() {
  local _
  for _ in $(seq 1 60); do
    dc exec -T db pg_isready -U sage -d postgres && return 0
    sleep 2
  done
  return 1
}

docker info >/dev/null 2>&1 || { info "$t_engine"; exit 1; }

# A complete copy of what is here now into <file>.
make_snapshot() {  # <destination file> <public key>
  rm -rf "$work/in" && mkdir -p "$work/in/caddy"
  dc "${up[@]}" db && wait_db &&
    dc exec -T db pg_dump -U sage -d bede -f /tmp/bede-snapshot.sql &&
    dc cp db:/tmp/bede-snapshot.sql "$work/in/db.sql" &&
    dc exec -T db rm -f /tmp/bede-snapshot.sql || return 1
  cp .env "$work/in/env"
  [[ -f RELEASE ]] && cp RELEASE "$work/in/release"
  # The local certificate authority, so tablets keep trusting this Bede.
  dc cp caddy:/data/. "$work/in/caddy" || true
  tool_run seal /work/in /work/out.bedesnapshot "$2" >>"$log" || return 1
  cp "$work/out.bedesnapshot" "$1" && cmp -s "$work/out.bedesnapshot" "$1" || return 1
  rm -rf "$work/in" "$work/out.bedesnapshot"
}

stamp() { date -u +%Y%m%d-%H%M%S; }

if [[ "$action" == backup ]]; then
  if [[ ! -s snapshot-key.pub ]]; then
    made="$(tool_run newkey)" || { info "$t_failed\n$log"; exit 1; }
    code="$(printf '%s\n' "$made" | sed -n 1p)"
    public="$(printf '%s\n' "$made" | sed -n 2p)"
    [[ "$public" =~ ^[0-9a-f]{64}$ ]] || { info "$t_failed\n$log"; exit 1; }
    info "$t_code_new\n\n$code"
    typed="$(ask_text "$t_code_check" | tr -d ' ' | tr '[:lower:]' '[:upper:]')"
    [[ "$typed" == "${code##*-}" ]] || { info "$t_code_bad"; exit 1; }
    printf '%s\n' "$public" > snapshot-key.pub
  fi
  destination="$(sed -n 1p snapshot-folder 2>/dev/null || true)"
  if [[ -z "$destination" || ! -d "$destination" ]]; then
    destination="$(choose_folder "$t_where")"
    [[ -d "$destination" ]] || { info "$t_cancel"; exit 0; }
    printf '%s\n' "$destination" > snapshot-folder
  fi
  file="${destination%/}/bede-$(stamp).bedesnapshot"
  busy "$t_saving"
  make_snapshot "$file" "$(cat snapshot-key.pub)" || { rm -f "$file"; info "$t_failed\n$log"; exit 1; }
  info "$t_saved$file"
  exit 0
fi

# ── Restore ─────────────────────────────────────────────────────────────────
start="$(sed -n 1p snapshot-folder 2>/dev/null || true)"
[[ -d "$start" ]] || start="$HOME"
source_file="$(choose_file "$t_pick" "$start")"
[[ -f "$source_file" ]] || { info "$t_cancel"; exit 0; }
BEDE_SNAPSHOT_CODE="$(ask_text "$t_code_ask")"
[[ -n "$BEDE_SNAPSHOT_CODE" ]] || { info "$t_cancel"; exit 0; }
export BEDE_SNAPSHOT_CODE
cp "$source_file" "$work/chosen.bedesnapshot"
# Nothing on this computer changes until the whole file has opened.
tool_run open /work/chosen.bedesnapshot /work/restore >>"$log" || { info "$t_wrong"; exit 1; }
public="$(tool_run public)"
unset BEDE_SNAPSHOT_CODE
new="$work/restore"
[[ -s "$new/db.sql" && -s "$new/env" ]] || { info "$t_wrong"; exit 1; }
password="$(sed -n 's/^POSTGRES_PASSWORD=//p' "$new/env" | tail -n 1)"
[[ "$password" =~ ^[A-Za-z0-9._~-]+$ ]] || { info "$t_failed\n$log"; exit 1; }
if [[ -f RELEASE && -f "$new/release" ]] && ! cmp -s RELEASE "$new/release"; then
  confirm "$t_other" || { info "$t_cancel"; exit 0; }
fi
confirm "$t_replace" || { info "$t_cancel"; exit 0; }
busy "$t_restoring"

# Keep the opened snapshot out of make_snapshot's way, then save what is here.
safety="$folder/before-restore-$(stamp).bedesnapshot"
if ! make_snapshot "$safety" "$public"; then
  safety=""
  confirm "$t_nosafety" || { info "$t_cancel"; exit 0; }
fi

broken() { info "$t_broken\n${safety:-$log}"; exit 1; }
printf "ALTER ROLE sage PASSWORD '%s';\n" "$password" > "$work/role.sql"
cp "$new/env" .env && chmod 600 .env || broken
dc down --remove-orphans || broken
dc "${up[@]}" db && wait_db || broken
dc cp "$work/role.sql" db:/tmp/role.sql &&
  dc exec -T db psql -X -q -v ON_ERROR_STOP=1 -U sage -d postgres -f /tmp/role.sql &&
  dc exec -T db rm -f /tmp/role.sql || broken
# The migrator creates the database users the backup's permissions name.
dc run --rm -T migrate || broken
dc exec -T db psql -X -q -v ON_ERROR_STOP=1 -U sage -d postgres -c 'DROP DATABASE bede WITH (FORCE)' &&
  dc exec -T db psql -X -q -v ON_ERROR_STOP=1 -U sage -d postgres -c 'CREATE DATABASE bede OWNER sage' &&
  dc cp "$new/db.sql" db:/tmp/bede-snapshot.sql &&
  dc exec -T db psql -X -q -v ON_ERROR_STOP=1 --single-transaction -U sage -d bede -f /tmp/bede-snapshot.sql &&
  dc exec -T db rm -f /tmp/bede-snapshot.sql || broken
dc run --rm -T migrate || broken
if [[ -d "$new/caddy" && -n "$(ls -A "$new/caddy")" ]]; then
  dc "${up[@]}" --no-deps caddy && dc cp "$new/caddy/." caddy:/data && dc restart caddy || broken
fi
dc "${up[@]}" || broken
printf '%s\n' "$public" > snapshot-key.pub
info "$t_restored"
