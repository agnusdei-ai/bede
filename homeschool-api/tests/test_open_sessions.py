"""Who is signed in, and the pause on sign-in around an update
(core/open_sessions.py, core/signin_gate.py, scripts/signin_gate.py).

Real HTTP through the assembled app on a file database per test, with the
refusal of a token that names no open session switched on. The PostgreSQL
side of the race and the runtime role's grants are in
tests/test_db_runtime_role.py.
"""
import ast
import asyncio
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import device_registry, open_sessions, public_demo_beta, signin_gate
from core.config import settings
from core.database import (
    Base, ChildLearnerBinding, ClassicalEducator, DemoCodeSession, OpenSession, SignInGate, StudentConfig, get_db,
)
from core.middleware import RunningRequests, reset_rate_limiter
from core.security import create_access_token, decode_token
from scripts import signin_gate as script

pytestmark = pytest.mark.real_open_sessions

API = Path(__file__).resolve().parents[1]
ONE = "Sample Learner One"
TABLET = "sample-tablet-a"
IPAD = {"User-Agent": "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) Safari/604.1"}


class Bede:
    def __init__(self, client, factory, clock):
        self.c, self.factory, self.clock = client, factory, clock

    def run(self, work):
        """``work(db)`` in a session of its own, committed."""
        async def go():
            async with self.factory() as db:
                out = await work(db)
                await db.commit()
                return out
        return self.c.portal.call(go)

    def rows(self):
        async def read(db):
            return list((await db.execute(select(OpenSession))).scalars())
        return self.run(read)

    def login(self, role="parent", credential=None, **body):
        credential = credential or (settings.parent_password if role == "parent" else settings.child_pin)
        r = self.c.post("/auth/login", headers=IPAD, json={"role": role, "credential": credential, **body})
        assert r.status_code == 200, r.text
        return self.bearer(r.json()["access_token"])

    @staticmethod
    def bearer(token):
        return {"Authorization": f"Bearer {token}", **IPAD}

    def valid(self, headers):
        return self.c.get("/auth/validate", headers=headers).status_code

    def child(self):
        """Signed in on a tablet a parent gave to one learner."""
        async def bind(db):
            if await db.get(ChildLearnerBinding, TABLET) is None:
                db.add(ChildLearnerBinding(device_id=TABLET, student_name=ONE, nonce="n1"))
        self.run(bind)
        return self.login("child", device_id=TABLET)

    def script(self, *argv):
        return self.c.portal.call(script.run, script.parse(list(argv)))

    def state(self, updater="gone"):
        return self.script("status", "--updater", updater)[1][0]


class Clock:
    offset = timedelta(0)

    def __init__(self):
        self.real = public_demo_beta.utc_now
        self.fixed = None

    def now(self):
        return self.fixed or self.real() + self.offset

    def move(self, **by):
        self.offset += timedelta(**by)


@pytest.fixture
def bede(monkeypatch, test_client_with_database_context):
    import core.database as database
    import core.encryption as encryption
    import main

    reset_rate_limiter()
    device_registry._set_cache(set())
    for name, value in {
        "hosted_profile": False, "educator_pilot_enabled": False, "demo_pin": "",
        "bede_passwordless_setup": False, "elevation_enforced": True, "rate_limit_auth_per_minute": 10_000,
    }.items():
        monkeypatch.setattr(settings, name, value)
    clock = Clock()
    monkeypatch.setattr(public_demo_beta, "utc_now", clock.now)
    engine = create_async_engine(f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/open.sqlite", poolclass=NullPool)

    async def create():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(create())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "AsyncSessionLocal", factory)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(script, "AsyncSessionLocal", factory)
    if encryption._DATA_KEY is None:
        from Crypto.Random import get_random_bytes
        monkeypatch.setattr(encryption, "_DATA_KEY", get_random_bytes(32))

    async def _db():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _db
    monkeypatch.setattr(signin_gate, "FINISH_SECONDS", 0.2)
    monkeypatch.setattr(signin_gate, "_POLL_SECONDS", 0.02)
    with test_client_with_database_context(main.app, engine) as c:
        def ask(update_id):
            r = c.get(script.RUNNING_PATH, headers={"X-Bede-Update": update_id})
            return r.json()["running"] if r.status_code == 200 else None
        monkeypatch.setattr(script, "_ask_api", ask)
        yield Bede(c, factory, clock)
    main.app.dependency_overrides.pop(get_db, None)
    device_registry._set_cache(set())
    reset_rate_limiter()


# ── Every sign-in is recorded ───────────────────────────────────────────────

def _calls(name):
    found = set()
    for folder in ("core", "routers", "services", "scripts"):
        for path in (API / folder).rglob("*.py"):
            tree = ast.parse(path.read_text())
            for outer in ast.walk(tree):
                if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for node in ast.walk(outer):
                        if isinstance(node, ast.Call) and name in (
                                getattr(node.func, "id", None), getattr(node.func, "attr", None)):
                            found.add(f"{path.relative_to(API)}:{outer.name}")
    return found


