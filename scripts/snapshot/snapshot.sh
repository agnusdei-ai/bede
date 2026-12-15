#!/usr/bin/env bash
# One-click full snapshot and restore of a Bede installation (macOS, Linux).
#   snapshot.sh backup|restore|status [installation folder]
# Every question is a dialog, in English or Spanish; a terminal is used only
# where there is no desktop. Windows: packaging/windows/BedeControl.ps1.
set -euo pipefail
umask 077
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin"

action="${1:-}"
[[ "$action" == backup || "$action" == restore || "$action" == status ]] || { echo "Usage: snapshot.sh backup|restore|status [folder]" >&2; exit 2; }

lang="${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}"
if [[ "$(uname -s)" == Darwin && -z "${BEDE_NO_DIALOGS:-}" ]]; then
  lang="$(defaults read -g AppleLanguages 2>/dev/null | tr -d '() "\n' | cut -d, -f1 || true)"
fi
case "$lang" in
  es*)
    t_none="Bede todavía no está configurado en esta computadora."
    t_remote="Este Bede guarda sus datos con un proveedor en línea. Use las copias de seguridad de ese proveedor."
    t_engine="Abra Docker, espere a que esté funcionando e inténtelo de nuevo."
    t_code_new="Escriba este CÓDIGO DE RESTAURACIÓN en papel y guárdelo lejos de esta computadora. Sin él nadie puede usar sus copias. No se vuelve a mostrar.\n\nNo es el Kit de recuperación que usa para entrar."
    t_code_type="Escriba el código de restauración completo desde su papel."
    t_code_bad="No coincide con el que se mostró. Revise su papel."
    t_code_nothing="No se guardó nada. Elija Guardar una copia cuando tenga papel y lápiz."
    t_code_check="Escriba su código de restauración para saber que aún lo tiene. Déjelo vacío si no lo encuentra."
    t_code_renew="Ese no es el código de sus copias. ¿Crear un código nuevo ahora? Las copias que ya tiene solo se abrirán con el código anterior."
    t_where="Elija dónde guardar las copias (una memoria USB es lo mejor)."
    t_saving="Guardando la copia. No apague la computadora..."
    t_saved="Copia de seguridad guardada en"
    t_saved_note="La copia coincide con lo creado. Esto no es una prueba de restauración. Desconecte el disco y guárdelo aparte."
    t_st_where="Guardada en"
    t_connect="Conecte %s y vuelva a intentarlo."
    t_elsewhere="¿Prefiere elegir otro lugar?"
    t_failed="La copia no se pudo hacer. No se cambió nada en esta computadora y las copias anteriores siguen igual. Detalles:"
    t_busy="Hay otra copia o restauración en curso. Espere a que termine."
    t_pick="Elija la copia que desea restaurar."
    t_code_ask="Escriba su Kit de recuperación. Para una copia anterior, escriba el código de restauración con el que se hizo."
    t_wrong="Ese Kit o código no abre esta copia, o el archivo está dañado. No se cambió nada."
    t_sum_made="Copia hecha"
    t_sum_other="de otra versión de Bede"
    t_sum_file="En la copia"
    t_sum_now="En esta computadora ahora"
    t_sum_children="niños"
    t_sum_records="registros"
    t_unknown="no se sabe"
    t_replace="Restaurar REEMPLAZA lo que hay en esta computadora con la copia: registros, ajustes, claves, PIN de entrada y certificado. Si esta computadora ya tiene un Kit de recuperación, lo conserva. Antes se guarda lo actual.\n\n¿Continuar?"
    t_nosafety="No se pudo leer lo actual, así que no se puede guardar antes. ¿Restaurar de todos modos?"
    t_restoring="Restaurando. No apague la computadora..."
    t_restored="Bede quedó restaurado y está respondiendo."
    t_counted="Contado otra vez después de restaurar"
    t_differ="Los números no coinciden con la copia. Abra Bede y revise sus registros."
    t_unchanged="La restauración no funcionó. No se cambió nada. Detalles:"
    t_rolled="La restauración no funcionó. Bede volvió a quedar como antes. Detalles:"
    t_broken="La restauración no terminó y puede que Bede no arranque. Lo que había antes está guardado aquí. Elija Restaurar y selecciónelo:"
    t_kept="Lo que había antes está guardado aquí (se abre con lo que acaba de escribir)"
    t_key_kept="Las próximas copias de esta computadora siguen usando su propio código, no el que acaba de escribir."
    t_key_new="Las próximas copias de esta computadora usarán el código que acaba de escribir."
    t_interrupted="Una restauración anterior no terminó. Elija Restaurar primero. Lo que había antes está guardado aquí:"
    t_cancel="No se cambió nada."
    t_st_never="Nunca se ha guardado una copia."
    t_st_last="Última copia correcta"
    t_st_note="(archivo comprobado, restauración no probada)"
    t_st_away="Su memoria no está conectada ahora."
    t_st_failed="El último intento no funcionó"
    t_kit_check="Escriba su Kit de recuperación para saber que aún lo tiene. Las copias se abren con él."
    t_kit_missing="No coincide. La copia se hará, pero solo se abre con su Kit de recuperación. Si lo perdió, elija Ayúdame a entrar en Bede para obtener uno nuevo."
    t_kit_first="Primero necesita su Kit de recuperación, que es lo que abre las copias. Elija Ayúdame a entrar en Bede y guarde el Kit que se muestra."
    t_kit_later="Su Kit de recuperación es anterior y no puede abrir copias, así que esta usa su código de restauración. Para tener una sola cosa que guardar, elija Ayúdame a entrar en Bede y obtenga un Kit nuevo."
    t_kit_opens="Esta copia se abre con el Kit marcado"
    t_kit_same="Las próximas copias se abren con el Kit de recuperación que acaba de escribir."
    t_kit_own="Esta computadora conserva su propio Kit de recuperación, y las próximas copias se abren con él. Kit:"
    t_st_kit="Kit de recuperación confirmado"
    t_st_nokit="Kit de recuperación aún sin confirmar."
    t_st_code="Código de restauración confirmado"
    t_st_nocode="Código de restauración aún sin confirmar."
    t_st_restored="Última restauración en esta computadora" ;;
  *)
    t_none="Bede is not set up on this computer yet."
    t_remote="This Bede keeps its data with an online provider. Use that provider's backups."
    t_engine="Open Docker, wait until it is running, then try again."
    t_code_new="Write this RESTORE CODE on paper and keep it away from this computer. Without it nobody can use your backups. It is not shown again.\n\nIt is not the Recovery Kit you use to sign in."
    t_code_type="Type the whole restore code from your paper."
    t_code_bad="That does not match what was shown. Check your paper."
    t_code_nothing="Nothing was saved. Choose Back up again when you have pen and paper."
    t_code_check="Type your restore code so we know you still have it. Leave it empty if you cannot find it."
    t_code_renew="That is not the code for your backups. Make a new code now? Backups you already have will still open only with the old code."
    t_where="Choose where to keep backups (a USB drive is best)."
    t_saving="Saving the backup. Do not turn off the computer..."
    t_saved="Backup saved to"
    t_saved_note="The copy matches what was made. This is not a restore test. Unplug the drive and keep it somewhere else."
    t_st_where="Saved to"
    t_connect="Connect %s, then try again."
    t_elsewhere="Choose a different place instead?"
    t_failed="The backup did not work. Nothing on this computer was changed, and earlier backups are as they were. Details:"
    t_busy="Another backup or restore is running. Wait for it to finish."
    t_pick="Choose the backup to restore."
    t_code_ask="Type your Recovery Kit. For an older backup, type the restore code it was made with."
    t_wrong="That Kit or code does not open this backup, or the file is damaged. Nothing was changed."
    t_sum_made="Backup made"
    t_sum_other="from another version of Bede"
    t_sum_file="In the backup"
    t_sum_now="On this computer now"
    t_sum_children="children"
    t_sum_records="records"
    t_unknown="not known"
    t_replace="Restoring REPLACES what is on this computer with the backup: records, settings, keys, sign-in PIN and certificate. A computer that already has a Recovery Kit keeps it. What is here now is saved first.\n\nContinue?"
    t_nosafety="What is here now could not be read, so it cannot be saved as a backup first. Restore anyway?"
    t_restoring="Restoring. Do not turn off the computer..."
    t_restored="Bede has been restored and is answering."
    t_counted="Counted again after restoring"
    t_differ="The numbers differ from the backup. Open Bede and check your records."
    t_unchanged="The restore did not work. Nothing was changed. Details:"
    t_rolled="The restore did not work. Bede was put back the way it was before. Details:"
    t_broken="The restore did not finish and Bede may not start. What was there before is saved here. Choose Restore and pick it:"
    t_kept="What was here before is saved here (it opens with what you just typed)"
    t_key_kept="Future backups on this computer still use its own code, not the one you just typed."
    t_key_new="Future backups on this computer will use the code you just typed."
    t_interrupted="An earlier restore did not finish. Choose Restore first. What was there before it is saved here:"
    t_cancel="Nothing was changed."
    t_st_never="Never backed up."
    t_st_last="Last successful backup"
    t_st_note="(copy checked, restore not tested)"
    t_st_away="The drive with it is not connected now."
    t_st_failed="The last try did not work"
    t_kit_check="Type your Recovery Kit so we know you still have it. It is what opens your backups."
    t_kit_missing="That does not match. The backup will be made, but only your Recovery Kit opens it. If you lost it, use Help me sign in to Bede to get a new one."
    t_kit_first="You need your Recovery Kit first: it is what opens backups. Use Help me sign in to Bede, and keep the Kit it shows."
    t_kit_later="Your Recovery Kit is an older one that cannot open backups, so this one uses your restore code. To have one thing to keep, use Help me sign in to Bede for a new Kit."
    t_kit_opens="This backup opens with the Kit marked"
    t_kit_same="Future backups open with the Recovery Kit you just typed."
    t_kit_own="This computer keeps its own Recovery Kit, and future backups open with it. Kit:"
    t_st_kit="Recovery Kit confirmed"
    t_st_nokit="Recovery Kit not confirmed yet."
    t_st_code="Restore code confirmed"
    t_st_nocode="Restore code not confirmed yet."
    t_st_restored="Last restore on this computer" ;;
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
# The restore code is shown through standard input, never on a command line,
# where any program on the computer could read it.
secret_info() {
  local text; text="$(printf '%b' "$1")"
  case "$ui" in
    mac) text="${text//\\/\\\\}"; text="${text//\"/\\\"}"
      printf 'display dialog "%s" with title "Bede" buttons {"OK"} default button "OK"\n' "$text" | osascript - >/dev/null ;;
    zenity) printf '%s\n' "$text" | zenity --text-info --title=Bede --width=560 --height=320 >/dev/null 2>&1 ;;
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
state() { [[ ! -f snapshot-status ]] || sed -n "s/^$1=//p" snapshot-status | tail -n 1; }
remember() {  # <key> <value>; an empty value forgets the key
  local rest=""
  [[ -f snapshot-status ]] && rest="$(grep -v "^$1=" snapshot-status || true)"
  { [[ -n "$rest" ]] && printf '%s\n' "$rest"; [[ -n "$2" ]] && printf '%s=%s\n' "$1" "$2"; true; } > snapshot-status
}
place_name() { basename "$1"; }
now() { date '+%Y-%m-%d %H:%M'; }
stamp() { date +%Y%m%d-%H%M%S; }

