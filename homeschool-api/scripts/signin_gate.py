"""Pause and reopen sign-in around an update, from this computer.

Run in the API's own container, like scripts/kit_state.py:

    close [--adult ID]            pause sign-in, unless Bede is in use.
                                  ID is the confirming adult's own session.
    running ID                    what is still running now that the update
                                  named ID has closed sign-in. Ask after the
                                  web entrance is stopped, until it is idle,
                                  and only then stop the API: the adult who
                                  confirmed can still start work until then
                                  (core/signin_gate.py gives the order).
    status --updater alive|gone   what state sign-in is in. The caller says
                                  whether the updater still holds its lock.
    open ID                       reopen what the update named ID closed;
                                  safe to repeat.
    after-restore                 a backup was just restored: reopen, and
                                  forget the sign-ins it brought back.

Answers are lines of name=value. ``state`` is always first:

    close    closed (with update=ID), in_use, not_adult, no_answer, already_closed
    running  idle, working (running=N), no_answer, or not_closed when that
             update does not have sign-in closed
    status   open, updating (update=ID), abandoned (update=ID)
    open     open, or other_update when a different update closed it

Each open sign-in is one more line: session=<role>\\t<name>\\t<device>\\t<since>\\t<until>
Exit code: 0 when what was asked is so, 3 when it is not, 1 on an error.
"""
import argparse
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

from core import open_sessions, signin_gate
from core.database import AsyncSessionLocal
from scripts.api_watchdog import Settings

RUNNING_PATH = "/maintenance/running"


def _ask_api(update_id: str) -> int | None:
    """Work running in the API, or None when it does not answer: that is
    "cannot tell", never "nothing is running"."""
    base = os.environ.get("BEDE_WATCHDOG_URL", Settings.url).rsplit("/", 1)[0]
    request = urllib.request.Request(base + RUNNING_PATH, headers={"X-Bede-Update": update_id})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=5) as answer:
            return int(json.load(answer)["running"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


async def _running(update_id: str) -> int | None:
    return await asyncio.to_thread(_ask_api, update_id)


def _session_lines(found) -> list[str]:
    def when(at: datetime) -> str:
        return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).isoformat(timespec="seconds")
    return ["session=" + "\t".join((
        row.role, " ".join((row.student_name or username or "").split()), row.device, when(row.opened_at),
        when(datetime.fromtimestamp(row.expires_at, timezone.utc)))) for row, username in found]


async def run(args) -> tuple[int, list[str]]:
    if args.command == "close":
        done = await signin_gate.close(_running, args.adult)
        lines = [f"state={done.result}"]
        if done.update_id:
            lines.append(f"update={done.update_id}")
        if done.running:
            lines.append(f"running={done.running}")
        return (0 if done.result == "closed" else 3), lines + _session_lines(done.sessions)
    if args.command == "running":
        if not await signin_gate.is_closed_by(args.update):
            return 3, ["state=not_closed"]
        left = await _running(args.update)
        if left is None:
            return 3, ["state=no_answer"]
        return (3, ["state=working", f"running={left}"]) if left else (0, ["state=idle"])
    if args.command == "status":
        state, update_id = await signin_gate.status(args.updater == "alive")
        async with AsyncSessionLocal() as db:
            found = await open_sessions.list_open(db)
        return 0, [f"state={state}", *([f"update={update_id}"] if update_id else []), *_session_lines(found)]
    if args.command == "open":
        opened = await signin_gate.reopen(args.update)
        return (0, ["state=open"]) if opened else (3, ["state=other_update"])
    await signin_gate.after_restore()
    return 0, ["state=open"]


def parse(argv: list[str]):
    parser = argparse.ArgumentParser(prog="python -m scripts.signin_gate")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("close").add_argument("--adult")
    commands.add_parser("status").add_argument("--updater", choices=("alive", "gone"), required=True)
    commands.add_parser("running").add_argument("update")
    commands.add_parser("open").add_argument("update")
    commands.add_parser("after-restore")
    return parser.parse_args(argv)


if __name__ == "__main__":
    code, said = asyncio.run(run(parse(sys.argv[1:])))
    print("\n".join(said))
    sys.exit(code)
