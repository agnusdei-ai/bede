#!/usr/bin/env bash
# Self-contained Bede operator bundle: no git, make, application sources, or build.
set -euo pipefail
cd "$(dirname "$0")"
# Keep failure telemetry local, secret-free and actionable for a nontechnical operator.
# No environment contents, commands, request bodies, credentials or docker logs
# are captured. A support record is written even if preflight fails.
umask 077
# One Bede application with separately owned campus and homeschool data.
install_context="${BEDE_INSTALL_CONTEXT:-homeschool}"
case "$install_context" in
  campus)
    [[ "${BEDE_CAMPUS_ID:-}" =~ ^[a-z0-9][a-z0-9_-]{2,63}$ ]] || {
      echo "A valid campus ID is needed for this pilot." >&2
      exit 2
    }
    export COMPOSE_PROJECT_NAME="bede_campus_${BEDE_CAMPUS_ID//-/_}"
    ;;
  homeschool)
    export BEDE_CAMPUS_ID=""
    export COMPOSE_PROJECT_NAME="bede_homeschool_local"
    ;;
  *)
    echo "Unsupported installation context." >&2
    exit 2
    ;;
esac
export BEDE_INSTALL_CONTEXT="$install_context"
support_dir="$(pwd)/bede-support"
mkdir -p "$support_dir"
chmod 700 "$support_dir"
support_log="$support_dir/setup-$(date -u +%Y%m%dT%H%M%SZ)-$.log"
phase="preflight"
progress() {
  local name="$1" state="$2" message="$3"
  printf 'BEDE_PROGRESS|%s|%s|%s\n' "$name" "$state" "$message"
}
progress "Checking this Mac" working "Checking the installation requirements"
diagnose_exit() {
  local status="$1"
  {
    printf 'timestamp_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'release_sha=%s\n' "$(if [[ -f RELEASE ]]; then tr -cd 'a-f0-9' < RELEASE | head -c 40; else printf unknown; fi)"
    printf 'phase=%s\n' "$phase"
    printf 'exit_status=%s\n' "$status"
    printf 'host_os=%s\n' "$(uname -s)"
    printf 'requested_arch=%s\n' "$(if [[ -f ARCH ]]; then tr -cd '[:alnum:]' < ARCH | head -c 16; else printf unknown; fi)"
    printf 'docker_available=%s\n' "$(if phase="docker-preflight"
command -v docker >/dev/null 2>&1; then echo yes; else echo no; fi)"
    printf 'compose_available=%s\n' "$(if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then echo yes; else echo no; fi)"
    printf 'docker_running=%s\n' "$(if declare -F bede_docker_usable >/dev/null && bede_docker_usable; then echo yes; else echo no; fi)"
    printf 'model_state=%s\n' "${BEDE_MODEL_STATE:-not_checked_yet}"
    printf 'model_reason=%s\n' "${BEDE_MODEL_REASON:-none}"
    printf 'result=%s\n' "$(if [[ "$status" != 0 ]]; then echo setup_incomplete; elif [[ "${BEDE_MODEL_STATE:-}" = ready || "${BEDE_MODEL_STATE:-}" = not_checked ]]; then echo ready_for_operator_verification; elif [[ "${BEDE_MODEL_STATE:-}" = fallback ]]; then echo ready_on_backup_provider; else echo services_started_model_not_ready; fi)"
  } > "$support_log"
  chmod 600 "$support_log"
  if [[ "$status" -ne 0 ]]; then
    printf 'Setup stopped at: %s (exit %s).\n' "$phase" "$status" >&2
    printf 'Share only this private, secret-free report with Bede support: %s\n' "$support_log" >&2
    printf 'You can still open Open-Bede-Prepilot.html without installing anything.\n' >&2
  else
    printf 'Setup diagnostics: %s\n' "$support_log"
  fi
}
trap 'diagnose_exit "$?"' EXIT
fail() { printf 'Bede installation incomplete: %s\n' "$*" >&2; exit 1; }
# The engine Bede runs on must answer. This is Bede's explicit startup path,
# so on a Mac it downloads and starts Bede's own engine (docker-ready.sh,
# bede-engine.sh).
if [[ -f docker-ready.sh ]]; then
  # shellcheck source=docker-ready.sh
  source ./docker-ready.sh
  # The Mac app shows only BEDE_PROGRESS lines, so the next step travels as one.
  bede_ensure_docker || { progress "Checking this Mac" failed "$BEDE_DOCKER_PROBLEM"; fail "$BEDE_DOCKER_PROBLEM"; }
