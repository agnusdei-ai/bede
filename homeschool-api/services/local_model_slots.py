"""Turns on the household's own model server, with safety checks first.

A local model server answers a fixed number of requests at a time (Ollama:
OLLAMA_NUM_PARALLEL, 1 unless the household changed it), and queues the rest
in arrival order. With two or more children in lessons, a child's safety check
(services/moderation.py) then waits behind other children's lesson replies,
each of which can take 20 s, and its own 20 s limit runs out before the model
has even started on it. The message is then not checked, so by design it never
reaches the tutor: measured on the Mac mini (2026-12-19), with two children at
once, about one turn in six was lost this way, and more with more children.

This module is the queue instead of the server's own. Every request Bede sends
to its local model server waits here for one of `settings.local_model_slots`
turns (match the server's parallel setting; 0 turns the queue off). Safety
checks (marked with `as_check()`) are served first, then lesson replies (a
request with tools), then background work (any other request: what a math
answer showed, session summaries, profiles), in arrival order within each kind.
A background call that went ahead of lessons held the only turn for up to 38 s
in the same measurement. A safety check then waits at most for the
reply already being generated, and `held()` lets it start its own timer only
once it has its turn (moderation.classify_child_message).

The queue lives in this process only (the API runs one worker by design, see
the Dockerfile).
"""
from __future__ import annotations

import asyncio
import contextvars
import heapq
import itertools
from contextlib import asynccontextmanager, contextmanager
from typing import AsyncIterator, Iterator, List, Optional, Tuple

from core.sse_utils import queued

# Lower is served first.
CHECK = 0       # a safety check: a child's message or picture (as_check())
LESSON = 1      # a lesson reply (a request with tools)
BACKGROUND = 2  # anything else: work no child is waiting on

# Set by the safety checks themselves; a request's kind is never guessed as
# CHECK, so background work cannot jump ahead of children's lessons.
_KIND: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar("local_model_kind", default=None)

# Set while this task holds a turn, so a nested call (the adapter inside a
# safety check that already waited here) does not wait a second time.
_HOLDING: contextvars.ContextVar[bool] = contextvars.ContextVar("local_model_slot_held", default=False)


def _limit() -> int:
    from core.config import settings
    return int(getattr(settings, "local_model_slots", 0) or 0)


class _Queue:
    def __init__(self) -> None:
        self._busy = 0
        self._waiting: List[Tuple[int, int, asyncio.Future]] = []
        self._order = itertools.count()

    def _hand_on(self, limit: int) -> None:
        while self._waiting and self._busy < limit:
            _, _, fut = heapq.heappop(self._waiting)
            if fut.done():  # its waiter gave up
                continue
            self._busy += 1
            fut.set_result(True)

    async def acquire(self, priority: int, limit: int) -> None:
        if any(w[2].done() for w in self._waiting):  # drop waiters that gave up
            self._waiting = [w for w in self._waiting if not w[2].done()]
            heapq.heapify(self._waiting)
        if self._busy < limit and not self._waiting:
            self._busy += 1
            return
        fut = asyncio.get_running_loop().create_future()
        heapq.heappush(self._waiting, (priority, next(self._order), fut))
        try:
            await fut
        except BaseException:
            if fut.done() and not fut.cancelled():
                # The turn was handed over just as this waiter gave up: pass it on.
                self.release(limit)
            else:
                fut.cancel()
            raise

    def release(self, limit: int) -> None:
        self._busy = max(0, self._busy - 1)
        self._hand_on(limit)


_queue = _Queue()


@asynccontextmanager
async def turn(priority: int, wait_seconds: Optional[float] = None, when: bool = True) -> AsyncIterator[None]:
    """Hold one of the server's turns for the body. A no-op when `when` is
    false, the queue is off, or this task already holds a turn. With
    `wait_seconds`, raises asyncio.TimeoutError if no turn comes in that time."""
    limit = _limit()
    if not when or limit <= 0 or _HOLDING.get():
        yield
        return
    # Waiting here is not the model stalling (core/sse_utils.py).
    with queued():
        if wait_seconds is None:
            await _queue.acquire(priority, limit)
        else:
            await asyncio.wait_for(_queue.acquire(priority, limit), wait_seconds)
    token = _HOLDING.set(True)
    try:
        yield
    finally:
        # The turn first: a stream stepped by a new task each time
        # (pilot_authz.guarded_stream) ends in another context than it began,
        # where resetting the flag raises, and the turn was then never freed.
        _queue.release(limit)
        try:
            _HOLDING.reset(token)
        except ValueError:
            pass  # that context, and its flag, went with the earlier task


def held() -> bool:
    return _HOLDING.get()


@contextmanager
def as_check() -> Iterator[None]:
    """Mark the model calls in this block as a safety check."""
    token = _KIND.set(CHECK)
    try:
        yield
    finally:
        _KIND.reset(token)


@contextmanager
def as_lesson() -> Iterator[None]:
    """Mark a call with no tools that a child is waiting on (the verdict on
    their answer), so it is not queued behind other children as background."""
    token = _KIND.set(LESSON)
    try:
        yield
    finally:
        _KIND.reset(token)


def priority_for(request: dict) -> int:
    """A request's place in the queue: what it was marked as, else a lesson
    reply if it offers tools, else background work."""
    kind = _KIND.get()
    if kind is not None:
        return kind
    return LESSON if request.get("tools") else BACKGROUND


def local_model_is_primary() -> bool:
    """True when Bede's turns go to the household's own model server first,
    so a safety check should wait its turn here (a cloud provider has no such
    queue, and its checks must not be put in one)."""
    try:
        from core.config import settings
        from services.adapters.router import current_primary_adapter
        return current_primary_adapter(settings) == "local"
    except Exception:
        return False


def _reset_for_tests() -> None:
    global _queue
    _queue = _Queue()
