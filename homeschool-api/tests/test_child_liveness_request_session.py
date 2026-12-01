"""
A child request's liveness checks (core/deps.py's require_live_child_pin and
require_live_hosted_child_pairing) read through the request's own session.

require_auth used to pass them no session, so each opened one of its own on
every request made with a child's own-PIN token. It now takes the same
get_db session the route gets and hands that connection back before the
route runs, so a streamed response never holds it.
"""
import pytest
import pytest_asyncio
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from starlette.requests import Request

import core.database as database
from core import child_pin
from core.database import ChildPin
from core.deps import require_auth
from core.middleware import compute_fingerprint
from core.security import create_access_token

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("demo_db")]


@pytest_asyncio.fixture
async def db_session(demo_db):
    async with demo_db() as session:
        yield session


@pytest.fixture
def sessions_opened(monkeypatch):
    opened = []
    real = database.AsyncSessionLocal

    def counting():
        opened.append(1)
        return real()

    monkeypatch.setattr(database, "AsyncSessionLocal", counting)
    return opened


def _request() -> Request:
    return Request({"type": "http", "client": ("127.0.0.1", 12345), "headers": [(b"user-agent", b"pytest")]})


async def _own_pin_token(db_session) -> HTTPAuthorizationCredentials:
    await child_pin.set_pin(db_session, "Ada", "482917")
    row = await db_session.get(ChildPin, "Ada")
    token = create_access_token(
        {"sub": "child", "role": "child", "learner": "Ada", "learner_pin_nonce": row.nonce},
        fingerprint=compute_fingerprint("127.0.0.1", "pytest"),
    )
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


async def test_a_live_own_pin_token_opens_no_extra_session(db_session, sessions_opened):
    bearer = await _own_pin_token(db_session)
    payload = await require_auth(_request(), bearer, db_session)
    assert payload["learner"] == "Ada"
    assert sessions_opened == []
    # The check's connection is handed back before the route runs.
    assert not db_session.in_transaction()


async def test_a_cleared_pin_still_ends_the_session_through_the_request_session(
    db_session, sessions_opened, monkeypatch,
):
    import core.deps as deps

    async def no_audit(*_a, **_k):  # the refusal's audit write has its own session
        return None

    monkeypatch.setattr(deps, "log_event", no_audit)
    bearer = await _own_pin_token(db_session)
    await child_pin.clear_pin(db_session, "Ada")
    with pytest.raises(HTTPException) as refused:
        await require_auth(_request(), bearer, db_session)
    assert refused.value.status_code == 401
    assert sessions_opened == []


async def test_a_direct_call_without_a_session_still_checks_on_its_own(db_session, sessions_opened):
    bearer = await _own_pin_token(db_session)
    payload = await require_auth(_request(), bearer)
    assert payload["learner"] == "Ada"
    assert len(sessions_opened) == 1