def test_only_known_code_signs_or_reads_a_token():
    """A new sign-in path must go through open_sessions.issue, and a new
    reader of tokens must ask whether the sign-in has ended."""
    assert _calls("create_access_token") == {
        "core/open_sessions.py:issue",
        "routers/auth.py:login",       # a second step still to come, and the demo code
        "routers/recovery.py:verify",  # recovery, not a sign-in
    }
    assert _calls("decode_token") == {
        "core/deps.py:_validate_token", "routers/auth.py:validate_token",
        "routers/auth.py:logout",  # ends that token's own sign-in, whatever its state
    }
    for reader in ("core/deps.py", "routers/auth.py"):
        assert "await require_open_session(request, payload, db)" in (API / reader).read_text()


def _recorded(bede, token, role):
    claims = decode_token(token)
    [row] = [r for r in bede.rows() if r.sid == claims["sid"]]
    assert (row.role, row.expires_at) == (role, claims["exp"])
    assert bede.valid(bede.bearer(token)) == 200
    return row


def _token(headers):
    return headers["Authorization"].split()[1]


def test_parent_password_sign_in_is_recorded(bede):
    row = _recorded(bede, _token(bede.login(device_id="mac-1")), "parent")
    assert (row.device, row.device_id, row.student_name) == ("ipad", "mac-1", None)


def test_child_shared_pin_and_own_pin_sign_ins_are_recorded(bede):
    from core import child_pin
    row = _recorded(bede, _token(bede.child()), "child")
    assert (row.student_name, row.device_id) == (ONE, TABLET)

    async def own(db):
        db.add(StudentConfig(student_name=ONE, config_enc=b"x"))
        await child_pin.set_pin(db, ONE, "481937")
    bede.run(own)
    assert _recorded(bede, _token(bede.login("child", "481937", student_name=ONE)), "child").student_name == ONE


def test_a_second_step_is_not_a_sign_in_until_it_is_done(bede, monkeypatch):
    from services import mfa_service

    async def methods(_db):
        return ["totp", "webauthn"]

    async def yes(*_a, **_k):
        return True
    monkeypatch.setattr(mfa_service, "enrolled_methods", methods)
    monkeypatch.setattr(mfa_service, "verify_totp_login", yes)
    monkeypatch.setattr(mfa_service, "verify_authentication", yes)
    waiting = bede.login()
    assert bede.rows() == []
    for path, body in (("totp", {"code": "123456"}), ("webauthn", {"credential": {"id": "x"}})):
        r = bede.c.post(f"/mfa/{path}/authenticate/verify", json=body, headers=waiting)
        assert r.status_code == 200, r.text
        _recorded(bede, r.json()["access_token"], "parent")


def test_passwordless_adult_sign_ins_are_recorded(bede, monkeypatch):
    from routers import adult_signin

    async def yes(*_a, **_k):
        return True
    monkeypatch.setattr(adult_signin, "_check_pin_and_code", yes)
    monkeypatch.setattr(adult_signin, "_verify_assertion", yes)
    for path, body in (("code", {"pin": "482915", "code": "123456"}),
                       ("passkey", {"ceremony_id": "x" * 36, "credential": {"id": "x"}})):
        r = bede.c.post(f"/auth/adult/login/{path}", json=body, headers=IPAD)
        assert r.status_code == 200, r.text
        _recorded(bede, r.json()["access_token"], "parent")


def _educator(bede, monkeypatch):
    from routers import educator_passkeys
    monkeypatch.setattr(settings, "educator_pilot_enabled", True)

    async def account(db):
        db.add(ClassicalEducator(id="e1", username="teacher.one", password_hash=b"", password_salt=b"", totp_enc=b""))

    async def verified(*_a):
        return {"role": "educator", "sub": "e1", "ev": 1, "auth_method": "webauthn_uv"}
    bede.run(account)
    monkeypatch.setattr(educator_passkeys.passkeys, "verify_authentication", verified)
    r = bede.c.post("/auth/educator-passkey/login/verify", headers=IPAD,
                    json={"username": "teacher.one", "ceremony_id": "x" * 36, "credential": {"id": "x"}})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_an_educator_sign_in_is_recorded_and_ends_with_the_account(bede, monkeypatch):
    _recorded(bede, _educator(bede, monkeypatch), "educator")

    async def names(db):
        return [name for _, name in await open_sessions.list_open(db)]

    async def change(db):
        (await db.get(ClassicalEducator, "e1")).credential_version += 1
    assert bede.run(names) == ["teacher.one"]
    bede.run(change)
    assert bede.run(names) == []  # already refused by its version, so it no longer holds an update


def test_the_hosted_demo_signs_in_and_out_as_before(bede, monkeypatch):
    """Its one-time code is the server's record, so it needs no second one."""
    monkeypatch.setattr(settings, "demo_pin", "demo-is-on")
    async def make(db):
        db.add(DemoCodeSession(code="123456", redeemed=False))
    bede.run(make)
    visitor = bede.login("demo_code", "123456")
    assert "sid" not in decode_token(_token(visitor))
    assert (bede.valid(visitor), bede.rows()) == (200, [])
    assert bede.c.post("/auth/logout", headers=visitor).status_code == 200
    r = bede.c.post("/auth/login", json={"role": "demo_code", "credential": "123456"}, headers=IPAD)
    assert r.status_code == 401


