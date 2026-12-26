"""
Opt-in lesson saving (SessionConfig.save_lesson_conversations,
routers/transcripts.py). Real assembled app over HTTP, SQLite per test, the
real consent gate.

What is pinned:
- the setting is off by default, for a new student and for a stored config
  written before the field existed;
- POST /transcripts refuses (403 lesson_saving_off) unless the SAVED config
  has it on, whatever the tablet's copy says, and fails closed when the
  saved config is missing or unreadable;
- consent is still checked first;
- turning the setting off stops new saves and deletes nothing;
- one conversation, or all of a child's, can be deleted, only with a
  current elevation, and nothing of another child's goes with it;
- saved conversations older than RETENTION_DAYS are removed by the real
  periodic purge in main.py, and newer ones are kept.
"""
import asyncio
import tempfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import consent
from core.config import settings
from core.database import (
    Base,
    ChildLearnerBinding,
    SessionTranscript,
    StudentConfig,
    get_db,
)
from core.security import create_access_token
from core.student_keys import clear_cache
from models.schemas import SessionConfig

pytestmark = pytest.mark.real_consent


def _h(role="parent", **claims):
    return {"Authorization": f"Bearer {create_access_token({'sub': role, 'role': role, **claims})}"}


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from core.middleware import reset_rate_limiter
    reset_rate_limiter()
    yield
    reset_rate_limiter()


@pytest.fixture
def ctx(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module

    monkeypatch.setattr(settings, "consent_install_ack_hash", "")
    monkeypatch.setattr(settings, "consent_install_ack_at", "")
    monkeypatch.setattr(settings, "elevation_enforced", False)

    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/lesson_saving.sqlite"

    async def _create():
        eng = create_async_engine(url, poolclass=NullPool)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await eng.dispose()

    asyncio.run(_create())
    engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database_module, "AsyncSessionLocal", factory)
    monkeypatch.setattr(database_module, "engine", engine)

    import core.encryption as encryption_module
    if encryption_module._DATA_KEY is None:
        from Crypto.Random import get_random_bytes
        monkeypatch.setattr(encryption_module, "_DATA_KEY", get_random_bytes(32))
    clear_cache()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        c.factory = factory
        yield c
        main.app.dependency_overrides.pop(get_db, None)
    clear_cache()


def _db(c, fn):
    async def run():
        async with c.factory() as s:
            return await fn(s)
    return asyncio.run(run())


def _cfg(name, **extra):
    return {"student_name": name, "subjects": ["history"], "grade": "3", "grade_stage": "3-5", **extra}


def _save_plan(c, *configs):
    r = c.post("/pod/configs", json={
        "configs": list(configs), "consent_notice_hash": consent.notice_hash(),
    }, headers=_h())
    assert r.status_code in (200, 204), r.text


def _body(name, text="Rome was founded on seven hills"):
    return {
        "student_name": name, "subjects": ["history"], "duration_minutes": 12,
        "messages": [
            {"role": "assistant", "content": "What did you notice about Rome?", "timestamp": "2026-11-29T10:00:00Z"},
            {"role": "user", "content": text, "timestamp": "2026-11-29T10:00:05Z"},
        ],
    }


def _count(c, name=None):
    async def q(s):
        stmt = select(func.count()).select_from(SessionTranscript)
        if name:
            stmt = stmt.where(SessionTranscript.student_name == name)
        return (await s.execute(stmt)).scalar_one()
    return _db(c, q)


# ── The setting and its default ─────────────────────────────────────────────

def test_the_setting_is_off_by_default():
    assert SessionConfig(student_name="Ada", subjects=["history"], grade="3", grade_stage="3-5").save_lesson_conversations is False


def test_a_config_stored_before_the_field_existed_reads_as_off():
    stored = {"student_name": "Ada", "subjects": ["history"], "grade": "3", "grade_stage": "3-5"}
    assert SessionConfig(**stored).save_lesson_conversations is False


def test_the_frontend_type_carries_the_field():
    from pathlib import Path
    types = (Path(__file__).resolve().parents[2] / "homeschool-tutor/src/types/index.ts").read_text()
    assert "save_lesson_conversations?: boolean" in types


# ── The save route enforces the SAVED setting ──────────────────────────────

def test_save_is_refused_when_the_saved_setting_is_off(ctx):
    _save_plan(ctx, _cfg("Ada"))
    r = ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h())
    assert r.status_code == 403
    assert r.json()["detail"]["error"] == "lesson_saving_off"
    assert _count(ctx) == 0


def test_save_succeeds_when_the_saved_setting_is_on(ctx):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    r = ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h())
    assert r.status_code == 200, r.text
    listed = ctx.get("/transcripts/Ada", headers=_h()).json()
    assert listed["saving_on"] is True and listed["retention_days"] == 90
    assert len(listed["transcripts"]) == 1
    tid = listed["transcripts"][0]["id"]
    full = ctx.get(f"/transcripts/Ada/{tid}", headers=_h()).json()
    assert full["messages"][1]["content"] == "Rome was founded on seven hills"
    assert full["expires_on"]


