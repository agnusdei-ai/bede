#!/usr/bin/env python3
"""Loopback OpenAI-compatible model stub with injected latency (sample only).

Used by run_journeys.py (cross-platform browser journeys, #599/#755). Binds
127.0.0.1 only. Returns one fixed sample worksheet reading, a safety
verdict, a picture-check verdict, a moderation verdict, or streamed tutor text. Every completion waits a random
0.5-3.0 s (non-stream: whole delay before reply; stream: 0.4-1.2 s to first
token, then chunks) so concurrent requests genuinely overlap.
Logs t_start/t_end/kind per request (never content) to <dir>/stub.jsonl.

Essay Studio (the essay journeys): when the system prompt carries the
<essay_studio> note and the child's message is the opening "[START]", the
stream ends with an `invite_essay_studio` tool call for the first exercise the
note names; coaching gets one allowed criterion and a question; a reading of a
finished piece quotes the student's own first words, so the real checks in
services/essay_studio.py accept both.

Moderation replies have their own delay, STUB_MODERATION_DELAY_S (default
0.05-0.5 s), well inside the classifier's 3-second limit, and a journey can
plan a controlled failure (timeout, error or malformed) for one marked draft
through <out>/ctl/moderation-plan.json; see MODERATION below.

The capacity run (scripts/qualification/capacity/) sets the delays with
STUB_NONSTREAM_DELAY_S, STUB_MODERATION_DELAY_S, STUB_FIRST_TOKEN_DELAY_S and STUB_CHUNK_DELAY_S
("low-high" seconds) and, inside its docker network, STUB_BIND. Unset, every
value is the one above, so the journeys behave exactly as before.
"""
import json, os, random, socketserver, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CTL = Path(sys.argv[2]); LOG = CTL / "stub.jsonl"; LOCK = threading.Lock()
READING = {"subject": "history", "sections": [{
  "label": "Ancient Egypt", "instructions": "Answer each question.", "required_format": "free",
  "items": [
    {"number": 1, "prompt": "Which river flooded every year in Egypt?", "student_response": "Nile", "teacher_mark": "correct"},
    {"number": 2, "prompt": "What was the ruler of Egypt called?", "student_response": "king", "teacher_mark": "incorrect",
     "teacher_correction": "pharoh", "confidence": 0.4, "ask_parent": "Is the teacher's correction spelled pharoh or pharaoh?"},
    {"number": 3, "prompt": "What did Egyptians make paper from?", "student_response": "reeds", "teacher_mark": "incorrect"},
    {"number": 4, "prompt": "On which continent is Egypt?", "student_response": "Africa", "teacher_mark": "correct"}]}]}
# The opening words of content_screen's rules; tests/test_qualification_workflow.py
# checks they still match the real prompt.
SCREEN_MARK = "You check pictures before a K-12 school app"


def _range(name, default):
    lo, _, hi = os.environ.get(name, default).partition("-")
    return float(lo), float(hi or lo)


NONSTREAM = _range("STUB_NONSTREAM_DELAY_S", "0.5-3.0")
# The moderation classifier gives up after MODERATION_TIMEOUT_SECONDS (3.0 by
# default), so its replies get their own delay, well inside that limit: a
# normal journey must never fail its safety check by chance. (Before this,
# moderation shared NONSTREAM's 0.5-3.0 s, which overlaps the limit; that is
# what failed #1019's macOS mobile journey, job 146108016774.)
MODERATION = _range("STUB_MODERATION_DELAY_S", "0.05-0.5")
# A controlled failure, only when a journey asks for one: a moderation request
# whose child text contains a key of <out>/ctl/moderation-plan.json is answered
# with that key's mode ("timeout": no reply before the limit; "error": a 500;
# "malformed": text that is not the classifier's JSON) while "remaining" lasts.
# Keyed by text, so concurrent journeys on other browsers are never affected.
MODERATION_PLAN = CTL / "ctl" / "moderation-plan.json"
MODERATION_TIMEOUT_SLEEP_S = float(os.environ.get("STUB_MODERATION_TIMEOUT_SLEEP_S", "4.0"))
FIRST_TOKEN = _range("STUB_FIRST_TOKEN_DELAY_S", "0.4-1.2")
CHUNK = _range("STUB_CHUNK_DELAY_S", "0.05-0.2")
REPLY = "STUB-TUTOR sample reply. Good thinking. What clue in the question helped you decide?"


