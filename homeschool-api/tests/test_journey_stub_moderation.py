"""The journey stub's moderation answers, through the real classifier.

The normal journey's safety check must pass by design, not by chance: the
stub used to answer moderation after 0.5-3.0 s, which overlaps the
classifier's 3-second limit, so a share of normal journeys failed their
safety check (#1019, macOS mobile job 146108016774). Moderation now has its
own delay (STUB_MODERATION_DELAY_S, default 0.05-0.5 s).

Controlled failures are separate and explicit: a draft carrying a marker the
journey planned in <out>/ctl/moderation-plan.json gets a timeout, an error or
malformed text, and only that draft. Each mode is driven here through the
real services.moderation.classify_child_message and the real
OpenAICompatibleClient, under the real 3-second limit, so each failure is
shown to fail closed and the normal answer is shown to arrive in time.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.config import settings
from services import moderation

STUB = Path(__file__).resolve().parents[2] / "scripts" / "qualification" / "browser_journeys" / "model_stub.py"
LIMIT = 3.0


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def stub(tmp_path, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    (tmp_path / "ctl").mkdir()
    port = _free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith("STUB_")}
    proc = subprocess.Popen([sys.executable, str(STUB), str(port), str(tmp_path)], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    from services import ai_service
    from services.adapters.openai_compatible_adapter import OpenAICompatibleClient

    client = OpenAICompatibleClient(base_url=f"http://127.0.0.1:{port}/v1", model="sample-stub")
    monkeypatch.setattr(ai_service, "_client", client)
    monkeypatch.setattr(settings, "moderation_timeout_seconds", LIMIT)

    async def _no_usage(**_k):
        return None

    from core import api_usage
    monkeypatch.setattr(api_usage, "record_usage", _no_usage)
    yield tmp_path
    proc.terminate()
    proc.wait(timeout=5)


def _plan(out: Path, marker: str, mode: str, remaining: int) -> None:
    (out / "ctl" / "moderation-plan.json").write_text(json.dumps({marker: {"mode": mode, "remaining": remaining}}))


def _log(out: Path) -> list:
    f = out / "stub.jsonl"
    return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


@pytest.mark.asyncio
async def test_a_normal_check_is_classified_well_inside_the_limit(stub):
    seconds = []
    for _ in range(8):
        started = time.monotonic()
        result = await moderation.classify_child_message("I put the dog part in the middle.")
        seconds.append(time.monotonic() - started)
        assert result["status"] == moderation.CLASSIFIED
    # The stub's own delay is at most 0.5 s; the margin below the limit is
    # what makes a normal journey deterministic. The margin allows for a busy
    # CI runner (a 1.7 s first call failed a 1.0 s bound on #1019's api-tests).
    assert max(seconds) < LIMIT - 0.5, seconds


@pytest.mark.asyncio
@pytest.mark.parametrize("mode, reason", [
    ("timeout", moderation.REASON_TIMEOUT),
    ("error", moderation.REASON_ERROR),
    ("malformed", moderation.REASON_MALFORMED),
])
async def test_a_planned_failure_fails_closed_and_only_for_the_marked_draft(stub, mode, reason):
    _plan(stub, "The hen laid one brown egg.", mode, 99)
    marked = await moderation.classify_child_message("A fox lived by the wood. The hen laid one brown egg.")
    assert marked["status"] == moderation.UNAVAILABLE and marked["reason"] == reason
    assert moderation.is_unchecked(marked) and marked["should_block"] is True
    # Another child's text at the same moment is not affected.
    other = await moderation.classify_child_message("Is 7 times 8 fifty-six?")
    assert other["status"] == moderation.CLASSIFIED
    planned = [e for e in _log(stub) if e.get("plan_key") == "The hen laid one brown egg."]
    assert planned and all(e["kind"].startswith(f"moderation-{mode}") for e in planned)


@pytest.mark.asyncio
async def test_a_one_time_failure_then_a_deliberate_retry_is_checked_again(stub):
    marker = "The rooster crowed twice."
    _plan(stub, marker, "timeout", 1)
    first = await moderation.classify_child_message(f"Morning came. {marker}")
    second = await moderation.classify_child_message(f"Morning came. {marker}")
    assert first["status"] == moderation.UNAVAILABLE and first["reason"] == moderation.REASON_TIMEOUT
    assert second["status"] == moderation.CLASSIFIED
    kinds = [e["kind"].removesuffix("-cancelled") for e in _log(stub) if e.get("plan_key") == marker]
    assert kinds == ["moderation-timeout", "moderation"], kinds  # the first failure stays on the record


def test_the_capacity_run_keeps_its_own_moderation_delay():
    source = (STUB.parents[1] / "capacity" / "run_capacity.py").read_text()
    assert 'STUB_MODERATION_DELAY_S=stub_cfg.get("moderation_delay_s", stub_cfg["nonstream_delay_s"])' in source


def test_the_normal_journey_never_asks_past_a_refusal():
    journeys = (STUB.parent / "journeys.cjs").read_text()
    helper = journeys[journeys.index("async function askForEssayNote"):journeys.index("function planModerationFailure")]
    assert helper.count("ask.click()") == 1, "the normal note is asked for once"
    assert "throw new Error" in helper
    for check in ("essay_persistent_check_failure_releases_nothing", "essay_deliberate_retry_is_checked_again"):
        assert journeys.count(f"'{check}'") >= 2, check  # checked, and listed as expected