else
  command -v docker >/dev/null || fail "Docker Engine is required"
  docker info >/dev/null 2>&1 || fail "Start Docker, then reopen Bede Setup"
fi
docker compose version >/dev/null 2>&1 || fail "Docker Compose is unavailable"
[[ -f images.tar || -f IMAGE_DIGESTS ]] || fail "Missing image archive or pinned registry digest manifest."
[[ -f ARCH ]] || fail "The package CPU architecture manifest is missing."
phase="architecture-check"
required_arch="$(tr -d '\r\n' < ARCH)"
actual_arch="$(docker info --format '{{.Architecture}}' | tr '[:upper:]' '[:lower:]')"
case "$actual_arch" in x86_64|amd64) actual_arch=amd64 ;; aarch64|arm64) actual_arch=arm64 ;; esac
[[ "$required_arch" = "$actual_arch" ]] || fail "This package targets $required_arch; Docker requires $actual_arch. Choose the $actual_arch installer."
[[ -f WIZARD_IMAGE ]] || fail "Wizard reference missing."
[[ -f compose.yaml && -f Caddyfile ]] || fail "Installation manifest is incomplete."
stop_check() { progress "Checking this Mac" failed "$1"; fail "$1"; }
# A backup or restore has this Bede's database in its hands (snapshot.sh). A
# lock left by a power cut can name a number another program has now, so the
# process must really be snapshot.sh.
if [[ -s snapshot-lock/pid ]] && ps -ww -o command= -p "$(cat snapshot-lock/pid)" 2>/dev/null | grep -F snapshot.sh >/dev/null; then
  stop_check "A backup or restore is running. Wait for it to finish, then try again."
fi
# .env holds the secret that opens the children's records. The database volume
# is first made by the `up` below, which only runs once .env is saved, so a new
# install and one abandoned in the wizard have neither. A volume without .env
# means the file was lost: the wizard would make new secrets that cannot open
# those records. Exit 3 lets a launcher say this in the family's language.
# On a Mac a family's Restore puts this right, so a file without a name Compose
# requires (cut short by a power failure, say) stops here too, and so does a
# restore that was cut off: the records in place may not be the family's own.
settings=""
family_mac=false
[[ "$install_context" != homeschool || "$(uname -s)" != Darwin ]] || family_mac=true
if $family_mac && [[ -e snapshot-undo ]]; then
  phase="settings-check"
  stop_check "A restore did not finish. Do not delete anything. Choose Restore from a backup, and Bede finishes it or puts your records back first."
