cd ~/bede-session-bench
BEDE_VOICE_DIR=$HOME/bede-session-bench/kokoro/files BEDE_VOICE_HOST=127.0.0.1 BEDE_VOICE_PORT=5055 kokoro/venv/bin/python -B $HOME/Projects/Code/bede/voice-service/server.py > kokoro/server.log 2>&1 &
V=$!; trap 'kill $V' EXIT
for i in $(seq 60); do curl -sf -m 2 127.0.0.1:5055/health >/dev/null && break; sleep 1; done
curl -s 127.0.0.1:5055/health; echo
DATABASE_URL=postgresql+asyncpg://x:x@127.0.0.1:1/x PARENT_PASSWORD=x LOCAL_LLM_BASE_URL=http://127.0.0.1:11434/v1 LOCAL_LLM_MODEL=gpt-oss:20b BEDE_FORCE_ADAPTER=local PYTHONPATH=$HOME/Projects/Code/bede/homeschool-api caffeinate -i venv/bin/python -B voicecheck.py $HOME/Bede-Acceptance/tool-optimization/with-voice-medium.json 5 2>$HOME/Bede-Acceptance/tool-optimization/voice-medium-stderr.log
echo "voice memory GB: $(ps -o rss= -p $V | awk '{printf "%.2f", $1/1048576}')"; curl -s -m 5 127.0.0.1:11434/api/ps | python3 -I -c "import json,sys; print([(m['name'],round(m['size']/1e9,1)) for m in json.load(sys.stdin)['models']])"