# ── Refusals ────────────────────────────────────────────────────────────────

GUARDED = ["/auth/validate", "/admin/sessions", "/pod/configs", "/pod/child-pins"]


@pytest.mark.parametrize("path", GUARDED)
def test_an_ended_unknown_or_older_token_is_refused(bede, path):
    ended = bede.login()
    assert bede.c.get(path, headers=ended).status_code != 401
    assert bede.c.post("/auth/logout", headers=ended).status_code == 200
    fp = decode_token(_token(ended))["fp"]
    claims = {"role": "parent", "sub": "parent", "cv": decode_token(_token(ended)).get("cv")}
    unknown = bede.bearer(create_access_token({**claims, "sid": "never-issued"}, fingerprint=fp))
    older = bede.bearer(create_access_token(claims, fingerprint=fp))  # from before sign-ins were recorded
    for headers in (ended, unknown, older):
        assert bede.c.get(path, headers=headers).status_code == 401


def test_a_child_with_their_own_pin_is_asked_to_try_again_when_the_database_is_down(bede, monkeypatch):
    from core import child_pin

    async def own(db):
        db.add(StudentConfig(student_name=ONE, config_enc=b"x"))
        await child_pin.set_pin(db, ONE, "481937")
    bede.run(own)
    child = bede.login("child", "481937", student_name=ONE)

    async def down(*_a):
        raise OperationalError("select", {}, Exception("down"))
    with monkeypatch.context() as broken:
        broken.setattr(child_pin, "token_is_live", down)
        for path in ("/auth/validate", f"/pod/configs/{ONE}"):
            r = bede.c.get(path, headers=child)
            assert r.status_code == 503 and "try again" in r.json()["detail"], path
    assert bede.valid(child) == 200  # still signed in


def test_a_streaming_reply_is_refused_before_it_starts(bede):
    child = bede.child()
    bede.c.post("/auth/logout", headers=child)
    r = bede.c.post("/tutor/chat", headers=child, json={
        "student_name": ONE, "subject": "history", "messages": [{"role": "user", "content": "hello"}],
        "session_config": {"student_name": ONE, "subjects": ["history"], "grade": "3", "grade_stage": "3-5"}})
    assert r.status_code == 401


def test_the_database_not_answering_refuses_access_but_is_not_a_sign_out(bede, monkeypatch):
    parent = bede.login()

    async def down(*_a):
        raise OperationalError("select", {}, Exception("down"))
    monkeypatch.setattr(open_sessions, "is_open", down)
    assert bede.valid(parent) == 503


def test_a_sign_out_ends_only_its_own_sign_in(bede):
    first, second = bede.login(), bede.login()
    bede.c.post("/auth/logout", headers=first)
    assert (bede.valid(first), bede.valid(second), len(bede.rows())) == (401, 200, 1)
    assert bede.c.post("/auth/logout", headers=first).status_code == 200  # again: harmless


def test_a_family_signing_in_and_out_never_uses_up_the_next_sign_in(bede, monkeypatch):
    """At the shipped limits, from one address, as a home network looks."""
    from core.config import Settings
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute",
                        Settings.model_fields["rate_limit_auth_per_minute"].default)
    reset_rate_limiter()
    children = [bede.child() for _ in range(6)]
    assert [bede.c.post("/auth/logout", headers=h).status_code for h in children] == [200] * 6
    assert bede.rows() == []
    bede.login()


def test_a_device_that_changed_address_or_browser_can_still_sign_out(bede):
    child, other = bede.child(), bede.login()
    moved = {**child, "User-Agent": "a newer browser"}
    assert bede.valid(moved) == 401  # and signing out is all it can do
    assert bede.c.post("/auth/logout", headers=moved).json() == {"success": True}
    assert [r.role for r in bede.rows()] == ["parent"]
    assert (bede.valid(child), bede.valid(other)) == (401, 200)


def test_signing_out_says_the_same_whatever_the_token(bede):
    """It ends that token's own sign-in or nothing, and tells nobody which."""
    parent = bede.login()
    sid = decode_token(_token(parent))["sid"]
    forged = _token(parent)[:-4] + "AAAA"
    unknown = create_access_token({"role": "parent", "sub": "parent", "sid": "never-issued"})
    expired = create_access_token({"role": "parent", "sub": "parent", "sid": sid}, expires_delta=timedelta(seconds=-5))
    for token in (forged, unknown, expired, "nonsense"):
        r = bede.c.post("/auth/logout", headers=bede.bearer(token))
        assert (r.status_code, r.json()) == (200, {"success": True})
    assert bede.valid(parent) == 200


# ── Expiry: the row and the token agree ─────────────────────────────────────

def _open_count(bede):
    async def count(db):
        return len(await open_sessions.list_open(db))
    return bede.run(count)