if [[ "$action" == status ]]; then
  if [[ -f snapshot-interrupted ]]; then printf '%s\n%s\n' "$t_interrupted" "$(sed -n 1p snapshot-interrupted)"; fi
  last="$(state last_ok)"
  if [[ -z "$last" ]]; then
    printf '%s\n' "$t_st_never"
  else
    printf '%s: %s %s\n' "$t_st_last" "$last" "$t_st_note"
    [[ -z "$(state last_file)" ]] || printf '%s: %s\n' "$t_st_where" "$(place_name "$(dirname "$(state last_file)")")"
    [[ -f "$(state last_file)" ]] || printf '%s\n' "$t_st_away"
  fi
  [[ -z "$(state last_failed)" ]] || printf '%s: %s\n' "$t_st_failed" "$(state last_failed)"
  confirmed="$(state code_confirmed)"
  code_label="$t_st_code"; missing_label="$t_st_nocode"
  kit="$(state kit_id)"
  if [[ -n "$kit" ]]; then code_label="$t_st_kit ($kit)"; missing_label="$t_st_nokit"; fi
  if [[ -n "$confirmed" ]]; then printf '%s: %s\n' "$code_label" "${confirmed#* }"; else printf '%s\n' "$missing_label"; fi
  [[ -z "$(state restored)" ]] || printf '%s: %s\n' "$t_st_restored" "$(state restored)"
  exit 0
