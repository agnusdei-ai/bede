"""
The change check on POST /pod/configs (routers/pod.py's module docstring).

Parent Setup sends the whole household on every save, from that tab's own
copy. Before this check, two parents (or two tabs or devices) with Setup open
meant the second save silently wrote its older copy over every child the
first had just changed. Each stored plan now carries a `config_version` (a
hash of its stored ciphertext), GET /pod/configs returns it, and a save that
sends a stale one is refused whole with 409 config_changed_elsewhere.

Everything runs over real HTTP through the assembled app on a SQLite file.
"""
import asyncio
import hashlib
import logging
import tempfile

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core.database import Base, StudentConfig, get_db
from core.security import create_access_token
from core.student_keys import clear_cache


def _h(role="parent"):
    return {"Authorization": f"Bearer {create_access_token({'sub': role, 'role': role})}"}


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from core.middleware import reset_rate_limiter
    reset_rate_limiter()
    yield
    reset_rate_limiter()


@pytest.fixture
def c(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module

    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/pod.sqlite"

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
    with test_client_with_database_context(main.app, engine) as client:
        client.factory = factory
        yield client
        main.app.dependency_overrides.pop(get_db, None)
    clear_cache()


def _cfg(name, **fields):
    return {"student_name": name, "subjects": ["history"], "grade": "4", "grade_stage": "3-5", **fields}


def _load(c):
    """What a Setup tab holds after it opens: the plans and their versions."""
    r = c.get("/pod/configs", headers=_h())
    assert r.status_code == 200, r.text
    return {row["student_name"]: row for row in r.json()}


def _versions(loaded):
    return {name: row["config_version"] for name, row in loaded.items()}


def _save(c, configs, versions):
    body = {"configs": configs}
    if versions is not None:
        body["config_versions"] = versions
    return c.post("/pod/configs", json=body, headers=_h())


def _stored(c):
    async def q():
        async with c.factory() as s:
            rows = (await s.execute(select(StudentConfig))).scalars().all()
            return {r.student_name: r.config_enc for r in rows}
    return asyncio.run(q())


def _seed(c, *names):
    r = _save(c, [_cfg(n) for n in names], {})
    assert r.status_code == 200, r.text
    return r


async def _write_behind_the_check(c, name, config):
    """Another writer's commit, landing on its own session and connection."""
    from core import student_keys
    from core.encryption import encrypt_json
    from routers.pod import _config_aad

    async with c.factory() as s:
        key = await student_keys.get_or_create(s, name)
        enc = encrypt_json(config, _config_aad(name), key)
        row = await s.get(StudentConfig, name)
        if row is None:
            s.add(StudentConfig(student_name=name, config_enc=enc))
        else:
            row.config_enc = enc
        await s.commit()


# ── The reported case: two tabs ─────────────────────────────────────────────

def test_a_stale_tab_is_refused_and_writes_nothing(c):
    _seed(c, "Emma", "Noah")
    tab_a, tab_b = _load(c), _load(c)

    a = _save(c, [_cfg("Emma", essay_ready_to_write=True), _cfg("Noah")], _versions(tab_a))
    assert a.status_code == 200, a.text
    after_a = _stored(c)

    b = _save(c, [_cfg("Emma"), _cfg("Noah", lesson_focus="fractions")], _versions(tab_b))
    assert b.status_code == 409, b.text
    detail = b.json()["detail"]
    assert detail["error"] == "config_changed_elsewhere"
    assert detail["students"] == ["Emma", "Noah"]
    # Nothing B sent reached the database: both rows are byte-for-byte A's.
    assert _stored(c) == after_a
    assert _load(c)["Emma"]["essay_ready_to_write"] is True


def test_the_whole_save_is_refused_even_for_students_that_did_not_change(c):
    _seed(c, "Emma", "Noah")
    tab_b = _load(c)
    # Another tab changes only Emma.
    tab_a = _load(c)
    assert _save(c, [_cfg("Emma", lesson_focus="maps")], _versions(tab_a)).status_code == 200
    before = _stored(c)

    b = _save(c, [_cfg("Emma"), _cfg("Noah", lesson_focus="poetry")], _versions(tab_b))
    assert b.status_code == 409
    assert b.json()["detail"]["students"] == ["Emma"]
    # Noah's own version was current, and he is still not written: never a
    # partial save.
    assert _stored(c) == before
    assert _load(c)["Noah"].get("lesson_focus") is None


def test_a_reloaded_tab_saves(c):
    _seed(c, "Emma")
    stale = _load(c)
    assert _save(c, [_cfg("Emma", lesson_focus="maps")], _versions(_load(c))).status_code == 200
    assert _save(c, [_cfg("Emma", lesson_focus="old")], _versions(stale)).status_code == 409

    fresh = _load(c)
    r = _save(c, [_cfg("Emma", lesson_focus="new")], _versions(fresh))
    assert r.status_code == 200, r.text
    assert _load(c)["Emma"]["lesson_focus"] == "new"


def test_versions_returned_by_a_save_are_the_new_ones(c):
    _seed(c, "Emma")
    first = _load(c)["Emma"]["config_version"]
    r = _save(c, [_cfg("Emma", lesson_focus="maps")], {"Emma": first})
    assert r.status_code == 200
    new = r.json()["config_versions"]["Emma"]
    assert new != first
    # The returned token is what the next GET reports, so a tab that stays on
    # Setup can save again without reloading.
    assert _load(c)["Emma"]["config_version"] == new
    assert hashlib.sha256(_stored(c)["Emma"]).hexdigest()[:32] == new
    assert _save(c, [_cfg("Emma", lesson_focus="again")], {"Emma": new}).status_code == 200
    # Saving identical content still moves the version (fresh AES-GCM nonce),
    # so "nothing changed" is never mistaken for "nobody wrote".
    again = _load(c)["Emma"]["config_version"]
    r2 = _save(c, [_cfg("Emma", lesson_focus="again")], {"Emma": again})
    assert r2.json()["config_versions"]["Emma"] != again


# ── New students ────────────────────────────────────────────────────────────

def test_a_new_student_needs_no_version(c):
    _seed(c, "Emma")
    loaded = _load(c)
    r = _save(c, [_cfg("Emma"), _cfg("Ada")], _versions(loaded))
    assert r.status_code == 200, r.text
    assert set(r.json()["config_versions"]) == {"Emma", "Ada"}


def test_a_student_another_tab_created_is_a_change(c):
    """This tab never saw Ada (no version), and another tab has saved her."""
    _seed(c, "Emma")
    tab_b = _load(c)
    assert _save(c, [_cfg("Ada", lesson_focus="a")], {}).status_code == 200
    ada_before = _stored(c)["Ada"]

    b = _save(c, [_cfg("Emma"), _cfg("Ada")], _versions(tab_b))
    assert b.status_code == 409
    assert b.json()["detail"]["students"] == ["Ada"]
    assert _stored(c)["Ada"] == ada_before


# ── Other writers move the version too ──────────────────────────────────────

def test_the_childs_narration_toggle_is_not_overwritten_by_a_stale_setup(c):
    _seed(c, "Emma")
    tab = _load(c)
    patch = c.patch("/pod/configs/Emma/voice-narration", json={"voice_narration_enabled": False}, headers=_h())
    assert patch.status_code == 204
    r = _save(c, [_cfg("Emma", voice_narration_enabled=True)], _versions(tab))
    assert r.status_code == 409
    assert _load(c)["Emma"]["voice_narration_enabled"] is False


def test_a_student_deleted_elsewhere_is_not_brought_back(c, monkeypatch):
    from core.config import settings
    monkeypatch.setattr(settings, "elevation_enforced", False)
    _seed(c, "Emma")
    tab = _load(c)
    assert c.delete("/pod/configs/Emma", headers=_h()).status_code == 204
    r = _save(c, [_cfg("Emma")], _versions(tab))
    assert r.status_code == 409
    assert r.json()["detail"]["students"] == ["Emma"]
    assert "Emma" not in _stored(c)


def test_a_write_landing_between_the_check_and_the_update_is_caught(c, monkeypatch):
    """The guarded UPDATE names the exact ciphertext the check compared, so a
    commit that lands after the check still refuses the save."""
    import core.consent as consent_module

    _seed(c, "Emma")
    tab = _load(c)

    async def _interloper(db, student_name):
        await _write_behind_the_check(c, "Emma", _cfg("Emma", lesson_focus="interloper"))
        return None

    # Runs after the version check and before the writes (routers/pod.py).
    monkeypatch.setattr(consent_module, "require_collection", _interloper)
    r = _save(c, [_cfg("Emma", lesson_focus="stale")], _versions(tab))
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error"] == "config_changed_elsewhere"
    assert _load(c)["Emma"]["lesson_focus"] == "interloper"


def test_a_new_student_inserted_between_the_check_and_the_insert_is_caught(c, monkeypatch):
    import core.consent as consent_module

    _seed(c, "Emma")
    tab = _load(c)
    fired = {"n": 0}

    async def _interloper(db, student_name):
        if fired["n"] == 0:
            fired["n"] += 1
            await _write_behind_the_check(c, "Ada", _cfg("Ada", lesson_focus="other tab"))
        return None

    monkeypatch.setattr(consent_module, "require_collection", _interloper)
    r = _save(c, [_cfg("Emma", lesson_focus="mine"), _cfg("Ada")], _versions(tab))
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["students"] == ["Ada"]
    loaded = _load(c)
    assert loaded["Ada"]["lesson_focus"] == "other tab"
    # Emma's update was rolled back with the failed insert.
    assert loaded["Emma"].get("lesson_focus") is None


def test_a_refused_save_is_never_half_written_by_a_new_students_key(c, monkeypatch):
    """Creating a new student's data key commits (core/student_keys.py). If
    that happened between two guarded writes, the first would be committed
    before the second was refused. Keys are created before any write."""
    import core.consent as consent_module

    _seed(c, "Emma", "Noah")
    tab = _load(c)

    async def _interloper(db, student_name):
        if student_name == "Noah":
            await _write_behind_the_check(c, "Noah", _cfg("Noah", lesson_focus="other tab"))
        return None

    monkeypatch.setattr(consent_module, "require_collection", _interloper)
    r = _save(c, [_cfg("Emma", lesson_focus="mine"), _cfg("Ada"), _cfg("Noah")], _versions(tab))
    assert r.status_code == 409, r.text
    loaded = _load(c)
    assert loaded["Emma"].get("lesson_focus") is None
    assert "Ada" not in loaded
    assert loaded["Noah"]["lesson_focus"] == "other tab"


# ── Older clients ───────────────────────────────────────────────────────────

def test_a_client_that_sends_no_versions_saves_as_before_and_is_logged(c, caplog):
    _seed(c, "Emma")
    with caplog.at_level(logging.WARNING, logger="routers.pod"):
        r = _save(c, [_cfg("Emma", lesson_focus="legacy")], None)
    assert r.status_code == 204
    assert r.content == b""
    assert _load(c)["Emma"]["lesson_focus"] == "legacy"
    assert any("without config_versions" in rec.getMessage() for rec in caplog.records)


def test_config_versions_are_bounded(c):
    r = _save(c, [_cfg("Emma")], {f"s{i}": "v" for i in range(11)})
    assert r.status_code == 422
    r = _save(c, [_cfg("Emma")], {"Emma": "x" * 65})
    assert r.status_code == 422
