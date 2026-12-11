#!/usr/bin/env bash
# Dual-lane synthetic diagnostic. No deployment, API keys, third-party code or learner input.
set -Eeuo pipefail
[[ $# == 2 ]]
mode="$1" variant="$2"
case "$variant" in instruct|reasoning) ;; *) exit 64 ;; esac
cd "$(dirname "$0")/../.."
root="$PWD"
public="$root/evidence/aggregate"; private="$root/evidence/private"
home=/var/lib/bede14qa
models="$home/models"
base=127.0.0.1:11434
unit=bede14-bench.service
cg="/sys/fs/cgroup/system.slice/$unit"
expected_runtime=cd138f8e33433ad7d5c227859e7dc04f6333e69fb1ad1729da5d972602064d7b
runtime_url=https://github.com/ollama/ollama/releases/download/v0.40.21/ollama-linux-amd64.tar.zst
[[ "${GITHUB_REF:-}" == refs/heads/local-model-comparison && "$(git rev-parse HEAD)" == "${GITHUB_SHA:-}" ]]
mkdir -p "$public" "$private"
egress_close() {
  local t
  for t in iptables ip6tables; do
    sudo "$t" -C OUTPUT -m owner --uid-owner bede14qa ! -o lo -j REJECT 2>/dev/null ||
      sudo "$t" -I OUTPUT 1 -m owner --uid-owner bede14qa ! -o lo -j REJECT
    sudo "$t" -C OUTPUT -m owner --uid-owner bede14qa ! -o lo -j REJECT
  done
}
if [[ "$mode" == setup ]]; then
  [[ "$(uname -m)" == x86_64 && -f /sys/fs/cgroup/cgroup.controllers ]]
  sudo swapoff -a
  awk '/MemTotal/{if(int($2/1024)<14000)exit 1} /MemAvailable/{if(int($2/1024)<11900)exit 1} /SwapTotal/{if($2!=0)exit 1}' /proc/meminfo
  printf 'commit=%s\nvariant=%s\n' "$GITHUB_SHA" "$variant" > "$public/runner.txt"
  printf 'vCPU=%s\n' "$(nproc)" >> "$public/runner.txt"
  grep -E '^(MemTotal|MemAvailable|SwapTotal):' /proc/meminfo >> "$public/runner.txt"
  sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL
  [[ "$(df -BG --output=avail / | tail -1 | tr -d ' G')" -ge 21 ]]
  sudo useradd --system --home-dir "$home" --create-home --shell /usr/sbin/nologin bede14qa
  command -v zstd >/dev/null || sudo apt-get install -y zstd
  curl -fsSL --retry 2 --max-time 360 "$runtime_url" -o "$private/runtime.tar.zst"
  printf '%s  %s\n' "$expected_runtime" "$private/runtime.tar.zst" | sha256sum --check
  sudo tar -C /usr --zstd -xf "$private/runtime.tar.zst"
  rm "$private/runtime.tar.zst"
  if [[ "$variant" == instruct ]]; then
    # Download pinned data as the runner user; no network or keys in the model daemon.
    python3 -I scripts/qualification/ministral_14b_ci.py download-instruct "$private"
    sudo mkdir -p "$models"
    sudo cp -a "$private/instruct-models/." "$models"
    rm -r "$private/instruct-models"
    sudo chown -R bede14qa:bede14qa "$models"
  else
    python3 -I scripts/qualification/ministral_14b_ci.py download-reasoning "$private"
  fi
  egress_close
  python3 -m pip install --quiet --require-hashes -r homeschool-api/requirements.lock.txt
  exit 0
