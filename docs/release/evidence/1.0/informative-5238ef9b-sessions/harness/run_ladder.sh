#!/bin/bash
# usage: run_ladder.sh MODEL LABEL   (set MODERATION_TIMEOUT_SECONDS to override the shipped 3 s)
B=$HOME/bede-session-bench; M="$1"; OUT="$HOME/Bede-Acceptance/session-ladder/$2"; mkdir -p "$OUT"
/Applications/Ollama.app/Contents/Resources/ollama stop "$M-bede-ctx32k" >/dev/null 2>&1
bash $B/api.sh "$M" http://127.0.0.1:11434/v1 "$OUT/api.log" & P=$!
for i in $(seq 1 90); do curl -fsS --max-time 5 -o /dev/null http://127.0.0.1:18777/auth/locales 2>/dev/null && break; sleep 2; done
echo "=== $M $2 $(date -u +%FT%TZ)"
$B/venv/bin/python $B/client.py ladder "$OUT" "$M"
/Applications/Ollama.app/Contents/Resources/ollama ps | tee "$OUT/ollama-ps.txt"
kill $P; wait $P 2>/dev/null
