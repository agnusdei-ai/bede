cd ~/bede-session-bench
BEDE_VOICE_DIR=$HOME/bede-session-bench/kokoro/files BEDE_VOICE_HOST=127.0.0.1 BEDE_VOICE_PORT=5055 kokoro/venv/bin/python -B $HOME/Projects/Code/bede/voice-service/server.py > kokoro/server.log 2>&1 &
V=$!; trap 'kill $V' EXIT
for i in $(seq 60); do curl -sf -m 2 127.0.0.1:5055/health >/dev/null && break; sleep 1; done
export DATABASE_URL=postgresql+asyncpg://x:x@127.0.0.1:1/x PARENT_PASSWORD=x LOCAL_LLM_BASE_URL=http://127.0.0.1:11434/v1 LOCAL_LLM_MODEL=gpt-oss:20b BEDE_FORCE_ADAPTER=local PYTHONPATH=$HOME/Projects/Code/bede/homeschool-api PYTHONDONTWRITEBYTECODE=1
O=$HOME/Bede-Acceptance/adaptive; mkdir -p $O
git -C $HOME/Projects/Code/bede rev-parse HEAD > $O/commit.txt
caffeinate -i venv/bin/python -B adaptivecheck.py $O > $O/adaptive.log 2> $O/adaptive.err; echo adaptive $?
caffeinate -i venv/bin/python -B queuecheck.py $O/queue.json > $O/queue.log 2> $O/queue.err; echo queue $?
caffeinate -i venv/bin/python -B tracecheck.py $O/trace.json > $O/trace.log 2> $O/trace.err; echo trace $?
grep -v "^lesson" $O/adaptive.log; grep -A50 ^SUMMARY $O/queue.log; grep -A50 ^SUMMARY $O/trace.log
grep -E "^[A-Za-z]*Error|^Traceback" $O/adaptive.err $O/queue.err $O/trace.err | grep -v Connection | sort | uniq -c | tail -8
