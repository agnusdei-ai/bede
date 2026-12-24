#!/usr/bin/env bash
# Remove one explicitly selected Bede installation, never the Docker engine.
set -euo pipefail
umask 077
(( $# <= 3 )) || exit 2
previous=""
if (( $# == 3 )); then
  [[ "$3" =~ ^--previous=([a-f0-9]{40})$ ]] || exit 2
  previous="${BASH_REMATCH[1]}"
fi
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
if [[ -f "$(dirname "$0")/FAMILY_STAGE" ]]; then
  [[ "$context" == homeschool ]] || exit 2
  unset DOCKER_CONTEXT
  export DOCKER_HOST="unix://$HOME/.docker/run/docker.sock"
  [[ -S "$HOME/.docker/run/docker.sock" ]] || export DOCKER_HOST="unix:///var/run/docker.sock"
  project="bede_staging_homeschool_local"
  installation="$HOME/Library/Application Support/Bede Staging/Homeschool/local"
fi
operator="$installation/bede-operator"
[[ -d "$installation" && ! -L "$installation" && -d "$operator" && ! -L "$operator" ]] || {
  echo "Selected Bede installation was not found" >&2; exit 2;
}
[[ -f "$operator/RELEASE" && -f "$operator/compose.yaml" && -f "$operator/.env" ]] || {
  echo "Installation metadata is incomplete. Nothing was deleted." >&2; exit 2;
}
# Only the native review can select an older build. Bind the request to the
# verified release again before touching Docker. Never run old Compose files
# against a remote daemon or a project with a different working directory.
if [[ -z "$previous" && -f "$(dirname "$0")/bede-operator/RELEASE" ]]; then
  cmp -s "$operator/RELEASE" "$(dirname "$0")/bede-operator/RELEASE" || exit 2
fi
if [[ -n "$previous" ]]; then
  [[ "$(cd "$operator" && pwd -P)" == "$operator" ]] || exit 2
  for file in .env compose.yaml RELEASE RELEASE_PROVENANCE.json WIZARD_IMAGE ARCH; do
    [[ -f "$operator/$file" && ! -L "$operator/$file" ]] || exit 2
  done
  [[ "$(cat "$operator/RELEASE")" == "$previous" ]] || exit 2
  arch="$(cat "$operator/ARCH")"
  [[ "$arch" == arm64 || "$arch" == amd64 ]] || exit 2
  wizard="$(cat "$operator/WIZARD_IMAGE")"
  prefix="ghcr.io/agnusdei-ai/bede"
  if [[ -f "$(dirname "$0")/FAMILY_STAGE" ]]; then
    [[ -f "$operator/FAMILY_STAGE" && ! -L "$operator/FAMILY_STAGE" ]] || exit 2
    [[ "$wizard" =~ ^(bede-staging-[a-f0-9]{64})-wizard: ]] || exit 2
    prefix="${BASH_REMATCH[1]}"
  else
    [[ ! -e "$operator/FAMILY_STAGE" ]] || exit 2
  fi
  [[ "$wizard" == "$prefix-wizard:sha-$previous-$arch" ]] || exit 2
  unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROFILES COMPOSE_ENV_FILES
  export DOCKER_HOST="unix://$HOME/.docker/run/docker.sock"
  [[ -S "$HOME/.docker/run/docker.sock" ]] || export DOCKER_HOST="unix:///var/run/docker.sock"
fi
command -v docker >/dev/null && docker info >/dev/null 2>&1 || {
  echo "Start Docker Desktop before removing Bede. Nothing was deleted." >&2; exit 2;
}
if [[ -n "$previous" ]]; then
  dirs="$(docker ps -a --filter "label=com.docker.compose.project=$project" --format 'root={{.Label "com.docker.compose.project.working_dir"}}')" || exit 1
  if [[ -n "$dirs" ]]; then
    while IFS= read -r dir; do
      [[ "$dir" == "root=$operator" ]] || { echo 'This Docker project belongs to another installation.' >&2; exit 1; }
    done <<< "$dirs"
  fi
fi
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
if [[ "$context" == campus && -z "$previous" ]]; then
  down+=(--volumes)
fi
(
  cd "$operator"
  docker compose --project-name "$project" --env-file .env "${compose[@]}" "${down[@]}" >/dev/null
) || { echo "Docker removal failed; local files are preserved for recovery." >&2; exit 1; }
containers="$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
[[ -z "$containers" ]] || { echo "Some Bede containers remain." >&2; exit 1; }
if [[ -n "$previous" ]]; then
  # Derive only exact old Bede tags. Do not remove shared engines, models,
  # volumes, certificates, credentials or images referenced elsewhere.
  tags="$(docker image ls --format '{{.Repository}}:{{.Tag}}')" || exit 1
  for component in api ui trust voice wizard; do
    tag="$prefix-$component:sha-$previous-$arch"
    grep -Fxq "$tag" <<< "$tags" || continue
    users="$(docker ps -aq --filter "ancestor=$tag")" || exit 1
    [[ -z "$users" ]] || continue
    docker image rm "$tag" >/dev/null || { echo 'Older image cleanup incomplete.' >&2; exit 1; }
  done
  echo 'BEDE_REMOVE|Old services stopped. Records retained.'
  exit 0
fi
if [[ "$context" == homeschool ]]; then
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
# Refuse anomalous linked content rather than deleting unexpected files.
if find "$installation" -type l -print -quit | grep -q .; then
  echo "This installation contains linked files. Manual review is needed." >&2
  exit 1
fi
rm -rf -- "$installation"
[[ ! -e "$installation" ]] || { echo "Installation files could not be removed" >&2; exit 1; }
echo 'BEDE_REMOVE|Removal verified'
