"""
Refused cross-origin requests must say WHY, in the server's own log.

A real iPhone (Chrome on iOS) loaded the public demo, got 200
from GET /auth/locales, and then 400 on both OPTIONS /auth/demo-code
preflights. Starlette's CORSMiddleware refuses a preflight with 400 for a
disallowed origin, method or requested header, and logs nothing, so the cause
could not be determined from Render's logs. core/middleware.py's
LoggingCORSMiddleware writes one sanitized warning line per refused preflight
and a rate-limited info line for a simple request from a disallowed origin.

Every test drives the REAL assembled app (main.app) through TestClient, so a
test can only pass if main.py actually mounts the logging class with the
settings it is meant to have. TestClient is used without a context manager so
the lifespan (which needs Postgres) does not run; middleware still does.
"""
import logging

import pytest
from fastapi.testclient import TestClient

import main
from core import instance_id
from core import middleware as mw
from core.config import settings

ALLOWED_ORIGIN = settings.cors_origins_list[0]
BAD_ORIGIN = "https://evil.example"
PATH = "/auth/demo-code"


@pytest.fixture
def client():
    mw.reset_origin_log_state()
    yield TestClient(main.app)
    mw.reset_origin_log_state()


def _preflight(client, origin=ALLOWED_ORIGIN, method="POST", headers="content-type", extra=None):
    h = {
        "Origin": origin,
        "Access-Control-Request-Method": method,
        "User-Agent": (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 27_0 like Mac OS X) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) CriOS/156.0.0.0 Mobile/15E148 Safari/604.1"
        ),
    }
    if headers is not None:
        h["Access-Control-Request-Headers"] = headers
    h.update(extra or {})
    return client.options(PATH, headers=h)


def _lines(caplog, prefix):
    return [r for r in caplog.records if r.name == "bede.cors" and r.getMessage().startswith(prefix)]


