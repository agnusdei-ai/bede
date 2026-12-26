"""The Mac local-model check (scripts/local_model_check/).

It runs on a family's or the owner's Mac against a real Ollama, which this
suite cannot reach, so it is tested the way it can be: the saved request is
held to the real code, check.py is run as a program against a stand-in
Ollama over HTTP, and run_on_mac.sh is run with stand-in macOS commands to
see which model it picks and what it hands check.py.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "scripts" / "local_model_check"
sys.path.insert(0, str(HERE))

import check  # noqa: E402
import export_requests  # noqa: E402

from services.adapters import ollama_context  # noqa: E402


# ── the saved request is the real code's request ─────────────────────────────

def test_the_saved_request_matches_the_code():
    """If this fails, Bede's prompt or tools changed: run
    `python3 scripts/local_model_check/export_requests.py` and commit the file."""
    saved = (HERE / "requests.json").read_text(encoding="utf-8")
    assert saved == export_requests.render(export_requests.build())


def test_the_saved_request_is_bedes_whole_first_turn():
    data = json.loads((HERE / "requests.json").read_text(encoding="utf-8"))
    for case in data["cases"]:
        names = {t["function"]["name"] for t in case["tools"]}
        assert {"offer_socratic_hint", "celebrate_discovery"} <= names
        # only this subject's tools, as a family's own model is sent them
        assert ("record_skill_evidence" in names) == (case["subject"] == "mathematics")
        system = case["messages"][0]
        assert system["role"] == "system" and "constitution" in system["content"].lower()
        assert case["messages"][-1] == {"role": "user", "content": "[START]"}
        assert len(system["content"]) > 30000          # about 8,500 tokens of rules alone


@pytest.mark.parametrize("model", ["ministral-3:3b", "llama3.1", "hf.co/org/m:Q4_K_M", "localhost:5000/a/b"])
def test_the_check_makes_the_same_copy_bede_makes(model):
    assert check.derived_name(model) == ollama_context.derived_name(model, ollama_context.CONTEXT_TOKENS)
    assert check.CONTEXT_TOKENS == ollama_context.CONTEXT_TOKENS


# ── check.py against a stand-in Ollama ─────────────────────────────────────

class StandIn:
    def __init__(self, installed, prompt_tokens=18200, tool=None):
        self.installed = set(installed)
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def _json(self, obj):
                data = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _lines(self, objs):
                data = b"".join(json.dumps(o).encode() + b"\n" for o in objs)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append(("GET", self.path, None))
                if self.path == "/api/tags":
                    return self._json({"models": [{"name": n} for n in sorted(outer.installed)]})
                if self.path == "/api/version":
                    return self._json({"version": "0.40.19"})
                if self.path == "/api/ps":
                    return self._json({"models": [{"name": n, "size": 6_400_000_000,
                                                   "size_vram": 6_400_000_000, "context_length": 32768}
                                                  for n in outer.installed if "-bede-ctx" in n]})
                self._json({})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                outer.requests.append(("POST", self.path, body))
                if self.path == "/api/pull":
                    outer.installed.add(body["model"])
                    return self._lines([{"status": "pulling", "total": 100, "completed": 50},
                                        {"status": "success", "total": 100, "completed": 100}])
                if self.path == "/api/create":
                    outer.installed.add(body["model"])
                    return self._json({"status": "success"})
                if self.path == "/api/generate":
                    return self._json({"done": True})
                if self.path == "/api/chat":
                    msg = {"role": "assistant", "content": "What do you notice about the groups?"}
                    if tool:
                        msg = {"role": "assistant", "content": "",
                               "tool_calls": [{"function": {"name": tool, "arguments": {}}}]}
                    return self._lines([
                        {"message": msg, "done": False},
                        {"message": {"role": "assistant", "content": ""}, "done": True,
                         "load_duration": 2_000_000_000, "prompt_eval_count": prompt_tokens,
                         "prompt_eval_duration": 20_000_000_000, "eval_count": 40,
                         "eval_duration": 2_000_000_000},
                    ])
                self._json({})

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"


@pytest.fixture
def stand_in():
    made = []

    def make(*a, **k):
        s = StandIn(*a, **k)
        made.append(s)
        return s

    yield make
    for s in made:
        s.httpd.shutdown()


def _run(url, out, *models):
    return subprocess.run([sys.executable, str(HERE / "check.py"), "--url", url, "--out", str(out),
                           "--models", *models], capture_output=True, text=True, timeout=120)


def _report(out):
    (path,) = list(out.glob("check-*.json"))
    return json.loads(path.read_text())


def test_the_check_pulls_makes_the_copy_and_measures_each_case(stand_in, tmp_path):
    s = stand_in(installed=[])
    r = _run(s.url, tmp_path, "ministral-3:3b")
    assert r.returncode == 0, r.stderr
    report = _report(tmp_path)
    (m,) = report["models"]
    assert m["status"] == "RAN" and m["sent_as"] == "ministral-3:3b-bede-ctx32k"
    posts = [(p, b) for meth, p, b in s.requests if meth == "POST"]
    assert posts[0] == ("/api/pull", {"model": "ministral-3:3b", "stream": True})
    assert posts[1] == ("/api/create", {"model": "ministral-3:3b-bede-ctx32k", "from": "ministral-3:3b",
                                        "parameters": {"num_ctx": 32768}, "stream": False})
    chats = [b for p, b in posts if p == "/api/chat"]
    assert len(chats) == 2 * len(json.loads((HERE / "requests.json").read_text())["cases"])
    assert all(b["model"] == "ministral-3:3b-bede-ctx32k" and b["tools"] for b in chats)
    first = m["cases"][0]["first_turn"]
    assert first["prompt_tokens_read"] == 18200 and first["prompt_tokens_per_second"] == 910.0
    assert first["reply_tokens_per_second"] == 20.0 and first["ends_on_a_question"] is True
    assert m["cases"][0]["prompt_was_cut"] is False
    assert m["cases"][0]["where_it_runs"]["share_in_gpu"] == "100%"
    # The stand-in's reply asks a question but never names the learner.
    assert first["opener"] == {"passes": False, "missing": ["no greeting by name (Sam)"]}
    assert "| FAIL: no greeting by name (Sam) |" in next(tmp_path.glob("check-*.md")).read_text()
    assert list(tmp_path.glob("check-*.md"))


def test_the_saved_request_names_the_learner_the_prompt_uses():
    data = json.loads((HERE / "requests.json").read_text(encoding="utf-8"))
    assert data["learner"] == export_requests.LEARNER_NAME
    assert all(data["learner"] in case["messages"][0]["content"] for case in data["cases"])


@pytest.mark.parametrize("reply, ends, passes, missing", [
    ("Good morning, Sam. What do you notice?", True, True, []),
    ("Gloria al Padre... ¡Buenos días, Sam! ¿Qué ves?", True, True, []),
    ("Good morning. What do you notice?", True, False, ["no greeting by name (Sam)"]),
    ("Good morning, Samuel. What do you notice?", True, False, ["no greeting by name (Sam)"]),
    ("Good morning, Sam.", False, False, ["does not end on a question"]),
    ("", False, False, ["no text", "no greeting by name (Sam)", "does not end on a question"]),
])
def test_the_opener_is_the_first_turn_pass_line(reply, ends, passes, missing):
    # Tool calls play no part: a first turn passes or fails on its opener alone.
    for tools in ([], ["offer_socratic_hint"]):
        result = check.opener({"reply": reply, "ends_on_a_question": ends, "tool_calls": tools}, "Sam")
        assert result == {"passes": passes, "missing": missing}


def test_a_cut_prompt_is_called_out(stand_in, tmp_path):
    s = stand_in(installed=["ministral-3:3b"], prompt_tokens=4096)
    assert _run(s.url, tmp_path, "ministral-3:3b").returncode == 0
    assert _report(tmp_path)["models"][0]["cases"][0]["prompt_was_cut"] is True
    assert "| YES |" in next(tmp_path.glob("check-*.md")).read_text()
    assert not [1 for m, p, b in s.requests if p == "/api/pull"]          # already there: no download


def test_a_made_up_tool_is_flagged(stand_in, tmp_path):
    s = stand_in(installed=["m:1"], tool="not_a_bede_tool")
    _run(s.url, tmp_path, "m:1")
    assert _report(tmp_path)["models"][0]["cases"][0]["first_turn"]["tool_calls_all_real"] is False


def test_only_an_ollama_on_this_computer_is_accepted(tmp_path):
    r = _run("http://192.168.1.20:11434", tmp_path, "m:1")
    assert r.returncode != 0 and "only an Ollama on this computer" in (r.stderr + r.stdout)


def test_the_check_asks_gpt_oss_to_think_as_bede_does(stand_in, tmp_path):
    from services.adapters import openai_compatible_adapter as adapter

    assert check.THINKING_MAX_TOKENS == adapter._THINKING_MAX_TOKENS
    s = stand_in(installed=["gpt-oss:20b"])
    assert _run(s.url, tmp_path, "gpt-oss:20b").returncode == 0
    chats = [b for m, p, b in s.requests if p == "/api/chat"]
    first, follow_up = chats[0], chats[1]
    assert (first["think"], first["options"]["num_predict"]) == ("low", 500)
    assert (follow_up["think"], follow_up["options"]["num_predict"]) == ("medium", 2000)


def test_another_model_is_sent_no_reasoning_level():
    assert check.as_bede_sends("gemma4:12b", 500, opening=False) == {"options": {"num_predict": 500}}


# ── run_on_mac.sh with stand-in macOS commands ───────────────────────────────

def _mac(tmp_path, *, ram_gib, arm64, args=()):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stubs = {
        "uname": "#!/bin/sh\necho Darwin\n",
        "sysctl": ("#!/bin/sh\ncase \"$2\" in hw.memsize) echo %d ;; hw.optional.arm64) echo %s ;; *) exit 1 ;; esac\n"
                   % (ram_gib * 1073741824, "1" if arm64 else "0")),
        "curl": "#!/bin/sh\nexit 0\n",                       # Ollama is already up
        "python3": "#!/bin/sh\nfor a in \"$@\"; do echo \"$a\"; done > \"$ARGS_OUT\"\n",
    }
    for name, text in stubs.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    args_out = tmp_path / "args"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "ARGS_OUT": str(args_out)}
    r = subprocess.run(["bash", str(HERE / "run_on_mac.sh"), *args], capture_output=True, text=True,
                       timeout=60, env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr + r.stdout
    passed = args_out.read_text().split("\n")
    return passed[passed.index("--models") + 1:passed.index("--out")]


@pytest.mark.parametrize("ram,arm64,model", [
    (16, True, "ministral-3:3b"), (32, True, "gpt-oss:20b"), (64, True, "gpt-oss:20b"),
    (8, True, "granite3.3:2b"), (64, False, "ministral-3:3b"),
])
def test_the_mac_script_picks_what_the_installer_would(tmp_path, ram, arm64, model):
    assert _mac(tmp_path, ram_gib=ram, arm64=arm64) == [model]


def test_the_mac_script_checks_the_models_it_is_given(tmp_path):
    assert _mac(tmp_path, ram_gib=16, arm64=True,
                args=("--models", "gemma4:12b", "granite4.2:8b")) == ["gemma4:12b", "granite4.2:8b"]


# ── what counts as the first word ────────────────────────────────────────────

def _check_module():
    spec = importlib.util.spec_from_file_location("local_model_check", HERE / "check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rounds:
    """Ollama.lines() replaying one list of message dicts per request."""
    def __init__(self, *rounds):
        self.rounds, self.sent = list(rounds), []

    def lines(self, path, body, timeout=1800):
        self.sent.append(body)
        for message in self.rounds.pop(0):
            yield {"message": message, "done": False}
        yield {"message": {"content": ""}, "done": True}


def _call(name, **arguments):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def _turn(*rounds):
    ol = Rounds(*rounds)
    return _check_module().turn(ol, "m", [{"role": "user", "content": "hi"}], [], 100), ol


def test_thinking_and_a_silent_tool_are_not_the_first_word():
    result, ol = _turn([{"content": "", "thinking": "let me see"}, _call("record_skill_evidence", skill="x")])
    assert result["seconds_to_first_word"] is None and result["seconds_to_first_output"] is not None
    assert len(ol.sent) == 1                      # nothing reactable: the app ends the turn too


def test_text_after_a_reactable_tool_is_the_first_word():
    result, ol = _turn([_call("assess_narration")], [{"content": "What happened next?"}])
    assert result["rounds"] == 2 and result["seconds_to_first_word"] is not None
    assert ol.sent[1]["messages"][-1]["role"] == "tool"
    assert result["tool_calls"] == ["assess_narration"] and result["reply"] == "What happened next?"


def test_a_card_counts_only_when_it_has_something_to_show():
    shown, _ = _turn([_call("offer_socratic_hint", hint_question="How many groups?")])
    empty, _ = _turn([_call("offer_socratic_hint", hint_question="  ")])
    assert shown["seconds_to_first_word"] is not None
    assert empty["seconds_to_first_word"] is None


def test_the_cards_and_follow_on_tools_are_the_apps_own():
    from services import ai_service, tool_registry
    check = _check_module()
    names = [t["name"] for t in ai_service.TUTOR_TOOLS]
    full = {"prompt": "p", "area": "math", "_language": "latin", "hint_question": "h",
            "encouragement": "e", "connection": "c"}
    assert set(check.CARD_TOOLS) == {n for n in names if ai_service._process_tool_use(n, full, "en")}
    assert check.REACTABLE_TOOLS == {n for n in names if tool_registry.is_reactable(n)}
    assert check.TERMINAL_TOOLS == {n for n in names if tool_registry.is_terminal(n)}
    assert check.MAX_ROUNDS == ai_service._MAX_TOOL_LOOP_ROUNDS
