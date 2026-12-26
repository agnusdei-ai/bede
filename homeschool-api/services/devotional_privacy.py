"""
What a child prays about is not kept (owner direction 2026-12-14).

The boundary is the lesson subject, chosen by the app: in Morning Time,
Scripture & Bible Study and Saints & Catechism no conversation is stored,
summarised into a resume note or turned into an observation about the child.

In other subjects there is no private mode, so the phrase check below is a
backstop, not a guarantee: it catches an exchange that names prayer and misses
one that does not ("please keep my grandma in mind").

Safety alerts are not covered. A child who discloses danger while praying is
still handled by the safeguarding path.
"""
from __future__ import annotations

import re
from typing import Iterable, TypeVar

# "oración" alone is also the Spanish for "sentence", so it does not count.
_PRAYER = re.compile(
    r"\bpray(?:s|ed|ing|er|ers)?\b"
    r"|\brez(?:a|as|an|ar|amos|ando|o|ó|é)\b|\brec(?:e|es|en|emos)\b|\boremos\b"
    r"|\boraci[oó]n(?:es)?\s+por\b|\bintenci[oó]n(?:es)?\s+de\s+oraci[oó]n\b|\bp[ií]de(?:le)?\s+a\s+Dios\b",
    re.IGNORECASE,
)

M = TypeVar("M")


def is_private_subject(subject: object) -> bool:
    from services.ai_service import NARRATION_UNSCORED_SUBJECTS

    value = getattr(subject, "value", subject)
    return any(value == s.value for s in NARRATION_UNSCORED_SUBJECTS)


def mentions_prayer(text: str) -> bool:
    return bool(_PRAYER.search(text or ""))


def drop_prayer_exchanges(messages: Iterable[M]) -> list[M]:
    """Every exchange that names prayer, removed whole.

    A child's mention takes Bede's answer with it. Bede's mention (an
    invitation to name an intention) takes the child's next message and the
    answer to it too, since that reply need not mention prayer at all.
    """
    kept: list[M] = []
    dropping = False
    awaiting_child = False
    for message in messages:
        from_child = message.role in ("user", "learner")
        prayer = mentions_prayer(message.content)
        if from_child:
            dropping = prayer or awaiting_child
            awaiting_child = False
        elif prayer:
            dropping = awaiting_child = True
        if not dropping:
            kept.append(message)
    return kept
