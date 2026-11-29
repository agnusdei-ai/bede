#!/usr/bin/env python3
"""
Run-by-hand Socratic audit: how often Bede asks rather than tells, over
saved conversations. See docs/SOCRATIC_AUDIT.md.

Reads conversations from files (JSON or JSONL), or read-only from the
deployment's own database:

    cd homeschool-api
    python3 scripts/socratic_audit.py export.json            # Markdown to stdout
    python3 scripts/socratic_audit.py export.json --json-out summary.json --md-out report.md
    python3 scripts/socratic_audit.py --database [--student NAME] [--json-out ...]

File shapes accepted (each is what the product itself produces):

- the parent's per-child export, GET /pod/students/{student}/review
  (`tables.session_transcripts[].transcript_enc.messages`; the grade is read
  from the same export's `student_config` row when present);
- one saved transcript, GET /transcripts/{student}/{id} (`{"messages": [...]}`);
- a list of messages `[{role, content, tool?, subject?}]`, a list of
  conversations, or `{"conversations": [...]}`; and JSONL with one of these
  per line.

The report counts Bede's replies only. It never prints a child's name or any
message text, so it can be shared. Like every backend script, run it in the
backend's own environment (its .env): it imports the tutor module so its
counts use the live pacing rule's own code.

This is NOT run in CI; it is a tool for the owner. Its logic is tested by
tests/test_socratic_audit.py.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Iterable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import socratic_audit as sa  # noqa: E402


class Conversation:
    def __init__(self, messages: list, date: Any = None, subjects: Any = None, grade: Optional[str] = None):
        self.messages = messages
        self.date = date
        self.subjects = subjects
        self.grade = grade


def _grade_from_export(tables: dict) -> Optional[str]:
    for row in tables.get("student_config") or []:
        cfg = row.get("config_enc") if isinstance(row, dict) else None
        if isinstance(cfg, dict) and cfg.get("grade"):
            return str(cfg["grade"])
    return None


def _label(index: int, date: Any, subjects: Any) -> str:
    """A label that names no child: a number, the date, the subjects."""
    parts = [f"#{index}"]
    if isinstance(date, str) and date:
        parts.append(date[:10])
    if isinstance(subjects, list):
        subjects = ",".join(str(s) for s in subjects)
    if isinstance(subjects, str) and subjects:
        parts.append(subjects)
    return " ".join(parts)


def conversations_from(obj: Any) -> tuple[list[Conversation], int]:
    """(conversations, unreadable_rows) from one parsed JSON value."""
    out: list[Conversation] = []
    unreadable = 0

    def add(messages: list, date=None, subjects=None, grade=None):
        out.append(Conversation(messages, date, subjects, grade))

    if isinstance(obj, dict) and isinstance(obj.get("tables"), dict):
        tables = obj["tables"]
        grade = _grade_from_export(tables)
        for row in tables.get("session_transcripts") or []:
            data = row.get("transcript_enc") if isinstance(row, dict) else None
            if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
                unreadable += 1
                continue
            add(data["messages"], row.get("session_date"), data.get("subjects") or row.get("subjects"), grade)
    elif isinstance(obj, dict) and isinstance(obj.get("conversations"), list):
        for conv in obj["conversations"]:
            sub, bad = conversations_from(conv)
            out.extend(sub)
            unreadable += bad
    elif isinstance(obj, dict) and isinstance(obj.get("messages") or obj.get("turns"), list):
        add(obj.get("messages") or obj.get("turns"),
            obj.get("saved_at") or obj.get("session_date"), obj.get("subjects"), obj.get("grade"))
    elif isinstance(obj, list):
        if obj and all(isinstance(m, dict) and "role" in m for m in obj):
            add(obj)
        else:
            for item in obj:
                sub, bad = conversations_from(item)
                out.extend(sub)
                unreadable += bad
    else:
        unreadable += 1
    return out, unreadable


def load_file(path: Path) -> tuple[list[Conversation], int]:
    text = path.read_text(encoding="utf-8")
    try:
        values: Iterable[Any] = [json.loads(text)]
    except json.JSONDecodeError:
        values = [json.loads(line) for line in text.splitlines() if line.strip()]
    convs: list[Conversation] = []
    unreadable = 0
    for value in values:
        sub, bad = conversations_from(value)
        convs.extend(sub)
        unreadable += bad
    return convs, unreadable


async def conversations_from_database(db, student: Optional[str] = None) -> tuple[list[Conversation], int]:
    """Read session_transcripts with the app's own keys. Read-only: keys are
    fetched with student_keys.get_existing (never created), and nothing is
    added, flushed or committed. Assumes encryption is already initialized."""
    from sqlalchemy import select

    from core import student_keys
    from core.database import SessionTranscript
    from core.encryption import decrypt_json, student_aad

    query = select(SessionTranscript).order_by(SessionTranscript.session_date)
    if student:
        query = query.where(SessionTranscript.student_name == student)
    rows = (await db.execute(query)).scalars().all()
    out: list[Conversation] = []
    unreadable = 0
    for row in rows:
        # The stored name is the key row's own id for household and pilot
        # learners alike (a pilot row's is "pilot:<campus>:<learner>").
        try:
            data = decrypt_json(
                row.transcript_enc,
                student_aad("session_transcripts", "transcript_enc", row.student_name),
                await student_keys.get_existing(db, row.student_name),
            )
        except Exception:  # noqa: BLE001 - an unreadable row is counted, never fatal
            unreadable += 1
            continue
        if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
            unreadable += 1
            continue
        out.append(Conversation(
            data["messages"],
            row.session_date.isoformat() if row.session_date else None,
            row.subjects,
        ))
    return out, unreadable


async def _open_database_read_only(student: Optional[str]) -> tuple[list[Conversation], int]:
    from sqlalchemy import select, text

    from core.config import settings
    from core.database import AsyncSessionLocal, EncryptionConfig
    from core.encryption import initialize_encryption

    async with AsyncSessionLocal() as db:
        if db.bind.dialect.name == "postgresql":
            # Any write in this transaction now fails instead of happening.
            await db.execute(text("SET TRANSACTION READ ONLY"))
        keys = set((await db.execute(select(EncryptionConfig.key))).scalars().all())
        if not {"device_salt", "data_key"} <= keys:
            raise SystemExit(
                "This database has no encryption keys yet, so there is nothing to read "
                "(and the audit will not create them)."
            )
        # With both rows present this only reads them and unwraps DATA_KEY.
        await initialize_encryption(settings.master_secret, db)
        try:
            return await conversations_from_database(db, student)
        finally:
            await db.rollback()


def audit(convs: list[Conversation], grade_override: Optional[str] = None) -> dict:
    audits = []
    for i, conv in enumerate(convs, start=1):
        turns, skipped = sa.normalize_turns(conv.messages)
        audits.append(sa.audit_conversation(
            turns, label=_label(i, conv.date, conv.subjects), grade=grade_override or conv.grade, skipped=skipped,
        ))
    return sa.summarize(audits)


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Measure how Bede asks rather than tells.")
    p.add_argument("files", nargs="*", type=Path, help="JSON or JSONL exports")
    p.add_argument("--database", action="store_true", help="read saved transcripts from the database, read-only")
    p.add_argument("--student", help="with --database: only this student's transcripts (not printed)")
    p.add_argument("--grade", help="grade to use for the follow-up limit (K-12); overrides any in the file")
    p.add_argument("--json-out", type=Path, help="write the JSON summary here")
    p.add_argument("--md-out", type=Path, help="write the Markdown report here instead of stdout")
    args = p.parse_args(argv)

    if not args.files and not args.database:
        p.error("give one or more export files, or --database")

    convs: list[Conversation] = []
    unreadable = 0
    for path in args.files:
        sub, bad = load_file(path)
        convs.extend(sub)
        unreadable += bad
    if args.database:
        sub, bad = asyncio.run(_open_database_read_only(args.student))
        convs.extend(sub)
        unreadable += bad

    summary = audit(convs, args.grade)
    summary["unreadable_transcripts"] = unreadable
    report = sa.render_markdown(summary)
    if unreadable:
        report += f"\n{unreadable} saved transcript(s) could not be read and were left out.\n"
    if not convs:
        report += "\nNo conversations were found in the input.\n"

    if args.json_out:
        args.json_out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if args.md_out:
        args.md_out.write_text(report, encoding="utf-8")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
