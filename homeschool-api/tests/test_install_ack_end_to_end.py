"""The installer and the API agree on the install-time acknowledgement.

The installer tests prove setup.sh writes sha256(notice bytes); the API tests
prove core/consent.py accepts a hash equal to notice_hash(). Neither proves the
two are the SAME value, which is the only thing that matters to a family: if
they drift, every fresh install silently gets no consent and tutoring is
refused. This runs the REAL setup.sh, reads the .env it produced, and hands
exactly those values to the API's validator.
"""
import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
import sys as _sys_q
_sys_q.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "setup_wizard"))
import qualified_for_tests as _qft  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
NOTICE = ROOT / "homeschool-api" / "data" / "consent_notice.txt"


@pytest.fixture(autouse=True)
def _self_hosted_install_ack_environment(monkeypatch):
    from core.config import settings

    monkeypatch.setattr(settings, "demo_pin", "")


# provider 1, api key, local db (default), parent password, child pin, licence
ANSWERS = "\n\nparentpass123\n805274199\nlicense-value\n"


def _install(tmp_path: Path) -> dict:
    shutil.copy(ROOT / "setup.sh", tmp_path / "setup.sh")
    (tmp_path / "homeschool-api" / "data").mkdir(parents=True)
    shutil.copy(NOTICE, tmp_path / "homeschool-api" / "data" / "consent_notice.txt")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    _qft.write_stubs(stubs)
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"}
    result = subprocess.run(
        ["bash", "setup.sh", "--accept-consent-notice"],
        cwd=tmp_path, input=ANSWERS, text=True, capture_output=True, env=env, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    values = {}
    for line in (tmp_path / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def test_the_installers_acknowledgement_is_valid_to_the_api(tmp_path):
    from core import consent
    from core.config import settings

    env = _install(tmp_path)
    assert env["CONSENT_INSTALL_ACK_HASH"] == consent.notice_hash()

    with patch.object(settings, "consent_install_ack_hash", env["CONSENT_INSTALL_ACK_HASH"]), \
         patch.object(settings, "consent_install_ack_at", env["CONSENT_INSTALL_ACK_AT"]):
        assert consent.install_ack_time() is not None


def test_an_edited_notice_invalidates_the_installers_acknowledgement(tmp_path):
    """A notice changed after install is a new notice: the old ack must not count."""
    from core import consent
    from core.config import settings

    env = _install(tmp_path)
    with patch.object(settings, "consent_install_ack_hash", env["CONSENT_INSTALL_ACK_HASH"]), \
         patch.object(settings, "consent_install_ack_at", env["CONSENT_INSTALL_ACK_AT"]), \
         patch.object(consent, "notice_hash", return_value="0" * 64):
        assert consent.install_ack_time() is None