def test_a_row_counts_for_exactly_as_long_as_its_token_is_accepted(bede):
    from datetime import datetime, timezone
    child = bede.child()
    exp = decode_token(_token(child))["exp"]
    for micro in (-1_000_000, -1, 0, 1, 999_999, 1_000_000):
        bede.clock.fixed = datetime.fromtimestamp(exp, timezone.utc) + timedelta(microseconds=micro)
        accepted = bede.valid(child) == 200
        assert accepted == (micro <= 0), micro
        assert _open_count(bede) == int(accepted), micro


@pytest.mark.parametrize("left", ["closed tab", "lost device", "cleared browser", "offline sign-out", "never delivered"])
def test_a_device_that_never_says_goodbye_holds_an_update_only_until_expiry(bede, left):
    """To the server all five are the same: nothing more is ever heard."""
    bede.child()
    assert bede.script("close")[1][0] == "state=in_use"
    bede.clock.move(minutes=settings.child_token_expire_minutes - 1)
    assert bede.script("close")[1][0] == "state=in_use"
    bede.clock.move(minutes=1, seconds=2)
    assert bede.script("close")[1][0] == "state=closed"


def test_a_clock_moved_back_or_forward_keeps_row_and_token_together(bede):
    child = bede.child()
    bede.clock.move(hours=-3)
    assert (bede.valid(child), _open_count(bede)) == (200, 1)
    bede.clock.move(hours=8)
    assert (bede.valid(child), _open_count(bede)) == (401, 0)
    # Once a closing has seen it expired, moving the clock back revives neither.
    closed = bede.script("close")[1]
    assert closed[0] == "state=closed"
    bede.clock.move(hours=-5)
    assert (bede.valid(child), _open_count(bede)) == (401, 0)


def test_step_up_and_language_leave_the_same_one_sign_in(bede):
    parent = bede.login()
    before = [r.sid for r in bede.rows()]
    assert bede.c.post("/auth/elevate", json={"password": settings.parent_password}, headers=parent).status_code == 200
    assert (bede.valid(parent), [r.sid for r in bede.rows()]) == (200, before)


def test_the_cleanup_job_deletes_expired_rows_only(bede):
    bede.child()
    bede.clock.move(minutes=settings.child_token_expire_minutes, seconds=2)
    bede.login()
    assert bede.run(open_sessions.purge_expired) == 1
    assert [r.role for r in bede.rows()] == ["parent"]


# ── Rules that already ended a sign-in end its row too ──────────────────────

def test_password_pin_device_and_learner_rules_stop_a_row_counting(bede):
    from core import child_pin, parent_credential
    from services.student_deletion import delete_all_student_data

    parent = bede.login()
    child = bede.child()

    async def new_pin(db):
        db.add(StudentConfig(student_name=ONE, config_enc=b"x"))
        await child_pin.set_pin(db, ONE, "481937")
    bede.run(new_pin)
    assert bede.valid(child) == 401
    own = bede.login("child", "481937", student_name=ONE)
    bede.run(lambda db: child_pin.clear_pin(db, ONE))
    assert bede.valid(own) == 401
    child = bede.child()
    bede.run(lambda db: device_registry.revoke(db, TABLET))
    assert [r.role for r in bede.rows()] == ["parent"]
    device_registry._set_cache(set())
    async def back(db):
        return await db.execute(text("UPDATE device_records SET revoked_at = NULL"))
    bede.run(back)
    child = bede.child()
    bede.run(lambda db: delete_all_student_data(db, ONE))
    assert bede.valid(child) == 401
    bede.run(lambda db: parent_credential.set_parent_password_override(db, "a-new-long-password-1"))
    assert bede.valid(parent) == 401
    assert bede.rows() == []


def test_giving_a_tablet_to_another_child_ends_the_first_childs_sign_in_there(bede):
    parent, first = bede.login(), bede.child()

    async def two(db):
        db.add(StudentConfig(student_name="Two", config_enc=b"x"))
    bede.run(two)
    r = bede.c.post(f"/auth/child-devices/{TABLET}/learner", json={"student_name": "Two"}, headers=parent)
    assert r.status_code == 200, r.text
    assert (bede.valid(first), [r.role for r in bede.rows()]) == (401, ["parent"])


def test_giving_a_tablet_away_leaves_a_child_signed_in_with_their_own_pin(bede):
    """That sign-in follows the PIN, not the tablet, and still opens lessons."""
    from core import child_pin

    async def set_up(db):
        db.add_all([StudentConfig(student_name=n, config_enc=b"x") for n in (ONE, "Two")])
        await child_pin.set_pin(db, ONE, "481937")
    bede.run(set_up)
    parent, own = bede.login(), bede.login("child", "481937", student_name=ONE, device_id=TABLET)
    bede.c.post(f"/auth/child-devices/{TABLET}/learner", json={"student_name": "Two"}, headers=parent)
    assert bede.valid(own) == 200


# ── The gate ────────────────────────────────────────────────────────────────