fi
if [[ ! -s .env ]]; then settings=missing
elif $family_mac; then
  for name in $(grep -o '\${[A-Z0-9_]*:?' compose.yaml | tr -cd 'A-Z0-9_\n' | sort -u); do
    [[ -n "$(sed -n "s/^$name=//p" .env | tail -n 1)" ]] || settings=damaged
  done
fi
if [[ -n "$settings" ]]; then
  phase="settings-check"
  volumes="$(docker volume ls -q 2>/dev/null)" ||
    stop_check "Docker could not say whether this computer already has Bede records, so setup stopped. Nothing was changed. Restart Docker, then try again."
  if grep -qxF "${COMPOSE_PROJECT_NAME}_pgdata" <<< "$volumes"; then
    lost="Bede's settings file is $settings, but this computer still has Bede records. Your records were not changed. Setup stopped because new settings could not open them. Do not delete anything."
    if $family_mac; then
      lost="$lost Choose Restore from a backup to bring Bede back. It looks for the settings on this computer first, so you may not need the backup. If you need help, write to bede@agnusdei.ai."
    else
      lost="$lost Keep your backups and your Recovery Kit, and write to bede@agnusdei.ai for help."
    fi
    progress "Checking this Mac" failed "$lost"
    printf '%s\n' "$lost" >&2
    exit 3
  fi
fi
progress "Checking this Mac" done "Mac checks complete"
phase="image-import"
if [[ -f images.tar || -f images.tar.zst ]]; then
  progress "Preparing Bede" working "Loading the Bede container images"
else
  progress "Preparing Bede" working "Downloading verified Bede container images"
fi
if [[ -f images.tar ]]; then
  docker load -i images.tar >/dev/null
elif [[ -f images.tar.zst ]]; then
  command -v zstd >/dev/null || fail "This package needs zstd; use the portable .tar.gz package or install zstd."
  zstd -dc images.tar.zst | docker load >/dev/null
else
  # Lite: only a release-published, digest-pinned manifest is permitted.
  [[ -s IMAGE_DIGESTS ]] || fail "Lite image digest manifest is empty"
  while IFS=' ' read -r image digest; do
    [[ -n "$image" && "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || fail "Invalid digest manifest entry"
    docker pull "${image}@${digest}" || fail "Unable to pull pinned image: $image"
    docker tag "${image}@${digest}" "$image" || fail "Unable to tag verified image: $image"
  done < IMAGE_DIGESTS
fi
progress "Preparing Bede" done "Bede container images are ready"
phase="configuration-wizard"
progress "Completing setup" working "Opening Bede setup in your browser"
if [[ ! -s .env ]]; then
  echo "Launching the secure Bede setup wizard..."
  # Mac: record the Ollama model already on this Mac in local-ai.json, the
  # marker the Windows/unix installers write, so the wizard sets
  # LOCAL_LLM_MODEL to a model Ollama actually serves. Only before .env exists.
  if [[ "$(uname -s)" = Darwin && -f record-local-ai.sh ]]; then
    bash ./record-local-ai.sh "$(pwd)" || true
  fi
  image="$(tr -d '\r\n' < WIZARD_IMAGE)"
  [[ -n "$image" ]] || fail "Wizard image missing"
  # Never assume the container starts within a fixed two-second delay.
  # The background browser helper times out and cannot keep the installer alive.
  (
    for attempt in $(seq 1 40); do
      if curl -fsS --max-time 2 http://127.0.0.1:8765/ >/dev/null 2>&1; then
        if [[ "$(uname -s)" = Darwin ]] && command -v open >/dev/null; then
          open http://127.0.0.1:8765 >/dev/null 2>&1 || true
        elif command -v wslview >/dev/null; then
          wslview http://127.0.0.1:8765 >/dev/null 2>&1 || true
        elif command -v xdg-open >/dev/null; then
          xdg-open http://127.0.0.1:8765 >/dev/null 2>&1 || true
        else
          echo "Open http://127.0.0.1:8765 in your browser"
        fi
        exit 0
      fi
      sleep 0.5
    done
    echo "Setup did not become reachable in the browser; check Docker and restart setup." >&2
  ) &
  browser_helper=$!
  wizard_status=0
  docker run --rm --network bridge -p 127.0.0.1:8765:8765 \
    --env BEDE_INSTALL_CONTEXT --env BEDE_CAMPUS_ID \
    --user "$(id -u):$(id -g)" --mount "type=bind,src=$(pwd),dst=/repo" "$image" || wizard_status=$?
  wait "$browser_helper" || true
  if [[ "$wizard_status" -ne 0 ]]; then
    if [[ "$wizard_status" -eq 130 ]]; then
      echo "Bede setup canceled. Obtain your approved license, then reopen Install-Bede.command to resume." >&2
      exit 130
    fi
    fail "Setup wizard exited before installation finished (exit $wizard_status). No application containers were started."
  fi
fi
[[ -s .env ]] || fail "The setup wizard did not save a valid configuration"
chmod 600 .env
# An .env from an older release gets the database users it is missing
# (the API's no-schema-rights user and the read-only backup user). An .env
# the wizard just wrote is already current and is left untouched.
if [[ -f db_runtime_role_env.sh ]]; then
  bash ./db_runtime_role_env.sh .env >/dev/null || fail "Could not update the database settings"
fi
# snapshot.sh tells Bede about each finished backup; Parent Setup speaks about
# backups only where that is so.
grep -q '^BACKUPS_RECORDED=' .env || printf '\nBACKUPS_RECORDED=true\n' >> .env || fail "Could not update the settings"
compose_files=(-f compose.yaml)
if grep -qx 'BEDE_LAN_ENABLED=true' .env; then
  [[ -f compose.lan.yaml ]] || fail "Private LAN configuration is missing"
  lan_ip="$(sed -n 's/^BEDE_LAN_BIND_IP=//p' .env | head -n1)"
  lan_rp="$(sed -n 's/^WEBAUTHN_RP_ID=//p' .env | head -n1)"
  lan_origin="$(sed -n 's/^WEBAUTHN_ORIGIN=//p' .env | head -n1)"
  [[ -n "$lan_rp" && "$lan_rp" != "localhost" && "$lan_origin" = "https://$lan_rp" ]] || fail "Private LAN HTTPS and WebAuthn hostname mismatch"
  [[ "$lan_ip" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || fail "Invalid private LAN IPv4 address"
  IFS=. read -r oct1 oct2 oct3 oct4 <<< "$lan_ip"
  for oct in "$oct1" "$oct2" "$oct3" "$oct4"; do
    (( 10#$oct >= 0 && 10#$oct <= 255 )) || fail "Invalid private LAN IPv4 octet"
  done
  if [[ "$oct1" = 10 ]]; then :
  elif [[ "$oct1" = 192 && "$oct2" = 168 ]]; then :
  elif [[ "$oct1" = 172 && "$oct2" -ge 16 && "$oct2" -le 31 ]]; then :
  else fail "Refusing a non-private LAN bind address (never use 0.0.0.0)"
  fi
  compose_files+=(-f compose.lan.yaml)
  if [[ -f .bede-engine && "$(uname -s)" = Darwin ]]; then
    bede_engine_classroom "$lan_ip" || fail "Classroom access could not be opened at $lan_ip. Check that this Mac still has that address, then run this again."
  fi
  echo "Private LAN access requested. Verify local DNS, firewall restrictions and certificate trust on each teacher Mac before enrollment."
elif [[ -f .bede-engine && "$(uname -s)" = Darwin ]]; then
  bede_engine_classroom off
fi
progress "Completing setup" done "Settings are saved"
phase="configuration-validation"
docker compose --env-file .env "${compose_files[@]}" config --quiet || fail "Invalid setup configuration"
progress "Starting Bede" working "Starting local services"
# The database itself is asked whether a restore is unfinished: then the records
# in place may not be the family's own, and Bede must not open on them. Elsewhere
# (Linux, Campus) that is read from what the restore wrote down.
phase="records-check"
if [[ -f snapshot.sh ]]; then
  records="$(LC_ALL=en_US.UTF-8 bash ./snapshot.sh check "$(pwd)" 2>/dev/null)" || {
    records="$(tr '\n' ' ' <<< "${records:-Bede could not check its records, so it did not start. Restart this computer, then try again.}")"
    progress "Starting Bede" failed "$records"
    fail "$records"
  }
fi
phase="container-start"
docker compose --env-file .env "${compose_files[@]}" up -d --no-build --pull never || fail "Bede containers did not start"
# `up -d` leaves a running container alone, so an API whose watchdog has used
# its recovery budget (running, unhealthy, no API) is restarted here: choosing
# Install again is how a family restarts Bede.
bede_restart_unhealthy_api() {
  local id health
  id="$(docker compose --env-file .env "${compose_files[@]}" ps -q api 2>/dev/null || true)"
  [[ -n "$id" ]] || return 0
  health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$id" 2>/dev/null || true)"
  [[ "$health" == "unhealthy" ]] || return 0
  progress "Starting Bede" working "Restarting the part of Bede that stopped answering"
  docker compose --env-file .env "${compose_files[@]}" restart api
}
bede_restart_unhealthy_api || fail "Bede could not restart its service that stopped answering"
progress "Starting Bede" done "Services started"
phase="https-health"
progress "Confirming secure access" working "Checking the secure local connection"
# Trigger Caddy's local certificate issuance on the loopback interface.
# This first probe is NOT security validation; the final health test below
# validates against the root CA exported from this instance.
curl --silent --max-time 5 --insecure https://localhost/api/health >/dev/null 2>&1 || true
ready=0
for attempt in $(seq 1 30); do
  if docker compose --env-file .env "${compose_files[@]}" exec -T caddy \
    cat /data/caddy/pki/authorities/local/root.crt > bede-root-ca.crt 2>/dev/null \
    && [[ -s bede-root-ca.crt ]]; then ready=1; break; fi
  sleep 2
done
[[ "$ready" = 1 ]] || fail "The Bede HTTPS authority did not initialize"
chmod 600 bede-root-ca.crt
ok=0
for attempt in $(seq 1 45); do
  if curl -fsS --max-time 5 --cacert bede-root-ca.crt https://localhost/api/health >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[[ "$ok" = 1 ]] || fail "Verified HTTPS health check failed. Inspect Bede container logs."
progress "Confirming secure access" done "Secure connection confirmed"
phase="model-readiness"
progress "Checking Bede's AI" working "Checking that Bede can reach its AI model"
# shellcheck source=model-readiness.sh
source ./model-readiness.sh
model_status=0
bede_model_readiness bede-root-ca.crt 45 || model_status=$?
model_line="$(bede_model_message en)"
phase="completed"
if [[ "$model_status" = 0 ]]; then
  progress "Checking Bede's AI" done "$model_line"
  echo "Bede is healthy at https://localhost. On any teacher Mac, confirm private DNS and CA trust before using the configured HTTPS name for passkeys."
else
  # Not an install failure: the services are up and Bede keeps retrying the
  # model by itself, so the script still exits 0. It just never says ready.
  progress "Checking Bede's AI" failed "$model_line"
  echo "Bede is running at https://localhost, but it is not ready for lessons: $model_line"
fi
