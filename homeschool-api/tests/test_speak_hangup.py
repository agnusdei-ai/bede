"""
A browser that gives up on a piece of speech must not leave the voice still
speaking it (owner report 2026-12-11: slow, then silent, voice on the demo).

The voice speaks one line at a time, so a line nobody is waiting for makes
every later line wait. The route now watches for the browser hanging up and
cancels its call to the voice, which closes the connection the voice looks at
(voice-service/server.py's `caller_gone`). Both tests drive the real
`/tutor/speak` route function; the second also drives the real
`_synthesize_local` against a listening socket that records when it is hung up on.
"""
import asyncio

import services.voice_synthesis as vs
from core.config import settings
from models.schemas import SpeakRequest
from routers import tutor


class _Request:
    """A request whose client hangs up after `after` seconds (None: never)."""

    def __init__(self, after):
        self.after, self.t0 = after, None

    async def is_disconnected(self):
        loop = asyncio.get_running_loop()
        self.t0 = self.t0 or loop.time()
        return self.after is not None and loop.time() - self.t0 >= self.after


def test_a_browser_that_hangs_up_cancels_the_line_at_once(monkeypatch):
    state = {"cancelled": False}

    async def slow(text, **kw):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    monkeypatch.setattr(tutor, "synthesize_speech", slow)

    async def go():
        t = asyncio.get_running_loop().time()
        resp = await tutor.speak(SpeakRequest(text="Hello"), _Request(0.3), auth={"role": "child", "locale": "en"})
        return resp, asyncio.get_running_loop().time() - t

    resp, took = asyncio.run(go())
    assert state["cancelled"] and took < 2
    assert resp.status_code == 204  # nobody is listening; nothing was kept


def test_a_browser_that_stays_gets_its_audio(monkeypatch):
    async def quick(text, **kw):
        await asyncio.sleep(0.5)
        return vs.SpokenAudio(b"RIFFok", "audio/wav")

    monkeypatch.setattr(tutor, "synthesize_speech", quick)
    resp = asyncio.run(tutor.speak(SpeakRequest(text="Hello"), _Request(None), auth={"role": "child", "locale": "en"}))
    assert (resp.status_code, resp.body) == (200, b"RIFFok")


def test_the_hangup_reaches_the_voice_as_a_closed_connection(monkeypatch):
    async def go():
        seen = {"closed_after": None}
        got_request = asyncio.Event()

        async def voice(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            got_request.set()
            t = asyncio.get_running_loop().time()
            try:
                while not await reader.read(1024) == b"":  # drain the body, wait for the hangup
                    pass
            except ConnectionError:
                pass
            seen["closed_after"] = asyncio.get_running_loop().time() - t
            writer.close()

        server = await asyncio.start_server(voice, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(settings, "tts_provider", "local")
        monkeypatch.setattr(settings, "local_tts_url", f"http://127.0.0.1:{port}")
        vs._http_client = None
        try:
            req = _Request(None)
            req.after = None
            task = asyncio.ensure_future(
                tutor.speak(SpeakRequest(text="Hello"), req, auth={"role": "child", "locale": "en"}))
            await asyncio.wait_for(got_request.wait(), 5)
            req.after, req.t0 = 0.0, asyncio.get_running_loop().time()  # the browser hangs up now
            resp = await asyncio.wait_for(task, 5)
            await asyncio.sleep(0.3)
            return resp, seen["closed_after"]
        finally:
            server.close()
            await vs.aclose_http_client()

    resp, closed_after = asyncio.run(go())
    assert resp.status_code == 204
    assert closed_after is not None and closed_after < 2  # the voice saw the connection close


def test_a_timed_out_line_is_not_asked_for_again(monkeypatch):
    """Unchanged rule, pinned because the backlog made it matter: the voice is
    still speaking the line it timed out on, so a retry only queues behind it."""
    import httpx
    calls = []

    class _Client:
        async def post(self, *a, **k):
            calls.append(1)
            raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(settings, "local_tts_url", "http://127.0.0.1:5000")
    monkeypatch.setattr(vs, "_get_http_client", lambda: _Client())
    assert asyncio.run(vs._synthesize_local("Hello", "en")) is None
    assert len(calls) == 1
