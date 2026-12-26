"""POST /tutor/summary stores nothing about a child while the parent has paused
collection, or has not consented (core/consent.py). The parent still gets the
summary. Real app, real consent gate; the model is a stub."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select

import core.database as database_module
from core.database import ApiUsageEvent, ConsentRecord, LessonBookmark, StudentKey
from services import ai_service
from tests.test_consent_gate import (  # noqa: F401  (fixtures)
    STUDENT,
    _grant,
    _parent_headers,
    _reset_rate_limiter,
    _tutor_body,
    client,
)

pytestmark = pytest.mark.real_consent

_REPLY = ('Rome went well today.\n<<<BOOKMARKS>>>\n'
          '{"history": "Stopped at the founding of Rome."}\n<<<END_BOOKMARKS>>>')


@pytest.fixture(autouse=True)
def _stub_model(monkeypatch):
    async def _create(**kwargs):
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=_REPLY)],
            usage=SimpleNamespace(input_tokens=11, output_tokens=7),
        )

    monkeypatch.setattr(ai_service._client.messages, "create", _create)


def _summary(client):
    r = client.post("/tutor/summary", json={
        "session_config": _tutor_body()["session_config"],
        "conversation_history": [{"role": "user", "content": "Rome was founded"}],
        "subjects_completed": ["history"],
        "duration_minutes": 10,
    }, headers=_parent_headers())
    assert r.status_code == 200
    assert r.json()["summary"] == "Rome went well today."


def _stored(client):
    async def _read():
        async with database_module.AsyncSessionLocal() as db:
            rows = {}
            for model in (LessonBookmark, StudentKey, ConsentRecord):
                rows[model] = len((await db.execute(select(model))).scalars().all())
            usage = (await db.execute(select(ApiUsageEvent))).scalars().all()
            return rows, [u.student_name for u in usage]

    return client.portal.call(_read)


def test_consented_summary_saves_the_bookmark(client):
    assert _grant(client).status_code == 201
    _summary(client)
    rows, usage = _stored(client)
    assert rows[LessonBookmark] == 1
    assert usage == [STUDENT]


@pytest.mark.parametrize("stop", [None, "pause", "revoke"])
def test_nothing_is_stored_about_the_child(client, stop):
    if stop:
        assert _grant(client).status_code == 201
        assert client.post(f"/consent/{STUDENT}/{stop}", json={}, headers=_parent_headers()).status_code == 200
    before, _ = _stored(client)
    _summary(client)
    after, usage = _stored(client)
    assert after == before
    assert after[LessonBookmark] == 0
    # The household's cost is still counted, against no child.
    assert usage == [None]
