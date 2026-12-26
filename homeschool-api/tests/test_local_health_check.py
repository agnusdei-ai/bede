"""
main.py's _periodic_local_health_check, the background loop behind model
readiness (services/model_readiness.py, tests/test_model_readiness.py).

It used to ping the local model every 10 minutes and only write an audit
event, so nothing an adult looked at changed while lessons failed. These
tests pin what it does now: the loop is model_readiness.run(), it alerts
through the same AI_BACKEND_FAILURE event (with a reason code), it never
dies on a failed check, and it rechecks quickly while the model is down.

asyncio.sleep is replaced by a fake that raises CancelledError after a fixed
number of calls, so the `while True` body runs a known number of times
without waiting and without leaving a task running.
"""
import asyncio

import pytest

import main
from core.audit import AuditEvent
from services import model_readiness

pytestmark = pytest.mark.asyncio


def _sleep_then_cancel(n_calls: int):
    calls = []

    async def _fake_sleep(seconds):
        calls.append(seconds)
        if len(calls) > n_calls:
            raise asyncio.CancelledError()

    return _fake_sleep, calls


@pytest.fixture(autouse=True)
def _fresh_state():
    model_readiness._reset_for_tests()
    yield
    model_readiness._reset_for_tests()


def _probe_returning(*answers):
    seq = list(answers)

    async def _probe(_settings):
        value = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(value, Exception):
            raise value
        return value

    return _probe


async def _run(monkeypatch, probe, n_sleeps):
    fake_sleep, calls = _sleep_then_cancel(n_sleeps)
    monkeypatch.setattr(model_readiness.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(model_readiness, "_probe", probe)
    # These tests pin the event and its cadence; the startup grace period
    # (ALERT_AFTER_SECONDS) has its own test in test_model_readiness.py.
    monkeypatch.setattr(model_readiness, "ALERT_AFTER_SECONDS", 0.0)
    logged = []

    async def _fake_log_event(event, **kwargs):
        logged.append((event, kwargs))

    monkeypatch.setattr("core.audit.log_event", _fake_log_event)
    with pytest.raises(asyncio.CancelledError):
        await main._periodic_local_health_check()
    return calls, logged


async def test_logs_ai_backend_failure_with_a_reason_when_the_model_stops_answering(monkeypatch):
    probe = _probe_returning((model_readiness.NOT_READY, "model_server_unreachable"))
    calls, logged = await _run(monkeypatch, probe, 1)
    # Checked at once, then rechecked soon, not in ten minutes.
    assert calls[0] == model_readiness.RETRY_SECONDS[0]
    assert logged == [(AuditEvent.AI_BACKEND_FAILURE, {
        "success": False,
        "detail": "cause=health_check adapter=local reason=model_server_unreachable",
    })]
    assert model_readiness.current().state == model_readiness.NOT_READY


async def test_no_log_when_the_model_is_ready(monkeypatch):
    calls, logged = await _run(monkeypatch, _probe_returning((model_readiness.READY, None)), 1)
    assert logged == []
    assert calls[0] == model_readiness.READY_INTERVAL_SECONDS
    assert model_readiness.current().state == model_readiness.READY


async def test_no_log_when_the_model_is_a_cloud_provider(monkeypatch):
    calls, logged = await _run(monkeypatch, _probe_returning((model_readiness.NOT_CHECKED, None)), 1)
    assert logged == []
    assert model_readiness.current().state == model_readiness.NOT_CHECKED


async def test_survives_an_exception_from_the_check_and_keeps_looping(monkeypatch):
    calls, logged = await _run(monkeypatch, _probe_returning(RuntimeError("boom")), 3)
    assert len(calls) == 4
    assert model_readiness.current().reason == "check_failed"
    # One alert for the outage, not one per check.
    assert len(logged) == 1


async def test_alerts_once_per_outage_window_not_on_every_check(monkeypatch):
    calls, logged = await _run(
        monkeypatch, _probe_returning((model_readiness.NOT_READY, "model_server_timeout")), 6)
    assert len(logged) == 1
