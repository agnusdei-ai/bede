"""
Shared helper for every SSE-streaming router (tutor, sandbox) — guards
against an upstream stall (a hung Anthropic API call, a network
black-hole) leaving a stream open with no more bytes ever coming. Without
this, the browser's own reader.read() on the other end waits forever with
no client-side timeout of its own either, so the UI's send button spins
indefinitely with no way to recover short of reloading the page.
"""

import asyncio
import contextvars
import logging
from contextlib import contextmanager
from typing import AsyncIterator, Iterator, Optional, TypeVar

log = logging.getLogger(__name__)

_T = TypeVar("_T")

# How long a single "step" of a stream (the gap between one SSE chunk and
# the next) may take before this gives up on it. Generous relative to
# these models' normal per-chunk latency, but short enough that a real
# stall surfaces as a recoverable error well within the range of "the
# child gave up waiting."
#
# It measures the MODEL being silent. Time this turn spends waiting for
# Bede's own model slot (services/local_model_slots.py, or the lesson gate)
# is Bede holding the request back, not the model stalling, so it is not
# counted here (queued()); it has its own bound below.
STREAM_STALL_TIMEOUT_SECONDS = 45.0

# The most one turn may wait for a model slot, all its waits added together
# (a turn with tool rounds queues once per round). Four children on one slot
# means up to three replies ahead, each up to about 40 s on the sold Mac mini.
STREAM_QUEUE_TIMEOUT_SECONDS = 120.0

# The most one turn may take from start to end, waiting and every tool round
# included, whatever keeps resetting the step clock.
STREAM_TURN_TIMEOUT_SECONDS = 240.0

_BUSY = {
    "en": "Bede is busy helping others right now. Please send that again in a moment.",
    "es": "Bede está ayudando a otros en este momento. Vuelve a enviarlo en un momento.",
}


def busy_message(locale: str = "en") -> str:
    return _BUSY.get(locale, _BUSY["en"])


class StallTimeout(asyncio.TimeoutError):
    """The model produced nothing for the whole step budget."""
    cause = "stall"


class TurnLimitTimeout(StallTimeout):
    """The turn ran past its overall limit."""
    cause = "turn_limit"


class QueueWaitTimeout(asyncio.TimeoutError):
    """No model slot came free in time. Bede was busy; the model did not fail."""
    cause = "queue"


class _Clock:
    """One stream's budgets. `timeout` is the running step's asyncio.Timeout."""

    def __init__(self, step: float, queue: float, turn: float) -> None:
        self._now = asyncio.get_running_loop().time
        self.step = step
        self.queue_left = queue
        self.turn_ends = self._now() + turn
        self.timeout: Optional[asyncio.Timeout] = None
        self.task: Optional[asyncio.Task] = None
        self.step_left = step
        self.since = 0.0
        self.waiting_since: Optional[float] = None

    def start_step(self) -> None:
        self.step_left, self.since, self.waiting_since = self.step, self._now(), None
        self.task = asyncio.current_task()

    def deadline(self) -> float:
        if self.waiting_since is not None:
            return min(self.turn_ends, self.waiting_since + self.queue_left)
        return min(self.turn_ends, self.since + self.step_left)

    def _running(self) -> bool:
        # Only the task running the step: background work it started inherits
        # this clock and must not stop it.
        return (self.timeout is not None and not self.timeout.expired()
                and self.task is asyncio.current_task())

    def pause(self) -> bool:
        if not self._running() or self.waiting_since is not None:
            return False
        self.waiting_since = self._now()
        self.step_left -= self.waiting_since - self.since
        self.timeout.reschedule(self.deadline())
        return True

    def resume(self, charge: bool = True) -> None:
        if not self._running():
            return  # expired while waiting: waiting_since says why
        self.since = self._now()
        if charge:
            self.queue_left -= self.since - self.waiting_since
        self.waiting_since = None
        self.timeout.reschedule(self.deadline())


_CLOCK: contextvars.ContextVar[Optional[_Clock]] = contextvars.ContextVar("stream_clock", default=None)


@contextmanager
def queued() -> Iterator[None]:
    """Mark the block as waiting for one of Bede's own model slots. Outside a
    with_stall_timeout step it does nothing."""
    clock = _CLOCK.get()
    paused = clock is not None and clock.pause()
    try:
        yield
    finally:
        if paused:
            clock.resume()


@contextmanager
def not_stalling() -> Iterator[None]:
    """Mark the block as a bounded step of Bede's own that comes before the
    reply (services/answer_judge.py). It is neither the model stalling nor
    time spent queued for the reply. The block must have its own time limit;
    the turn's overall limit still applies."""
    clock = _CLOCK.get()
    paused = clock is not None and clock.pause()
    try:
        yield
    finally:
        if paused:
            clock.resume(charge=False)


async def with_stall_timeout(
    agen: AsyncIterator[_T],
    timeout_seconds: float = STREAM_STALL_TIMEOUT_SECONDS,
    queue_timeout_seconds: Optional[float] = None,
    turn_timeout_seconds: Optional[float] = None,
) -> AsyncIterator[_T]:
    """Wraps any async generator so that it cannot hang forever. Raises an
    asyncio.TimeoutError subclass when its NEXT item takes longer than
    timeout_seconds, not counting time queued for a model slot (StallTimeout),
    when the queued time adds up past queue_timeout_seconds (QueueWaitTimeout),
    or when the whole stream passes turn_timeout_seconds (TurnLimitTimeout).
    The step budget resets on every item actually produced, so a
    slow-but-steady stream is not a stall."""
    it = agen.__aiter__()
    clock = _Clock(
        timeout_seconds,
        STREAM_QUEUE_TIMEOUT_SECONDS if queue_timeout_seconds is None else queue_timeout_seconds,
        STREAM_TURN_TIMEOUT_SECONDS if turn_timeout_seconds is None else turn_timeout_seconds,
    )
    while True:
        clock.start_step()
        token = _CLOCK.set(clock)
        try:
            async with asyncio.timeout_at(clock.deadline()) as cm:
                clock.timeout = cm
                item = await it.__anext__()
        except StopAsyncIteration:
            return
        except TimeoutError as exc:
            if not cm.expired():
                raise  # the stream's own timeout, not one of these budgets
            if clock.waiting_since is not None:
                raise QueueWaitTimeout() from exc
            if asyncio.get_running_loop().time() >= clock.turn_ends:
                raise TurnLimitTimeout() from exc
            raise StallTimeout() from exc
        finally:
            clock.timeout = None
            _CLOCK.reset(token)
        yield item
