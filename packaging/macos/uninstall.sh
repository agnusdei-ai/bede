#!/usr/bin/env bash
# Remove one explicitly selected Bede installation, never the Docker engine.
set -euo pipefail
umask 077
(( $# <= 2 )) || exit 2
context="${1:-}"
campus="${2:-}"
case "$context" in
  campus)
    [[ "$campus" =~ ^[a-z0-9][a-z0-9_-]{2,63}$ ]] || { echo "Invalid campus identifier" >&2; exit 2; }
    project="bede_campus_${campus//-/_}"
    installation="$HOME/Library/Application Support/Bede/Campus/$campus"
    ;;
  homeschool)
    [[ -z "$campus" ]] || exit 2
    project="bede_homeschool_local"
    installation="$HOME/Library/Application Support/Bede/Homeschool/local"
    ;;
  *) echo "Unknown Bede installation type" >&2; exit 2 ;;
esac
operator="$installation/bede-operator"
[[ -d "$installation" && ! -L "$installation" && -d "$operator" && ! -L "$operator" ]] || {
  echo "Selected Bede installation was not found" >&2; exit 2;
}
[[ -f "$operator/RELEASE" && -f "$operator/compose.yaml" && -f "$operator/.env" ]] || {
  echo "Installation metadata is incomplete. Nothing was deleted." >&2; exit 2;
}
# The same check as start.sh: a restore has the database in its hands.
if [[ -s "$operator/snapshot-lock/pid" ]] && ps -ww -o command= -p "$(cat "$operator/snapshot-lock/pid")" 2>/dev/null | grep -F snapshot.sh >/dev/null; then
  echo "A backup or restore is running. Wait for it to finish, then try again. Nothing was deleted." >&2; exit 2
fi
# Bede's own engine is started if needed.
own_engine=false
if [[ -f "$operator/.bede-engine" && -f "$operator/bede-engine.sh" ]]; then
  # shellcheck source=/dev/null
  source "$operator/bede-engine.sh"
  if bede_engine_env "$operator"; then
    own_engine=true
    bede_engine_start || { echo "The engine Bede runs on did not start. Restart this Mac, then try again. Nothing was deleted." >&2; exit 2; }
  fi
fi
$own_engine || {
  echo "An older version set this Bede up, and its records are somewhere this one cannot see. Nothing was deleted. Write to bede@agnusdei.ai, and we will help." >&2; exit 2;
}
docker info >/dev/null 2>&1 || {
  echo "The engine Bede runs on is not answering. Restart this Mac, then try again. Nothing was deleted." >&2; exit 2;
}
echo 'BEDE_REMOVE|Stopping and removing this Bede installation'
# Include the LAN compose file only when previously enabled.
compose=(-f "$operator/compose.yaml")
if grep -qx 'BEDE_LAN_ENABLED=true' "$operator/.env"; then
  [[ -f "$operator/compose.lan.yaml" ]] || { echo "Private-network settings are incomplete" >&2; exit 2; }
  compose+=(-f "$operator/compose.lan.yaml")
fi
# Household removal never authorizes data erasure. Keep the named volumes,
# operator secrets and backup material together for a same-machine reinstall.
down=(down --remove-orphans)
if [[ "$context" == campus ]]; then
  down+=(--volumes)
fi
(
  cd "$operator"
  docker compose --project-name "$project" --env-file .env "${compose[@]}" "${down[@]}" >/dev/null
) || { echo "Docker removal failed; local files are preserved for recovery." >&2; exit 1; }
containers="$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
[[ -z "$containers" ]] || { echo "Some Bede containers remain." >&2; exit 1; }
if [[ "$context" == homeschool ]]; then
  if [[ "$own_engine" == true ]]; then bede_engine_rest || true; fi
  echo 'BEDE_REMOVE|Services removed. Local volumes and installation files retained.'
  exit 0
fi
volumes="$(docker volume ls -q --filter "label=com.docker.compose.project=$project")"
if [[ -n "$volumes" ]]; then
  echo "Some Bede resources remain; local files are preserved for recovery." >&2; exit 1
fi
echo 'BEDE_REMOVE|Checking certificates and local files'
# Only delete the exact root CA previously generated for this installation.
ca="$operator/bede-root-ca.crt"
if [[ -f "$ca" && ! -L "$ca" ]] && openssl x509 -in "$ca" -noout -subject 2>/dev/null | grep -q 'Caddy Local Authority'; then
  sha1="$(openssl x509 -in "$ca" -noout -fingerprint -sha1 | sed -n 's/^.*=//p' | tr -d ':')"
  if security find-certificate -a -Z "$HOME/Library/Keychains/login.keychain-db" 2>/dev/null | grep -qi "$sha1"; then
    security delete-certificate -Z "$sha1" "$HOME/Library/Keychains/login.keychain-db" || {
      echo "Bede stopped, but its certificate could not be removed from the login keychain. Installation files are preserved." >&2; exit 1;
    }
  fi
  if security find-certificate -a -Z /Library/Keychains/System.keychain 2>/dev/null | grep -qi "$sha1"; then
    echo "A Bede certificate remains in the System keychain. Remove that exact certificate with administrator approval before finishing." >&2
    exit 1
  fi
fi
# Remove only release-specific Bede image tags when no other container uses them.
# Never delete shared PostgreSQL/Caddy images or prune Docker globally.
if [[ -f "$operator/IMAGE_DIGESTS" ]]; then
  while IFS=' ' read -r image digest; do
    case "$image" in
      ghcr.io/agnusdei-ai/bede-api:sha-*|ghcr.io/agnusdei-ai/bede-ui:sha-*|ghcr.io/agnusdei-ai/bede-trust:sha-*|ghcr.io/agnusdei-ai/bede-voice:sha-*|ghcr.io/agnusdei-ai/bede-wizard:sha-*)
        docker image rm "$image" >/dev/null 2>&1 || true
        ;;
    esac
  done < "$operator/IMAGE_DIGESTS"
fi
# The engine goes too, unless another Bede on this Mac still has records in it.
if [[ "$own_engine" == true ]]; then
  engine_left=0; bede_engine_remove || engine_left=$?
  [[ "$engine_left" == 0 || "$engine_left" == 4 ]] || { echo "Bede was stopped, but the engine it runs on could not be removed. Restart this Mac, then try again." >&2; exit 1; }
fi
# Refuse anomalous linked content rather than deleting unexpected files.
if find "$installation" -type l -print -quit | grep -q .; then
  echo "This installation contains linked files. Manual review is needed." >&2
  exit 1
fi
rm -rf -- "$installation"
[[ ! -e "$installation" ]] || { echo "Installation files could not be removed" >&2; exit 1; }
echo 'BEDE_REMOVE|Removal verified'
