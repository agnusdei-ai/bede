"""
core/credential_hash.py — the one-way PBKDF2-HMAC-SHA256 hashing used for
verify-only secrets (the parent password override, the recovery code).
"""
from core.credential_hash import hash_secret, verify_secret


def test_verify_secret_accepts_the_correct_value():
    digest, salt = hash_secret("a-strong-password")
    assert verify_secret("a-strong-password", digest, salt) is True


def test_verify_secret_rejects_the_wrong_value():
    digest, salt = hash_secret("a-strong-password")
    assert verify_secret("a-different-password", digest, salt) is False


def test_hash_is_salted_differently_each_time():
    digest1, salt1 = hash_secret("same-secret")
    digest2, salt2 = hash_secret("same-secret")
    assert salt1 != salt2
    assert digest1 != digest2
    # Both still verify correctly against their own salt.
    assert verify_secret("same-secret", digest1, salt1) is True
    assert verify_secret("same-secret", digest2, salt2) is True


def test_verify_secret_rejects_a_hash_produced_with_a_different_salt():
    digest, _ = hash_secret("a-strong-password")
    _, other_salt = hash_secret("unrelated")
    assert verify_secret("a-strong-password", digest, other_salt) is False


# ── The slow verify runs off the event loop ─────────────────────────────────

import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import core.credential_hash as credential_hash


class _FakeDb:
    def __init__(self, row):
        self.row = row

    async def get(self, _model, _key):
        return self.row

    async def commit(self):
        return None


@pytest.fixture
def verify_threads(monkeypatch):
    """Records which thread each real verify ran on."""
    threads = []
    real = credential_hash.verify_secret

    def recording(secret, stored_hash, salt):
        threads.append(threading.current_thread())
        return real(secret, stored_hash, salt)

    monkeypatch.setattr(credential_hash, "verify_secret", recording)
    return threads


def _row(secret: str):
    digest, salt = hash_secret(secret)
    return SimpleNamespace(hash=digest, salt=salt, pin_hash=digest, pin_salt=salt,
                           failure_count=0, locked_until=None, last_failure_at=None)


@pytest.mark.asyncio
async def test_every_async_verify_runs_in_a_worker_thread(verify_threads):
    from core import child_pin
    from core.parent_credential import verify_parent_password
    from services import parent_recovery

    loop_thread = threading.current_thread()
    assert await verify_parent_password(_FakeDb(_row("a-strong-password")), "a-strong-password") is True
    assert await child_pin.check(_FakeDb(None), _row("482917"), "482917") is True
    locked = _row("482917")
    locked.locked_until = datetime(2999, 1, 1, tzinfo=timezone.utc)
    assert await child_pin.check(_FakeDb(None), locked, "482917") is False  # a lock still pays for the hash
    await child_pin.burn_dummy_verify("000000")
    assert await parent_recovery.verify_recovery_code(_FakeDb(_row("ABCD-EFGH")), "abcd-efgh") is True
    assert await parent_recovery.verify_recovery_pin(_FakeDb(_row("739204")), "739204") is True

    assert len(verify_threads) == 6
    assert all(t is not loop_thread for t in verify_threads)
