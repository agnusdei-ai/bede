"""Keep the household's model loaded while a child is in a lesson.

Ollama unloads a model after 5 idle minutes. A child back from a 6-minute
break then waited for a cold start and a full reread of the lesson: 23 to 31 s
to the reply (2026-12-28). A child keeps a lesson seat for
`lesson_seats.SEAT_HOLD_SECONDS` after their last message, so the model stays
that long too, and no longer: the memory goes back once no child holds a seat.

Ollama counts the time from its last request and remembers it until the model
unloads, so asking once a minute at most is enough. This only ever extends the
time: a household that keeps its model loaded longer is left alone. It loads
nothing, sends no words of a child's, and a server that is not Ollama is left
as it is.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from core.config import settings
from services import lesson_seats, local_model_slots
from services.adapters.ollama_context import base_of, server_root

log = logging.getLogger(__name__)

_ASK_AGAIN_SECONDS = 60
_asked_at: Optional[float] = None


def _seconds_left(expires_at: Any) -> Optional[float]:
    # Go writes nanoseconds, which Python cannot read; seconds are enough.
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)", str(expires_at))
    if not m:
        return None
    when = datetime.fromisoformat(m[1] + m[2].replace("Z", "+00:00"))
    return (when - datetime.now(timezone.utc)).total_seconds()


def _is_ours(name: str) -> bool:
    model = settings.local_llm_model
    return bool(model) and model in (name, base_of(name))


async def stay_for_lesson(http: Optional[httpx.AsyncClient] = None) -> None:
    """Call after a child's turn has its seat. Never raises: without it the
    lesson goes on, and only a break costs more."""
    global _asked_at
    if not settings.local_model_stays_for_lessons or not local_model_slots.local_model_is_primary():
        return
    now = time.monotonic()
    if _asked_at is not None and now - _asked_at < _ASK_AGAIN_SECONDS:
        return
    _asked_at = now
    root = server_root(settings.local_llm_base_url)
    keep = int(lesson_seats.SEAT_HOLD_SECONDS)
    # A local server: through no proxy but Bede's own gate, and no redirect.
    client = http or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0), trust_env=False,
                                       proxy=settings.bede_egress_proxy or None, follow_redirects=False)
    try:
        loaded = await client.get(f"{root}/api/ps")
        if loaded.status_code != 200:
            return
        for model in loaded.json().get("models") or []:
            left = _seconds_left(model.get("expires_at"))
            if _is_ours(model.get("name", "")) and left is not None and left < keep - _ASK_AGAIN_SECONDS:
                await client.post(f"{root}/api/generate", json={"model": model["name"], "keep_alive": f"{keep}s"})
    except Exception as exc:
        log.info("Could not ask the local model server to stay ready (%s)", type(exc).__name__)
    finally:
        if http is None:
            await client.aclose()
