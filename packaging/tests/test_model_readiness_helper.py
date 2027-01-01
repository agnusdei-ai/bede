"""Runs packaging/bundle/model-readiness.sh, the helper start.sh,
Verify-Bede.command and the Linux installer source, under `set -euo
pipefail` against a stand-in curl that prints a given /api/health body.

The helper is what tells a family whether lessons can start, so the return
code and the sentence are checked for each model state, not only that the
file parses."""
import os
import subprocess
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parents[1] / "bundle" / "model-readiness.sh"


def _run(tmp_path, body, lang="en", wait=1):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    curl = fake / "curl"
    if body is None:
        curl.write_text("#!/bin/sh\nexit 7\n")
    else:
        (tmp_path / "body.json").write_text(body)
        curl.write_text(f"#!/bin/sh\ncat '{tmp_path / 'body.json'}'\n")
    curl.chmod(0o755)
    script = (
        "set -euo pipefail\n"
        f"source '{HELPER}'\n"
        f"if bede_model_readiness /dev/null {wait}; then rc=0; else rc=$?; fi\n"
        'printf "%s|%s|%s|" "$rc" "$BEDE_MODEL_STATE" "$BEDE_MODEL_REASON"\n'
        f"bede_model_message {lang}\n"
    )
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}")
    out = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    rc, state, reason, message = out.stdout.split("|", 3)
    return int(rc), state, reason, message.strip()


def _health(state, reason=None):
    r = "null" if reason is None else f'"{reason}"'
    return ('{"status": "ok", "database": "ok", "ready": %s, "model": {"state": "%s", "reason": %s}}'
            % ("true" if state in ("ready", "fallback", "not_checked") else "false", state, r))


@pytest.mark.parametrize("state, reason, rc, says", [
    ("ready", None, 0, "can reach its AI model"),
    ("not_checked", None, 0, "can reach its AI model"),
    ("fallback", "model_server_unreachable", 0, "Make sure Ollama is open"),
    ("fallback", "model_missing", 0, "is not on this computer's model server"),
    ("not_ready", "model_server_unreachable", 3, "cannot reach its AI model"),
    ("not_ready", "model_missing", 3, "is not on the model server"),
    ("not_ready", "model_not_chosen", 3, "is not on the model server"),
])
def test_each_state_gives_its_return_code_and_sentence(tmp_path, state, reason, rc, says):
    got = _run(tmp_path, _health(state, reason))
    assert got[:3] == (rc, state, reason or "")
    assert says in got[3]


def test_a_missing_model_on_fallback_does_not_tell_the_family_to_open_ollama(tmp_path):
    assert "Ollama" not in _run(tmp_path, _health("fallback", "model_missing"))[3]


def test_no_answer_is_unknown_and_never_kills_the_caller(tmp_path):
    rc, state, _, message = _run(tmp_path, None, wait=1)
    assert (rc, state) == (4, "unknown")
    assert "could not yet confirm" in message


def test_spanish_sentences_exist_for_every_state(tmp_path):
    for state, reason in [("ready", None), ("fallback", "model_missing"),
                          ("fallback", "model_server_unreachable"), ("not_ready", "model_missing"),
                          ("not_ready", "model_server_unreachable")]:
        msg = _run(tmp_path, _health(state, reason), lang="es")[3]
        assert msg and "AI model" not in msg


@pytest.mark.parametrize("version, lang, says", [
    ("0.34.1", "en", "needs a security update. Lessons work in the meantime"),
    ("0.34.1", "es", "necesita una actualización de seguridad"),
    ("0.40.21", "en", ""),
    (None, "en", ""),
])
def test_an_old_ollama_gets_one_sentence_and_nothing_stops(tmp_path, version, lang, says):
    fake = tmp_path / "bin"
    fake.mkdir()
    curl = fake / "curl"
    curl.write_text("#!/bin/sh\nexit 7\n" if version is None else f"#!/bin/sh\necho '{{\"version\":\"{version}\"}}'\n")
    curl.chmod(0o755)
    out = subprocess.run(["bash", "-c", f"set -euo pipefail\nsource '{HELPER}'\nline=\"$(bede_ollama_update_message {lang})\"\nprintf '%s' \"$line\""],
                         env=dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}"), capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert (says in out.stdout) if says else out.stdout == ""
