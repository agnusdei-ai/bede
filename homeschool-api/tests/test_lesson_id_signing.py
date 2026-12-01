"""
Map practice and K-2 practice sign their lesson ids through one module,
core/lesson_id.py. The ids must be byte-identical to what each router minted
before the two copies were merged, or every lesson a child has open would
404 on its next answer after an update.
"""
import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import pytest

from core import lesson_id as lesson_signing
from core.config import settings
from routers import k2_practice, map_practice


def _old_mac(prefix: str, student: str, body: str) -> str:
    """The formula both routers carried before, byte for byte."""
    msg = f"{prefix}|{student}|{body}".encode()
    return hmac.new(settings.secret_key.encode(), msg, hashlib.sha256).hexdigest()[:20]


@pytest.mark.parametrize("student,body", [
    ("Ada", "K-0-12345-20261130"),
    ("Sam Ortiz", "1-2-99-20261129-1"),
    ("Ñandú", "2-4-7-20261130-0"),
])
def test_router_macs_are_byte_identical_to_the_old_formula(student, body):
    assert map_practice._mac(student, body) == _old_mac("map-practice", student, body)
    for area in ("phonics", "math", "handwriting"):
        assert k2_practice._mac(student, body, area) == _old_mac(f"k2-practice-{area}", student, body)


def test_each_area_still_signs_under_its_own_prefix():
    body = "K-0-1-20261130-1"
    macs = {map_practice._mac("Ada", body)} | {
        k2_practice._mac("Ada", body, area) for area in ("phonics", "math", "handwriting")
    }
    assert len(macs) == 4


def test_valid_days_are_today_and_yesterday_utc():
    now = datetime(2026, 11, 30, 0, 5, tzinfo=timezone.utc)
    assert lesson_signing.valid_days(now) == {"20261130", "20261129"}


@pytest.mark.parametrize("router", [map_practice, k2_practice])
def test_both_routers_sign_and_date_through_the_shared_module(router, monkeypatch):
    """Invocation guard: the routers call core/lesson_id.py, not a copy."""
    calls = []
    real = lesson_signing.lesson_mac

    def spy(prefix, student, body):
        calls.append(prefix)
        return real(prefix, student, body)

    monkeypatch.setattr(lesson_signing, "lesson_mac", spy)
    fixed = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(lesson_signing, "utc_now", lambda: fixed)
    if router is map_practice:
        level = map_practice.maps.LEVELS[0]
        skill = map_practice.maps.SKILLS[level][0]
        minted = map_practice.mint_lesson_id("Ada", level, skill, 42)
        assert map_practice.read_lesson_id("Ada", minted) == (level, skill, 42)
    else:
        level = k2_practice.phonics.LEVELS[0]
        domain = k2_practice.phonics.DOMAINS[0]
        minted = k2_practice.mint_lesson_id("Ada", level, domain, 42)
        assert k2_practice.read_lesson_id("Ada", minted) == (level, domain, 42, True)
    assert "20261130" in minted
    assert len(calls) == 2  # mint and read

    stale = fixed + timedelta(days=2)
    monkeypatch.setattr(lesson_signing, "utc_now", lambda: stale)
    with pytest.raises(Exception):
        router.read_lesson_id("Ada", minted)
