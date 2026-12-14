#!/bin/bash
# qwen3.8:27b, informative only. Downloaded by the Ollama app; tested on a second server that can reach only this computer.
B=$HOME/bede-session-bench; D=$HOME/Bede-Acceptance/qwen-egress; M=qwen3.8:27b; S=qwen3.8_27b
O=/Applications/Ollama.app/Contents/Resources/ollama; U=http://127.0.0.1:11500
mkdir -p $D
echo "=== pull $(date -u +%FT%TZ)"; $O pull $M > $D/pull.log 2>&1 || { echo "PULL FAILED"; tail -c 400 $D/pull.log; exit 1; }
MF=$HOME/.ollama/models/manifests/registry.ollama.ai/library/qwen3.8/27b
{ echo "$M: not pinned; manifest sha256 $(shasum -a 256 $MF | cut -d' ' -f1)"; $O show $M; } > $D/model.txt 2>&1

echo "=== blocked server $(date -u +%FT%TZ)"
OLLAMA_HOST=127.0.0.1:11500 sandbox-exec -f $B/egress/local-only.sb $O serve > $D/serve.log 2>&1 &
P=$!
for i in $(seq 1 30); do curl -fsS -m 2 $U/api/version >/dev/null 2>&1 && break; sleep 1; done
curl -fsS -m 5 $U/api/version || { echo "SERVER FAILED"; tail -20 $D/serve.log; kill $P; exit 1; }; echo
# every second, note each network socket held by that server and its children
( : > $D/sockets.raw
  while kill -0 $P 2>/dev/null; do
    pids=$(ps -axo pid=,ppid= | awk -v r=$P '{c[$1]=$2} END {for (p in c) {q=p; while (q>1) {if (q==r) {printf "%s,", p; break} q=c[q]}}}')
    lsof -nP -i -a -p "${pids%,}" -F n 2>/dev/null | grep '^n' >> $D/sockets.raw
    sleep 1
  done ) &
W=$!

echo "=== as built, eb72ded8 four cases $(date -u +%FT%TZ)"
python3 $HOME/bede-1.0-eb72/homeschool-api/scripts/local_model_check/check.py --url $U --models $M --out $D/$S; echo "exit=$?"
curl -s -m 10 $U/api/ps > $D/api-ps.json
echo "=== reasoning off, 5238ef9b three cases $(date -u +%FT%TZ)"
python3 $B/nothink/check.py --url $U --models $M --out $D/$S-nothink; echo "exit=$?"; cp $B/nothink/changes.diff $D/$S-nothink/check.py.diff
for flag in "" --think-off; do
  echo "=== tool test $flag $(date -u +%FT%TZ)"; OLLAMA_URL=$U $B/venv/bin/python $B/toolcheck.py $M $D/tools $flag
done
echo "=== tool control"; OLLAMA_URL=$U $B/venv/bin/python $B/toolcontrol.py $M $D/tools
# six tools: skipped at the owner's request                                                   

kill $P; wait $P 2>/dev/null; wait $W 2>/dev/null
sort $D/sockets.raw | sed -E 's/:[0-9]+->/:*->/' | sort | uniq -c | sort -rn > $D/sockets.txt
echo "=== qwen finished"
