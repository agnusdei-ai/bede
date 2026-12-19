# Sourced, not run. Asks a running Bede whether a lesson could reach its
# model right now (GET /api/health's "model" field, services/model_readiness.py
# in the API), so "the containers are running" is never reported as "ready"
# while the model server is stopped or not serving the configured model.
#
# Shared by start.sh, Verify-Bede.command and the Linux installer so the three
# cannot drift apart. Needs only bash, curl, grep and sed: no jq, and not the
# Mac's python3, which can open an install dialog on a fresh Mac.
#
#   bede_model_readiness <ca-file> [seconds]
#     Sets BEDE_MODEL_STATE (ready | not_ready | fallback | not_checked | checking |
#     unknown) and BEDE_MODEL_REASON (a code, or empty). Waits up to
#     <seconds> (default 30) while the API is still making its first check.
#     Returns 0 when a lesson can run (ready, or a cloud model the API does
#     not check), 3 when it cannot, 4 when it could not tell.
#
#   bede_model_message <en|es>
#     One plain sentence for a family, from the state and reason above.
#     Never names a host, address or model.

bede_model_readiness() {
  local ca="$1" wait="${2:-30}" body="" deadline=$((SECONDS + ${2:-30}))
  BEDE_MODEL_STATE=unknown
  BEDE_MODEL_REASON=""
  while :; do
    body="$(curl -fsS --max-time 5 --cacert "$ca" https://localhost/api/health 2>/dev/null | tr -d ' \n')" || body=""
    if [[ -n "$body" ]]; then
      BEDE_MODEL_STATE="$(printf '%s' "$body" | sed -n 's/.*"model":{[^}]*"state":"\([a-z_]*\)".*/\1/p')"
      BEDE_MODEL_REASON="$(printf '%s' "$body" | sed -n 's/.*"model":{[^}]*"reason":"\([a-z_]*\)".*/\1/p')"
      [[ -n "$BEDE_MODEL_STATE" ]] || BEDE_MODEL_STATE=unknown
    fi
    [[ "$BEDE_MODEL_STATE" = checking || -z "$body" ]] || break
    (( SECONDS < deadline )) || break
    sleep 2
  done
  case "$BEDE_MODEL_STATE" in
    ready|not_checked|fallback) return 0 ;;
    not_ready) return 3 ;;
    *) return 4 ;;
  esac
}

bede_model_message() {
  local lang="${1:-en}"
  if [[ "$lang" = es ]]; then
    case "$BEDE_MODEL_STATE:$BEDE_MODEL_REASON" in
      ready:*|not_checked:*) echo "Bede puede comunicarse con su modelo de IA." ;;
      fallback:model_missing|fallback:model_not_chosen)
        echo "El modelo de IA que eligió no está en el servidor de modelos de esta computadora; las lecciones usan el proveedor de respaldo que se configuró." ;;
      fallback:*) echo "El modelo de IA de esta computadora no responde; las lecciones usan el proveedor de respaldo que se configuró. Asegúrese de que Ollama esté abierto." ;;
      not_ready:model_missing|not_ready:model_not_chosen)
        echo "Bede está funcionando, pero el modelo de IA que eligió no está instalado en el servidor de modelos. Las lecciones no empezarán hasta que lo esté." ;;
      not_ready:*) echo "Bede está funcionando, pero no puede comunicarse con su modelo de IA, así que las lecciones no empezarán todavía. Asegúrese de que Ollama esté abierto; Bede lo volverá a intentar por sí solo." ;;
      *) echo "Bede está funcionando, pero todavía no se pudo confirmar que alcance su modelo de IA." ;;
    esac
  else
    case "$BEDE_MODEL_STATE:$BEDE_MODEL_REASON" in
      ready:*|not_checked:*) echo "Bede can reach its AI model." ;;
      fallback:model_missing|fallback:model_not_chosen)
        echo "The AI model Bede was set up with is not on this computer's model server, so lessons are using the backup provider you set up." ;;
      fallback:*) echo "The AI model on this computer is not answering, so lessons are using the backup provider you set up. Make sure Ollama is open." ;;
      not_ready:model_missing|not_ready:model_not_chosen)
        echo "Bede is running, but the AI model it was set up with is not on the model server, so lessons will not start until it is." ;;
      not_ready:*) echo "Bede is running, but it cannot reach its AI model, so lessons will not start yet. Make sure Ollama is open; Bede will keep trying on its own." ;;
      *) echo "Bede is running, but it could not yet confirm it can reach its AI model." ;;
    esac
  fi
}