def test_a_sleeping_tablet_and_another_adult_each_hold_the_gate_and_stay_signed_in(bede):
    adult, other, child = bede.login(), bede.login(), bede.child()
    mine = decode_token(_token(adult))["sid"]
    bede.clock.move(hours=3)  # nothing heard from the tablet all afternoon
    code, said = bede.script("close", "--adult", mine)
    assert (code, said[0]) == (3, "state=in_use")
    assert len([line for line in said if line.startswith("session=")]) == 2
    assert any(line.startswith(f"session=child\t{ONE}\tipad\t") for line in said)
    assert [bede.valid(h) for h in (adult, other, child)] == [200, 200, 200]
    assert bede.state() == "state=open"


def test_the_confirming_adult_stays_signed_in_while_everyone_else_waits(bede):
    adult = bede.login()
    code, said = bede.script("close", "--adult", decode_token(_token(adult))["sid"])
    assert (code, said[0]) == (0, "state=closed")
    assert bede.valid(adult) == 200
    for body in ({"role": "parent", "credential": settings.parent_password},
                 {"role": "child", "credential": settings.child_pin}):
        r = bede.c.post("/auth/login", json=body)
        assert r.status_code == 423 and "being updated" in r.json()["detail"]
    assert bede.c.get("/auth/sign-in-state").json() == {"paused": True}


def test_ids_can_always_be_given_to_the_script(bede):
    """An id starting with "-" would be read as an option."""
    sid = decode_token(_token(bede.login()))["sid"]
    update = bede.script("close", "--adult", sid)[1][1].removeprefix("update=")
    assert all(set(one) <= set("0123456789abcdef") and len(one) == 32 for one in (sid, update))


def test_the_updater_can_see_work_the_named_adult_starts_after_the_closing(bede, monkeypatch):
    adult = bede.login()
    update = bede.script("close", "--adult", decode_token(_token(adult))["sid"])[1][1].removeprefix("update=")
    assert bede.script("running", update) == (0, ["state=idle"])
    monkeypatch.setattr(RunningRequests, "count", RunningRequests.count + 2)
    assert bede.script("running", update) == (3, ["state=working", "running=2"])
    assert bede.script("running", "another-update") == (3, ["state=not_closed"])
    monkeypatch.setattr(script, "_ask_api", lambda _id: None)
    assert bede.script("running", update) == (3, ["state=no_answer"])
    bede.script("open", update)
    assert bede.script("running", update) == (3, ["state=not_closed"])


def test_only_a_signed_in_parent_can_be_the_named_adult(bede):
    child = bede.child()
    for sid in ("nobody", decode_token(_token(child))["sid"]):
        assert bede.script("close", "--adult", sid)[1][0] == "state=not_adult"
    assert bede.state() == "state=open"


def test_every_route_that_signs_in_or_changes_sign_in_is_paused(bede):
    import main
    from test_app_composition import _assembled_routes
    from core.deps import require_sign_in_open

    paused = {route.path for route in _assembled_routes(main.app)
              if any(d.call is require_sign_in_open for d in route.dependant.dependencies)}
    assert paused == {
        "/auth/login", "/mfa/webauthn/authenticate/verify", "/mfa/totp/authenticate/verify",
        "/auth/educator-passkey/login/verify", "/auth/educator-passkey/register/verify",
        "/auth/recovery/verify", "/auth/recovery/reset-password", "/auth/adult/recovery/verify",
        "/auth/adult/login/passkey/options", "/auth/adult/login/passkey", "/auth/adult/login/code",
        "/auth/adult/enrol/passkey/options", "/auth/adult/enrol/passkey",
        "/auth/adult/enrol/authenticator/options", "/auth/adult/enrol/authenticator",
    }


def test_a_demo_code_is_not_used_up_by_a_paused_sign_in_and_a_visitor_holds_the_gate(bede):
    from core import demo_code_session

    async def make(db):
        db.add_all([DemoCodeSession(code="111111", redeemed=False), DemoCodeSession(code="222222", redeemed=False)])
    bede.run(make)
    update = bede.script("close")[1][1].removeprefix("update=")
    assert bede.c.portal.call(demo_code_session.redeem_code, "111111") is False
    bede.script("open", update)
    assert bede.c.portal.call(demo_code_session.redeem_code, "111111") is True
    assert bede.script("close")[1][:2] == ["state=in_use", "running=1"]


async def _sign_in_row(db):
    await open_sessions.issue(db, {"role": "child", "sub": "child"}, fingerprint=None, expires_delta=timedelta(hours=1))


@pytest.mark.parametrize("state,let_in", [("open", True), ("closed", False)])
def test_two_first_ever_sign_ins_at_once_are_both_let_in(bede, state, let_in):
    """The other one makes the row just after this one looked for it. On
    PostgreSQL that read as "paused", and one of fifty visitors was refused."""
    async def race():
        async with bede.factory() as db:
            await db.execute(text("DELETE FROM signin_gate"))
            await db.commit()
            run, looked = db.execute, []

            async def execute(statement, *args, **kwargs):
                if not looked:
                    looked.append(True)
                    async with bede.factory() as other:
                        await other.execute(text("INSERT INTO signin_gate (id, state, update_id) VALUES (1, :s, 'u')"), {"s": state})
                        await other.commit()
                    return SimpleNamespace(rowcount=0)
                return await run(statement, *args, **kwargs)

            db.execute = execute
            return await signin_gate.admit(db)

    assert asyncio.run(race()) is let_in


