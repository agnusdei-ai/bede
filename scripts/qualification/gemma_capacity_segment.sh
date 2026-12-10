#!/usr/bin/env bash
# Used only on an ephemeral CPU runner; one freshly started capped service per stage.
set -Eeuo pipefail

stage="${1:?pins, boundary, technical, or teaching}"
case "$stage" in pins|boundary|technical|teaching) ;; *) exit 64 ;; esac
if [[ "$stage" == teaching ]]; then
  [[ $# == 2 && "$2" == --teaching-review ]] || exit 64
else
  [[ $# == 1 ]] || exit 64
fi

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
root="$PWD"
ev="$root/evidence/$stage"
mkdir -p "$ev"
# The shared catalogue keeps both historical pins; only this fixed tag is run.
only_tag='gemma4:e2b-it-qat'
mapfile -t models < <(printf '%s' "$MODELS" | awk -F'|' -v t="$only_tag" '$1==t')
[[ ${#models[@]} == 1 ]]
IFS='|' read -r tag switch manifest_id layers _gb <<<"${models[0]}"
[[ "$tag" == 'gemma4:e2b-it-qat' && "$switch" == reasoning_effort ]]
[[ "$OLLAMA_CONTEXT_LENGTH" == 8192 && "$OLLAMA_MEMORY_MAX" == 8G ]]
name="bede-gemma-$stage.service"
cg="/sys/fs/cgroup/system.slice/$name"
url="http://$OLLAMA_HOST"
status=FAILED
monitor_pid=
started=no

egress_close() {
  local t
  for t in iptables ip6tables; do
    sudo "$t" -C OUTPUT -m owner --uid-owner "$QA_USER" ! -o lo -j REJECT 2>/dev/null ||
      sudo "$t" -I OUTPUT 1 -m owner --uid-owner "$QA_USER" ! -o lo -j REJECT || return 1
  done
}
egress_open() {
  local t
  for t in iptables ip6tables; do
    sudo "$t" -D OUTPUT -m owner --uid-owner "$QA_USER" ! -o lo -j REJECT
  done
}

save_counters() {
  local key
  for key in memory.events memory.peak; do
    if [[ -r "$cg/$key" ]] && cat "$cg/$key" > "$ev/$key.tmp" && [[ -s "$ev/$key.tmp" ]]; then
      mv -f "$ev/$key.tmp" "$ev/$key"
    fi
  done
  return 0
}

finish() {
  local rc=$?
  trap - EXIT
  set +e
  if [[ -n "$monitor_pid" ]]; then
    touch "$ev/monitor-done"
    wait "$monitor_pid"
  fi
  save_counters
  if [[ "$started" == yes ]]; then
    sudo systemctl show "$name" -p Result -p ExecMainCode -p ExecMainStatus -p MemoryCurrent > "$ev/service-result.txt"
    sudo systemctl stop "$name" || { if sudo systemctl is-active --quiet "$name"; then rc=1; fi; }
    sudo journalctl -u "$name" --no-pager -n 120 > "$ev/service-journal.txt"
  fi
  egress_close || rc=1
  {
    echo '# Ollama user blocked from non-loopback traffic outside the pin pull.'
    echo '# Not isolated: GitHub runner agent, system resolver, and other processes.'
    sudo iptables -L OUTPUT -v -n
    sudo ip6tables -L OUTPUT -v -n
  } >"$ev/network.txt" 2>&1
  rm -f "$ev"/memory.*.tmp
  if [[ -f "$ev/capacity-stop.txt" ]]; then
    status=CAPACITY_STOP
    rc=1
  elif [[ "$rc" != 0 && "$status" == COMPLETE ]]; then
    status=FAILED
  fi
  echo "$stage $status exit=$rc" | tee "$ev/status.txt"
  exit "$rc"
}
trap finish EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

egress_close
touch "$ev/ollama.log"
sudo systemd-run --unit="$name" --uid="$QA_USER" --gid="$QA_USER" \
  -p MemoryMax="$OLLAMA_MEMORY_MAX" -p MemorySwapMax=0 \
  -p OOMPolicy=stop -p TimeoutStopSec=15s \
  -p StandardOutput=append:"$ev/ollama.log" -p StandardError=append:"$ev/ollama.log" \
  --setenv=HOME="$QA_HOME" --setenv=OLLAMA_MODELS="$QA_HOME/models" \
  --setenv=OLLAMA_HOST="$OLLAMA_HOST" --setenv=OLLAMA_CONTEXT_LENGTH="$OLLAMA_CONTEXT_LENGTH" \
  --setenv=OLLAMA_MAX_LOADED_MODELS=1 --setenv=OLLAMA_NUM_PARALLEL=1 \
  --setenv=OLLAMA_KEEP_ALIVE="$OLLAMA_KEEP_ALIVE" --setenv=OLLAMA_NOPRUNE=1 --setenv=DO_NOT_TRACK=1 \
  /usr/bin/ollama serve
started=yes
for _ in $(seq 1 30); do
  if curl --noproxy '*' --max-time 3 -fsS "$url/api/version" > "$ev/version.json"; then break; fi
  sleep 1
done
curl --noproxy '*' --max-time 3 -fsS "$url/api/version" > "$ev/version.json"
test "$(cat "$cg/memory.max")" = 8589934592
test "$(cat "$cg/memory.swap.max")" = 0
printf 'context_tokens=%s\nmemory_max_bytes=%s\nswap_max=0\n' "$OLLAMA_CONTEXT_LENGTH" "$(cat "$cg/memory.max")" > "$ev/budget.txt"
printf 'ts,cgroup_mib,available_mib,swap_mib\n' > "$ev/memory.csv"
(
  while [[ ! -f "$ev/monitor-done" ]]; do
    if ! cur="$(cat "$cg/memory.current" 2>/dev/null)"; then
      echo 'cgroup disappeared; see service result and last recorded counters' > "$ev/cgroup-lost.txt"
      break
    fi
    save_counters
    avail="$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)"
    swap="$(awk '/SwapTotal/{t=$2}/SwapFree/{f=$2}END{print int((t-f)/1024)}' /proc/meminfo)"
    mib="$((cur/1048576))"
    printf '%s,%s,%s,%s\n' "$(date +%s)" "$mib" "$avail" "$swap" >> "$ev/memory.csv"
    if [[ "$mib" -ge "$OLLAMA_MEMORY_STOP_MB" || "$avail" -lt "$MEM_FLOOR_MB" || "$swap" -gt 0 ]]; then
      printf 'limit reached: cgroup_mib=%s available_mib=%s swap_mib=%s\n' "$mib" "$avail" "$swap" > "$ev/capacity-stop.txt"
      sudo systemctl stop "$name"
      break
    fi
    sleep 1
  done
) &
monitor_pid=$!

if [[ "$stage" == pins ]]; then
  egress_open
  timeout -k 10 1800 ollama pull "$tag" </dev/null > "$ev/pull.txt" 2>&1
  egress_close
  manifest="$QA_HOME/models/manifests-v2/ollama.com/library/${tag%%:*}/${tag#*:}"
  if ! sudo cat "$manifest" > "$ev/manifest.json"; then
    status=ARTIFACT_MISMATCH
    echo canonical_manifest_unreadable > "$ev/digests.txt"
    exit 1
  fi
  cfgpin="$(printf '%s\n' "$MODEL_CONFIG_PINS" | awk -F'|' -v t="$tag" '$1==t{print $2}')"
  if ! python3 -I scripts/qualification/model_pin.py --manifest "$ev/manifest.json" \
    --manifest-pin "$manifest_id" --layers "$layers" --config-pin "$cfgpin" > "$ev/digests.txt"; then
    status=ARTIFACT_MISMATCH
    exit 1
  fi
  lic="$(python3 -I -c 'import json,sys;print(next(l["digest"] for l in json.load(open(sys.argv[1]))["layers"] if l["mediaType"].endswith("license")))' "$ev/manifest.json")"
  sudo cat "$QA_HOME/models/blobs/${lic/:/-}" > "$ev/license.txt"
else
  test -f "$root/evidence/pins/status.txt"
  grep -Fxq 'pins COMPLETE exit=0' "$root/evidence/pins/status.txt"
  if [[ "$stage" != boundary ]]; then
    grep -Fxq 'boundary COMPLETE exit=0' "$root/evidence/boundary/status.txt"
  fi
  run_local() {
    local limit="$1"
    shift
    LOOPBACK_ONLY_LOG="$ev/python-egress-refused.txt" timeout -k 20 "$limit" \
      python3 -I "$root/scripts/qualification/loopback_only.py" "$@" </dev/null
  }
  cd "$root/homeschool-api"
  if [[ "$stage" == boundary ]]; then
    run_local 600 scripts/local_context_boundary_check.py --model "$tag" --thinking-off-via "$switch" \
      --ollama-log "$ev/ollama.log" --out "$ev/boundary.json" | tee "$ev/probe.txt"
    python3 -I - "$ev/boundary.json" <<'PYTHON'
import json,sys
d=json.load(open(sys.argv[1]))
assert d["loaded_context"] == 8192
assert all(d["cases"][case]["status"] == "PASS"
           for case in ("fitting_text", "fitting_tool_round", "fitting_picture", "oversized"))
PYTHON
  elif [[ "$stage" == technical ]]; then
    probe_rc=0
    run_local 1320 scripts/local_model_comparison.py --models "$tag" --thinking "$switch" \
      --evidence-dir "$ev" | tee "$ev/probe.txt" || probe_rc=$?
    # A real reported technical FAIL/INCOMPLETE can still have teaching output.
    # Never proceed after missing files, failed identity, timeout, or dead server.
    [[ "$probe_rc" == 0 || "$probe_rc" == 1 ]]
    python3 -I - "$ev/local-model-comparison.json" <<'PYTHON'
import json,sys
[r]=json.load(open(sys.argv[1]))["runs"]
assert r["status"] in {"FAIL","INCOMPLETE","PASS_NEEDS_HUMAN_REVIEW"}
assert r["digest_match"] is True
if (ctx := r["cases"]["context"].get("context_length")) is not None:
    assert ctx == 8192
PYTHON
  else
    run_local 900 scripts/local_model_comparison.py --models "$tag" --thinking "$switch" \
      --evidence-dir "$ev" --teaching-only | tee "$ev/probe.txt"
  fi
fi
# Refuse a nominally completed segment when the local daemon actually died.
sudo systemctl is-active --quiet "$name"
curl --noproxy '*' --max-time 3 -fsS "$url/api/version" > /dev/null
status=COMPLETE