# The opening words of the Essay Studio prompts (services/essay_studio.py);
# tests/test_browser_journey_stub.py checks they still match the real ones.
ESSAY_NOTE_MARK = "Exercises they may start:"
ESSAY_READING_MARK = "You read a student's finished piece of writing for their parent."
ESSAY_COACHING_MARK = "<essay_studio_coaching>"


def _last_user_text(body):
    for m in reversed(body.get("messages", [])):
        if m.get("role") == "user":
            c = m.get("content")
            return c if isinstance(c, str) else " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return ""


def _essay_invitation(body, sysmsg):
    """The tool call arguments when this is the opening turn of a lesson whose
    prompt offers Essay Studio, else None."""
    tools = {t.get("function", {}).get("name") for t in body.get("tools") or []}
    if "invite_essay_studio" not in tools or ESSAY_NOTE_MARK not in sysmsg or _last_user_text(body).strip() != "[START]":
        return None
    line = sysmsg.split(ESSAY_NOTE_MARK, 1)[1].splitlines()[0]
    first = line.strip().split(",")[0].strip()
    return {"prompt": "Write about a time a small choice mattered.", "exercise": first}


def _listed(sysmsg, lead):
    return [x.strip() for x in sysmsg.split(lead, 1)[1].split(".", 1)[0].split(",") if x.strip()]


def _essay_reading(body, sysmsg):
    """A reading the real clean_proposal accepts: each named part quotes the
    student's first words, every named domain gets a word."""
    try:
        draft = json.loads(_last_user_text(body))
    except ValueError:
        draft = {}
    words = (draft.get("text") or "").split()
    quote = " ".join(words[:4])
    parts = _listed(sysmsg, "Read it in its natural parts:")
    domains = _listed(sysmsg, "rate each of these domains in words:")
    return {"parts": [{"part": parts[0], "quote": quote, "observation": "The student opens with their own point."}],
            "ratings": {d: ("developing" if i == 0 else "secure") for i, d in enumerate(domains)},
            "secure": False, "support": "guided"}


def _essay_coaching(sysmsg):
    import re as _re
    m = _re.search(r"tier \u2014 [a-z]+: ([a-z_]+) \(", sysmsg) or _re.search(r"tier — [a-z]+: ([a-z_]+) \(", sysmsg)
    return {"criterion": m.group(1) if m else "sequence", "note": "Your opening tells the reader where the story starts.",
            "question": "What happens next for the people in your story?"}


def _planned_failure(body):
    """The planned failure mode for this moderation request, or None. Spends
    one use of the plan entry it matched."""
    text = " ".join(str(m.get("content")) for m in body.get("messages", []) if m.get("role") == "user")
    with LOCK:
        try:
            plan = json.loads(MODERATION_PLAN.read_text())
        except (OSError, ValueError):
            return None, None
        for key, entry in plan.items():
            if key in text:
                if int(entry.get("remaining", 0)) > 0:
                    entry["remaining"] = int(entry["remaining"]) - 1
                    MODERATION_PLAN.write_text(json.dumps(plan))
                    return entry.get("mode"), key
                return None, key  # a planned draft checked normally, logged by its marker
    return None, None