fi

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
lock="$folder/snapshot-lock"
# One at a time: two runs would delete each other's work.
if ! mkdir "$lock" 2>/dev/null; then
  holder="$(cat "$lock/pid" 2>/dev/null || true)"
  if [[ -n "$holder" ]] && kill -0 "$holder" 2>/dev/null; then info "$t_busy"; exit 1; fi
  rm -rf "$lock"; mkdir "$lock" || { info "$t_busy"; exit 1; }
fi
echo $$ > "$lock/pid"
rm -rf "$work"
mkdir -m 700 "$work"
trap 'rm -rf "$work" "$lock"' EXIT

run() { "$@" >>"$log" 2>&1; }
dc() { run "${compose[@]}" "$@"; }
tool_run() {  # <args for bede_snapshot.py>, in the API image with only $work
  local user=()
  [[ "$(uname -s)" == Linux ]] && user=(--user "$(id -u):$(id -g)")
  cp "$tool" "$work/bede_snapshot.py"
  "${compose[@]}" run --rm --no-deps -T ${user[@]+"${user[@]}"} -e BEDE_SNAPSHOT_CODE \
    -v "$work:/work" --entrypoint python api /work/bede_snapshot.py "$@" 2>>"$log"
}
public_of() {  # <typed code>: its public key, or nothing
  BEDE_SNAPSHOT_CODE="$1" tool_run public || true
}
# The Recovery Kit's record lives in Bede's database. Only "import" reads stdin.
kit_state() {
  "${compose[@]}" run --rm --no-deps -T --entrypoint python api -m scripts.kit_state "$@" 2>>"$log"
}
wait_db() {
  local _
  for _ in $(seq 1 60); do
    dc exec -T db pg_isready -U sage -d postgres && return 0
    sleep 2
  done
  return 1
}
# Ready means Bede answers with its database and its key, not only that
# containers started.
wait_api() {
  local _
  for _ in $(seq 1 "${BEDE_SNAPSHOT_API_TRIES:-90}"); do
    dc exec -T api python -c 'import urllib.request; urllib.request.urlopen("http://localhost:8000/health", timeout=5)' && return 0
    sleep 2
  done
  return 1
}

