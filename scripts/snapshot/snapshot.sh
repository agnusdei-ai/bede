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
    t_where="Elija dónde guardar las copias (una memoria USB es lo mejor)."
    t_saving="Guardando la copia. No apague la computadora..."
    t_saved="Copia de seguridad guardada en"
    t_saved_note="La copia coincide con lo creado. Esto no es una prueba de restauración. Desconecte el disco y guárdelo aparte."
    t_st_where="Guardada en"
    t_no_certificate="No se pudo copiar el certificado en el que confían sus tabletas. Lo demás está en la copia. Si la restaura, quizá tenga que volver a confiar en Bede en cada tableta."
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
    t_interrupted="Una restauración anterior no terminó. Elija Restaurar primero. Lo que había antes está guardado aquí:"
    t_cancel="No se cambió nada."
    t_st_never="Bede no tiene registro de ninguna copia hecha en esta computadora. Si esta computadora falla, podría perder los registros de sus hijos. Elija Back up Bede (guardar una copia)."
    t_st_old="Si esta computadora falla, perdería el trabajo hecho desde entonces. Elija Back up Bede (guardar una copia)."
    t_st_last="Última copia correcta"
    t_st_note="(archivo comprobado, restauración no probada)"
    t_st_away="Su memoria no está conectada ahora."
    t_st_failed="El último intento no funcionó"
    t_kit_check="Escriba su Kit de recuperación para saber que aún lo tiene. Las copias se abren con él."
    t_kit_missing="No coincide. La copia se hará, pero solo se abre con su Kit de recuperación. Si lo perdió, elija Ayúdame a entrar en Bede para obtener uno nuevo."
    t_kit_opens="Esta copia se abre con el Kit marcado"
    t_kit_same="Las próximas copias se abren con el Kit de recuperación que acaba de escribir."
    t_kit_own="Esta computadora conserva su propio Kit de recuperación, y las próximas copias se abren con él. Kit:"
    t_st_kit="Kit de recuperación confirmado"
    t_st_nokit="Kit de recuperación aún sin confirmar. Sin él no se puede abrir ninguna copia. Elija Back up Bede y escríbalo cuando se le pida."
    t_kit_first="Las copias se abren con su Kit de recuperación, y esta computadora todavía no tiene uno. Elija Ayúdame a entrar en Bede, configure la entrada y guarde el Kit que se muestra."
    t_kit_password="Al configurar la entrada, se reemplaza su contraseña de padre o madre."
    t_kit_keep_old="Guarde su código de restauración: las copias hechas con él todavía lo necesitan."
    t_moved="Su Kit de recuperación reemplaza a su código de restauración. Las copias nuevas se abren con su Kit, no con el código. Guarde el código anterior: las copias hechas con él todavía lo necesitan. Kit:"
    t_kit_unread="Bede no pudo leer el Kit de recuperación de esta computadora, así que la restauración se detuvo antes de reemplazar nada. Compruebe que Bede esté funcionando y vuelva a intentarlo. Si sus registros están dañados, no borre nada y escriba a bede@agnusdei.ai."
    t_kit_lost="Los registros de esta computadora ya no tienen su Kit de recuperación, así que aquí solo se puede restaurar una copia hecha con ese Kit. No se cambió nada. Para otra copia, restaure en otra computadora con un Bede nuevo, o escriba a bede@agnusdei.ai. Kit:"
    t_kit_from="Las próximas copias se abren con el Kit de recuperación de esta copia. Kit:"
    t_needs_kit="Esta computadora todavía no tiene Kit de recuperación. Antes de la próxima copia, elija Ayúdame a entrar en Bede y configure la entrada. Guarde este código de restauración: la copia que restauró todavía lo necesita."
    t_st_restored="Última restauración en esta computadora"
    t_unset="Bede todavía no está configurado en esta computadora, así que no hay dónde restaurar. Elija primero Install Bede y termine la configuración; después, restaure."
    t_space="No hay espacio suficiente en esta computadora. No se cambió nada. Libere espacio y vuelva a intentarlo."
    t_lost="El archivo de ajustes de Bede falta o está dañado. Sus registros siguen en esta computadora. Elija Restaurar y escoja una copia para recuperar Bede."
    t_lost_back="Bede funciona otra vez, con los registros que hay en esta computadora."
    t_lost_nothing="No se perdió ningún registro."
    t_lost_settings="Los ajustes son los de la copia hecha el %s. Si cambió algún ajuste después, cámbielo otra vez."
    t_lost_start="Los ajustes de esta copia son los correctos, pero Bede no arrancó. Sus registros no se cambiaron. Reinicie la computadora, abra Docker y elija Restaurar otra vez. Detalles:"
    t_lost_unsure="Bede no pudo comprobar sus registros, así que se detuvo. No se cambió nada. Reinicie la computadora, abra Docker y elija Restaurar otra vez. Si vuelve a pasar, no borre nada y escriba a bede@agnusdei.ai. Detalles:"
    t_lost_replace="Los ajustes de esta copia no abren los registros que hay en esta computadora.\n\nSi tiene una copia más reciente, elija Cancelar y pruebe primero con esa.\n\nTambién puede restaurar todo desde esta copia. Eso REEMPLAZA los registros de esta computadora: se perdería el trabajo hecho después del %s. Antes se guarda una copia completa de lo actual, pero no se puede abrir sin su propio archivo de ajustes.\n\n¿Reemplazarlos?"
    t_lost_nocopy="No se pudo guardar una copia completa de lo que hay ahora, así que la restauración se detuvo. No se cambió nada. Libere espacio en esta computadora y elija Restaurar otra vez. Detalles:"
    t_lost_rolled="La restauración no funcionó. Sus registros están como antes. Elija Restaurar para intentarlo otra vez. Detalles:"
    t_lost_kept="Lo que había antes está guardado aquí (no se puede abrir sin su propio archivo de ajustes; no lo borre)"
    t_lost_copy="Esta es una copia que Bede guardó de unos registros sin su archivo de ajustes, así que no se puede restaurar por sí sola. No se cambió nada. Guárdela y escriba a bede@agnusdei.ai."
    t_undo="Una restauración no terminó. Sus registros siguen en esta computadora. Elija Restaurar: Bede primero los deja como estaban."
    t_undo_failed="Una restauración no terminó y Bede no pudo dejar los registros como estaban. Siguen en esta computadora. Reinicie la computadora, abra Docker y elija Restaurar otra vez. Si vuelve a pasar, no borre nada y escriba a bede@agnusdei.ai. Detalles:" ;;
  *)
    t_none="Bede is not set up on this computer yet."
    t_remote="This Bede keeps its data with an online provider. Use that provider's backups."
    t_engine="Open Docker, wait until it is running, then try again."
    t_where="Choose where to keep backups (a USB drive is best)."
    t_saving="Saving the backup. Do not turn off the computer..."
    t_saved="Backup saved to"
    t_saved_note="The copy matches what was made. This is not a restore test. Unplug the drive and keep it somewhere else."
    t_st_where="Saved to"
    t_no_certificate="The certificate your tablets trust could not be copied. Everything else is in the backup. If you restore it, you may need to trust Bede again on each tablet."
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
    t_interrupted="An earlier restore did not finish. Choose Restore first. What was there before it is saved here:"
    t_cancel="Nothing was changed."
    t_st_never="Bede has no record of a backup made on this computer. If this computer fails, your children's records could be lost. Choose Back up Bede."
    t_st_old="If this computer fails, work done since then would be lost. Choose Back up Bede."
    t_st_last="Last successful backup"
    t_st_note="(copy checked, restore not tested)"
    t_st_away="The drive with it is not connected now."
    t_st_failed="The last try did not work"
    t_kit_check="Type your Recovery Kit so we know you still have it. It is what opens your backups."
    t_kit_missing="That does not match. The backup will be made, but only your Recovery Kit opens it. If you lost it, use Help me sign in to Bede to get a new one."
    t_kit_opens="This backup opens with the Kit marked"
    t_kit_same="Future backups open with the Recovery Kit you just typed."
    t_kit_own="This computer keeps its own Recovery Kit, and future backups open with it. Kit:"
    t_st_kit="Recovery Kit confirmed"
    t_st_nokit="Recovery Kit not confirmed yet. No backup can be opened without it. Choose Back up Bede and type it when asked."
    t_kit_first="Backups open with your Recovery Kit, and this computer does not have one yet. Choose Help me sign in to Bede, set up sign-in, and keep the Kit it shows."
    t_kit_password="Setting up sign-in replaces your parent password."
    t_kit_keep_old="Keep your restore code: backups made with it still need it."
    t_moved="Your Recovery Kit replaces your restore code. New backups open with your Kit, not the restore code. Keep the old restore code: backups made with it still need it. Kit:"
    t_kit_unread="Bede could not read this computer's Recovery Kit, so the restore stopped before replacing anything. Check that Bede is running, then try again. If its records are damaged, do not delete anything, and write to bede@agnusdei.ai."
    t_kit_lost="This computer's records no longer hold its Recovery Kit, so only a backup made with that Kit can be restored here. Nothing was changed. For another backup, restore on another computer with a new Bede, or write to bede@agnusdei.ai. Kit:"
    t_kit_from="Future backups open with the Recovery Kit from this backup. Kit:"
    t_needs_kit="This computer has no Recovery Kit yet. Before the next backup, choose Help me sign in to Bede and set up sign-in. Keep this restore code: the backup you restored still needs it."
    t_st_restored="Last restore on this computer"
    t_unset="Bede is not set up on this computer yet, so there is nothing to restore into. Choose Install Bede and finish setup first, then restore."
    t_space="There is not enough free space on this computer. Nothing was changed. Free some space, then try again."
    t_lost="Bede's settings file is missing or damaged. Your records are still on this computer. Choose Restore from a backup to bring Bede back."
    t_lost_back="Bede is working again, with the records that are on this computer."
    t_lost_nothing="No records were lost."
    t_lost_settings="Its settings come from the backup made %s. If you changed a setting after that, change it again."
    t_lost_start="The settings in this backup are the right ones, but Bede did not start. Your records were not changed. Restart this computer, open Docker, then choose Restore again. Details:"
    t_lost_unsure="Bede could not check your records, so it stopped. Nothing was changed. Restart this computer, open Docker, then choose Restore again. If this happens again, do not delete anything, and write to bede@agnusdei.ai. Details:"
    t_lost_replace="The settings in this backup do not open the records on this computer.\n\nIf you have a newer backup, choose Cancel and try that one first.\n\nYou can also restore everything from this backup. That REPLACES the records on this computer: work done after %s would be lost. A complete copy of what is here now is kept first, but it cannot be opened without its own settings file.\n\nReplace them?"
    t_lost_nocopy="A complete copy of what is here now could not be made, so the restore stopped. Nothing was changed. Free some space on this computer, then choose Restore again. Details:"
    t_lost_rolled="The restore did not work. Your records are the way they were before. Choose Restore to try again. Details:"
    t_lost_kept="What was here before is saved here (it cannot be opened without its own settings file; do not delete it)"
    t_lost_copy="This is a copy Bede kept of records whose settings file was lost, so it cannot be restored by itself. Nothing was changed. Keep it, and write to bede@agnusdei.ai."
    t_undo="A restore did not finish. Your records are still on this computer. Choose Restore from a backup: Bede first puts them back the way they were."
    t_undo_failed="A restore did not finish, and Bede could not put the records back the way they were. They are still on this computer. Restart it, open Docker, then choose Restore again. If this happens again, do not delete anything, and write to bede@agnusdei.ai. Details:" ;;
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
  # The family's Bede with its settings file gone.
  [[ -n "$folder" || ! -f "$data/Homeschool/local/bede-operator/RELEASE" ]] || folder="$data/Homeschool/local/bede-operator"