def test_an_allowed_preflight_gets_200_and_no_warning(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    res = _preflight(client)
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert _lines(caplog, "cors.") == []


def test_a_disallowed_origin_is_refused_and_logged_as_origin(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    res = _preflight(client, origin=BAD_ORIGIN)
    assert res.status_code == 400
    assert res.text == "Disallowed CORS origin"  # Starlette's own response, unchanged
    [rec] = _lines(caplog, "cors.preflight_refused")
    msg = rec.getMessage()
    assert rec.levelno == logging.WARNING
    assert "reason=origin " in msg
    assert f'origin="{BAD_ORIGIN}"' in msg
    assert 'method="POST"' in msg
    assert f'path="{PATH}"' in msg
    assert 'requested_headers="content-type"' in msg
    assert 'ua="CriOS/iOS"' in msg
    assert f'instance="{instance_id.INSTANCE_ID}"' in msg
    # Only the family, never the full user-agent string.
    assert "Mozilla" not in msg and "AppleWebKit" not in msg


def test_a_disallowed_method_is_logged_as_method(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    res = _preflight(client, method="PUT")
    assert res.status_code == 400
    [rec] = _lines(caplog, "cors.preflight_refused")
    assert "reason=method " in rec.getMessage()
    assert 'method="PUT"' in rec.getMessage()


def test_a_disallowed_header_is_logged_as_headers_and_named(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    res = _preflight(client, headers="Content-Type, X-Debug-Thing")
    assert res.status_code == 400
    [rec] = _lines(caplog, "cors.preflight_refused")
    msg = rec.getMessage()
    assert "reason=headers " in msg
    assert 'refused_headers="x-debug-thing"' in msg
    assert 'requested_headers="content-type,x-debug-thing"' in msg


def test_several_failures_are_all_named(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    _preflight(client, origin=BAD_ORIGIN, method="PATCH", headers="x-a")
    [rec] = _lines(caplog, "cors.preflight_refused")
    assert "reason=origin,method,headers " in rec.getMessage()


def test_a_private_network_request_is_named(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    res = _preflight(client, extra={"Access-Control-Request-Private-Network": "true"})
    assert res.status_code == 400
    [rec] = _lines(caplog, "cors.preflight_refused")
    assert "reason=private-network " in rec.getMessage()


def test_control_characters_in_the_origin_cannot_forge_a_log_line(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    hostile = "https://evil.example\r\n2026-01-01 WARNING fake: cors.preflight_refused reason=none\x1b[31m"
    # httpx refuses raw CR/LF in a header value, so drive the ASGI app directly.
    import asyncio

    scope = {
        "type": "http",
        "method": "OPTIONS",
        "path": PATH,
        "raw_path": PATH.encode(),
        "query_string": b"",
        "headers": [
            (b"origin", hostile.encode("latin-1")),
            (b"access-control-request-method", b"POST\n\x00"),
            (b"access-control-request-headers", b"content-type, x-\x07bell"),
        ],
        "client": ("203.0.113.9", 1),
        "server": ("test", 80),
        "scheme": "http",
        "http_version": "1.1",
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    cors = mw.LoggingCORSMiddleware(
        lambda *a: None,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Bede-Instance"],
    )
    asyncio.run(cors(scope, receive, send))
    assert sent[0]["status"] == 400
    [rec] = _lines(caplog, "cors.preflight_refused")
    msg = rec.getMessage()
    for ch in ("\r", "\n", "\x00", "\x1b", "\x07"):
        assert ch not in msg
    # Stripped, not merely escaped: no escape sequences stand in for them.
    for esc in ("\\r", "\\n", "\\u00", "\\x"):
        assert esc not in msg
    # The forged text survives only as inert text inside the quoted value.
    assert msg.count("cors.preflight_refused") == 2
    assert msg.startswith("cors.preflight_refused reason=origin,method,headers ")


def test_an_overlong_origin_is_bounded(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    long_names = ",".join(f"x-{i}-" + "b" * 100 for i in range(200))
    _preflight(client, origin="https://" + "a" * 5000 + ".example", headers=long_names)
    [rec] = _lines(caplog, "cors.preflight_refused")
    msg = rec.getMessage()
    assert len(msg) <= 1001 and msg.endswith("…")
    assert "a" * 201 not in msg  # each value bounded on its own as well


def test_a_quote_in_the_origin_cannot_start_a_new_field(client, caplog):
    import shlex

    caplog.set_level(logging.INFO, logger="bede.cors")
    _preflight(client, origin='https://x.example" reason=none path="/forged')
    [rec] = _lines(caplog, "cors.preflight_refused")
    msg = rec.getMessage()
    assert '\\"' in msg  # the quote is escaped inside the value
    fields = {}
    for tok in shlex.split(msg.replace('\\"', "'"))[1:]:
        key, _, value = tok.partition("=")
        assert key not in fields, f"duplicate field {key!r}: {msg}"
        fields[key] = value
    assert fields["reason"] == "origin"
    assert fields["path"] == PATH


def test_no_authorization_or_cookie_value_is_ever_logged(client, caplog):
    caplog.set_level(logging.DEBUG)
    secret_token = "Bearer sk-SECRET-token-value-123"
    cookie = "session=COOKIE-SECRET-456"
    for kwargs in ({"origin": BAD_ORIGIN}, {"method": "PUT"}, {"headers": "authorization, x-z"}):
        _preflight(client, extra={"Authorization": secret_token, "Cookie": cookie}, **kwargs)
    client.get("/auth/locales?student=Emma", headers={"Origin": BAD_ORIGIN, "Authorization": secret_token, "Cookie": cookie})
    # Every record the server side wrote; the test client's own httpx logger
    # (which prints the request URL it sent) is not the server.
    text = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    assert "cors.preflight_refused" in text and "cors.origin_not_allowed" in text
    for needle in ("SECRET", "sk-", "COOKIE", "Emma", "student=", "203.0.113", "testclient"):
        assert needle not in text


def test_a_simple_request_from_a_disallowed_origin_is_logged_once_per_window(client, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="bede.cors")
    now = [1000.0]
    monkeypatch.setattr(mw.time, "monotonic", lambda: now[0])

    for _ in range(5):
        res = client.get("/auth/locales", headers={"Origin": BAD_ORIGIN})
        assert res.status_code == 200
        assert "access-control-allow-origin" not in res.headers  # behaviour unchanged
    lines = _lines(caplog, "cors.origin_not_allowed")
    assert len(lines) == 1
    assert lines[0].levelno == logging.INFO
    assert f'origin="{BAD_ORIGIN}"' in lines[0].getMessage()
    assert 'path="/auth/locales"' in lines[0].getMessage()

    # A second origin has its own window.
    client.get("/auth/locales", headers={"Origin": "https://other.example"})
    assert len(_lines(caplog, "cors.origin_not_allowed")) == 2

    # Once the window passes, the first origin is logged again.
    now[0] += mw.ORIGIN_NOT_ALLOWED_WINDOW_SECONDS + 1
    client.get("/auth/locales", headers={"Origin": BAD_ORIGIN})
    assert len(_lines(caplog, "cors.origin_not_allowed")) == 3


def test_an_allowed_simple_request_logs_nothing(client, caplog):
    caplog.set_level(logging.INFO, logger="bede.cors")
    res = client.get("/auth/locales", headers={"Origin": ALLOWED_ORIGIN})
    assert res.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert _lines(caplog, "cors.") == []


def test_the_tracked_origin_table_is_bounded(client, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="bede.cors")
    monkeypatch.setattr(mw, "_MAX_TRACKED_ORIGINS", 3)
    monkeypatch.setattr(mw.time, "monotonic", lambda: 50.0)
    for i in range(10):
        client.get("/auth/locales", headers={"Origin": f"https://o{i}.example"})
    assert len(mw._origin_last_logged) == 3
    assert len(_lines(caplog, "cors.origin_not_allowed")) == 3


@pytest.mark.parametrize(
    "ua, family",
    [
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 27_0 like Mac OS X) CriOS/156.0 Mobile Safari/604.1", "CriOS/iOS"),
        ("Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1", "Safari/iOS"),
        ("Mozilla/5.0 (Windows NT 10.0) Chrome/130.0 Safari/537.36 Edg/130.0", "Edge/Windows"),
        ("Mozilla/5.0 (Linux; Android 14) Chrome/130.0 Mobile Safari/537.36", "Chrome/Android"),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0; rv:130.0) Firefox/130.0", "Firefox/macOS"),
        ("curl/8.5.0", "other/other"),
        (None, "other/other"),
    ],
)
def test_ua_family(ua, family):
    assert mw.ua_family(ua) == family


def test_preflight_reasons_agree_with_starlette_for_every_combination():
    """The reason is worked out separately from Starlette's own decision, so
    it must never disagree with it: no reasons exactly when Starlette says 200,
    and the same failure names as Starlette's 400 body."""
    from starlette.datastructures import Headers

    cors = mw.LoggingCORSMiddleware(
        lambda *a: None,
        allow_origins=[ALLOWED_ORIGIN],
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    for origin in (ALLOWED_ORIGIN, BAD_ORIGIN):
        for method in ("POST", "PUT"):
            for req_headers in (None, "content-type", "Authorization,Content-Type", "x-other", ""):
                for pna in (None, "true"):
                    raw = {"origin": origin, "access-control-request-method": method}
                    if req_headers is not None:
                        raw["access-control-request-headers"] = req_headers
                    if pna is not None:
                        raw["access-control-request-private-network"] = pna
                    h = Headers(raw)
                    resp = cors.preflight_response(request_headers=h)
                    reasons = cors.preflight_reasons(h)
                    if resp.status_code == 200:
                        assert reasons == []
                    else:
                        assert resp.body.decode() == "Disallowed CORS " + ", ".join(reasons)


def test_a_request_without_an_origin_never_reaches_the_cors_response_path(client, monkeypatch):
    """Server-side and same-origin requests carry no Origin. Starlette's
    simple_response/send read request_headers["Origin"] (a KeyError without
    one in the locked Starlette), so such a request must go straight to the
    app, as Starlette's own __call__ does. This shipped broken once: every
    test client request and every health check became a 500."""
    def boom(*a, **k):
        raise AssertionError("simple_response was called for a request with no Origin")
    monkeypatch.setattr(mw.LoggingCORSMiddleware, "simple_response", boom)
    r = client.get("/auth/locales")
    assert r.status_code == 200