docker info >/dev/null 2>&1 || { info "$t_engine"; exit 1; }

# A readable copy of what is here now into <folder>. Reads only.
gather() {
  rm -rf "$1" && mkdir -p "$1/caddy"
  dc "${up[@]}" db && wait_db &&
    dc exec -T db pg_dump -U sage -d bede -f /tmp/bede-snapshot.sql &&
    dc cp db:/tmp/bede-snapshot.sql "$1/db.sql" || { dc exec -T db rm -f /tmp/bede-snapshot.sql; return 1; }
  dc exec -T db rm -f /tmp/bede-snapshot.sql
  cp .env "$1/env"
  [[ -f RELEASE ]] && cp RELEASE "$1/release"
  now > "$1/made"
  # The local certificate authority, so tablets keep trusting this Bede.
  dc cp caddy:/data/. "$1/caddy" || true
}
seal_to() {  # <folder under $work> <destination file> <public key>
  tool_run seal "/work/$(basename "$1")" /work/out.bedesnapshot "$3" >>"$log" || return 1
  cp "$work/out.bedesnapshot" "$2" && cmp -s "$work/out.bedesnapshot" "$2" || { rm -f "$2"; return 1; }
  rm -f "$work/out.bedesnapshot"
}

# Show a code, and keep its public half only once the whole code has been
# typed back from paper.
new_code() {
  local made code public attempt typed
  made="$(tool_run newkey)" || return 1
  code="$(printf '%s\n' "$made" | sed -n 1p)"
  public="$(printf '%s\n' "$made" | sed -n 2p)"
  [[ "$public" =~ ^[0-9a-f]{64}$ ]] || return 1
  for attempt in 1 2 3; do
    secret_info "$t_code_new\n\n$code"
    typed="$(ask_text "$t_code_type")"
    [[ -n "$typed" ]] || break
    if [[ "$(public_of "$typed")" == "$public" ]]; then
      printf '%s\n' "$public" > snapshot-key.pub
      remember code_confirmed "$(date +%s) $(date +%Y-%m-%d)"
      return 0
    fi
    info "$t_code_bad"
  done
  info "$t_code_nothing"
  exit 1
}
check_code() {  # every 90 days, or when never confirmed
  local confirmed typed
  confirmed="$(state code_confirmed)"; confirmed="${confirmed%% *}"
  [[ -z "$confirmed" ]] || (( $(date +%s) - confirmed > 90 * 86400 )) || return 0
  typed="$(ask_text "$t_code_check")"
  if [[ -n "$typed" && "$(public_of "$typed")" == "$(cat snapshot-key.pub)" ]]; then
    remember code_confirmed "$(date +%s) $(date +%Y-%m-%d)"
  elif confirm "$t_code_renew"; then
    new_code || backup_failed
  else
    remember code_confirmed ""
  fi
}
check_kit() {  # every 90 days, or when the Kit is new to this computer
  local confirmed typed
  confirmed="$(state code_confirmed)"; confirmed="${confirmed%% *}"
  [[ -z "$confirmed" ]] || (( $(date +%s) - confirmed > 90 * 86400 )) || return 0
  typed="$(ask_text "$t_kit_check")"
  if [[ -n "$typed" && "$(public_of "$typed")" == "$(cat snapshot-key.pub)" ]]; then
    remember code_confirmed "$(date +%s) $(date +%Y-%m-%d)"
  else
    remember code_confirmed ""
    info "$t_kit_missing"
  fi
}
backup_failed() {
  remember last_failed "$(now)"
  info "$t_failed\n$log"
  exit 1
}

