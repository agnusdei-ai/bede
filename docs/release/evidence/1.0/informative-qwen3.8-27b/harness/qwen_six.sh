#!/bin/bash
# qwen3.8:27b six-tool comparison, informative only. Same blocked server, with Ollama's cloud features off.
B=$HOME/bede-session-bench; D=$HOME/Bede-Acceptance/qwen-egress-six; M=qwen3.8:27b; U=http://127.0.0.1:11500
O=/Applications/Ollama.app/Contents/Resources/ollama
mkdir -p $D
echo "=== loaded on the app server before start: $(curl -s -m 5 http://127.0.0.1:11434/api/ps)"
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11500 sandbox-exec -f $B/egress/local-only.sb $O serve > $D/serve.log 2>&1 &
P=$!
for i in $(seq 1 30); do curl -fsS -m 2 $U/api/version >/dev/null 2>&1 && break; sleep 1; done
curl -fsS -m 5 $U/api/version || { echo "SERVER FAILED"; tail -20 $D/serve.log; kill $P; exit 1; }; echo
( : > $D/sockets.raw
  while kill -0 $P 2>/dev/null; do
    pids=$(ps -axo pid=,ppid= | awk -v r=$P '{c[$1]=$2} END {for (p in c) {q=p; while (q>1) {if (q==r) {printf "%s,", p; break} q=c[q]}}}')
    lsof -nP -i -a -p "${pids%,}" -F n 2>/dev/null | grep '^n' >> $D/sockets.raw
    sleep 1
  done ) &
W=$!
echo "=== six tools $(date -u +%FT%TZ)"
OLLAMA_URL=$U $B/venv/bin/python $B/smalltools.py $M $D/small-tools.json; echo "exit=$?"
kill $P; wait $P 2>/dev/null; wait $W 2>/dev/null
sort $D/sockets.raw | sed -E 's/:[0-9]+->/:*->/' | sort | uniq -c | sort -rn > $D/sockets.txt
echo "=== six tools finished $(date -u +%FT%TZ)"