def test_a_student_with_no_saved_config_is_refused(ctx):
    """Fails closed. Consent alone is not enough."""
    consent_ok = ctx.post("/consent/Nobody", json={
        "method": "parent_attested_checkbox", "notice_hash": consent.notice_hash(), "parent_label": "Mum",
    }, headers=_h())
    assert consent_ok.status_code == 201
    r = ctx.post("/transcripts/Nobody", json=_body("Nobody"), headers=_h())
    assert r.status_code == 403
    assert r.json()["detail"]["error"] == "lesson_saving_off"


def test_an_unreadable_saved_config_fails_closed(ctx):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))

    async def corrupt(s):
        row = await s.get(StudentConfig, "Ada")
        row.config_enc = b"not a ciphertext"
        await s.commit()
    _db(ctx, corrupt)
    r = ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h())
    assert r.status_code == 403
    assert r.json()["detail"]["error"] == "lesson_saving_off"


def test_consent_is_still_checked_first(ctx):
    """A child with saving on but no consent gets the consent refusal."""
    async def seed(s):
        from core import student_keys
        from core.encryption import encrypt_json
        from routers.pod import _config_aad
        key = await student_keys.get_or_create(s, "Ada")
        s.add(StudentConfig(student_name="Ada", config_enc=encrypt_json(
            _cfg("Ada", save_lesson_conversations=True), _config_aad("Ada"), key)))
        await s.commit()
    _db(ctx, seed)
    r = ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h())
    assert r.status_code == 403
    assert r.json()["detail"]["error"] == "parental_consent_required"


def test_a_child_session_saves_only_by_the_saved_setting(ctx):
    """The tablet cannot opt itself in: the request carries no setting at all,
    and the server reads the parent's saved plan."""
    _save_plan(ctx, _cfg("Ada"))

    async def bind(s):
        s.add(ChildLearnerBinding(device_id="tablet-1", student_name="Ada", nonce="n1"))
        await s.commit()
    _db(ctx, bind)
    child = _h("child", device_id="tablet-1", learner_nonce="n1")
    body = {**_body("Ada"), "save_lesson_conversations": True}  # ignored extra field
    assert ctx.post("/transcripts/Ada", json=body, headers=child).status_code == 403

    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=child).status_code == 200
    assert _count(ctx, "Ada") == 1


def test_turning_the_setting_off_stops_saves_and_deletes_nothing(ctx):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h()).status_code == 200
    _save_plan(ctx, _cfg("Ada"))
    assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h()).status_code == 403
    assert _count(ctx, "Ada") == 1
    assert ctx.get("/transcripts/Ada", headers=_h()).json()["saving_on"] is False


# ── Deletion ────────────────────────────────────────────────────────────────

def test_delete_one_and_delete_all_touch_only_that_child(ctx):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True), _cfg("Ben", save_lesson_conversations=True))
    for _ in range(2):
        assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h()).status_code == 200
    assert ctx.post("/transcripts/Ben", json=_body("Ben"), headers=_h()).status_code == 200

    ids = [t["id"] for t in ctx.get("/transcripts/Ada", headers=_h()).json()["transcripts"]]
    ben_id = ctx.get("/transcripts/Ben", headers=_h()).json()["transcripts"][0]["id"]
    # Another child's id under this child's name deletes nothing.
    assert ctx.delete(f"/transcripts/Ada/{ben_id}", headers=_h()).status_code == 404
    assert ctx.delete(f"/transcripts/Ada/{ids[0]}", headers=_h()).json() == {"deleted": 1}
    assert _count(ctx, "Ada") == 1
    assert ctx.delete("/transcripts/Ada", headers=_h()).json() == {"deleted": 1}
    assert _count(ctx, "Ada") == 0
    assert _count(ctx, "Ben") == 1
    # The setting itself is unchanged by deleting conversations.
    assert ctx.get("/transcripts/Ada", headers=_h()).json()["saving_on"] is True


def test_deletion_needs_a_current_elevation(ctx, monkeypatch):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h()).status_code == 200
    monkeypatch.setattr(settings, "elevation_enforced", True)
    r = ctx.delete("/transcripts/Ada", headers=_h())
    assert r.status_code == 403
    assert _count(ctx, "Ada") == 1


def test_a_child_cannot_list_or_delete(ctx):
    child = _h("child", device_id="tablet-1", learner_nonce="n1")
    assert ctx.get("/transcripts/Ada", headers=child).status_code in (401, 403)
    assert ctx.delete("/transcripts/Ada", headers=child).status_code in (401, 403)


# ── Retention ───────────────────────────────────────────────────────────────

