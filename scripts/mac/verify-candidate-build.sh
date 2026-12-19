#!/usr/bin/env bash
# Checks that what is on this Mac is the release candidate's own build, before
# any acceptance testing and again after Bede is installed. It tests nothing
# about Bede itself; scripts/mac/collect-g3-evidence.sh does that.
#
#   bash scripts/mac/verify-candidate-build.sh artifact --candidate SHA --run RUN_ID [--arch arm64] [--dir DIR]
#     1. This checkout is at the candidate.
#     2. The workflow run built exactly the candidate and every job passed.
#     3. Downloads the Mac zip by artifact id and checks its SHA-256 against
#        the digest GitHub recorded for it, before unzipping.
#     4. Checks the DMG against its .sha256 and RELEASE_PROVENANCE.json's
#        source_sha against the candidate.
#     Leaves the DMG in DIR (default ~/Bede-1.0-release/SHA) and writes
#     identity-artifact.txt beside it.
#
#   bash scripts/mac/verify-candidate-build.sh installed --candidate SHA [--dir DIR] [--context homeschool|campus] [--campus ID]
#     After installing from that DMG:
#     5. The installed RELEASE is the candidate, and the installed
#        IMAGE_DIGESTS is byte-for-byte the one in the DMG.
#     6. Each running Bede container's image is one listed in IMAGE_DIGESTS
#        (read from the image's own registry digest; an image loaded from an
#        archive has none and is reported as "not checkable", never as a pass).
#     7. Reports GET /api/health's model state (reported, not a pass condition
#        here; the acceptance runs judge it).
#     Writes identity-installed.txt.
#
# Exits 0 only when every check passed, 1 on any mismatch, 2 on bad usage.
# Reads and downloads only; changes nothing in the installation.
set -euo pipefail

REPO="agnusdei-ai/bede"
MODE="${1:-}"; shift || true
CANDIDATE="" RUN="" ARCH="arm64" DIR="" CONTEXT="homeschool" CAMPUS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --candidate) CANDIDATE="${2:-}"; shift 2 ;;
    --run) RUN="${2:-}"; shift 2 ;;
    --arch) ARCH="${2:-}"; shift 2 ;;
    --dir) DIR="${2:-}"; shift 2 ;;
    --context) CONTEXT="${2:-}"; shift 2 ;;
    --campus) CAMPUS="${2:-}"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
usage() { sed -n '5,25p' "$0" >&2; exit 2; }
[ "$MODE" = artifact ] || [ "$MODE" = installed ] || usage
printf '%s' "$CANDIDATE" | grep -Eq '^[0-9a-f]{40}$' || { echo "--candidate must be the full 40-character commit" >&2; exit 2; }
case "$ARCH" in arm64|amd64) ;; *) echo "--arch is arm64 or amd64" >&2; exit 2 ;; esac
DIR="${DIR:-$HOME/Bede-1.0-release/$CANDIDATE}"
mkdir -p "$DIR"

FAILED=0
REPORT=""
check() { # check NAME RESULT NOTE
  printf '%-8s %-22s %s\n' "$2" "$1" "$3"
  REPORT="${REPORT}$(printf '%s\t%s\t%s' "$1" "$2" "$3")"$'\n'
  [ "$2" = PASS ] || [ "$2" = INFO ] || FAILED=1
}
sha256() { shasum -a 256 "$1" | awk '{print $1}'; }
finish() {
  local out="$DIR/identity-$MODE.txt"
  { printf 'candidate\t%s\nmode\t%s\nutc\t%s\n' "$CANDIDATE" "$MODE" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf '%s' "$REPORT"; } > "$out"
  echo
  if [ "$FAILED" = 0 ]; then echo "All identity checks passed. Record: $out"; exit 0; fi
  echo "An identity check did not pass. Do not test this build. Record: $out"; exit 1
}