def test_a_sign_in_that_reached_the_gate_first_is_waited_for_and_counted(bede):
    async def nothing(_id):
        return 0

    async def race():
        async with bede.factory() as db:
            assert await signin_gate.admit(db)
            closing = asyncio.create_task(signin_gate.close(nothing))
            await asyncio.sleep(0.3)
            assert not closing.done()
            await _sign_in_row(db)
        return await closing
    assert bede.c.portal.call(race).result == "in_use"


def test_a_sign_in_that_arrives_during_the_check_is_refused(bede):
    seen = []

    async def someone_tries(_id):
        async with bede.factory() as db:
            try:
                await _sign_in_row(db)
            except Exception as exc:
                seen.append(exc.status_code)
        return 0
    assert bede.c.portal.call(signin_gate.close, someone_tries).result == "closed"
    assert seen == [423] and bede.rows() == []


def test_sign_ins_and_a_closing_together_never_leave_both(bede):
    async def nothing(_id):
        return 0

    async def one():
        async with bede.factory() as db:
            await _sign_in_row(db)

    async def together():
        for _ in range(10):
            done, *signed = await asyncio.gather(
                signin_gate.close(nothing), *(one() for _ in range(3)), return_exceptions=True)
            async with bede.factory() as db:
                count = len(await open_sessions.list_open(db))
                assert not isinstance(done, BaseException), done
                assert done.result == ("in_use" if count else "closed")
                await open_sessions.forget(db)
                await db.commit()
            if done.update_id:
                assert await signin_gate.reopen(done.update_id)
    bede.c.portal.call(together)


# ── Work that outlives its sign-in ──────────────────────────────────────────

def test_a_reply_still_streaming_after_its_sign_in_expired_holds_the_gate(bede):
    """The real counter, around a reply that is still being sent."""
    async def scenario():
        finish, sent = asyncio.Event(), []

        async def reply(scope, receive, send):
            await send("first words")
            await finish.wait()

        async def send(part):
            sent.append(part)

        async def ask(_id):
            return RunningRequests.count
        before = RunningRequests.count
        streaming = asyncio.create_task(RunningRequests(reply)({"type": "http"}, None, send))
        await asyncio.sleep(0)
        assert sent and RunningRequests.count == before + 1
        held = await signin_gate.close(ask)
        finish.set()
        await streaming
        return held, await signin_gate.close(ask), RunningRequests.count - before
    bede.child()
    bede.clock.move(minutes=settings.child_token_expire_minutes, seconds=2)
    held, after, left = bede.c.portal.call(scenario)
    assert (held.result, held.running) == ("in_use", 1)
    assert after.result == "closed" and left == 0


def test_a_request_that_fails_is_not_counted_forever():
    async def broken(scope, receive, send):
        raise RuntimeError("boom")

    async def go():
        with pytest.raises(RuntimeError):
            await RunningRequests(broken)({"type": "http"}, None, None)
    before = RunningRequests.count
    asyncio.run(go())
    assert RunningRequests.count == before


def test_a_background_save_and_a_voice_step_hold_the_gate(bede, monkeypatch):
    from core import audit
    from services import streaming_transcription

    async def save():
        await asyncio.sleep(30)

    async def start():
        task = asyncio.create_task(save())
        audit._background_tasks.add(task)
        return task
    task = bede.c.portal.call(start)
    assert bede.script("close")[1][:2] == ["state=in_use", "running=1"]
    async def stop():
        task.cancel()
        audit._background_tasks.discard(task)
    bede.c.portal.call(stop)
    monkeypatch.setitem(streaming_transcription._sessions, "s1", object())
    assert bede.script("close")[1][:2] == ["state=in_use", "running=1"]
    monkeypatch.delitem(streaming_transcription._sessions, "s1")
    assert bede.script("close")[1][0] == "state=closed"


def test_work_that_finishes_in_time_does_not_stop_the_closing(bede):
    left = [2, 1, 0]

    async def finishing(_id):
        return left.pop(0)
    assert bede.c.portal.call(signin_gate.close, finishing).result == "closed"


def test_an_api_that_does_not_answer_is_not_read_as_idle(bede, monkeypatch):
    monkeypatch.setattr(script, "_ask_api", lambda _id: None)
    assert bede.script("close") == (3, ["state=no_answer"])
    assert bede.state() == "state=open"


def test_asking_an_api_that_is_down_gives_no_number(monkeypatch):
    monkeypatch.setenv("BEDE_WATCHDOG_URL", "http://127.0.0.1:9/health")
    assert script._ask_api("x") is None


# ── Crashes, restarts and restores ──────────────────────────────────────────