def test_the_periodic_purge_removes_only_conversations_past_retention(ctx, monkeypatch):
    """Drives main._periodic_data_purge itself (one loop iteration), so the
    purge is proven to be invoked from the real schedule, not just defined."""
    import main
    from routers.transcripts import RETENTION_DAYS

    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    for _ in range(2):
        assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h()).status_code == 200

    async def age_one(s):
        row = (await s.execute(select(SessionTranscript).order_by(SessionTranscript.id))).scalars().first()
        row.session_date = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS + 1)
        await s.commit()
    _db(ctx, age_one)

    calls = {"n": 0}

    async def one_tick(_seconds):
        calls["n"] += 1
        if calls["n"] > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr(main.asyncio, "sleep", one_tick)

    async def _none():
        return 0
    import services.interaction_signals as signals
    monkeypatch.setattr(signals, "purge_old_signals", _none)
    import core.audit as audit
    async def _audit_none():
        return {"deleted": 0, "minimised": 0}
    monkeypatch.setattr(audit, "purge_audit_log", _audit_none)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._periodic_data_purge())
    assert _count(ctx, "Ada") == 1


# ── Encryption: the student's own key, bound to the row ────────────────────

def test_a_saved_conversation_uses_the_students_key_and_is_bound_to_its_row(ctx):
    from core import student_keys
    from core.encryption import decrypt_json
    from routers.transcripts import _row_aad, _transcript_aad, decrypt_row

    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    assert ctx.post("/transcripts/Ada", json=_body("Ada", "first"), headers=_h()).status_code == 200
    assert ctx.post("/transcripts/Ada", json=_body("Ada", "second"), headers=_h()).status_code == 200

    async def check(s):
        rows = list((await s.execute(select(SessionTranscript).order_by(SessionTranscript.id))).scalars())
        key = await student_keys.get_existing(s, "Ada")
        assert key is not None
        # Readable with the student's key and its own row binding...
        assert decrypt_json(rows[0].transcript_enc, _row_aad("Ada", rows[0].session_date), key)["messages"]
        # ...and not with the student-only binding, nor another row's.
        for aad in (_transcript_aad("Ada"), _row_aad("Ada", rows[1].session_date)):
            with pytest.raises(Exception):
                decrypt_json(rows[0].transcript_enc, aad, key)
        # Swapping two of the child's ciphertexts is detected.
        rows[0].transcript_enc, rows[1].transcript_enc = rows[1].transcript_enc, rows[0].transcript_enc
        with pytest.raises(Exception):
            decrypt_row(rows[0], key)
    _db(ctx, check)


def test_a_row_written_before_row_binding_is_still_readable(ctx):
    from core import student_keys
    from core.encryption import encrypt_json
    from routers.transcripts import _transcript_aad

    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))

    async def seed(s):
        key = await student_keys.get_or_create(s, "Ada")
        s.add(SessionTranscript(
            student_name="Ada", session_date=datetime.now(timezone.utc), subjects="history",
            duration_minutes=5, transcript_enc=encrypt_json(
                {"messages": [{"role": "user", "content": "old", "timestamp": ""}]}, _transcript_aad("Ada"), key),
        ))
        await s.commit()
    _db(ctx, seed)
    listed = ctx.get("/transcripts/Ada", headers=_h()).json()["transcripts"]
    assert listed[0]["message_count"] == 1
    export = ctx.get("/pod/students/Ada/review", headers=_h()).json()
    assert export["tables"]["session_transcripts"][0]["transcript_enc"]["messages"][0]["content"] == "old"


def test_the_export_decrypts_a_row_bound_conversation(ctx):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h()).status_code == 200
    export = ctx.get("/pod/students/Ada/review", headers=_h()).json()
    saved = export["tables"]["session_transcripts"]
    assert saved[0]["transcript_enc"]["messages"][1]["content"] == "Rome was founded on seven hills"


def test_deleting_the_student_removes_saved_conversations_and_their_key(ctx):
    from core import student_keys
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    assert ctx.post("/transcripts/Ada", json=_body("Ada"), headers=_h()).status_code == 200
    r = ctx.delete("/pod/configs/Ada", headers=_h())
    assert r.status_code in (200, 204), r.text
    assert _count(ctx, "Ada") == 0
    assert _db(ctx, lambda s: student_keys.get_existing(s, "Ada")) is None


# ── What a child prays about is not kept ────────────────────────────────────

@pytest.mark.parametrize("subject", ["morning_time", "scripture", "saints"])
def test_a_faith_subject_conversation_is_not_stored(ctx, subject):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    r = ctx.post("/transcripts/Ada", json={**_body("Ada"), "subjects": [subject]}, headers=_h())
    assert r.status_code == 200 and r.json() == {"saved": False, "reason": "private"}
    assert _count(ctx) == 0


def test_a_prayer_in_another_subject_is_left_out_of_what_is_stored(ctx):
    _save_plan(ctx, _cfg("Ada", save_lesson_conversations=True))
    body = _body("Ada")
    body["messages"] += [
        {"role": "user", "content": "please pray for my grandma Ruth", "timestamp": "2026-11-29T10:01:00Z"},
        {"role": "assistant", "content": "We will remember Ruth.", "timestamp": "2026-11-29T10:01:05Z"},
    ]
    assert ctx.post("/transcripts/Ada", json=body, headers=_h()).json() == {"saved": True}
    listed = ctx.get("/transcripts/Ada", headers=_h()).json()
    items = listed if isinstance(listed, list) else listed["transcripts"]
    shown = ctx.get(f"/transcripts/Ada/{items[0]['id']}", headers=_h()).text
    assert "seven hills" in shown and "Ruth" not in shown
