"""Whether the Ollama on this computer has the security fixes Bede expects.

Bede uses the family's own Ollama, so an old copy stays old until someone
updates it. Versions from 0.14.3 up to 0.35.0 let anyone who can reach Ollama
write files outside its model folder (CVE-2026-103663), and older ones have
further flaws. This asks Ollama which version it is and remembers the answer
for GET /admin/status, where Setup shows an adult a plain notice.

It only tells. Nothing here stops a lesson, refuses a model or updates
anything: an outdated Ollama still teaches, and it listens only on this
computer by default. A server that is not Ollama, or one whose version cannot
be read, gets no notice.

MINIMUM is repeated in packaging/unix/install.sh, packaging/bundle/
model-readiness.sh and packaging/windows/Setup-Bede.ps1;
tests/test_ollama_version.py keeps the four the same.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Optional

import httpx

from services.adapters.ollama_context import server_root

log = logging.getLogger("bede.ollama_version")

MINIMUM = "0.35.0"
CHECK_EVERY_SECONDS = 60 * 60.0
_VERSION = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})(-rc\d+)?(?:[-+][0-9A-Za-z.+-]*)?$")

_report: Optional[dict] = None
_last_check: Optional[float] = None


def is_outdated(version: str) -> Optional[bool]:
    """True or False, or None when the text is not a released version. A
    release candidate of MINIMUM came before the fix, so it counts as older.
    0.0.0 is what a copy built from source reports, which says nothing."""
    match = _VERSION.match((version or "").strip())
    if not match:
        return None
    parts = tuple(int(n) for n in match.groups()[:3])
    if parts == (0, 0, 0):
        return None
    minimum = tuple(int(n) for n in MINIMUM.split("."))
    return parts < minimum or (parts == minimum and bool(match.group(4)))


def current() -> Optional[dict]:
    """For GET /admin/status; None when there is nothing to say."""
    return _report


async def refresh(settings: Any, http: Optional[httpx.AsyncClient] = None) -> Optional[dict]:
    """Ask the local model server its version. Never raises."""
    global _report
    base_url = getattr(settings, "local_llm_base_url", "") or ""
    if not base_url:
        _report = None
        return None
    client = http or httpx.AsyncClient(
        timeout=httpx.Timeout(5.0), trust_env=False, follow_redirects=False,
        proxy=getattr(settings, "bede_egress_proxy", "") or None,
    )
    try:
        resp = await client.get(f"{server_root(base_url)}/api/version")
        body = resp.json() if resp.status_code == 200 else None
        version = body.get("version") if isinstance(body, dict) else None
    except Exception as exc:  # noqa: BLE001 - asked again next hour
        log.debug("Could not read the model server's version (%s)", type(exc).__name__)
        return _report
    finally:
        if http is None:
            await client.aclose()
    outdated = is_outdated(version) if isinstance(version, str) else None
    before = _report
    _report = None if outdated is None else {
        "installed": version.strip()[:40], "minimum": MINIMUM, "update_needed": outdated}
    if outdated and before != _report:
        log.warning("Ollama %s is older than %s, which has security fixes. Lessons continue; please update Ollama.",
                    _report["installed"], MINIMUM)
    return _report


async def refresh_if_due(settings: Any = None) -> None:
    """Called by services/model_readiness.run after the model answers."""
    global _last_check
    now = time.monotonic()
    if _last_check is not None and now - _last_check < CHECK_EVERY_SECONDS:
        return
    _last_check = now
    if settings is None:
        from core.config import settings as _settings
        settings = _settings
    await refresh(settings)


def _reset_for_tests() -> None:
    global _report, _last_check
    _report, _last_check = None, None