fi
[[ "$mode" == run ]]
egress_close
mon=
finish() {
  rc=$?
  trap - EXIT
  set +e
  touch "$private/monitor-finished"
  if [[ -n "$mon" ]]; then wait "$mon"; fi
  for name in memory.events memory.peak; do
    if [[ -r "$cg/$name" ]]; then cat "$cg/$name" > "$public/$name"; fi
  done
  sudo systemctl stop "$unit"
  rm -f "$private"/reason.gguf "$private"/raw-teaching.json
  printf 'job_shell_exit=%s\n' "$rc" > "$public/runner-exit.txt"
  exit "$rc"
}
trap finish EXIT
trap 'exit 143' TERM
sudo systemd-run --unit=bede14-bench --uid=bede14qa --gid=bede14qa \
  -p MemoryMax=12G -p MemorySwapMax=0 -p OOMPolicy=stop -p TimeoutStopSec=15s \
  -p StandardOutput=append:"$private/ollama.log" -p StandardError=append:"$private/ollama.log" \
  --setenv=HOME="$home" --setenv=OLLAMA_MODELS="$models" --setenv=OLLAMA_HOST="$base" \
  --setenv=OLLAMA_CONTEXT_LENGTH=24576 --setenv=OLLAMA_NUM_PARALLEL=1 --setenv=OLLAMA_MAX_LOADED_MODELS=1 \
  --setenv=OLLAMA_KEEP_ALIVE=10m --setenv=OLLAMA_FLASH_ATTENTION=1 --setenv=OLLAMA_KV_CACHE_TYPE=q4_0 \
  --setenv=OLLAMA_NO_CLOUD=1 --setenv=DO_NOT_TRACK=1 /usr/bin/ollama serve
for _ in $(seq 1 40); do
  if curl --noproxy '*' --max-time 2 -fsS "http://$base/api/version" > "$public/runtime.json"; then break; fi
  sleep 1
done
python3 -c 'import json,sys;assert json.load(open(sys.argv[1]))["version"]=="0.40.21"' "$public/runtime.json"
[[ "$(cat "$cg/memory.max")" == 12884901888 && "$(cat "$cg/memory.swap.max")" == 0 ]]
if [[ "$variant" == reasoning ]]; then
  printf 'FROM %s/reason.gguf\nPARAMETER num_ctx 24576\n' "$private" > "$private/Modelfile"
  OLLAMA_HOST="$base" timeout 180 /usr/bin/ollama create bede14-reasoning:diagnostic -f "$private/Modelfile" > "$private/import.log" 2>&1
  sudo cat "$models/manifests-v2/ollama.com/library/bede14-reasoning/diagnostic" > "$private/reason-manifest.json"
fi
printf 'epoch,cgroup_bytes,available_mib\n' > "$public/resources.csv"
(
  while [[ ! -e "$private/monitor-finished" ]]; do
    [[ -r "$cg/memory.current" ]] || break
    bytes="$(cat "$cg/memory.current")"
    available="$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)"
    printf '%s,%s,%s\n' "$(date +%s)" "$bytes" "$available" >> "$public/resources.csv"
    for n in memory.events memory.peak; do
      if [[ -r "$cg/$n" ]]; then cat "$cg/$n" > "$public/$n"; fi
    done
    if (( bytes>=12348030976 || available<1600 )); then
      printf 'CAPACITY_STOP cgroup_bytes=%s available_mib=%s\n' "$bytes" "$available" > "$public/capacity-stop.txt"
      sudo systemctl stop "$unit"
      break
    fi
    sleep 1
  done
) &
mon=$!
cd "$root/homeschool-api"
run_phase() {
  local phase="$1" seconds="$2" code=0
  LOOPBACK_ONLY_LOG="$private/python-egress-refused.log" timeout -k 12 "$seconds" \
    python3 -I "$root/scripts/qualification/loopback_only.py" "$root/scripts/qualification/ministral_14b_ci.py" \
    "$phase" "$variant" "$public" "$private" > "$private/$phase.log" 2>&1 || code=$?
  printf '%s %s\n' "$phase" "$code" >> "$public/phases.txt"
  echo "$variant $phase exit=$code"
  return "$code"
}
run_phase smoke 240
run_phase moderation 120 || true
sudo systemctl is-active --quiet "$unit"
run_phase boundary 450
sudo systemctl is-active --quiet "$unit"
run_phase context 780
sudo systemctl is-active --quiet "$unit"
run_phase tool 660 || true
sudo systemctl is-active --quiet "$unit"
run_phase teaching 1600