if [[ "$action" == backup ]]; then
  [[ ! -f snapshot-interrupted ]] || { info "$t_interrupted\n$(sed -n 1p snapshot-interrupted)"; exit 1; }
  dc "${up[@]}" db && wait_db || backup_failed
  kit="$(kit_state public </dev/null)" || backup_failed
  kit_id=""; note=""
  if [[ "${kit%% *}" =~ ^[0-9a-f]{64}$ ]]; then
    kit_id="${kit##* }"
    if [[ "$(cat snapshot-key.pub 2>/dev/null || true)" != "${kit%% *}" ]]; then
      printf '%s\n' "${kit%% *}" > snapshot-key.pub
      remember code_confirmed ""
    fi
    remember kit_id "$kit_id"
    check_kit
  else
    passwordless=false
    [[ "$kit" != old && "$(env_value BEDE_PASSWORDLESS_SETUP)" != true ]] || passwordless=true
    remember kit_id ""
    if [[ -s snapshot-key.pub ]]; then check_code
    elif $passwordless; then info "$t_kit_first"; exit 1
    else new_code || backup_failed
    fi
    ! $passwordless || note="\n\n$t_kit_later"
  fi
  destination="$(sed -n 1p snapshot-folder 2>/dev/null || true)"
  if [[ -n "$destination" && ! -d "$destination" ]]; then
    printf -v missing "$t_connect" "$(place_name "$destination")"
    confirm "$missing\n\n$t_elsewhere" || exit 1
    destination=""
  fi
  if [[ -z "$destination" ]]; then
    destination="$(choose_folder "$t_where")"
    [[ -d "$destination" ]] || { info "$t_cancel"; exit 0; }
    printf '%s\n' "$destination" > snapshot-folder
  fi
  file="${destination%/}/bede-$(stamp)${kit_id:+-kit-$kit_id}.bedesnapshot"
  busy "$t_saving"
  { gather "$work/in" && seal_to "$work/in" "$file" "$(cat snapshot-key.pub)"; } || backup_failed
  remember last_ok "$(now)"; remember last_file "$file"; remember last_failed ""
  info "$t_saved $(place_name "$destination").\n\n$t_saved_note\n\n$file$note"
  exit 0
fi

