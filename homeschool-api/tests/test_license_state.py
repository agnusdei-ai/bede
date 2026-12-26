"""
core/license_state.py — the effective-license resolution that replaced the
old refuse-to-boot Settings validator, plus the LicenseGateMiddleware's
allowlist behavior. Signed against a throwaway keypair, same technique as
test_config.py's license fixtures.
"""
import base64
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

from core import license_state, licensing
from core.middleware import LicenseGateMiddleware


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign(key, *, licensee="Fam", tier="core", seats=10, expires=None, issued=None):
    payload = {
        "id": str(uuid.uuid4()), "licensee": licensee, "tier": tier,
        "seats": seats, "issued": issued or date.today().isoformat(),
        "expires": expires if isinstance(expires, str) else (expires.isoformat() if expires else None),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    signature = eddsa.new(key, "rfc8032").sign(payload_bytes)
    return f"{_b64url(payload_bytes)}.{_b64url(signature)}"


@pytest.fixture()
def keypair(monkeypatch):
    key = ECC.generate(curve="ed25519")
    monkeypatch.setattr(licensing, "PUBLIC_KEY_PEM", key.public_key().export_key(format="PEM"))
    yield key


@pytest.fixture(autouse=True)
def _reset_state():
    yield
    # Leave the module ungated for whatever test runs next.
    license_state.refresh("", None, required=False)


def test_dev_mode_never_gated():
    state = license_state.refresh("", None, required=False)
    assert state.ok and not license_state.is_gated()
    assert license_state.effective_info() is None


def test_env_license_used_when_no_db_license(keypair):
    env_key = _sign(keypair, licensee="Env Family")
    state = license_state.refresh(env_key, None, required=True)
    assert state.ok and state.source == "env"
    assert license_state.effective_info().licensee == "Env Family"


def test_db_license_wins_over_env(keypair):
    env_key = _sign(keypair, licensee="Env Family", seats=5)
    db_key = _sign(keypair, licensee="Renewed Family", seats=15)
    state = license_state.refresh(env_key, db_key, required=True)
    assert state.ok and state.source == "db"
    assert license_state.effective_info().seats == 15


def test_expired_db_license_falls_back_to_valid_env(keypair):
    env_key = _sign(keypair, licensee="Env Family")
    stale_db = _sign(keypair, licensee="Old Renewal", expires=date.today() - timedelta(days=1))
    state = license_state.refresh(env_key, stale_db, required=True)
    assert state.ok and state.source == "env"


def test_all_expired_gates_with_expiry_message(keypair):
    expired = _sign(keypair, tier="trial", expires=date.today() - timedelta(days=3))
    state = license_state.refresh(expired, None, required=True)
    assert not state.ok and license_state.is_gated()
    assert "expired" in state.problem
    # An expired license grants nothing — no seats, no enforcement identity.
    assert license_state.effective_info() is None


def test_renewal_lifts_gate_live(keypair):
    expired = _sign(keypair, expires=date.today() - timedelta(days=1))
    license_state.refresh(expired, None, required=True)
    assert license_state.is_gated()
    renewed = _sign(keypair, licensee="Renewed", expires=date.today() + timedelta(days=365))
    state = license_state.refresh(expired, renewed, required=True)
    assert state.ok and not license_state.is_gated()
    assert state.source == "db"


def test_gate_allowlist_paths():
    """The middleware's allowlist must cover exactly the fix-it-in-app
    surface: health, login (+MFA second factor), and the license endpoints."""
    allowed = ("/health", "/auth/login", "/auth/validate", "/mfa/verify", "/admin/license")
    blocked = ("/tutor/chat", "/pod/configs", "/admin/status", "/voice/transcribe", "/narration/emma/profile")
    prefixes = LicenseGateMiddleware._ALLOWED_PREFIXES
    for path in allowed:
        assert path == "/health" or any(path.startswith(p) for p in prefixes), path
    for path in blocked:
        assert not any(path.startswith(p) for p in prefixes), path


# ── Integration: the gate middleware + the in-app apply endpoint ────────────

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _gated_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(LicenseGateMiddleware)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/auth/login")
    def login():
        return {"ok": True}

    @app.get("/admin/license")
    def license_route():
        return {"ok": True}

    @app.get("/tutor/chat")
    def tutoring():
        return {"ok": True}

    return app


TIMED = {"tier": "trial", "issued": "2026-03-01T18:30:00.123Z", "expires": "2026-03-31T18:30:00.123Z"}
START = datetime(2026, 3, 1, 18, 30, 0, 123000, tzinfo=timezone.utc)


def test_a_timed_trial_ends_at_its_instant_without_a_restart(keypair, monkeypatch):
    """The licence server's 720-hour trial key (decision 70 as amended). Nothing
    refreshes the state between the two requests: the gate must notice itself."""
    key, end = _sign(keypair, **TIMED), START + timedelta(hours=720)
    now = START
    monkeypatch.setattr(licensing, "_now_utc", lambda: now)
    assert license_state.refresh(key, None, required=True).ok
    client = TestClient(_gated_app())
    now = end - timedelta(milliseconds=1)
    assert client.get("/tutor/chat").status_code == 200
    now = end
    assert client.get("/tutor/chat").status_code == 403
    assert client.get("/admin/license").status_code == 200
    assert license_state.effective_info() is None
    assert "expired" in license_state.current().problem
    assert not license_state.refresh(key, None, required=True).ok


@pytest.mark.parametrize("early,ok", [(timedelta(hours=3), True), (timedelta(days=2), False)])
def test_a_slow_clock_does_not_refuse_a_new_trial(keypair, monkeypatch, early, ok):
    now = START - early
    monkeypatch.setattr(licensing, "_now_utc", lambda: now)
    state = license_state.refresh(_sign(keypair, **TIMED), None, required=True)
    assert state.ok is ok
    assert ok or state.problem == license_state.CLOCK_PROBLEM
    now = START  # the clock is corrected; nothing is restarted or pasted again
    assert license_state.current().ok


def test_a_paid_key_takes_over_the_moment_a_trial_ends(keypair, monkeypatch):
    now = START
    monkeypatch.setattr(licensing, "_now_utc", lambda: now)
    paid = _sign(keypair, tier="core")
    assert license_state.refresh(paid, _sign(keypair, **TIMED), required=True).info.tier == "trial"
    now = START + timedelta(hours=720)
    assert license_state.current().ok and license_state.current().info.tier == "core"


def test_the_last_hours_of_a_trial_are_one_day_left(keypair, monkeypatch):
    info = licensing.verify_license(_sign(keypair, **TIMED))
    for hours, left in ((0, 30), (1, 30), (719, 1), (720, 0)):
        monkeypatch.setattr(licensing, "_now_utc", lambda h=hours: START + timedelta(hours=h))
        assert (info.days_remaining, info.is_expired) == (left, hours == 720)


def test_no_server_answer_extends_a_timed_trial(keypair, monkeypatch):
    key = _sign(keypair, **TIMED)
    monkeypatch.setattr(licensing, "_now_utc", lambda: START + timedelta(hours=721))
    report = license_state.server_report_from_payload(
        {"status": "active", "valid_until": "2099-01-01T00:00:00Z"}, key, reported_at=license_state._now())
    assert not license_state.refresh(key, None, required=True, server_report=report).ok


@pytest.mark.parametrize("expiry", ["2026-03-31T18:30:00.124Z", "2026-03-31", None])
def test_a_timed_trial_with_the_wrong_length_is_refused(keypair, expiry):
    with pytest.raises(licensing.InvalidLicenseError):
        licensing.verify_license(_sign(keypair, **{**TIMED, "expires": expiry}))


def test_gate_blocks_tutoring_but_not_the_fix_it_surface(keypair):
    expired = _sign(keypair, expires=date.today() - timedelta(days=1))
    license_state.refresh(expired, None, required=True)
    client = TestClient(_gated_app())
    assert client.get("/health").status_code == 200
    assert client.post("/auth/login").status_code == 200
    assert client.get("/admin/license").status_code == 200
    blocked = client.get("/tutor/chat")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "license_required"
    assert "expired" in blocked.json()["detail"]
    # A renewal (as POST /admin/license would apply it) lifts the gate LIVE.
    renewed = _sign(keypair, expires=date.today() + timedelta(days=365))
    license_state.refresh(expired, renewed, required=True)
    assert client.get("/tutor/chat").status_code == 200


@pytest.mark.asyncio
async def test_apply_license_endpoint_persists_and_lifts_gate(keypair, demo_db, monkeypatch):
    """Drives the REAL apply_license handler against a real (SQLite) DB:
    invalid key rejected, expired key rejected, valid key stored + gate
    lifted, and a re-apply overwrites the stored row."""
    from fastapi import HTTPException
    from core.config import settings
    from routers.admin import ApplyLicenseRequest, apply_license
    from unittest.mock import MagicMock

    monkeypatch.setattr(settings, "production", "true")
    monkeypatch.setattr(settings, "license_key", "")
    license_state.refresh("", None, required=True)
    assert license_state.is_gated()

    request = MagicMock()
    request.client.host = "127.0.0.1"
    request.headers = {}

    async with demo_db() as db:
        with pytest.raises(HTTPException) as exc_info:
            await apply_license(ApplyLicenseRequest(license_key="garbage"), request, db=db, _={})
        assert exc_info.value.status_code == 422

        expired = _sign(keypair, expires=date.today() - timedelta(days=1))
        with pytest.raises(HTTPException) as exc_info:
            await apply_license(ApplyLicenseRequest(license_key=expired), request, db=db, _={})
        assert "expired" in exc_info.value.detail
        assert license_state.is_gated()  # nothing bad was stored

        good = _sign(keypair, licensee="Renewed Family", seats=12)
        result = await apply_license(ApplyLicenseRequest(license_key=good), request, db=db, _={})
        assert result["gated"] is False
        assert result["license"]["licensee"] == "Renewed Family"
        assert not license_state.is_gated()
        assert license_state.effective_info().seats == 12

        # Upgrade re-apply overwrites the single stored row.
        bigger = _sign(keypair, licensee="Renewed Family", seats=30)
        await apply_license(ApplyLicenseRequest(license_key=bigger), request, db=db, _={})
        assert license_state.effective_info().seats == 30

        from core.database import LicenseConfig
        row = await db.get(LicenseConfig, "license")
        assert row is not None and row.license_text == bigger


@pytest.mark.asyncio
async def test_household_records_survive_expiry_reopen_and_reactivation(keypair, tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from core import student_keys
    from core.security import create_access_token
    from core.config import settings
    from core.database import Base, StudentConfig, get_db
    from core.encryption import encrypt_json, initialize_encryption, student_aad
    from routers import consent

    url = f"sqlite+aiosqlite:///{tmp_path / 'records.db'}"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine)() as db:
        await initialize_encryption(settings.master_secret, db)
        for name in ("Aster", "Birch"):
            key = await student_keys.get_or_create(db, name)
            aad = student_aad("student_configs", "config_enc", name)
            db.add(StudentConfig(student_name=name, config_enc=encrypt_json({"goal": name}, aad, key)))
        await db.commit()
    student_keys.clear_cache()
    await engine.dispose()

    engine = create_async_engine(url)

    async def sessions():
        async with async_sessionmaker(engine)() as db:
            yield db

    app = FastAPI()
    app.include_router(consent.router)
    app.add_middleware(LicenseGateMiddleware)
    app.dependency_overrides[get_db] = sessions
    audit = AsyncMock()
    monkeypatch.setattr(consent, "log_event", audit)
    expired = _sign(keypair, tier="trial", expires=date.today() - timedelta(days=1))
    paid = _sign(keypair, expires=date.today() + timedelta(days=365))
    path = "/pod/records/review"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        async def read():
            return await client.post(path, json={"student_name": "Aster"})

        license_state.refresh(expired, None, required=True)
        assert (await read()).status_code in (401, 403)
        audit.assert_not_awaited()
        for role in ("child", "demo_code", "parent"):
            token = create_access_token({"sub": role, "role": role})
            client.headers["Authorization"] = f"Bearer {token}"
            if role != "parent":
                assert (await read()).status_code in (401, 403)
                audit.assert_not_awaited()
        assert (await client.delete("/pod/configs/Aster")).status_code == 403
        assert (await client.post("/lessons")).status_code == 403
        assert (await client.post(path + "/extra")).status_code == 403
        result = await read()
        assert result.status_code == 200
        assert "no-store" in result.headers["cache-control"]
        assert "Birch" not in result.text
        assert result.json()["tables"]["student_config"][0]["config_enc"] == {"goal": "Aster"}
        audit.assert_awaited_once()
        for flag, value in (("bede_location_id", "campus"), ("educator_pilot_enabled", True)):
            with monkeypatch.context() as m:
                m.setattr(settings, flag, value)
                assert (await read()).status_code == 403
        for invalid in ("", "invalid"):
            license_state.refresh(invalid, None, required=True)
            assert (await read()).status_code == 403
        stale = license_state.server_report_from_payload(
            {"status": "active"}, paid,
            reported_at=license_state._now() - timedelta(days=license_state.SERVER_GRACE_DAYS + 1),
        )
        for report in (None, stale, license_state.server_report_from_payload({"status": "revoked"}, paid), None):
            state = license_state.refresh(expired, paid, required=True, server_report=report)
            assert state.ok == (report is None)
            assert (await read()).json() == result.json()
    await engine.dispose()
