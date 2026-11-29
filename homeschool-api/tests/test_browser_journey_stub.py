"""The browser journeys' model stub must answer the real picture check
(scripts/qualification/browser_journeys/model_stub.py).

The check (services/content_screen.py) sends images, as a worksheet reading
does. The stub once answered it with the reading, which the real parser
correctly refuses as unclear, so every journey's upload failed closed and the
run timed out. This runs the stub as a real server and parses its reply with
the real parser.
"""
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from services import content_screen

STUB = Path(__file__).resolve().parents[2] / "scripts" / "qualification" / "browser_journeys" / "model_stub.py"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ask(port, system):
    body = {"model": "sample-stub", "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}},
                                      {"type": "text", "text": "Check these pictures."}]}]}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.loads(res.read())["choices"][0]["message"]["content"]


def test_the_stub_answers_the_real_picture_check_with_a_parseable_verdict(tmp_path):
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(STUB), str(port), str(tmp_path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        for context in ("worksheet", "lesson"):
            reply = _ask(port, content_screen._rules(context))
            assert content_screen.parse_verdict(reply, context, 1) is None, reply
        # A reading prompt with images still gets the worksheet reading.
        assert "sections" in json.loads(_ask(port, "Subject: history. Read the pages."))
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def _stub(tmp_path):
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(STUB), str(port), str(tmp_path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    return port, proc


def _post(port, body):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as res:
        return res.read().decode()


def test_the_stub_answers_essay_studio_readings_and_coaching_that_the_real_checks_accept(tmp_path):
    """The essay journeys need replies services/essay_studio.py accepts: a
    reading clean_proposal keeps, and coaching clean_coaching keeps, for each
    band and exercise the journeys write."""
    from services import essay_studio as es

    port, proc = _stub(tmp_path)
    try:
        for exercise, band, stage in (("narrative", "logic", "draft"), ("fable", "grammar", "draft"),
                                      ("refutation", "logic", "draft")):
            draft = {"exercise": exercise, "band": band, "prompt": "Write about a choice.",
                     "text": "We missed the bus that morning and walked the long way to school."}
            reply = json.loads(_post(port, {"model": "sample-stub", "messages": [
                {"role": "system", "content": es.proposal_system_prompt(exercise, band)},
                {"role": "user", "content": es.proposal_user_message(draft)}]}))["choices"][0]["message"]["content"]
            reading = es.clean_proposal(json.loads(reply), draft=draft, band=band)
            assert set(reading["ratings"]) == set(es.proposal_domains(exercise, band))
            coach = json.loads(_post(port, {"model": "sample-stub", "messages": [
                {"role": "system", "content": es.coaching_system_prompt(exercise, stage, band)},
                {"role": "user", "content": es.coaching_user_message(draft)}]}))["choices"][0]["message"]["content"]
            es.clean_coaching(json.loads(coach), draft=draft, stage=stage, draft_version=1)
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_the_stub_offers_essay_studio_only_on_the_opening_turn_of_a_lesson_whose_prompt_offers_it(tmp_path):
    from services.ai_service import TUTOR_TOOLS

    tools = [{"type": "function", "function": {"name": t["name"]}} for t in TUTOR_TOOLS]
    note = "\n<essay_studio>\nThis student may write in Essay Studio today. Exercises they may start: narrative, refutation\n"
    port, proc = _stub(tmp_path)
    try:
        def stream(system, text):
            return _post(port, {"model": "sample-stub", "stream": True, "tools": tools, "messages": [
                {"role": "system", "content": system}, {"role": "user", "content": text}]})
        offered = stream("Tutor." + note, "[START]")
        assert '"invite_essay_studio"' in offered and '\\"exercise\\": \\"narrative\\"' in offered
        assert "STUB-TUTOR" in offered and '"finish_reason": "tool_calls"' in offered
        assert "invite_essay_studio" not in stream("Tutor." + note, "I think so")       # not a later turn
        assert "invite_essay_studio" not in stream("Tutor.", "[START]")                 # not without the note
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_the_stubs_essay_marks_match_the_real_prompts():
    from services import essay_studio as es
    from services.ai_service import _essay_studio_note  # noqa: F401  (the note's own source carries the mark)
    import inspect
    from services import ai_service

    stub = STUB.read_text()
    assert 'ESSAY_READING_MARK = "You read a student\'s finished piece of writing for their parent."' in stub
    # The constitution now opens this prompt (test_constitution_on_every_prompt.py);
    # the stub looks for its mark anywhere in the system message, as checked here.
    assert "You read a student's finished piece of writing for their parent." in es.proposal_system_prompt(
        "narrative", "logic")
    assert "<essay_studio_coaching>" in es.coaching_system_prompt("narrative", "draft", "logic")
    assert "Exercises they may start:" in inspect.getsource(ai_service._essay_studio_note)
    assert inspect.getsource(ai_service._essay_studio_note).count("Exercises they may start:") >= 2