fi

env_in() { sed -n "s/^$2=//p" "$1" | tail -n 1; }
env_value() { env_in .env "$1"; }
settings_problem() {  # <env file>: "missing", "damaged", or nothing when it is whole
  local name
  [[ -s "$1" ]] || { echo missing; return 0; }
  [[ -f compose.yaml ]] || return 0
  # Compose will not start Bede without the names it marks as required.
  for name in $(grep -o '\${[A-Z0-9_]*:?' compose.yaml | tr -cd 'A-Z0-9_\n' | sort -u); do
    [[ -n "$(env_in "$1" "$name")" ]] || { echo damaged; return 0; }
  done
  [[ "$(env_in "$1" DATABASE_URL)" != *@db:* ]] ||
    [[ -n "$(env_in "$1" POSTGRES_PASSWORD)" && -n "$(env_in "$1" COMPOSE_PROFILES)" ]] || echo damaged
}
# Why the settings file cannot be used: missing, damaged, or (found later)
# "other", a whole file that belongs to other records. Empty: it is good.
lost=""
[[ -z "$folder" || ! -d "$folder" ]] || { cd "$folder"; folder="$(pwd)"; lost="$(settings_problem .env)"; }
# Only the family Bede is recovered here, and "missing" is only said of a Bede
# that was set up: these two files are first made after its settings are saved.
if [[ ! -f compose.yaml || "$folder" == */Campus/* ]]; then recoverable=false; else recoverable=true; fi
was_set_up() { [[ -f bede-root-ca.crt || -f snapshot-status ]]; }
if [[ -z "$folder" || ! -d "$folder" ]] ||
  { [[ "$lost" == missing ]] && { ! $recoverable || { [[ "$action" != restore ]] && ! was_set_up; }; }; }; then
  # The Mac app asks for the status by itself: that must never open a dialog.
  [[ "$action" == status ]] || info "$t_none"
  exit 1
fi
$recoverable || lost=""

lock="$folder/snapshot-lock"
running() {  # is the run that holds the lock still alive?
  local holder; holder="$(cat "$lock/pid" 2>/dev/null || true)"
  # The number of a run that was cut off can belong to another program now.
  [[ -n "$holder" ]] && ps -ww -o command= -p "$holder" 2>/dev/null | grep -F snapshot.sh >/dev/null
}
# snapshot-undo: how to put the records back if a restore without a good
# settings file is cut off. That restore saves the new settings file last, so
# the file being in place means it finished.
undo_value() { sed -n "s/^$1=//p" snapshot-undo; }
unfinished() { [[ -f snapshot-undo ]] && [[ "$(cksum 2>/dev/null < .env || true)" != "$(undo_value settings)" ]]; }
state() { [[ ! -f snapshot-status ]] || sed -n "s/^$1=//p" snapshot-status | tail -n 1; }
remember() {  # <key> <value>; an empty value forgets the key
  local rest=""
  [[ -f snapshot-status ]] && rest="$(grep -v "^$1=" snapshot-status || true)"
  # Written beside it first: a full disk must not wipe what was noted before.
  if { { [[ -z "$rest" ]] || printf '%s\n' "$rest"; } && { [[ -z "$2" ]] || printf '%s=%s\n' "$1" "$2"; }; } > snapshot-status.new
  then mv -f snapshot-status.new snapshot-status
  else rm -f snapshot-status.new; fi
}
place_name() { basename "$1"; }
now() { date '+%Y-%m-%d %H:%M'; }
stamp() { date +%Y%m%d-%H%M%S; }

if [[ "$action" == status ]]; then
  if ! running; then
    if unfinished; then printf '%s\n' "$t_undo"
    elif [[ -n "$lost" ]]; then printf '%s\n' "$t_lost"; fi
  fi
  if [[ -f snapshot-interrupted ]]; then printf '%s\n%s\n' "$t_interrupted" "$(sed -n 1p snapshot-interrupted)"; fi
  last="$(state last_ok)"
  if [[ -z "$last" ]]; then
    printf '%s\n' "$t_st_never"
  else
    printf '%s: %s %s\n' "$t_st_last" "$last" "$t_st_note"
    [[ -z "$(state last_file)" ]] || printf '%s: %s\n' "$t_st_where" "$(place_name "$(dirname "$(state last_file)")")"
    [[ -f "$(state last_file)" ]] || printf '%s\n' "$t_st_away"
    days=""
    [[ ! -f .env ]] || days="$(env_value BACKUP_REMINDER_DAYS)"
    [[ "$days" =~ ^[1-9][0-9]{0,2}$ ]] || days=14  # core/config.py's default; a test compares them
    cutoff="$(date -v-"${days}"d +%Y-%m-%d 2>/dev/null || date -d "$days days ago" +%Y-%m-%d)"
    [[ ! "${last%% *}" < "$cutoff" ]] || printf '%s\n' "$t_st_old"
  fi
  [[ -z "$(state last_failed)" ]] || printf '%s: %s\n' "$t_st_failed" "$(state last_failed)"
  confirmed="$(state code_confirmed)"
  kit="$(state kit_id)"
  if [[ -n "$kit" && -n "$confirmed" ]]; then printf '%s (%s): %s\n' "$t_st_kit" "$kit" "${confirmed#* }"
  else printf '%s\n' "$t_st_nokit"; fi
  [[ -z "$(state restored)" ]] || printf '%s: %s\n' "$t_st_restored" "$(state restored)"
  exit 0
fi

if [[ "$action" == backup ]]; then
  ! unfinished || { info "$t_undo"; exit 1; }
  [[ -z "$lost" ]] || { info "$t_lost"; exit 1; }
fi
[[ -n "$lost" || ",$(env_value COMPOSE_PROFILES)," == *,local-db,* ]] || { info "$t_remote"; exit 1; }

use_settings() {  # <env file> that the container commands below read
  compose=(docker compose)
  [[ -f compose.yaml ]] || return 0
  compose+=(--env-file "$1" -f compose.yaml)
  ! grep -qx 'BEDE_LAN_ENABLED=true' "$1" || compose+=(-f compose.lan.yaml)
}
if [[ -f compose.yaml ]]; then
  if [[ "$folder" =~ /Campus/([^/]+)/bede-operator$ ]]; then project="bede_campus_${BASH_REMATCH[1]//-/_}"
  else project="bede_homeschool_local"; fi
  export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-$project}"
  up=(up -d --no-build --pull never)
else
  up=(up -d)
fi
tool="$here/bede_snapshot.py"
[[ -f "$tool" ]] || tool="$folder/bede_snapshot.py"

log="$folder/snapshot.log"
work="$folder/snapshot-work"
# One at a time: two runs would delete each other's work.
if ! mkdir "$lock" 2>/dev/null; then
  if running; then info "$t_busy"; exit 1; fi
  rm -rf "$lock"; mkdir "$lock" || { info "$t_busy"; exit 1; }
fi
was_running=yes
committed=false
finish() {
  # Without a good settings file, leave Bede stopped if it was stopped.
  [[ -z "$lost" || -n "$was_running" ]] || $committed || dc stop || true
  rm -rf "$work" "$lock"
}
trap finish EXIT
echo $$ > "$lock/pid" && rm -rf "$work" && mkdir -m 700 "$work" || { info "$t_space"; exit 1; }
if [[ -n "$lost" ]]; then
  # Stand-ins, so the tools that open a backup can run before its settings are
  # known. They are never saved, and no Bede service is started with them.
  { echo COMPOSE_PROFILES=local-db
    for name in $(grep -o '\${[A-Z0-9_]*:?' compose.yaml | tr -cd 'A-Z0-9_\n' | sort -u); do echo "$name=not-known"; done
  } > "$work/stand-in.env" || { info "$t_space"; exit 1; }
  use_settings "$work/stand-in.env"
else
  use_settings .env
fi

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
bede_kit() {
  "${compose[@]}" run --rm --no-deps -T --entrypoint python api -m scripts.kit_state "$@" 2>>"$log"
}
kit_state() { bede_kit "$@"; }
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

start_db() {
  # Without a good settings file, a database container that exists is started as
  # it is: making it anew could discard the only other copy of its settings.
  dc "${up[@]}" ${lost:+--no-recreate} db && wait_db
}
settings_fit() {  # <env file under $work>: fits, other or empty; nothing if not known
  local user=()
  [[ "$(uname -s)" == Linux ]] && user=(--user "$(id -u):$(id -g)")
  "${compose[@]}" run --rm --no-deps -T ${user[@]+"${user[@]}"} -v "$work:/work" \
    --entrypoint python api -m scripts.settings_fit "/work/$1" </dev/null 2>>"$log" || true
}
put_settings() {  # <env file>: all of it in place, or the old one untouched
  { cp "$1" .env.new && chmod 600 .env.new && cmp -s "$1" .env.new && sync; } 2>>"$log" &&
    { [[ -z "$lost" || ! -s .env ]] || cp -p .env ".env.replaced-$(stamp)"; } 2>>"$log" &&
    mv -f .env.new .env || { rm -f .env.new; return 1; }
}

docker info >/dev/null 2>&1 || { info "$t_engine"; exit 1; }

psql=(exec -T db psql -X -q -v ON_ERROR_STOP=1 -U sage)
sql() { dc "${psql[@]}" -d postgres -c "$1"; }
ask_db() { "${compose[@]}" "${psql[@]}" -d "$1" -tAc "$2" </dev/null 2>>"$log"; }
run_role_file() {
  dc cp "$work/role.sql" db:/tmp/role.sql &&
    dc "${psql[@]}" -d postgres -f /tmp/role.sql &&
    dc exec -T db rm -f /tmp/role.sql
}
undo_swap() {  # what snapshot-undo describes; safe to run again if cut off
  local id names; id="$(undo_value id)"
  [[ "$id" =~ ^[0-9]+$ ]] || return 1
  start_db && names="$(ask_db postgres "SELECT datname FROM pg_database")" || return 1
  if grep -qx "bede_before_$id" <<< "$names"; then
    dc down --remove-orphans && start_db || return 1
    if grep -qx bede <<< "$names"; then
      sql "DROP DATABASE IF EXISTS bede_incoming_$id" && sql "ALTER DATABASE bede RENAME TO bede_incoming_$id" || return 1
    fi
    sql "ALTER DATABASE bede_before_$id RENAME TO bede" || return 1
  fi
  sql "DROP DATABASE IF EXISTS bede_incoming_$id" || return 1
  printf "ALTER ROLE sage PASSWORD '%s';\n" "$(undo_value role)" > "$work/role.sql" && run_role_file || return 1
  dc exec -T db rm -f /tmp/bede-snapshot.sql
  rm -f snapshot-undo
}

if [[ -n "$lost" || -f snapshot-undo ]]; then
  was_running="$("${compose[@]}" ps -q --status running 2>>"$log" || echo unknown)"
fi
if [[ -n "$lost" ]]; then
  volumes="$(docker volume ls -q 2>/dev/null)" || { info "$t_engine"; exit 1; }
  grep -qxF "${COMPOSE_PROJECT_NAME}_pgdata" <<< "$volumes" || { info "$t_unset"; exit 1; }
fi
if [[ -f snapshot-undo ]]; then
  if unfinished; then undo_swap || { info "$t_undo_failed\n$log"; exit 1; }
  else rm -f snapshot-undo; fi
fi

# A readable copy of what is here now into <folder>. Reads only.
# Callers use "gather ... ||", which turns off stop-on-error in here, so every
# step that a restore needs says "|| return 1" itself.
gather() {
  rm -rf "$1" && mkdir -p "$1/caddy" || return 1
  start_db &&
    dc exec -T db pg_dump -U sage -d bede -f /tmp/bede-snapshot.sql &&
    dc cp db:/tmp/bede-snapshot.sql "$1/db.sql" || { dc exec -T db rm -f /tmp/bede-snapshot.sql; return 1; }
  dc exec -T db rm -f /tmp/bede-snapshot.sql
  # pg_dump ends a whole copy with this line; without it the copy was cut short.
  tail -n 20 "$1/db.sql" | grep "PostgreSQL database dump complete" >/dev/null ||
    { echo "The database copy is empty or cut short." >>"$log"; return 1; }
  # .env holds the secret that opens the records: no backup is good without it.
  # A copy kept while it is lost says so, and holds what the containers still
  # know of the settings, for whoever helps this family later.
  if [[ -n "$lost" ]] && ! $committed; then
    echo "$lost" > "$1/settings-lost" || return 1
    [[ ! -s .env ]] || cp .env "$1/env" || return 1
    local ids; ids="$("${compose[@]}" ps -aq 2>>"$log" || true)"
    # shellcheck disable=SC2086
    [[ -z "$ids" ]] || docker inspect --format '{{.Name}}{{println}}{{range .Config.Env}}{{println .}}{{end}}' $ids \
      > "$1/container-settings" 2>>"$log" || true
  else
    { [[ -s .env ]] && cp .env "$1/env" && cmp -s .env "$1/env"; } 2>>"$log" ||
      { echo "The settings file (.env) could not be copied." >>"$log"; return 1; }
  fi
  if [[ -f RELEASE ]]; then cp RELEASE "$1/release" || return 1; fi
  now > "$1/made" || return 1
  # The local certificate authority, so tablets keep trusting this Bede. The
  # records open without it, so a backup is still made, and says it is missing.
  no_certificate=false
  dc cp caddy:/data/. "$1/caddy" || { no_certificate=true; rm -rf "$1/caddy"; mkdir -p "$1/caddy"; }
}
seal_to() {  # <folder under $work> <destination file> <public key>
  tool_run seal "/work/$(basename "$1")" /work/out.bedesnapshot "$3" >>"$log" || return 1
  # Under its real name only once it is whole, so a half copy never looks good.
  cp "$work/out.bedesnapshot" "$2.part" && cmp -s "$work/out.bedesnapshot" "$2.part" && mv -f "$2.part" "$2" ||
    { rm -f "$2.part"; return 1; }
  rm -f "$work/out.bedesnapshot"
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
  old_key="$(cat snapshot-key.pub 2>/dev/null || true)"
  had_kit="$(state kit_id)"
  if [[ "${kit%% *}" =~ ^[0-9a-f]{64}$ ]]; then
    kit_id="${kit##* }"
    if [[ "$old_key" != "${kit%% *}" ]]; then
      printf '%s\n' "${kit%% *}" > snapshot-key.pub
      remember code_confirmed ""
      [[ -z "$old_key" || -n "$had_kit" ]] || info "$t_moved $kit_id"
    fi
    remember kit_id "$kit_id"
    check_kit
  else
    # Without a Kit there is nothing to seal to: no second secret is made.
    message="$t_kit_first"
    [[ -n "$kit" || "$(env_value BEDE_PASSWORDLESS_SETUP)" == true ]] || message="$message $t_kit_password"
    [[ -z "$old_key" || -n "$had_kit" ]] || message="$message\n\n$t_kit_keep_old"
    info "$message"
    exit 1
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
  started="$(date +%s)"
  { gather "$work/in" && seal_to "$work/in" "$file" "$(cat snapshot-key.pub)"; } || backup_failed
  remember last_ok "$(now)"; remember last_file "$file"; remember last_failed ""
  # Bede itself runs in a container and cannot see the file: this is how Parent
  # Setup knows. If it cannot be noted the backup is still good, and Parent Setup
  # goes on showing the one it knows of.
  kit_state backed_up "$started" $([[ -z "$(state code_confirmed)" ]] || echo "$kit_id") </dev/null >>"$log" || true
  message="$t_saved $(place_name "$destination").\n\n$t_saved_note"
  ! $no_certificate || message="$message\n\n$t_no_certificate"
  info "$message\n\n$file"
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
cp "$source_file" "$work/chosen.bedesnapshot" 2>>"$log" || { info "$t_space"; exit 1; }
# Nothing on this computer changes until the whole file has opened.
opened=0
tool_run open /work/chosen.bedesnapshot /work/restore >>"$log" || opened=$?
case "$opened" in 0) ;; 3) info "$t_wrong"; exit 1 ;; *) info "$t_unchanged\n$log"; exit 1 ;; esac
public="$(tool_run public)"
unset BEDE_SNAPSHOT_CODE
new="$work/restore"
[[ ! -f "$new/settings-lost" ]] || { info "$t_lost_copy"; exit 1; }
[[ -s "$new/db.sql" && -s "$new/env" ]] || { info "$t_wrong"; exit 1; }
password_in() { sed -n 's/^POSTGRES_PASSWORD=//p' "$1" | tail -n 1; }
usable_password() { [[ "$1" =~ ^[A-Za-z0-9._~-]+$ ]]; }
usable_password "$(password_in "$new/env")" || { info "$t_unchanged\n$log"; exit 1; }

value() { printf '%s\n' "$1" | sed -n "s/^$2=//p"; }
in_file="$(tool_run summary /work/restore)" || { info "$t_wrong"; exit 1; }
made_on="$(value "$in_file" made)"

# ── The settings file is lost, but the records are still here ───────────────
# The records on this computer can be newer than the backup, so its settings
# file is tried with them first. Only "fits" uses it, and only "other" offers to
# replace the records: whatever could not be proven stops here.
if [[ -z "$lost" ]] && cp .env "$work/now.env" && start_db && [[ "$(settings_fit now.env)" == other ]]; then
  lost=other  # a whole settings file, but not the one these records were made with
fi
if [[ -n "$lost" ]]; then
  trap 'exit 1' INT TERM HUP
  [[ -z "$(settings_problem "$new/env")" ]] || { info "$t_wrong"; exit 1; }
  use_settings "$new/env"
  start_db || { info "$t_lost_unsure\n$log"; exit 1; }
  case "$(settings_fit restore/env)" in
    fits)
      busy "$t_restoring"
      # The settings file is saved last: cut off before that, nothing has changed.
      if ! { dc "${up[@]}" && wait_api; }; then info "$t_lost_start\n$log"; exit 1; fi
      put_settings "$new/env" || { info "$t_space"; exit 1; }
      committed=true
      printf -v message "$t_lost_settings" "$made_on"
      if [[ -f snapshot-interrupted ]]; then
        # An earlier restore was cut off, so these may not be the newest records.
        info "$t_lost_back\n\n$message\n\n$t_interrupted\n$(sed -n 1p snapshot-interrupted)"
      else
        info "$t_lost_back $t_lost_nothing\n\n$message"
      fi
      exit 0 ;;
    other|empty) ;;
    *) info "$t_lost_unsure\n$log"; exit 1 ;;
  esac
fi

# The summary: what is in the file, and what would be replaced.
before="$work/before"
have_before=true
gather "$before" || have_before=false
[[ -z "$lost" ]] || $have_before || { info "$t_lost_nocopy\n$log"; exit 1; }
# This computer's Kit, to be carried into the restored data. If it cannot be
# read, or this computer had one that is gone and the backup was not made with
# it, stop: nothing may quietly take its place.
if [[ -n "$lost" ]]; then
  # Bede cannot sign in to its database without its settings, so these two are
  # read there directly. The names are routers/adult_signin.py's (a test checks).
  kit_state() {
    case "$1" in
      export)
        local held; held="$(ask_db bede "SELECT convert_from(value, 'UTF8') FROM encryption_config WHERE key = 'adult_recovery_kit'")" || return 1
        [[ -z "$held" || ( "$held" == *'"hash"'* && "$held" == *'"salt"'* ) ]] || return 1
        printf '%s\n' "$held" ;;
      set_up) ask_db bede "SELECT 'yes' FROM encryption_config WHERE key IN ('adult_password_closed', 'adult_pin') LIMIT 1" ;;
    esac
  }
fi
own_kit="$(kit_state export </dev/null)" || { info "$t_kit_unread\n$log"; exit 1; }
had_kit="$(state kit_id)"
# Whether sign-in was ever set up is read from the records themselves, not from
# the Kit record or this folder's notes, so a missing or damaged Kit record on a
# computer that was set up is never mistaken for a fresh install.
set_up="$(kit_state set_up </dev/null)" || { info "$t_kit_unread\n$log"; exit 1; }
[[ -z "$set_up" || -n "$had_kit" ]] || had_kit="-"
[[ -n "$own_kit" || -z "$had_kit" || "$public" == "$own_key" ]] || { info "$t_kit_lost ${had_kit#-}"; exit 1; }
kit_state() { bede_kit "$@"; }
keep_kit() {
  [[ -z "$own_kit" ]] || printf '%s\n' "$own_kit" | kit_state import >>"$log" || return 1
  # An older backup carries no sign-in set-up: keep this computer's, so its password stays closed.
  [[ -z "$set_up" ]] || kit_state mark_set_up </dev/null >>"$log"
}
counts() { printf '%s %s, %s %s' "$(value "$1" children)" "$t_sum_children" "$(value "$1" records)" "$t_sum_records"; }
now_line="$t_unknown"
$have_before && now_line="$(counts "$(tool_run summary /work/before)")"
made="$made_on"
[[ -f RELEASE && -f "$new/release" ]] && ! cmp -s RELEASE "$new/release" && made="$made ($t_sum_other)"
replace="$t_replace"
[[ -z "$lost" ]] || printf -v replace "$t_lost_replace" "$made_on"
confirm "$t_sum_made: $made\n$t_sum_file: $(counts "$in_file")\n$t_sum_now: $now_line\n\n$replace" || { info "$t_cancel"; exit 0; }
busy "$t_restoring"

safety=""
kept="$folder/before-restore-$(stamp).bedesnapshot"
if $have_before && seal_to "$before" "$kept" "$public"; then
  safety="$kept"
elif [[ -n "$lost" ]]; then
  info "$t_lost_nocopy\n$log"; exit 1
else
  confirm "$t_nosafety" || { info "$t_cancel"; exit 0; }
fi

id="$(date +%Y%m%d%H%M%S)"
incoming="bede_incoming_$id"
previous="bede_before_$id"
exists() { "${compose[@]}" "${psql[@]}" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$1'" 2>>"$log" | grep -q 1; }
set_password() {  # <env file>: the database owner's password must match it
  local password; password="$(password_in "$1")"
  usable_password "$password" || return 0
  printf "ALTER ROLE sage PASSWORD '%s';\n" "$password" > "$work/role.sql"
  run_role_file
}
put_certificates() {  # <caddy folder>
  [[ -d "$1" && -n "$(ls -A "$1")" ]] || return 0
  dc "${up[@]}" --no-deps caddy && dc cp "$1/." caddy:/data && dc restart caddy
}

# 1. Load the backup beside the current data. Any failure leaves Bede as it was.
load_incoming() {
  start_db || return 1
  # The migrator creates the database users the backup's permissions name. With
  # the settings lost it cannot sign in, and those users are already here.
  [[ -n "$lost" ]] || dc run --rm -T migrate || true
  sql "CREATE DATABASE $incoming OWNER sage" &&
    dc cp "$new/db.sql" db:/tmp/bede-snapshot.sql &&
    dc "${psql[@]}" --single-transaction -d "$incoming" -f /tmp/bede-snapshot.sql
}
if [[ -n "$lost" ]]; then
  # The database's own password is about to change. Only its one-way form can be
  # read, which is enough to put it back.
  role="$(ask_db postgres "SELECT rolpassword FROM pg_authid WHERE rolname = 'sage'")" || role=""
  [[ "$role" =~ ^(SCRAM-SHA-256|md5)[A-Za-z0-9+/=:\$]+$ ]] &&
    printf 'id=%s\nrole=%s\nsettings=%s\n' "$id" "$role" "$(cksum < "$new/env")" > snapshot-undo.new &&
    mv -f snapshot-undo.new snapshot-undo || { rm -f snapshot-undo.new; info "$t_lost_rolled\n$log"; exit 1; }
fi
if ! load_incoming; then
  if [[ -n "$lost" ]]; then
    if undo_swap; then info "$t_lost_rolled\n$log"; else info "$t_undo_failed\n$log"; fi
    exit 1
  fi
  dc exec -T db rm -f /tmp/bede-snapshot.sql
  sql "DROP DATABASE IF EXISTS $incoming"
  info "$t_unchanged\n$log"
  exit 1
fi
dc exec -T db rm -f /tmp/bede-snapshot.sql

# 2. Swap it in. The current database is renamed, not deleted, until Bede answers.
[[ -n "$lost" ]] || cp .env "$work/env.before"
# An earlier unfinished restore keeps its own record until one succeeds.
was_broken=false
[[ ! -f snapshot-interrupted ]] || was_broken=true
[[ -n "$lost" ]] || $was_broken || printf '%s\n' "${safety:-$log}" > snapshot-interrupted
swap_in() {
  dc down --remove-orphans && { [[ -n "$lost" ]] || put_settings "$new/env"; } && start_db || return 1
  if [[ -n "$lost" ]]; then sql "ALTER DATABASE bede RENAME TO $previous" || return 1
  elif exists bede; then sql "ALTER DATABASE bede RENAME TO $previous" || return 1; fi
  sql "ALTER DATABASE $incoming RENAME TO bede" && set_password "$new/env" &&
    dc run --rm -T migrate && keep_kit && { [[ -n "$lost" ]] || put_certificates "$new/caddy"; } &&
    dc "${up[@]}" && wait_api || return 1
  # Without a good settings file, saving the new one is what makes this final.
  [[ -z "$lost" ]] || put_settings "$new/env"
}
put_back() {
  if [[ -n "$lost" ]]; then
    unfinished || return 0  # stopped just after the settings were saved: it is done
    dc down --remove-orphans
    undo_swap; return
  fi
  dc down --remove-orphans
  put_settings "$work/env.before" && start_db || return 1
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
  if [[ -n "$lost" ]]; then
    if put_back; then info "$t_lost_rolled\n$log"; else info "$t_undo_failed\n$log"; fi
  elif put_back; then
    $was_broken || rm -f snapshot-interrupted
    info "$t_rolled\n$log"
  else
    info "$t_broken\n${safety:-$log}"
  fi
  exit 1
fi
trap - INT TERM HUP
no_certificate=false
if [[ -n "$lost" ]]; then
  committed=true
  rm -f snapshot-undo
  use_settings .env
  put_certificates "$new/caddy" || no_certificate=true
fi
rm -f snapshot-interrupted
[[ -n "$safety" ]] && sql "DROP DATABASE IF EXISTS $previous"
key_line=""
kit="$(kit_state public </dev/null || true)"
if [[ "${kit%% *}" =~ ^[0-9a-f]{64}$ ]]; then
  # The computer's Kit, or on a computer without one, the backup's.
  printf '%s\n' "${kit%% *}" > snapshot-key.pub
  remember kit_id "${kit##* }"
  if [[ -n "$own_key" && -z "$had_kit" && "$own_key" != "${kit%% *}" ]]; then key_line="$t_moved ${kit##* }"
  elif [[ "${kit%% *}" == "$public" ]]; then key_line="$t_kit_same"
  elif [[ -n "$own_kit" ]]; then key_line="$t_kit_own ${kit##* }"
  else key_line="$t_kit_from ${kit##* }"; fi
  [[ "${kit%% *}" == "$own_key" || "${kit%% *}" == "$public" ]] || remember code_confirmed ""
else
  key_line="$t_needs_kit"
fi
# Only what was just typed has been proven to be on paper.
[[ "$(cat snapshot-key.pub 2>/dev/null || true)" != "$public" ]] || remember code_confirmed "$(date +%s) $(date +%Y-%m-%d)"
remember restored "$(now)"

message="$t_restored"
! $no_certificate || message="$message\n\n$t_no_certificate"
if gather "$work/after" && after="$(tool_run summary /work/after)"; then
  message="$message\n\n$t_counted: $(counts "$after")"
  [[ "$(value "$after" children)/$(value "$after" records)" == "$(value "$in_file" children)/$(value "$in_file" records)" ]] ||
    message="$message\n$t_differ"
fi
[[ -z "$key_line" ]] || message="$message\n\n$key_line"
[[ -z "$lost" ]] || t_kept="$t_lost_kept"
[[ -z "$safety" ]] || message="$message\n\n$t_kept:\n$safety"
info "$message"
