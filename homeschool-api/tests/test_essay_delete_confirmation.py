"""Deleting an essay takes two steps on the server (owner decision 2026-11-29).

Step one (POST .../delete-request) returns a one-time token; step two (DELETE)
must present it. Each refusal case below was verified by breaking the check
that holds it, and each also proves the essay is still there afterwards, since
a refusal that still deleted would pass a status-only test.
"""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from core.database import EssayDraft
from core.deps import require_parent
from routers import essay_studio as routes
from tests.test_essay_studio_phase2 import PARENT, _finish, db, model  # noqa: F401 (fixtures)

OTHER_SIGN_IN = {"role": "parent", "iat": 1, "exp": 2}


async def _count(db) -> int:
    return (await db.execute(select(func.count()).select_from(EssayDraft))).scalar_one()


async def _refused(coro) -> dict:
    with pytest.raises(HTTPException) as caught:
        await coro
    assert caught.value.status_code == 403
    return caught.value.detail


def _confirm(token):
    return routes.DeleteConfirmation(confirm_token=token)


@pytest.mark.asyncio
async def test_the_right_token_deletes_once(db, model):
    d = await _finish(db)
    step = await routes.request_delete("Gil", d["id"], auth=PARENT, db=db)
    assert step["expires_in_seconds"] == routes.DELETE_TOKEN_SECONDS
    await routes.delete_draft("Gil", d["id"], _confirm(step["confirm_token"]), auth=PARENT, db=db)
    assert await _count(db) == 0


@pytest.mark.asyncio
async def test_missing_token_is_refused_and_nothing_is_deleted(db, model):
    d = await _finish(db)
    assert await _refused(routes.delete_draft("Gil", d["id"], None, auth=PARENT, db=db)) == routes.DELETE_CONFIRMATION_REQUIRED
    assert await _count(db) == 1


@pytest.mark.asyncio
async def test_an_expired_token_is_refused(db, model, monkeypatch):
    d = await _finish(db)
    now = [1000.0]
    monkeypatch.setattr(routes, "_clock", lambda: now[0])
    step = await routes.request_delete("Gil", d["id"], auth=PARENT, db=db)
    now[0] += routes.DELETE_TOKEN_SECONDS
    assert await _refused(routes.delete_draft("Gil", d["id"], _confirm(step["confirm_token"]),
                                              auth=PARENT, db=db)) == routes.DELETE_CONFIRMATION_INVALID
    assert await _count(db) == 1


@pytest.mark.asyncio
async def test_a_token_works_only_once(db, model):
    first, second = await _finish(db), await _finish(db)
    step = await routes.request_delete("Gil", first["id"], auth=PARENT, db=db)
    await routes.delete_draft("Gil", first["id"], _confirm(step["confirm_token"]), auth=PARENT, db=db)
    # Reused, even against an essay that does exist.
    assert await _refused(routes.delete_draft("Gil", second["id"], _confirm(step["confirm_token"]),
                                              auth=PARENT, db=db)) == routes.DELETE_CONFIRMATION_INVALID
    assert await _count(db) == 1


@pytest.mark.asyncio
async def test_a_token_from_another_sign_in_is_refused(db, model):
    d = await _finish(db)
    step = await routes.request_delete("Gil", d["id"], auth=PARENT, db=db)
    assert await _refused(routes.delete_draft("Gil", d["id"], _confirm(step["confirm_token"]),
                                              auth=OTHER_SIGN_IN, db=db)) == routes.DELETE_CONFIRMATION_INVALID
    assert await _count(db) == 1


@pytest.mark.asyncio
async def test_a_token_for_another_essay_is_refused_and_spent(db, model):
    first, second = await _finish(db), await _finish(db)
    step = await routes.request_delete("Gil", first["id"], auth=PARENT, db=db)
    assert await _refused(routes.delete_draft("Gil", second["id"], _confirm(step["confirm_token"]),
                                              auth=PARENT, db=db)) == routes.DELETE_CONFIRMATION_INVALID
    # Presenting it spent it: it no longer deletes the essay it was issued for.
    assert await _refused(routes.delete_draft("Gil", first["id"], _confirm(step["confirm_token"]),
                                              auth=PARENT, db=db)) == routes.DELETE_CONFIRMATION_INVALID
    assert await _count(db) == 2


@pytest.mark.asyncio
async def test_a_made_up_token_is_refused(db, model):
    d = await _finish(db)
    assert await _refused(routes.delete_draft("Gil", d["id"], _confirm("not-a-token"),
                                              auth=PARENT, db=db)) == routes.DELETE_CONFIRMATION_INVALID
    assert await _count(db) == 1


def test_the_token_is_held_only_as_a_digest():
    token = routes._issue_delete_token("Gil", "d1", PARENT)
    assert token not in routes._delete_tokens and token not in repr(routes._delete_tokens)
    assert routes._token_digest(token) in routes._delete_tokens


def test_step_one_is_parent_only():
    route = next(r for r in routes.router.routes if r.endpoint is routes.request_delete)
    assert any(d.call is require_parent for d in route.dependant.dependencies)


def test_the_token_travels_in_the_delete_body_over_http(monkeypatch):
    """The real route over HTTP: a DELETE carries its token in a JSON body,
    never the URL, and without one the server refuses."""
    deleted = []

    async def _noop(*a, **k):
        return None

    async def _record(*a, **k):
        return object()

    async def _remove(db, student_name, auth, record):
        deleted.append(record)

    monkeypatch.setattr(routes, "_learner", _noop)
    monkeypatch.setattr(routes, "_one", _record)
    monkeypatch.setattr(routes, "_remove", _remove)
    monkeypatch.setattr(routes, "_persistence", lambda: "session")

    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_parent] = lambda: PARENT
    app.dependency_overrides[routes.get_db] = lambda: None
    client = TestClient(app)
    base = "/essay-studio/Gil/drafts/d1"
    assert client.delete(base).status_code == 403
    token = client.post(f"{base}/delete-request").json()["confirm_token"]
    assert client.request("DELETE", base, json={"confirm_token": token}).status_code == 204
    assert len(deleted) == 1
    assert client.request("DELETE", base, json={"confirm_token": token}).status_code == 403
    assert len(deleted) == 1
