"""Consistency check of Bede's proposed readings against the constructed
reference set (data/essay_reference/reference_set.json, docs/ESSAY_STUDIO.md
"Reference set").

The pieces are constructed by the builder to show specific traits; they are
not human-scored. The check asks only whether proposals respect the stated
relations (a complete fable rates higher on completeness than one with no
ending) and the stated secure expectations. It says nothing about whether a
rating is right for a real child, and a model's judgment of writing is less
reliable than checking a math answer.
"""
from __future__ import annotations

import json
from pathlib import Path

REFERENCE_PATH = Path(__file__).resolve().parents[1] / "data" / "essay_reference" / "reference_set.json"


def load() -> dict:
    return json.loads(REFERENCE_PATH.read_text())


def _order(word: str) -> int:
    # Ratings are words; their order is not_yet < developing < secure.
    from services.essay_studio import RATING_WORDS
    return RATING_WORDS.index(word) if word in RATING_WORDS else -1


def check(proposals: dict[str, dict], reference: dict | None = None) -> dict:
    """`proposals` maps a piece id to a cleaned proposal (`ratings`, `secure`).
    Returns `{passed, failed, missing}`: each relation or secure expectation
    as a short string."""
    ref = reference or load()
    passed, failed, missing = [], [], []
    for rel in ref["expect"]:
        hi, lo, d = rel["higher"], rel["lower"], rel["domain"]
        label = f"{hi} > {lo} on {d}"
        a, b = proposals.get(hi), proposals.get(lo)
        if a is None or b is None or d not in a.get("ratings", {}) or d not in b.get("ratings", {}):
            missing.append(label)
        elif _order(a["ratings"][d]) > _order(b["ratings"][d]):
            passed.append(label)
        else:
            failed.append(label)
    for pid, want in ref.get("secure_expected", {}).items():
        label = f"{pid} secure={want}"
        if pid not in proposals:
            missing.append(label)
        elif bool(proposals[pid].get("secure")) == want:
            passed.append(label)
        else:
            failed.append(label)
    return {"passed": passed, "failed": failed, "missing": missing}
