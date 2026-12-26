"""The one card a turn may add by itself.

A turn that only did silent work, or whose one card was refused, would leave
the child with a blank reply, so stream_tutor_response adds a plain support
hint. Tests about what a TOOL shows ignore exactly that card and nothing else.
"""
from services import discovery_feedback


def is_fallback(chunk: dict) -> bool:
    return (chunk.get("type") == "tool" and chunk.get("tool") == "offer_socratic_hint"
            and chunk.get("content") in {discovery_feedback.line("support", loc) for loc in ("en", "es")})


def without_fallback(chunks: list[dict]) -> list[dict]:
    return [c for c in chunks if not is_fallback(c)]
