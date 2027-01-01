"""A license key is accepted with or without a leading ``LICENSE_KEY=``.

Welcome emails before 1.0 told families to "paste the whole line, including
the LICENSE_KEY= prefix", and both places a family pastes a key refused that
line: the setup wizard's preflight called it unreadable, and Parent Setup's
POST /admin/license failed signature verification. The same key is accepted
in either form; what is stored is always the bare key. Signed against a
throwaway keypair, as tests/test_license_state.py does.
"""

import base64
import importlib.util
import json
import sys
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

from core import license_heartbeat, license_state, licensing
from routers import admin

ROOT = Path(__file__).resolve().parents[2]


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign(key) -> str:
    payload = {
        "id": str(uuid.uuid4()), "licensee": "Fam", "tier": "trial", "seats": 6,
        "issued": date.today().isoformat(), "expires": None,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    signature = eddsa.new(key, "rfc8032").sign(payload_bytes)
    return f"{_b64url(payload_bytes)}.{_b64url(signature)}"


@pytest.fixture()
def keypair(monkeypatch):
    key = ECC.generate(curve="ed25519")
    monkeypatch.setattr(licensing, "PUBLIC_KEY_PEM", key.public_key().export_key(format="PEM"))
    yield key
    license_state.refresh("", None, required=False)


def _wizard():
    sys.path.insert(0, str(ROOT / "homeschool-api"))
    spec = importlib.util.spec_from_file_location("wizard_under_test", ROOT / "scripts/setup_wizard/wizard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Db:
    def __init__(self):
        self.added = []

    async def get(self, *_):
        return None

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        return None


async def _apply(monkeypatch, pasted: str) -> str:
    async def _no_report(_db):
        return None

    async def _no_log(*_a, **_k):
        return None

    monkeypatch.setattr(license_heartbeat, "read_cached_report", _no_report)
    monkeypatch.setattr(license_heartbeat, "kick", lambda: None)
    monkeypatch.setattr(admin, "log_event", _no_log)
    monkeypatch.setattr(admin, "audit_from_request", lambda _r: {})
    db = _Db()
    await admin.apply_license(SimpleNamespace(license_key=pasted), None, db, {})
    assert len(db.added) == 1
    return db.added[0].license_text


@pytest.mark.parametrize("form", ["{k}", "LICENSE_KEY={k}", "  LICENSE_KEY={k}\n"])
@pytest.mark.asyncio
async def test_parent_setup_accepts_the_key_with_or_without_the_prefix(monkeypatch, keypair, form):
    key = _sign(keypair)
    assert await _apply(monkeypatch, form.format(k=key)) == key


@pytest.mark.parametrize("form", ["{k}", "LICENSE_KEY={k}", "  LICENSE_KEY={k}\n"])
def test_the_wizard_accepts_the_key_with_or_without_the_prefix(keypair, form):
    wizard = _wizard()
    key = _sign(keypair)
    assert wizard.normalize_license_key(form.format(k=key)) == key
    assert wizard.license_preflight_error(form.format(k=key), "homeschool", "") == ""


def test_an_altered_key_is_still_refused_in_parent_setup(monkeypatch, keypair):
    key = _sign(keypair)
    payload, signature = key.split(".")
    altered = payload[:-2] + ("AA" if payload[-2:] != "AA" else "BB") + "." + signature
    import asyncio
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as refused:
        asyncio.run(_apply(monkeypatch, "LICENSE_KEY=" + altered))
    assert refused.value.status_code == 422


def test_setup_reads_every_kind_of_key_the_app_accepts(monkeypatch):
    """Setup once refused every trial key the license server makes: those end
    at an instant, and setup read only a date, so a family pasting a good key
    was told it could not be read."""
    from datetime import date, datetime, timedelta, timezone
    import base64
    import json

    from Crypto.PublicKey import ECC
    from Crypto.Signature import eddsa

    from core import licensing

    wizard = _wizard()
    signer = ECC.generate(curve="ed25519")
    monkeypatch.setattr(licensing, "PUBLIC_KEY_PEM", signer.public_key().export_key(format="PEM"))

    def made(tier, issued, expires):
        text = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
        payload = json.dumps({"id": "s", "licensee": "Sample", "tier": tier, "seats": 6,
                              "issued": issued, "expires": expires}).encode()
        return f"{text(payload)}.{text(eddsa.new(signer, 'rfc8032').sign(payload))}"

    def instant(at):  # exactly JavaScript's toISOString(), which is what the license server signs
        return at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond // 1000:03d}Z"

    now, term = datetime.now(timezone.utc), timedelta(hours=720)
    good = [made("trial", instant(now), instant(now + term)),
            made("trial", str(date.today()), str(date.today() + timedelta(days=30))),
            made("core", str(date.today()), None)]
    for given in good:
        assert not licensing.verify_license(given).is_expired
        assert wizard.license_preflight_error(given, "homeschool", "") == ""
    ended = made("trial", instant(now - term - timedelta(minutes=1)), instant(now - timedelta(minutes=1)))
    assert licensing.verify_license(ended).is_expired
    assert "expired on" in wizard.license_preflight_error(ended, "homeschool", "")