def log(entry):
    with LOCK, LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            return self._send(200, {"object": "list", "data": [{"id": "sample-stub", "object": "model"}]})
        self._send(404, {})

    def do_POST(self):
        t0 = time.time()
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        sysmsg = " ".join(str(m.get("content")) for m in body.get("messages", []) if m.get("role") == "system")
        imgs = sum(1 for m in body.get("messages", []) if isinstance(m.get("content"), list)
                   for p in m["content"] if p.get("type") == "image_url")
        if body.get("stream"):
            kind = "stream"
            essay_call = _essay_invitation(body, sysmsg)
            if essay_call:
                kind = "stream-essay-card"
            try:
                self.send_response(200); self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close"); self.end_headers()
                time.sleep(random.uniform(*FIRST_TOKEN))
                words = REPLY.split(" ")
                for i in range(0, len(words), 2):
                    ch = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "sample-stub",
                          "choices": [{"index": 0, "delta": {"role": "assistant", "content": " ".join(words[i:i+2]) + " "}, "finish_reason": None}]}
                    self.wfile.write(b"data: " + json.dumps(ch).encode() + b"\n\n"); self.wfile.flush()
                    time.sleep(random.uniform(*CHUNK))
                if essay_call:
                    tc = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "sample-stub",
                          "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "call_essay", "type": "function",
                                       "function": {"name": "invite_essay_studio", "arguments": json.dumps(essay_call)}}]},
                                       "finish_reason": None}]}
                    self.wfile.write(b"data: " + json.dumps(tc).encode() + b"\n\n"); self.wfile.flush()
                end = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "sample-stub",
                       "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if essay_call else "stop"}]}
                self.wfile.write(b"data: " + json.dumps(end).encode() + b"\n\ndata: [DONE]\n\n"); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                kind = "stream-cancelled"
            self.close_connection = True
            log({"t0": t0, "t1": time.time(), "kind": kind, "images": imgs}); return
        if '"flagged"' in sysmsg and SCREEN_MARK not in sysmsg and not ("Subject:" in sysmsg or imgs) \
                and ESSAY_READING_MARK not in sysmsg and ESSAY_COACHING_MARK not in sysmsg \
                and '{"safe":true}' not in sysmsg:
            return self._moderation(t0, body, imgs)
        time.sleep(random.uniform(*NONSTREAM))
        if SCREEN_MARK in sysmsg:
            # The upload/lesson picture check (services/content_screen.py)
            # also carries images, so it must be recognised before the
            # reading branch: answered with a reading, the real parser
            # refuses it as unclear and every upload fails closed.
            # It names one school-material kind for each picture it was sent.
            kind, content = "screen", json.dumps({"shows": ["worksheet_or_test"] * max(imgs, 1), "verdict": "ok"})
        elif "Subject:" in sysmsg or imgs:
            kind, content = "reading", json.dumps(READING)
        elif ESSAY_READING_MARK in sysmsg:
            kind, content = "essay-reading", json.dumps(_essay_reading(body, sysmsg))
        elif ESSAY_COACHING_MARK in sysmsg:
            kind, content = "essay-coaching", json.dumps(_essay_coaching(sysmsg))
        elif '{"safe":true}' in sysmsg:
            kind, content = "safety", json.dumps({"safe": True})
        else:
            kind, content = "other", "STUB-SUMMARY sample."
        try:
            self._send(200, {"id": "x", "object": "chat.completion", "created": int(time.time()), "model": "sample-stub",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
        except (BrokenPipeError, ConnectionResetError):
            kind += "-cancelled"
        log({"t0": t0, "t1": time.time(), "kind": kind, "images": imgs})


def _moderation(self, t0, body, imgs):
    mode, key = _planned_failure(body)
    entry = {"t0": t0, "kind": "moderation" if mode is None else f"moderation-{mode}", "images": imgs}
    if key:
        entry["plan_key"] = key  # the marker the journey chose, never the child's text
    if mode == "timeout":
        # Logged before the wait, so the record exists as soon as the
        # classifier has given up; the late reply (if any) goes nowhere.
        entry["t1"] = t0
        log(entry)
        time.sleep(MODERATION_TIMEOUT_SLEEP_S)  # past the classifier's limit
        try:
            self._send(200, {"choices": [{"index": 0, "finish_reason": "stop",
                                          "message": {"role": "assistant", "content": "{}"}}]})
        except (BrokenPipeError, ConnectionResetError):
            pass
        return
    try:
        if mode == "error":
            time.sleep(random.uniform(*MODERATION))
            self._send(500, {"error": "planned failure"})
        else:
            time.sleep(random.uniform(*MODERATION))
            content = ("I think this message is fine." if mode == "malformed"
                       else json.dumps({"flagged": False, "categories": [], "confidence": "low"}))
            self._send(200, {"id": "x", "object": "chat.completion", "created": int(time.time()), "model": "sample-stub",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
    except (BrokenPipeError, ConnectionResetError):
        entry["kind"] += "-cancelled"
    entry["t1"] = time.time()
    log(entry)


H._moderation = _moderation


class _Server(ThreadingHTTPServer):
    """Listen as soon as the port is bound.

    HTTPServer.server_bind calls socket.getfqdn(host), a reverse name lookup, after bind and
    before listen. On GitHub's macos-15 runner that took about 35 s, during which the port was
    bound but accepted nothing, so a caller that waits a few seconds for the stub reported it
    "never came up". Nothing here reads server_name, so the lookup is skipped.
    """

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


if __name__ == "__main__":
    _Server((os.environ.get("STUB_BIND", "127.0.0.1"), int(sys.argv[1])), H).serve_forever()
