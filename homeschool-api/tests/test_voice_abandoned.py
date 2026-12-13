"""
The voice does not finish a line whose caller has hung up (owner report
2026-12-11: slow, then silent, voice on the demo).

The voice speaks one line at a time. When a browser gave up on a piece, the
API's call to the voice carried on, the voice carried on, and every later line
waited behind work nobody wanted until the API's own 30-second limit ended it
in silence. Now a request whose caller is gone is never begun, and a long line
stops between its pieces. Driven over real sockets against the real handler
and the real `speak_line`, with a slow stand-in for Kokoro; the thread timing
of the real model is measured by hand (scripts/voice/bench_voice_load.py).
"""
import importlib.util
import json
import logging
import socket
import threading
import time
from pathlib import Path

import pytest

SERVER_PY = Path(__file__).resolve().parents[2] / "voice-service" / "server.py"


def _load():
    spec = importlib.util.spec_from_file_location("bede_voice_server_abandon", SERVER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LONG = " ".join(f"This is sentence number {i} of a long line and it is quite long indeed." for i in range(6))


@pytest.fixture
def voice():
    mod = _load()
    lock = threading.Lock()
    started = []  # the pieces the "model" actually worked on

    def make(piece_seconds):
        def synth(piece):
            started.append(piece)
            time.sleep(piece_seconds)
            return [0.0, 0.1]

        def speak(text, names=()):
            return mod.speak_line(text, lock, synth, lambda: [0.0], lambda parts: b"RIFF" + str(len(parts)).encode())
        return speak

    boxes = []

    def start(piece_seconds=0.3):
        httpd = mod.serve("127.0.0.1", 0, {"en": make(piece_seconds)})
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        boxes.append(httpd)
        return httpd.server_address[1]

    yield mod, start, started
    for h in boxes:
        h.shutdown(); h.server_close()


def _open(port, text):
    s = socket.create_connection(("127.0.0.1", port))
    body = json.dumps({"text": text, "locale": "en"}).encode()
    s.sendall(b"POST /synthesize HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
              b"Content-Length: %d\r\n\r\n" % len(body) + body)
    return s


def _read(s):
    s.settimeout(15)
    data = b""
    while True:
        chunk = s.recv(4096)
        if not chunk:
            return data
        data += chunk


def test_a_request_whose_caller_left_while_waiting_is_never_begun(voice):
    mod, start, started = voice
    port = start(0.4)
    first = _open(port, "First sentence here.")   # takes the lock
    time.sleep(0.15)
    gone = [_open(port, f"Abandoned line number {i}.") for i in range(3)]
    time.sleep(0.15)
    for s in gone:
        s.close()                                 # the browsers give up
    last = _open(port, "A line somebody still wants.")
    assert b"200 OK" in _read(first)
    assert b"200 OK" in _read(last)
    assert started == ["First sentence here.", "A line somebody still wants."]


def test_a_long_line_stops_between_its_pieces_when_the_caller_leaves(voice):
    mod, start, started = voice
    port = start(0.3)
    s = _open(port, LONG)
    time.sleep(0.45)          # one piece done, a second under way
    s.close()
    time.sleep(1.2)
    assert 1 <= len(started) <= 3 and len(started) < len(mod.pieces(LONG))
    # the voice is free again at once
    t = time.time()
    done = _read(_open(port, "Next."))
    assert b"200 OK" in done and time.time() - t < 1.5


def test_a_gone_caller_causes_no_traceback_and_no_text_in_the_log(voice, caplog, capfd):
    mod, start, started = voice
    caplog.set_level(logging.DEBUG)
    port = start(0.3)
    holder = _open(port, "Holder line.")
    time.sleep(0.1)
    secret = _open(port, "Zanzibar marmalade is the password.")
    time.sleep(0.1)
    secret.close()
    _read(holder)
    time.sleep(0.8)
    assert "Traceback" not in capfd.readouterr().err
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert "Zanzibar" not in caplog.text


def test_a_normal_request_is_byte_identical(voice):
    mod, start, started = voice
    lock = threading.Lock()
    pieces_made = []

    def synth(piece):
        pieces_made.append(piece)
        return [float(len(piece))]

    def wrap(parts):
        return json.dumps(parts).encode()

    direct = mod.speak_line(LONG, lock, synth, lambda: [0.0], wrap)
    expected = []
    for i, piece in enumerate(mod.pieces(LONG)):
        if i:
            expected.append([0.0])
        expected.append([float(len(piece))])
    assert direct == json.dumps(expected).encode()
    # and through the handler with polling on, nothing changes
    port = start(0.0)
    body = _read(_open(port, "Hello there."))
    assert b"200 OK" in body and body.endswith(b"RIFF3") is False  # a short line: one piece, no joins
    assert body.endswith(b"RIFF1")


def test_caller_gone_is_false_with_no_request():
    mod = _load()
    assert mod.caller_gone() is False


def test_a_caller_who_leaves_during_the_last_piece_gets_nothing_sent_and_no_traceback(voice, capfd, caplog):
    mod, start, started = voice
    caplog.set_level(logging.INFO)
    port = start(0.6)
    s = _open(port, "One short piece only.")
    time.sleep(0.2)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")  # hang up hard (RST)
    s.close()
    time.sleep(1.0)
    assert started == ["One short piece only."]  # it was begun while the caller was there
    assert "Traceback" not in capfd.readouterr().err
    assert "the line was not sent" in caplog.text