if [ "$MODE" = artifact ]; then
  [ -n "$RUN" ] || { echo "artifact needs --run RUN_ID" >&2; exit 2; }
  command -v gh >/dev/null || { echo "Needs the GitHub CLI (gh), signed in." >&2; exit 2; }
  REPO_DIR="$(cd "$(dirname "$0")/../.." && pwd)"

  head="$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || echo none)"
  if [ "$head" = "$CANDIDATE" ]; then check checkout PASS "$REPO_DIR is at the candidate"
  else check checkout FAIL "$REPO_DIR is at $head"; fi

  run_line="$(gh api "repos/$REPO/actions/runs/$RUN" --jq '"\(.head_sha) \(.event) \(.status) \(.conclusion) \(.name)"')"
  read -r run_sha run_event run_status run_conclusion run_name <<<"$run_line"
  if [ "$run_sha" = "$CANDIDATE" ]; then check run-commit PASS "run $RUN ($run_event) built the candidate"
  else check run-commit FAIL "run $RUN built $run_sha"; fi
  if [ "$run_status $run_conclusion" = "completed success" ]; then check run-result PASS "every job passed"
  else check run-result FAIL "run is $run_status/$run_conclusion"; fi

  name="bede-mac-engineering-unnotarized-$ARCH-$CANDIDATE"
  art="$(gh api "repos/$REPO/actions/runs/$RUN/artifacts?per_page=100" \
    --jq ".artifacts[] | select(.name == \"$name\") | \"\(.id) \(.digest) \(.expired)\"")"
  read -r art_id art_digest art_expired <<<"${art:-none none none}"
  if [ "$art_id" = none ]; then check artifact FAIL "no artifact named $name in run $RUN"; finish; fi
  if [ "$art_expired" = true ]; then check artifact FAIL "artifact $art_id has expired"; finish; fi
  zip="$DIR/$name.zip"
  if ! gh api "repos/$REPO/actions/artifacts/$art_id/zip" > "$zip" 2>"$DIR/download-error.txt"; then
    rm -f "$zip"
    check zip-download "NOT RUN" "artifact $art_id could not be downloaded ($(head -c 160 "$DIR/download-error.txt" | tr '\n' ' '))"
    finish
  fi
  got="sha256:$(sha256 "$zip")"
  if [ "$got" = "$art_digest" ]; then check zip-sha256 PASS "${got#sha256:} (artifact $art_id)"
  else check zip-sha256 FAIL "downloaded $got, GitHub recorded $art_digest"; finish; fi

  out="$DIR/unzipped"; rm -rf "$out"; mkdir -p "$out"
  unzip -q "$zip" -d "$out"
  dmg="$(cd "$out" && ls Bede-Engineering-Mac-*.dmg 2>/dev/null | head -1 || true)"
  if [ -n "$dmg" ] && [ -f "$out/$dmg.sha256" ] && (cd "$out" && shasum -a 256 -c "$dmg.sha256" >/dev/null 2>&1); then
    check dmg-sha256 PASS "$(sha256 "$out/$dmg") ($dmg)"
  else check dmg-sha256 FAIL "DMG or its .sha256 is missing, or they do not match"; fi
  prov="$(grep -o '"source_sha"[^,}]*' "$out/RELEASE_PROVENANCE.json" 2>/dev/null | grep -oE '[0-9a-f]{40}' | head -1 || true)"
  if [ "$prov" = "$CANDIDATE" ]; then check provenance PASS "RELEASE_PROVENANCE.json source_sha is the candidate"
  else check provenance FAIL "source_sha is ${prov:-missing}"; fi
  [ -n "$dmg" ] && echo "DMG for installing: $out/$dmg"
  finish
fi

# installed
if [ "$CONTEXT" = campus ]; then APP="$HOME/Library/Application Support/Bede/Campus/${CAMPUS:-unset}/bede-operator"
else APP="$HOME/Library/Application Support/Bede/Homeschool/local/bede-operator"; fi
rel="$(tr -cd 'a-f0-9' < "$APP/RELEASE" 2>/dev/null || true)"
if [ "$rel" = "$CANDIDATE" ]; then check installed-release PASS "$APP/RELEASE is the candidate"
else check installed-release FAIL "installed RELEASE is ${rel:-missing}"; fi

# The IMAGE_DIGESTS from the verified DMG, read from the mounted image.
dmg="$(ls "$DIR"/unzipped/Bede-Engineering-Mac-*.dmg 2>/dev/null | head -1 || true)"
want=""
if [ -n "$dmg" ]; then
  mnt="$(mktemp -d)"
  if hdiutil attach -readonly -nobrowse -mountpoint "$mnt" "$dmg" >/dev/null 2>&1; then
    want="$(find "$mnt" -name IMAGE_DIGESTS -print -quit 2>/dev/null || true)"
    [ -n "$want" ] && cp "$want" "$DIR/IMAGE_DIGESTS.dmg" && want="$DIR/IMAGE_DIGESTS.dmg"
    hdiutil detach "$mnt" >/dev/null 2>&1 || true
  fi
  rmdir "$mnt" 2>/dev/null || true
fi
if [ -z "$want" ]; then check image-list FAIL "could not read IMAGE_DIGESTS from the verified DMG (run the artifact step first)"
elif cmp -s "$want" "$APP/IMAGE_DIGESTS"; then check image-list PASS "installed IMAGE_DIGESTS equals the DMG's"
else check image-list FAIL "installed IMAGE_DIGESTS differs from the DMG's"; fi

if [ -n "$want" ] && docker info >/dev/null 2>&1; then
  digests="$(awk '{print $NF}' "$want")"
  seen=0
  while read -r cid image; do
    case "$image" in *agnusdei-ai/bede-*|*bede-*) ;; *) continue ;; esac
    seen=$((seen + 1))
    repo_digests="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$(docker inspect --format '{{.Image}}' "$cid")" 2>/dev/null || true)"
    match=""
    for d in $digests; do printf '%s' "$repo_digests" | grep -q "@$d" && match="$d"; done
    if [ -n "$match" ]; then check "image ${image##*/}" PASS "$match"
    elif [ -z "$repo_digests" ]; then check "image ${image##*/}" "NOT RUN" "loaded from an archive; no registry digest to compare"
    else check "image ${image##*/}" FAIL "running image is not one listed in IMAGE_DIGESTS"; fi
  done < <(docker ps --format '{{.ID}} {{.Image}}')
  [ "$seen" -gt 0 ] || check containers FAIL "no running Bede containers"
else
  check containers FAIL "Docker is not running, or the image list is unavailable"
fi

ca="$APP/certs/ca.crt"; [ -f "$ca" ] || ca="$(find "$APP" -name 'ca.crt' -print -quit 2>/dev/null || true)"
body="$(curl -fsS --max-time 5 ${ca:+--cacert "$ca"} https://localhost/api/health 2>/dev/null | tr -d ' \n' || true)"
state="$(printf '%s' "$body" | sed -n 's/.*"model":{[^}]*"state":"\([a-z_]*\)".*/\1/p')"
reason="$(printf '%s' "$body" | sed -n 's/.*"model":{[^}]*"reason":"\([a-z_]*\)".*/\1/p')"
check model-readiness INFO "state=${state:-unknown} reason=${reason:-none} (reported only)"
finish