# ── Restore ─────────────────────────────────────────────────────────────────
# A computer that already has a restore code keeps it: restoring an older
# backup must never change which code opens the backups made from now on.
own_key="$(cat snapshot-key.pub 2>/dev/null || true)"
start="$(sed -n 1p snapshot-folder 2>/dev/null || true)"
[[ -d "$start" ]] || start="$HOME"
source_file="$(choose_file "$t_pick" "$start")"
[[ -f "$source_file" ]] || { info "$t_cancel"; exit 0; }
ask="$t_code_ask"
[[ "$(basename "$source_file")" =~ -kit-([0-9A-F]{6}) ]] && ask="$ask\n\n$t_kit_opens ${BASH_REMATCH[1]}."
BEDE_SNAPSHOT_CODE="$(ask_text "$ask")"
[[ -n "$BEDE_SNAPSHOT_CODE" ]] || { info "$t_cancel"; exit 0; }
export BEDE_SNAPSHOT_CODE
cp "$source_file" "$work/chosen.bedesnapshot"
# Nothing on this computer changes until the whole file has opened.
tool_run open /work/chosen.bedesnapshot /work/restore >>"$log" || { info "$t_wrong"; exit 1; }
public="$(tool_run public)"
unset BEDE_SNAPSHOT_CODE
new="$work/restore"
[[ -s "$new/db.sql" && -s "$new/env" ]] || { info "$t_wrong"; exit 1; }
password_in() { sed -n 's/^POSTGRES_PASSWORD=//p' "$1" | tail -n 1; }
usable_password() { [[ "$1" =~ ^[A-Za-z0-9._~-]+$ ]]; }
usable_password "$(password_in "$new/env")" || { info "$t_unchanged\n$log"; exit 1; }

# The summary: what is in the file, and what would be replaced.
before="$work/before"
have_before=true
gather "$before" || have_before=false
# This computer's Kit, to be carried into the restored data.
own_kit="$(kit_state export </dev/null || true)"
keep_kit() { [[ -z "$own_kit" ]] || printf '%s\n' "$own_kit" | kit_state import >>"$log"; }
value() { printf '%s\n' "$1" | sed -n "s/^$2=//p"; }
in_file="$(tool_run summary /work/restore)" || { info "$t_wrong"; exit 1; }
counts() { printf '%s %s, %s %s' "$(value "$1" children)" "$t_sum_children" "$(value "$1" records)" "$t_sum_records"; }
now_line="$t_unknown"
$have_before && now_line="$(counts "$(tool_run summary /work/before)")"
made="$(value "$in_file" made)"
[[ -f RELEASE && -f "$new/release" ]] && ! cmp -s RELEASE "$new/release" && made="$made ($t_sum_other)"
confirm "$t_sum_made: $made\n$t_sum_file: $(counts "$in_file")\n$t_sum_now: $now_line\n\n$t_replace" || { info "$t_cancel"; exit 0; }
busy "$t_restoring"

safety=""
kept="$folder/before-restore-$(stamp).bedesnapshot"
if $have_before && seal_to "$before" "$kept" "$public"; then
  safety="$kept"
else
  confirm "$t_nosafety" || { info "$t_cancel"; exit 0; }
fi

