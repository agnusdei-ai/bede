"""
Keeps one tutoring turn from saying the same thing twice.

A turn can call the model more than once: when a tool's result is sent
back to it (``show_visual_aid``, ``assess_narration``, see
``tool_registry``'s ``reactable``), ``stream_tutor_response`` asks the
model again within the same turn. The model has often already written its
whole reply in the first round, and in the second it can write that reply
again. Both rounds stream into the same chat bubble, so the child saw the
reply twice in a row (reported from the public demo, Nature Study, where
there are no pictures at all, so every picture request misses and buys a
second round).

Rule 14 in the tutor prompt asks the model not to repeat itself, but a
prompt rule is soft. This is the deterministic backstop: text from the
first round streams as before, and text from any later round is held
until the round ends (or a tool card starts), then only the part that is
not a repeat is released.

Conservative in the same way as the frontends' ``isDuplicateUtterance``
(``demo/src/dedupe.ts``, ``homeschool-tutor/src/utils/dedupe.ts``), whose
normalization this mirrors: only leading sentences that were already said
this turn are dropped, and only when the dropped part is long enough to
be a real repeat rather than a short word like "Great!". Anything new,
including a new question after a repeated recap, is kept.
"""
from __future__ import annotations

import re
import unicodedata

#: Shorter than this (after normalization) is too little to call a repeat.
#: The same threshold the frontends' isDuplicateUtterance uses.
MIN_REPEAT_CHARS = 12

_SENTENCE_BREAK = re.compile(r"(?<=[.!?…])\s+")


def normalize(text: str) -> str:
    """Lower-case, strip emoji and punctuation, collapse whitespace."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if ch.isalnum() or ch.isspace())
    return " ".join(text.split())


def strip_repeat(candidate: str, said: str) -> str:
    """Return ``candidate`` without its leading sentences already in ``said``.

    Leading sentences are dropped while each is contained in ``said``; the
    drop happens only if the dropped part is at least ``MIN_REPEAT_CHARS``
    long once normalized. Otherwise ``candidate`` is returned unchanged.
    """
    said_norm = normalize(said)
    if not candidate.strip() or not said_norm:
        return candidate
    sentences = _SENTENCE_BREAK.split(candidate.strip())
    dropped = 0
    for sentence in sentences:
        norm = normalize(sentence)
        if norm and norm in said_norm:
            dropped += 1
        elif not norm:
            dropped += 1  # an emoji or punctuation on its own
        else:
            break
    if dropped == 0:
        return candidate
    if len(normalize(" ".join(sentences[:dropped]))) < MIN_REPEAT_CHARS:
        return candidate
    return " ".join(sentences[dropped:])


class RepeatGuard:
    """Tracks what one turn has said and filters later rounds' text."""

    def __init__(self) -> None:
        self._said: list[str] = []
        self._held = ""

    def said(self, text: str) -> None:
        """Record text that has already been sent to the child."""
        self._said.append(text)

    def hold(self, text: str) -> None:
        """Keep text from a later round until ``release``."""
        self._held += text

    def release(self) -> str:
        """Return the held text minus any repeat, and record what is kept."""
        held, self._held = self._held, ""
        if not held:
            return ""
        said = "".join(self._said)
        kept = strip_repeat(held, said)
        if not kept.strip():
            return ""
        # A later round starts a new piece of text in the same bubble; keep a
        # space between it and what is already shown, so "rests?" and the
        # next sentence do not run together.
        joins = said and not said[-1].isspace() and not kept[0].isspace()
        out = (" " if joins else "") + kept
        self._said.append(out)
        return out
