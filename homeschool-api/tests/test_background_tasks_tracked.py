"""
Fire-and-forget work started from a request handler must be tracked.

asyncio keeps only a weak reference to a task nobody else holds, so a bare
``asyncio.create_task`` from a router can be garbage-collected mid-flight
(a safeguarding email that never goes out), and the test fixtures that
drain ``core.audit._background_tasks`` cannot see it. Routers use
``core.audit.run_in_background`` or ``log_event_nowait`` instead.
"""
import ast
import asyncio
from pathlib import Path

import pytest

from core import audit

ROUTERS = Path(__file__).resolve().parent.parent / "routers"


def _bare_create_task_calls(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lines = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "create_task"
        ):
            lines.append(node.lineno)
    return lines


def test_no_router_starts_an_untracked_task():
    offenders = {
        p.name: lines
        for p in sorted(ROUTERS.glob("*.py"))
        if (lines := _bare_create_task_calls(p))
    }
    assert offenders == {}, (
        "Use core.audit.run_in_background (or log_event_nowait) instead of "
        f"asyncio.create_task in routers: {offenders}"
    )


@pytest.mark.asyncio
async def test_run_in_background_holds_the_task_until_it_finishes():
    release = asyncio.Event()

    async def work():
        await release.wait()
        return "done"

    task = audit.run_in_background(work())
    assert task in audit._background_tasks
    release.set()
    assert await task == "done"
    await asyncio.sleep(0)
    assert task not in audit._background_tasks