def test_a_closing_that_dies_while_checking_lapses_by_itself(bede):
    async def stuck(db):
        await signin_gate.admit(db)
        await db.execute(text("UPDATE signin_gate SET state='checking', update_id='dead', check_until=:t"),
                         {"t": int(bede.clock.now().timestamp()) + signin_gate.CHECK_SECONDS})
    bede.run(stuck)
    assert bede.state() == "state=abandoned"
    bede.clock.move(seconds=signin_gate.CHECK_SECONDS + 2)
    assert bede.state() == "state=open"
    bede.login()


def test_a_check_left_behind_does_not_outlast_a_clock_moved_back(bede):
    async def stuck(db):
        await signin_gate.admit(db)
        await db.execute(text("UPDATE signin_gate SET state='checking', update_id='dead', check_until=:t"),
                         {"t": int(bede.clock.now().timestamp()) + 86400})
    bede.run(stuck)
    bede.login()


def test_a_closed_gate_survives_a_restart_and_is_reopened_by_name_only(bede):
    update = bede.script("close")[1][1].removeprefix("update=")
    bede.c.portal.call(_startup, bede)
    bede.clock.move(days=30)  # time alone never opens it
    assert bede.script("status", "--updater", "alive") == (0, ["state=updating", f"update={update}"])
    assert bede.script("status", "--updater", "gone") == (0, ["state=abandoned", f"update={update}"])
    assert bede.script("close")[1] == ["state=already_closed", f"update={update}"]
    assert bede.script("open", "another-update") == (3, ["state=other_update"])
    assert bede.script("open", update) == (0, ["state=open"])
    assert bede.script("open", update) == (0, ["state=open"])  # safe to repeat
    bede.login()


async def _startup(bede):
    """What an API restart does to the database: create what is missing."""
    from core.database import create_tables
    await create_tables()


def test_a_sign_in_from_before_a_restart_still_works_and_still_expires(bede):
    child = bede.child()
    bede.c.portal.call(_startup, bede)
    assert (bede.valid(child), _open_count(bede)) == (200, 1)
    bede.clock.move(minutes=settings.child_token_expire_minutes, seconds=2)
    assert _open_count(bede) == 0


def test_restoring_a_backup_opens_the_gate_and_ends_the_sign_ins_it_brought_back(bede):
    adult = bede.login()
    bede.script("close", "--adult", decode_token(_token(adult))["sid"])
    assert bede.script("after-restore") == (0, ["state=open"])
    assert bede.rows() == [] and bede.valid(adult) == 401
    bede.login()


def test_after_restore_changes_nothing_in_a_backup_that_holds_neither(bede):
    bede.script("after-restore")

    async def gates(db):
        return await db.scalar(select(func.count()).select_from(SignInGate))
    assert bede.run(gates) == 0


def test_the_windows_restore_clears_the_gate():
    """Text only: Windows PowerShell does not run here. The Mac, make and
    campus restores are run for real, with docker replaced, in
    tests/test_snapshot.py and tests/test_db_runtime_role.py."""
    window = (API.parent / "packaging/windows/BedeControl.ps1").read_text(encoding="utf-8-sig")
    restore = window[window.index("'scripts.signin_gate', 'after-restore'") - 900:]
    migrate, clear, start = (restore.index(x) for x in ("'migrate')", "'after-restore')", "Start-Restored $Install"))
    assert migrate < clear < start


# ── Closing ships only together with the way back ───────────────────────────

_SHIPPED = ("scripts", "packaging", "homeschool-api/scripts")
_COMMANDS = {"close", "status", "open", "running", "after-restore"}


def _gate_commands(texts):
    """Every signin_gate command the given files run. A call whose command is
    not written out is an error: it could be "close"."""
    import re
    found = set()
    for name, content in texts.items():
        for call in re.finditer(r"""scripts[./]signin_gate(?:\.py)?["']?[\s,]*["']?([^\s"',)]*)""", content):
            assert call[1] in _COMMANDS, f"{name}: write the signin_gate command out, not {call[1]!r}"
            found.add(call[1])
    return found


def _way_back_ships_too(texts):
    used = _gate_commands(texts)
    return "close" not in used or {"status", "open"} <= used


def test_nothing_shipped_can_close_the_gate_without_the_way_to_reopen_it():
    root = API.parent
    # The repository's own files only: compiled Python and a test job's notes
    # name the module too, and neither is shipped.
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True).stdout
    files = [root / name for name in listed.split("\0")
             if name and ("/" not in name or name.startswith(tuple(f"{folder}/" for folder in _SHIPPED)))]
    texts = {}
    for path in files:
        if path.is_file() and path.suffix != ".md" and path != API / "scripts/signin_gate.py" \
                and "tests" not in path.relative_to(root).parts and not path.name.startswith(".env"):
            texts[str(path.relative_to(root))] = path.read_text(errors="ignore")
    assert "packaging/macos/BedeInstallerApp.swift" in texts and "scripts/snapshot/snapshot.sh" in texts
    assert "after-restore" in _gate_commands(texts)  # the search does see real calls
    assert _way_back_ships_too(texts)


