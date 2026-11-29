"""
Measures BEDE's questioning behavior over saved conversations, so the claim
that Bede "asks, rather than tells" has evidence for or against it.

What this module is, and what it refuses to be:

- It measures Bede, never the child. Every number below is about Bede's own
  replies. No child message is scored, rated, or counted toward anything
  about the child; a child message is read only to tell whether it was a
  real reply (so a handed-over answer can be told apart from an answer the
  child asked for). Nothing here ever returns message text, so a report
  built from it can be shared without carrying anything a child said.
- It is pure: no I/O, no clock, no network, no database. Loading files and
  decrypting rows is scripts/socratic_audit.py's job.
- It reuses the live pacing rule's own pieces rather than restating them.
  The question-run depth is computed by `_consecutive_question_turns`, the
  same function that writes the `<pacing>` note into a real tutoring turn,
  and the hint/celebration card prefixes and the follow-up limits are the
  constants that function and `_pacing_note` read. So the audit and the
  live count cannot disagree about what a "run" is.

See docs/SOCRATIC_AUDIT.md for how to run it and what each number does and
does not mean.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from models.schemas import ChatMessage, GradeStage, grade_to_stage
from services.ai_service import (
    _CELEBRATION_CARD_PREFIX,
    _FOLLOW_UP_SOFT_LIMIT,
    _FOLLOW_UP_SOFT_LIMIT_FOUNDATIONS,
    _HINT_CARD_PREFIX,
    _consecutive_question_turns,
)

BEDE = "bede"
CHILD = "child"

# Role names the product actually writes, mapped to who spoke. The household
# save path (routers/transcripts.py) stores the app's own "user"/"assistant";
# the pilot tutor (routers/pilot_tutor.py) stores "learner"/"bede".
_BEDE_ROLES = frozenset({"assistant", "bede", "tutor"})
_CHILD_ROLES = frozenset({"user", "learner", "child", "student"})

# Sentinels the app sends in the child's place: [START] opens a subject,
# [CONTINUE] fires when the child has been silent. Neither is the child
# answering anything.
_SENTINELS = frozenset({"[START]", "[CONTINUE]"})

# A message made only of these is noise or a hesitation the microphone
# picked up, not an attempt (Sacred Rule 15 names exactly this case).
# English and Spanish; deliberately does NOT include "I don't know" or
# "no sé", which are a real reply - the child asked for help.
_FILLER_TOKEN = re.compile(
    r"^(u+m+|u+h+|h+m+|m+|e+r+m*|a+h+|e+h+|o+h+|e+s+t+e+|pues)$"
)

# What may trail a question mark at the end of a reply without making it
# "not a question": closing quotes, brackets, markdown emphasis, and emoji.
_TRAILING_NOISE = re.compile(r"[\s\"'”’»)\]*_~`☀-➿\U0001F300-\U0001FAFF️‍]+$")

_WORD = re.compile(r"[^\W_]", re.UNICODE)


@dataclass(frozen=True)
class Turn:
    speaker: str  # BEDE or CHILD
    content: str
    subject: Optional[str] = None


@dataclass
class ConversationAudit:
    """Counts for one conversation. Contains no message text."""

    label: str
    stage: Optional[str]
    follow_up_limit: int
    limit_is_assumed: bool
    bede_replies: int = 0
    ends_with_question: int = 0
    question_not_at_end: int = 0
    statement_only: int = 0
    hint_cards: int = 0
    celebration_cards: int = 0
    question_then_non_attempt: int = 0
    handed_over_after_non_attempt: int = 0
    longest_question_run: int = 0
    runs_past_limit: int = 0
    replies_past_limit: int = 0
    reply_words: list[int] = field(default_factory=list)
    skipped_messages: int = 0

    def as_dict(self) -> dict[str, Any]:
        out = {k: v for k, v in self.__dict__.items() if k != "reply_words"}
        out["reply_words"] = word_stats(self.reply_words)
        return out


# ── Normalizing input ────────────────────────────────────────────────────────

def normalize_turns(raw: Iterable[Any]) -> tuple[list[Turn], int]:
    """Turn the product's saved messages into Turns.

    Accepts `{role, content, tool?, subject?}`. A message with a role this
    module does not recognize (or no string content) is skipped and counted,
    never guessed at. A `tool` field is accepted but not needed: a tool card
    is recognized by its emoji prefix, exactly as the live count does.
    """
    turns: list[Turn] = []
    skipped = 0
    for item in raw:
        if not isinstance(item, dict):
            skipped += 1
            continue
        role = str(item.get("role", "")).strip().lower()
        content = item.get("content")
        if not isinstance(content, str):
            skipped += 1
            continue
        subject = item.get("subject")
        subject = subject if isinstance(subject, str) and subject else None
        if role in _BEDE_ROLES:
            turns.append(Turn(BEDE, content, subject))
        elif role in _CHILD_ROLES:
            turns.append(Turn(CHILD, content, subject))
        else:
            skipped += 1
    return turns, skipped


# ── Small classifiers ────────────────────────────────────────────────────────

def is_card(text: str) -> bool:
    t = (text or "").strip()
    return t.startswith(_HINT_CARD_PREFIX) or t.startswith(_CELEBRATION_CARD_PREFIX)


def is_hint_card(text: str) -> bool:
    return (text or "").strip().startswith(_HINT_CARD_PREFIX)


def is_celebration_card(text: str) -> bool:
    return (text or "").strip().startswith(_CELEBRATION_CARD_PREFIX)


def ends_with_question(text: str) -> bool:
    """True when the last thing in `text` is a question.

    Spanish opens a question with "¿" and closes it with "?", so the closing
    mark is what decides it in both languages. Trailing quotes, brackets,
    markdown emphasis and emoji are ignored.
    """
    t = _TRAILING_NOISE.sub("", (text or "").strip())
    return t.endswith("?")


def has_question(text: str) -> bool:
    return "?" in (text or "")


def is_non_attempt(text: str) -> bool:
    """A child message that is not the child answering: empty, a sentinel,
    or filler only ("um", "hmm", "este"). Conservative on purpose: anything
    with a real word in it counts as an attempt."""
    t = (text or "").strip()
    if not t or t in _SENTINELS:
        return True
    tokens = [re.sub(r"[^\w]", "", tok.lower()) for tok in t.split()]
    tokens = [tok for tok in tokens if tok]
    if not tokens:
        return True  # punctuation only, e.g. "..."
    return all(_FILLER_TOKEN.match(tok) for tok in tokens)


def word_count(text: str) -> int:
    return sum(1 for tok in (text or "").split() if _WORD.search(tok))


def word_stats(counts: list[int]) -> dict[str, Any]:
    if not counts:
        return {"replies": 0, "mean": None, "median": None, "p90": None, "max": None}
    ordered = sorted(counts)
    p90 = ordered[max(0, -(-9 * len(ordered) // 10) - 1)]  # nearest rank
    return {
        "replies": len(ordered),
        "mean": round(statistics.fmean(ordered), 1),
        "median": statistics.median(ordered),
        "p90": p90,
        "max": ordered[-1],
    }


def follow_up_limit_for(grade: Optional[str]) -> tuple[int, Optional[str], bool]:
    """(limit, stage name, limit_is_assumed). The same two figures
    `_pacing_note` uses; with no grade, the general limit is assumed."""
    if grade is None or not str(grade).strip():
        return _FOLLOW_UP_SOFT_LIMIT, None, True
    stage = grade_to_stage(str(grade))
    limit = (
        _FOLLOW_UP_SOFT_LIMIT_FOUNDATIONS
        if stage is GradeStage.foundations
        else _FOLLOW_UP_SOFT_LIMIT
    )
    return limit, stage.name, False


# ── The audit ────────────────────────────────────────────────────────────────

def _group_replies(turns: list[Turn]) -> list[tuple[str, list[Turn]]]:
    """Consecutive messages by the same speaker become one group. A Bede
    group is one reply: its text, any tool cards, and text after a card all
    arrive as separate assistant messages within one turn."""
    groups: list[tuple[str, list[Turn]]] = []
    for t in turns:
        if groups and groups[-1][0] == t.speaker:
            groups[-1][1].append(t)
        else:
            groups.append((t.speaker, [t]))
    return groups


def _segments(turns: list[Turn]) -> list[list[Turn]]:
    """Split where the subject changes, when turns carry a subject. The live
    count only ever sees one subject's history (sessionStore.ts slices it),
    so a run must not carry across a subject change either."""
    segs: list[list[Turn]] = []
    current_subject: Optional[str] = None
    for t in turns:
        if not segs or (t.subject and current_subject and t.subject != current_subject):
            segs.append([])
        if t.subject:
            current_subject = t.subject
        segs[-1].append(t)
    return segs


def audit_conversation(
    turns: list[Turn],
    *,
    label: str = "conversation",
    grade: Optional[str] = None,
    skipped: int = 0,
) -> ConversationAudit:
    limit, stage, assumed = follow_up_limit_for(grade)
    a = ConversationAudit(
        label=label, stage=stage, follow_up_limit=limit,
        limit_is_assumed=assumed, skipped_messages=skipped,
    )
    for seg in _segments(turns):
        _audit_segment(seg, a)
    return a


def _audit_segment(seg: list[Turn], a: ConversationAudit) -> None:
    groups = _group_replies(seg)
    history: list[ChatMessage] = []
    prev_depth = 0
    run_peak = 0
    for i, (speaker, msgs) in enumerate(groups):
        history.extend(
            ChatMessage(role="assistant" if m.speaker == BEDE else "user", content=m.content)
            for m in msgs
        )
        if speaker != BEDE:
            continue

        texts = [m.content for m in msgs]
        a.bede_replies += 1
        a.hint_cards += sum(1 for t in texts if is_hint_card(t))
        a.celebration_cards += sum(1 for t in texts if is_celebration_card(t))
        a.reply_words.append(sum(word_count(t) for t in texts))

        last_text = next((t for t in reversed(texts) if t.strip()), "")
        if ends_with_question(last_text):
            a.ends_with_question += 1
        elif any(has_question(t) for t in texts):
            a.question_not_at_end += 1
        else:
            a.statement_only += 1

        # Handed over: the reply two groups back ended on a question, the
        # child's messages in between were not a real attempt, and this
        # reply neither asks again nor offers a hint - it just tells.
        if i >= 2 and groups[i - 1][0] == CHILD and groups[i - 2][0] == BEDE:
            prev_texts = [m.content for m in groups[i - 2][1]]
            prev_last = next((t for t in reversed(prev_texts) if t.strip()), "")
            child_msgs = [m.content for m in groups[i - 1][1]]
            if ends_with_question(prev_last) and all(is_non_attempt(c) for c in child_msgs):
                a.question_then_non_attempt += 1
                if not any(has_question(t) or is_hint_card(t) for t in texts):
                    a.handed_over_after_non_attempt += 1

        # Run depth exactly as the live pacing note would count it.
        depth = _consecutive_question_turns(history)
        if depth > a.longest_question_run:
            a.longest_question_run = depth
        if depth > a.follow_up_limit:
            a.replies_past_limit += 1
        if depth <= prev_depth or depth == 0:
            # a new run starts (or none is running): close the last one
            if run_peak > a.follow_up_limit:
                a.runs_past_limit += 1
            run_peak = depth
        else:
            run_peak = max(run_peak, depth)
        prev_depth = depth
    if run_peak > a.follow_up_limit:
        a.runs_past_limit += 1


# ── Aggregation ──────────────────────────────────────────────────────────────

def _share(n: int, d: int) -> Optional[float]:
    return round(n / d, 3) if d else None


def summarize(audits: list[ConversationAudit]) -> dict[str, Any]:
    """Totals across conversations, plus each conversation's own counts."""
    keys = (
        "bede_replies", "ends_with_question", "question_not_at_end",
        "statement_only", "hint_cards", "celebration_cards",
        "question_then_non_attempt", "handed_over_after_non_attempt",
        "runs_past_limit", "replies_past_limit", "skipped_messages",
    )
    totals = {k: sum(getattr(a, k) for a in audits) for k in keys}
    all_words = [w for a in audits for w in a.reply_words]
    replies = totals["bede_replies"]
    return {
        "about": (
            "Counts of Bede's own replies. Nothing here measures, scores or "
            "describes a child, and no message text is included."
        ),
        "conversations": len(audits),
        "totals": totals,
        "shares": {
            "ends_with_question": _share(totals["ends_with_question"], replies),
            "question_not_at_end": _share(totals["question_not_at_end"], replies),
            "statement_only": _share(totals["statement_only"], replies),
            "handed_over_after_non_attempt": _share(
                totals["handed_over_after_non_attempt"], totals["question_then_non_attempt"]
            ),
        },
        "longest_question_run": max((a.longest_question_run for a in audits), default=0),
        "conversations_past_limit": sum(1 for a in audits if a.runs_past_limit),
        "reply_words": word_stats(all_words),
        "per_conversation": [a.as_dict() for a in audits],
    }


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def render_markdown(summary: dict[str, Any]) -> str:
    t = summary["totals"]
    s = summary["shares"]
    w = summary["reply_words"]
    lines = [
        "# Socratic audit: how Bede asked",
        "",
        "This report counts Bede's own replies. It does not measure, score or "
        "describe any child, and it contains no message text, so it can be shared.",
        "",
        f"- Conversations: {summary['conversations']}",
        f"- Bede replies: {t['bede_replies']}",
        "",
        "## Does Bede ask, or tell?",
        "",
        f"- Replies that end with a question: {t['ends_with_question']} ({_pct(s['ends_with_question'])})",
        f"- Replies with a question, but ending on a statement: {t['question_not_at_end']} ({_pct(s['question_not_at_end'])})",
        f"- Replies with no question at all: {t['statement_only']} ({_pct(s['statement_only'])})",
        "",
        "## Does Bede hand over the answer before the child tries?",
        "",
        f"- Times Bede asked and the child's next message was silence or filler only: {t['question_then_non_attempt']}",
        f"- Of those, times Bede's next reply simply told (no question, no hint): "
        f"{t['handed_over_after_non_attempt']} ({_pct(s['handed_over_after_non_attempt'])})",
        "",
        "## Does Bede back off after a round or two?",
        "",
        f"- Longest run of question-only replies before a hint or celebration: {summary['longest_question_run']}",
        f"- Runs longer than the stated limit: {t['runs_past_limit']} "
        f"(in {summary['conversations_past_limit']} of {summary['conversations']} conversations)",
        f"- Replies past the limit: {t['replies_past_limit']}",
        f"- Hint cards offered: {t['hint_cards']}; celebration cards: {t['celebration_cards']}",
        "",
        "## How long are Bede's replies?",
        "",
        f"- Words per reply: mean {w['mean']}, median {w['median']}, 90th percentile {w['p90']}, longest {w['max']}",
        "",
        "## Per conversation",
        "",
        "| Conversation | Stage | Limit | Replies | End with ? | No question | Handed over | Longest run | Runs past limit |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for c in summary["per_conversation"]:
        limit = f"{c['follow_up_limit']}{' (assumed)' if c['limit_is_assumed'] else ''}"
        lines.append(
            f"| {c['label']} | {c['stage'] or 'unknown'} | {limit} | {c['bede_replies']} | "
            f"{c['ends_with_question']} | {c['statement_only']} | "
            f"{c['handed_over_after_non_attempt']}/{c['question_then_non_attempt']} | "
            f"{c['longest_question_run']} | {c['runs_past_limit']} |"
        )
    if t["skipped_messages"]:
        lines += ["", f"{t['skipped_messages']} message(s) had an unrecognized shape and were skipped."]
    lines += [
        "",
        "What these numbers cannot tell you: whether a question was a good one, whether "
        "Bede's questions in a run were on the same idea, or whether a statement was the "
        "right thing to say. See docs/SOCRATIC_AUDIT.md.",
        "",
    ]
    return "\n".join(lines)