id="$(date +%Y%m%d%H%M%S)"
incoming="bede_incoming_$id"
previous="bede_before_$id"
psql=(exec -T db psql -X -q -v ON_ERROR_STOP=1 -U sage)
sql() { dc "${psql[@]}" -d postgres -c "$1"; }
exists() { "${compose[@]}" "${psql[@]}" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$1'" 2>>"$log" | grep -q 1; }
set_password() {  # <env file>: the database owner's password must match it
  local password; password="$(password_in "$1")"
  usable_password "$password" || return 0
  printf "ALTER ROLE sage PASSWORD '%s';\n" "$password" > "$work/role.sql"
  dc cp "$work/role.sql" db:/tmp/role.sql &&
    dc "${psql[@]}" -d postgres -f /tmp/role.sql &&
    dc exec -T db rm -f /tmp/role.sql
}
put_certificates() {  # <caddy folder>
  [[ -d "$1" && -n "$(ls -A "$1")" ]] || return 0
  dc "${up[@]}" --no-deps caddy && dc cp "$1/." caddy:/data && dc restart caddy
}

# 1. Load the backup beside the current data. Any failure leaves Bede as it was.
load_incoming() {
  dc "${up[@]}" db && wait_db || return 1
  # The migrator creates the database users the backup's permissions name.
  dc run --rm -T migrate || true
  sql "CREATE DATABASE $incoming OWNER sage" &&
    dc cp "$new/db.sql" db:/tmp/bede-snapshot.sql &&
    dc "${psql[@]}" --single-transaction -d "$incoming" -f /tmp/bede-snapshot.sql
}
if ! load_incoming; then
  dc exec -T db rm -f /tmp/bede-snapshot.sql
  sql "DROP DATABASE IF EXISTS $incoming"
  info "$t_unchanged\n$log"
  exit 1
fi
dc exec -T db rm -f /tmp/bede-snapshot.sql

# 2. Swap it in. The current database is renamed, not deleted, until Bede answers.
cp .env "$work/env.before"
# An earlier unfinished restore keeps its own record until one succeeds.
was_broken=false
[[ ! -f snapshot-interrupted ]] || was_broken=true
$was_broken || printf '%s\n' "${safety:-$log}" > snapshot-interrupted
swap_in() {
  dc down --remove-orphans && cp "$new/env" .env && chmod 600 .env &&
    dc "${up[@]}" db && wait_db || return 1
  if exists bede; then sql "ALTER DATABASE bede RENAME TO $previous" || return 1; fi
  sql "ALTER DATABASE $incoming RENAME TO bede" && set_password .env &&
    dc run --rm -T migrate && keep_kit && put_certificates "$new/caddy" && dc "${up[@]}" && wait_api
}
put_back() {
  dc down --remove-orphans
  cp "$work/env.before" .env && chmod 600 .env && dc "${up[@]}" db && wait_db || return 1
  if exists "$previous"; then
    if exists bede; then sql "ALTER DATABASE bede RENAME TO $incoming" || return 1; fi
    sql "ALTER DATABASE $previous RENAME TO bede" || return 1
  fi
  sql "DROP DATABASE IF EXISTS $incoming"
  set_password .env && dc run --rm -T migrate && put_certificates "$before/caddy" && dc "${up[@]}" && wait_api
}
# Stopped half-way (a closed window, a shutdown): put things back first.
trap 'trap "" INT TERM HUP; put_back && ! $was_broken && rm -f snapshot-interrupted; exit 1' INT TERM HUP
if ! swap_in; then
  if put_back; then
    $was_broken || rm -f snapshot-interrupted
    info "$t_rolled\n$log"
  else
    info "$t_broken\n${safety:-$log}"
  fi
  exit 1
fi
trap - INT TERM HUP
rm -f snapshot-interrupted
[[ -n "$safety" ]] && sql "DROP DATABASE IF EXISTS $previous"
key_line=""
kit="$(kit_state public </dev/null || true)"
if [[ "${kit%% *}" =~ ^[0-9a-f]{64}$ ]]; then
  # The computer's Kit, or on a computer without one, the backup's.
  printf '%s\n' "${kit%% *}" > snapshot-key.pub
  remember kit_id "${kit##* }"
  if [[ "${kit%% *}" == "$public" ]]; then key_line="$t_kit_same"
  else key_line="$t_kit_own ${kit##* }"; fi
  [[ "${kit%% *}" == "$own_key" || "${kit%% *}" == "$public" ]] || remember code_confirmed ""
elif [[ -z "$own_key" ]]; then
  printf '%s\n' "$public" > snapshot-key.pub
  key_line="$t_key_new"
elif [[ "$own_key" != "$public" ]]; then
  key_line="$t_key_kept"
fi
# Only what was just typed has been proven to be on paper.
[[ "$(cat snapshot-key.pub)" != "$public" ]] || remember code_confirmed "$(date +%s) $(date +%Y-%m-%d)"
remember restored "$(now)"

message="$t_restored"
if gather "$work/after" && after="$(tool_run summary /work/after)"; then
  message="$message\n\n$t_counted: $(counts "$after")"
  [[ "$(value "$after" children)/$(value "$after" records)" == "$(value "$in_file" children)/$(value "$in_file" records)" ]] ||
    message="$message\n$t_differ"
fi
[[ -z "$key_line" ]] || message="$message\n\n$key_line"
[[ -z "$safety" ]] || message="$message\n\n$t_kept:\n$safety"
info "$message"