def test_that_check_notices_a_closing_shipped_alone():
    close = {"update.sh": "python api -m scripts.signin_gate close --adult 1"}
    swift = {"App.swift": '["-m", "scripts.signin_gate", "status", "--updater", "gone"]; ["scripts.signin_gate", "open", id]'}
    assert not _way_back_ships_too(close)
    assert _way_back_ships_too({**close, **swift})
    with pytest.raises(AssertionError):
        _gate_commands({"update.sh": 'scripts.signin_gate "$@"'})


def test_a_build_from_before_the_session_list_gains_it_with_every_record_unchanged(monkeypatch):
    """A family's existing records: every other table filled with one row,
    then this build's own startup. Only the two new tables are added."""
    import sqlite3
    import core.database as database

    new = {"open_sessions", "signin_gate"}
    path = tempfile.mkdtemp() + "/family.sqlite"
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}", poolclass=NullPool)
    older = [t for t in Base.metadata.sorted_tables if t.name not in new]

    async def before():
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=older))
    asyncio.run(before())
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA ignore_check_constraints = ON")
    # Two or three tables guard their own rows with triggers; not the subject here.
    for (trigger,) in raw.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
        raw.execute(f'DROP TRIGGER "{trigger}"')
    for table in older:
        columns = list(table.columns)
        raw.execute(f'INSERT INTO "{table.name}" ({", ".join(chr(34) + c.name + chr(34) for c in columns)}) '
                    f'VALUES ({", ".join("?" * len(columns))})', [1] * len(columns))
    raw.commit()

    def dump():
        held = {}
        for (name, sql) in raw.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall():
            if name not in new:
                held[name] = (sql, raw.execute(f'SELECT * FROM "{name}"').fetchall())
        return held
    kept = dump()
    assert len(kept) > 50 and all(rows for name, (_, rows) in kept.items() if not name.startswith("sqlite_"))
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(settings, "db_schema_managed_by_migrator", False)
    asyncio.run(database.create_tables())
    asyncio.run(database.create_tables())
    assert dump() == kept
    assert {n for (n,) in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")} >= new
    assert raw.execute("SELECT count(*) FROM open_sessions").fetchone() == (0,)


# ── Who may see it ──────────────────────────────────────────────────────────

def test_the_list_says_name_device_and_times_and_no_ids(bede):
    adult = bede.login()
    bede.child()
    rows = bede.c.get("/admin/sessions", headers=adult).json()
    assert [(r["role"], r["name"], r["device"], r["this_device"]) for r in rows] == [
        ("parent", None, "ipad", True), ("child", ONE, "ipad", False)]
    assert set(rows[0]) == {"role", "name", "device", "since", "until", "this_device"}
    assert rows[1]["since"] < rows[1]["until"]


def test_a_child_is_refused_the_list_and_the_maintenance_state(bede):
    child = bede.child()
    assert bede.c.get("/admin/sessions", headers=child).status_code == 403
    assert bede.c.get("/admin/sessions").status_code in (401, 403)
    guess = {**child, "X-Bede-Update": "guess"}
    assert bede.c.get(script.RUNNING_PATH, headers=guess).status_code == 404
    bede.c.post("/auth/logout", headers=child)
    bede.script("close")
    for headers in ({}, {"X-Bede-Update": "guess"}, {"X-Bede-Update": ""}):
        assert bede.c.get(script.RUNNING_PATH, headers=headers).status_code == 404


@pytest.mark.parametrize("ua, word", [
    ("Mozilla/5.0 (iPad; CPU OS 18_0)", "ipad"), ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)", "iphone"),
    ("Mozilla/5.0 (Linux; Android 15)", "android"), ("Mozilla/5.0 (X11; CrOS x86_64)", "chromebook"),
    ("Mozilla/5.0 (Windows NT 10.0)", "windows"), ("Mozilla/5.0 (Macintosh) Chrome/140", "mac"),
    ("Mozilla/5.0 (Macintosh) Safari/605", "mac_or_ipad"), ("Mozilla/5.0 (X11; Linux)", "linux"), ("", "other"),
])
def test_a_device_is_one_plain_word(ua, word):
    assert open_sessions.device_word(ua) == word


# ── Cost ────────────────────────────────────────────────────────────────────

def test_the_check_is_one_lookup_by_primary_key(bede):
    import core.database as database
    child = bede.child()
    asked = []
    listen = lambda conn, cur, sql, *a: asked.append(sql)  # noqa: E731
    event.listen(database.engine.sync_engine, "before_cursor_execute", listen)
    try:
        assert bede.valid(child) == 200
    finally:
        event.remove(database.engine.sync_engine, "before_cursor_execute", listen)
    assert len([q for q in asked if "open_sessions" in q]) == 1

    async def plan(db):
        rows = await db.execute(text("EXPLAIN QUERY PLAN SELECT sid FROM open_sessions WHERE sid = 'x'"))
        return " ".join(str(r) for r in rows)
    assert "INDEX" in bede.run(plan)
