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

**Stepping aside.** Waiting last is not enough for work that has already
started: the private note on what a math answer showed held the only turn for
15 s while another child waited 12 s for it (2026-12-28). `stepping_aside()` drops
such a call when a child's check or reply is waiting and starts it again
afterwards, from the same words and in its old place in line, so notes are
still written, whole and in order. It does this for at most
`settings.local_model_step_aside_seconds`; after that the call waits its turn
like a lesson reply and is not dropped again.

The queue lives in this process only (the API runs one worker by design, see
the Dockerfile).
"""
from __future__ import annotations

import asyncio
import contextvars
import heapq
import itertools
import time
from contextlib import asynccontextmanager, contextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Iterator, List, Optional, Set, Tuple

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
        self._child_waits: Set[asyncio.Event] = set()

    def place(self) -> int:
        """A place in line, to keep across several waits."""
        return next(self._order)

    def _child_waiting(self) -> bool:
        return any(p < BACKGROUND and not fut.done() for p, _, fut in self._waiting)

    @contextmanager
    def child_waits(self) -> Iterator[asyncio.Event]:
        """An event set once a safety check or a lesson reply waits for a turn."""
        event = asyncio.Event()
        if self._child_waiting():
            event.set()
        self._child_waits.add(event)
        try:
            yield event
        finally:
            self._child_waits.discard(event)

    def _hand_on(self, limit: int) -> None:
        while self._waiting and self._busy < limit:
            _, _, fut = heapq.heappop(self._waiting)
            if fut.done():  # its waiter gave up
                continue
            self._busy += 1
            fut.set_result(True)

    async def acquire(self, priority: int, limit: int, place: Optional[int] = None) -> None:
        if any(w[2].done() for w in self._waiting):  # drop waiters that gave up
            self._waiting = [w for w in self._waiting if not w[2].done()]
            heapq.heapify(self._waiting)
        if self._busy < limit and not self._waiting:
            self._busy += 1
            return
        fut = asyncio.get_running_loop().create_future()
        heapq.heappush(self._waiting, (priority, self.place() if place is None else place, fut))
        if priority < BACKGROUND:
            for event in self._child_waits:
                event.set()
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
async def turn(priority: int, wait_seconds: Optional[float] = None, when: bool = True,
               place: Optional[int] = None) -> AsyncIterator[None]:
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
            await _queue.acquire(priority, limit, place)
        else:
            await asyncio.wait_for(_queue.acquire(priority, limit, place), wait_seconds)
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


async def stepping_aside(call: Callable[[], Awaitable[Any]]) -> Any:
    """The result of `call()`, a model call no child is waiting on.

    `call` may run more than once, and only its last run counts, so it must
    do nothing but ask the model."""
    if _limit() <= 0 or held() or not local_model_is_primary():
        return await call()
    from core.config import settings
    until = time.monotonic() + settings.local_model_step_aside_seconds
    place = _queue.place()
    while (left := until - time.monotonic()) > 0:
        started = False
        try:
            async with turn(BACKGROUND, wait_seconds=left, place=place):
                started = True
                with _queue.child_waits() as child_waits:
                    work = asyncio.ensure_future(call())
                    waiting = asyncio.ensure_future(child_waits.wait())
                    try:
                        await asyncio.wait({work, waiting}, return_when=asyncio.FIRST_COMPLETED)
                        if work.done():
                            return work.result()
                    finally:
                        # Dropping the request is what frees the model server.
                        for task in (work, waiting):
                            task.cancel()
                        await asyncio.gather(work, waiting, return_exceptions=True)
        except asyncio.TimeoutError:
            if started:  # the call's own, not the wait for a turn
                raise
    async with turn(LESSON):
        return await call()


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


def priority_for(request: dict) -> int:
    """A request's place in the queue: a marked safety check, else a lesson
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
