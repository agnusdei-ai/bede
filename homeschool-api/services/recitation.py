"""
How many of a passage's words a child said back from memory.

Pure functions, no I/O. The count is a fact about one attempt ("38 of the
44 words"), recorded for the parent as a work-ledger event and never as a
score, a percentage or a level (services/diagnostic/activity.py's rules).

FAIR TO THE CHILD. Editions spell Shakespeare differently ("honourable",
"honorable"; "slumber'd", "slumb'red"; "everywhere", "every where"), and
children write or speak contractions their own way. Words are compared by
their letters alone, two spellings within a small edit of each other count
as the same word, and any whole-line reading recorded in the catalog's
`variants` is accepted. Words are matched in order (a longest common
subsequence), so a word said in the wrong place is not counted twice and an
extra word does not cost anything.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from itertools import product
from typing import Iterable, Sequence

MAX_ATTEMPT_CHARS = 4000

_WORD = re.compile(r"[A-Za-z’']+")


def words(text: str) -> list[str]:
    """Letters only, lower case: "'Tis" -> "tis", "school-boy" -> "school", "boy"."""
    out = []
    for w in _WORD.findall(text or ""):
        k = re.sub(r"[^a-z]", "", w.lower())
        if k:
            out.append(k)
    return out


def _close(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) < 5:
        return False
    # One or two letters apart: an edition's spelling, not a different word.
    if abs(len(a) - len(b)) > 2:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] <= 2


def _join_split_words(said: list[str], target: list[str]) -> list[str]:
    """'every where' said for 'everywhere' (or the reverse) is one word."""
    targets = set(target)
    out: list[str] = []
    i = 0
    while i < len(said):
        if i + 1 < len(said) and said[i] + said[i + 1] in targets and said[i] not in targets:
            out.append(said[i] + said[i + 1])
            i += 2
        else:
            out.append(said[i])
            i += 1
    return out


def _lcs_matches(target: Sequence[str], said: Sequence[str]) -> list[bool]:
    n, m = len(target), len(said)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if _close(target[i], said[j]):
                dp[i][j] = dp[i + 1][j + 1] + 1
            else:
                dp[i][j] = max(dp[i + 1][j], dp[i][j + 1])
    hit = [False] * n
    i = j = 0
    while i < n and j < m:
        if _close(target[i], said[j]) and dp[i][j] == dp[i + 1][j + 1] + 1:
            hit[i] = True
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    return hit


def recall(lines: Sequence[str], variants: dict[int, Iterable[str]], attempt: str) -> dict:
    """Which words of the passage the attempt contains, in order.

    Returns {"recalled": int, "total": int, "lines": [[bool, ...], ...]}.
    `recalled` and `total` count the reading the child seems to have learned:
    every combination of recorded variants is tried (there are only a few)
    and the one the attempt fits best is kept. `lines` gives one flag per
    word of the BASE text for display; a base word the chosen reading does
    not have is shown as said, since in the child's edition it is not there.
    """
    attempt = (attempt or "")[:MAX_ATTEMPT_CHARS]
    said_raw = words(attempt)
    keys = sorted(variants)
    choices = [[lines[i], *variants[i]] for i in keys]
    best = None
    for combo in product(*choices) if choices else [()]:
        chosen = list(lines)
        for i, text in zip(keys, combo, strict=True):
            chosen[i] = text
        reading = [words(l) for l in chosen]
        flat = [w for r in reading for w in r]
        said = _join_split_words(said_raw, flat)
        hit = _lcs_matches(flat, said)
        got = sum(hit)
        fit = 2 * got - len(flat)
        if best is None or fit > best[0]:
            best = (fit, chosen, reading, hit)
    _, chosen, reading, hit = best
    per_line: list[list[bool]] = []
    k = 0
    for idx, line in enumerate(lines):
        n = len(reading[idx])
        h = hit[k:k + n]
        k += n
        base = words(line)
        if chosen[idx] == line:
            per_line.append(list(h))
            continue
        flags = [True] * len(base)
        sm = SequenceMatcher(None, base, reading[idx], autojunk=False)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
                for a, b in zip(range(i1, i2), range(j1, j2), strict=True):
                    flags[a] = h[b]
            elif op == "replace":
                ok = all(h[j1:j2])
                for a in range(i1, i2):
                    flags[a] = ok
        per_line.append(flags)
    return {"recalled": sum(hit), "total": len(hit), "lines": per_line}
