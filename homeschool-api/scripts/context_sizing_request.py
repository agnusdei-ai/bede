"""Write the lesson request the native installers measure to size the local
model's context (packaging/local-ai/context-sizing-request.json).

Why it exists. The installers set the context Bede's own copy of a local
model loads with, and that number must come from measuring a real lesson
request with the selected model's own tokenizer, not from an estimate of
characters (docs/LOCAL_MODEL_COMPARISON.md, "Context length"). An installer
runs before Bede's API exists, so it cannot build the request itself; this
script builds it the way a lesson does, through the real
`stream_tutor_response` with a stand-in model that only records what it was
sent, and translates it exactly as the local adapter does. The installer adds
the model name and sends it to Ollama, which counts it.

What the request holds, chosen to be the largest of the ordinary cases:
every subject at grades K, 4 and 8 is built, and the one whose system prompt
and tool list are longest is kept. Its conversation is a full history window
(`ai_service._HISTORY_WINDOW` messages) of turns of a stated size,
SIZING_CHILD_CHARS for the child and SIZING_BEDE_CHARS for Bede. Those two
numbers are a planning choice, not a limit: a child may type up to 6,000
characters, and a lesson longer than this one is still checked on every call
by the runtime guard (services/adapters/context_guard.py), which stops the
lesson and names the context it needed. The owner may change them.

Run from homeschool-api/:  python scripts/context_sizing_request.py
tests/test_context_sizing_request.py fails when the checked-in file is not
exactly what this script writes, so a prompt change that grows the request
also updates what the installers measure.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

HERE = Path(__file__).resolve()
API_DIR = HERE.parents[1]
OUTPUT = API_DIR.parent / "packaging" / "local-ai" / "context-sizing-request.json"

SIZING_DATE = date(2026, 12, 7)
SIZING_GRADES = ("K", "4", "8")
SIZING_CHILD_CHARS = 400
SIZING_BEDE_CHARS = 1200

_CHILD_TEXT = (
    "I think the answer is that the river carried the boat down to the town, "
    "because the water was moving faster after the rain, and the men had to "
    "row hard to keep it away from the rocks near the bend. "
)
_BEDE_TEXT = (
    "That is a careful observation, and you noticed something the author "
    "wanted us to see. Let us look at that part again together. What do you "
    "think the men were feeling when the current took them past the old mill? "
)


def _text(seed: str, chars: int) -> str:
    return (seed * (chars // len(seed) + 1))[:chars].rstrip() + "."


def sizing_history() -> List[Any]:
    from models.schemas import ChatMessage
    from services import ai_service

    turns = ai_service._HISTORY_WINDOW // 2
    history: List[Any] = []
    for _ in range(turns):
        history.append(ChatMessage(role="user", content=_text(_CHILD_TEXT, SIZING_CHILD_CHARS)))
        history.append(ChatMessage(role="assistant", content=_text(_BEDE_TEXT, SIZING_BEDE_CHARS)))
    return history


class _Recorder:
    """Stands in for the model: records the call and ends the turn."""

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.messages = self

    def stream(self, **kwargs: Any):
        self.calls.append(kwargs)
        recorder = self

        class _Ctx:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return None

            def __aiter__(self):
                async def gen():
                    if False:
                        yield None
                return gen()

            async def get_final_message(self):
                from services.adapters.base import AdapterMessage, AdapterUsage

                return AdapterMessage(content=[], usage=AdapterUsage(), stop_reason="end_turn")

        _ = recorder
        return _Ctx()


async def _capture(grade: str, subject: Any) -> Dict[str, Any]:
    from models.schemas import SessionConfig, grade_to_stage
    from services import ai_service

    recorder = _Recorder()
    from core import api_usage

    saved = ai_service._client, ai_service.log_event_nowait, api_usage.record_usage
    ai_service._client = recorder
    ai_service.log_event_nowait = lambda *a, **k: None

    async def no_usage(*a, **k):
        return None

    api_usage.record_usage = no_usage
    try:
        config = SessionConfig(
            student_name="Sample", grade=grade, grade_stage=grade_to_stage(grade), subjects=[subject],
        )
        async for _ in ai_service.stream_tutor_response(
            config=config, subject=subject, history=sizing_history(),
            child_message=_text(_CHILD_TEXT, SIZING_CHILD_CHARS),
            time_of_day="morning", local_date=SIZING_DATE,
        ):
            pass
    finally:
        ai_service._client, ai_service.log_event_nowait, api_usage.record_usage = saved
    if not recorder.calls:
        raise RuntimeError(f"no model call for grade {grade} {subject.value}")
    return recorder.calls[0]


def _translated(call: Dict[str, Any]) -> Dict[str, Any]:
    """The request exactly as the local adapter would send it, in Ollama's
    native message shape, without the model name."""
    from services.adapters.context_guard import _native_messages
    from services.adapters.openai_compatible_adapter import _build_request

    req = _build_request("", call)
    out: Dict[str, Any] = {"messages": _native_messages(req["messages"])}
    if req.get("tools"):
        out["tools"] = req["tools"]
    out["max_tokens"] = req.get("max_tokens")
    return out


async def build() -> Tuple[Dict[str, Any], str]:
    from models.schemas import Subject

    best: Tuple[int, Dict[str, Any], str] = (-1, {}, "")
    for grade in SIZING_GRADES:
        for subject in Subject:
            try:
                call = await _capture(grade, subject)
            except Exception as exc:  # a subject not offered at a grade
                if "no model call" in str(exc) or isinstance(exc, ValueError):
                    continue
                raise
            body = _translated(call)
            size = len(json.dumps(body["messages"][0])) + len(json.dumps(body.get("tools", [])))
            if size > best[0]:
                best = (size, body, f"grade {grade}, {subject.value}")
    return best[1], best[2]


def render() -> str:
    body, chosen = asyncio.run(build())
    document = {
        "_about": (
            "Generated by homeschool-api/scripts/context_sizing_request.py; do not edit. "
            "The installers add the model name and ask Ollama to count this request "
            "with the model's own tokenizer, then set the context of Bede's copy of the "
            f"model from that count. Largest system prompt and tools: {chosen}. "
            f"Conversation: {len(body['messages']) - 1} messages "
            f"({SIZING_CHILD_CHARS} characters per child turn, {SIZING_BEDE_CHARS} per Bede turn)."
        ),
        **body,
    }
    return json.dumps(document, ensure_ascii=False, indent=1, sort_keys=False) + "\n"


def _prepare_environment() -> None:
    """Placeholder credentials so core.config imports (nothing connects:
    the lesson is built with no database and a stand-in model), and the
    built-in defaults for everything else, so a developer's own .env never
    changes what is measured."""
    import os
    import tempfile

    for key in list(os.environ):
        if key in ("LOCALE", "BEDE_DEPLOYMENT", "BEDE_OFFLINE_INSTALLATION"):
            del os.environ[key]
    os.environ.setdefault("SECRET_KEY", "sizing-secret-" + "x" * 32)
    os.environ.setdefault("MASTER_SECRET", "sizing-master-" + "y" * 32)
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://sizing:sizing@localhost/sizing")
    os.environ.setdefault("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1")
    os.chdir(tempfile.mkdtemp(prefix="bede-sizing-"))
    sys.path.insert(0, str(API_DIR))


def main() -> int:
    _prepare_environment()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUTPUT.relative_to(API_DIR.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
