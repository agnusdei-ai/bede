"""Stage 1 of a local model run: does Bede's context check hold on a real Ollama?

Run by hand, or as the first stage of .github/workflows/local-model-compare.yml,
against ONE model already pulled into a loopback Ollama. It uses Bede's own
router-built local client (services/adapters/router.py's ``_build("local")``),
so the check under test is the one a lesson goes through.

Cases:

  fitting_text        a short lesson turn
  fitting_tool_round  the second round of a tool turn, shaped as
                      stream_tutor_response builds it (assistant text and a
                      tool call, then the tool's result)
  fitting_picture     a caption and a child's picture; only when the model
                      reports the vision capability, otherwise NOT_APPLICABLE
                      (recorded, not a pass)
  oversized           a request longer than the context the model is loaded
                      with

A fitting case passes when the check lets it through AND the number of prompt
tokens the check counted equals the number Ollama reports for the real
generation call (usage.prompt_tokens on the OpenAI endpoint): the evidence that
the check counted the prompt the model actually received. The oversized case
passes when the check refuses it with context_too_small, the generation
endpoint is never called (counted both at the client and in Ollama's own
request log), and a cloud provider configured after the local model is never
called either.

Exit 0 only when every applicable case passes. Evidence goes to --out as JSON:
token counts, statuses and the Ollama version, never anything a learner wrote
(there is no learner here; every message is fixed text in this file).

    python3 scripts/local_context_boundary_check.py --model ministral-3:3b-instruct-2512-q4_K_M \\
        --ollama-log /tmp/ollama.log --out evidence/boundary-ministral.json
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))

DEFAULT_URL = "http://127.0.0.1:11434/v1"
SYSTEM = [{"type": "text", "text": "You are Bede, a patient tutor. Answer in one short sentence."}]
_GENERATION_PATH = re.compile(r'POST\s+"?/v1/chat/completions')


def picture_png() -> str:
    """A 64x64 picture, the shape of a rebuilt lesson drawing."""
    from PIL import Image

    img = Image.new("RGB", (64, 64), (240, 230, 200))
    for x in range(10, 54):
        img.putpixel((x, 32), (40, 90, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def cases(oversize_words: int) -> Dict[str, List[Dict[str, Any]]]:
    return {
        "fitting_text": [
            {"role": "user", "content": "[START]"},
            {"role": "assistant", "content": "Good morning! What is 3/4 of 8?"},
            {"role": "user", "content": "Is it 6?"},
        ],
        "fitting_tool_round": [
            {"role": "user", "content": "Can I see the painting?"},
            {"role": "assistant", "content": [
                {"type": "text", "text": "Let's look together."},
                {"type": "tool_use", "id": "toolu_1", "name": "show_visual_aid",
                 "input": {"visual_aid_id": "millet-gleaners"}},
            ]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": json.dumps({"found": True})},
            ]},
        ],
        "fitting_picture": [
            {"role": "user", "content": [
                {"type": "text", "text": "Here is my drawing of a leaf."},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": picture_png()}},
            ]},
        ],
        "oversized": [
            {"role": "user", "content": "Tell me about this: " + "leaf " * oversize_words},
        ],
    }


def judge_fitting(counted: Optional[int], generated: Optional[int], error: Optional[str]) -> Dict[str, Any]:
    """A fitting case: let through, and counted the prompt generation used."""
    if error:
        return {"status": "FAIL", "reason": error}
    if counted is None or generated is None:
        return {"status": "FAIL", "reason": "a count is missing", "counted": counted, "generated": generated}
    ok = counted == generated
    return {"status": "PASS" if ok else "FAIL", "counted": counted, "generated": generated,
            **({} if ok else {"reason": "the check counted a different prompt from the one generated"})}


def judge_oversized(refusal_code: Optional[str], client_calls: int, log_calls: Optional[int],
                    cloud_calls: int) -> Dict[str, Any]:
    """The oversized case: refused before generation, and never sent to a cloud provider."""
    problems = []
    if refusal_code != "context_too_small":
        problems.append(f"not refused as context_too_small ({refusal_code})")
    if client_calls:
        problems.append("the generation call was made")
    if log_calls is None:
        problems.append("Ollama's request log could not be read")
    elif log_calls:
        problems.append("Ollama logged a generation request")
    if cloud_calls:
        problems.append("a cloud provider was called")
    return {"status": "PASS" if not problems else "FAIL", "refusal": refusal_code,
            "generation_calls": client_calls, "ollama_logged_generations": log_calls,
            "cloud_calls": cloud_calls, **({"reason": "; ".join(problems)} if problems else {})}


def logged_generations(log_path: Optional[Path]) -> Optional[int]:
    if log_path is None or not log_path.exists():
        return None
    return sum(1 for line in log_path.read_text(errors="replace").splitlines() if _GENERATION_PATH.search(line))


def _settings(url: str, model: str, thinking_off_via: str) -> SimpleNamespace:
    # A cloud provider is configured AFTER local, with a key that is never
    # used: the run checks the boundary keeps a refused lesson away from it.
    return SimpleNamespace(
        bede_force_adapter="", bede_adapter_order="local,anthropic",
        anthropic_api_key="sk-ant-boundary-check-not-used", local_llm_base_url=url,
        local_llm_api_key="not-needed", local_llm_model=model,
        local_llm_thinking_off_via=thinking_off_via, openai_api_key="", openai_model="",
        mistral_api_key="", mistral_model="", bede_offline_installation=False,
        local_model_cloud_fallback=False, tutor_model="claude-not-used",
    )


async def run(url: str, model: str, thinking_off_via: str, log_path: Optional[Path]) -> Dict[str, Any]:
    from services.adapters import router
    from services.adapters.context_guard import LocalContextError

    settings = _settings(url, model, thinking_off_via)
    client = router._build("local", settings)
    guard = client._context_guard
    report: Dict[str, Any] = {"model": model, "url": url, "thinking_off_via": thinking_off_via, "cases": {}}
    kind, version = await guard.server_kind()
    report["server"] = {"kind": kind, "version": ".".join(map(str, version)) if version else None}

    # Count real generation calls at the client, under the adapter.
    real_create = client._openai.chat.completions.create
    calls = {"n": 0}

    async def counted_create(**kw):
        calls["n"] += 1
        return await real_create(**kw)
    client._openai.chat.completions.create = counted_create

    caps: List[str] = []
    try:
        resp = await guard._client().post(f"{guard._root}/api/show", json={"model": model})
        caps = list((resp.json() or {}).get("capabilities") or []) if resp.status_code == 200 else []
    except Exception:
        caps = []
    report["capabilities"] = caps

    from services.adapters.openai_compatible_adapter import _build_request

    loaded: Optional[int] = None
    for name, messages in cases(oversize_words=1).items():
        if name == "oversized":
            continue
        if name == "fitting_picture" and "vision" not in caps:
            report["cases"][name] = {"status": "NOT_APPLICABLE", "reason": "the model does not report vision"}
            continue
        kwargs = {"model": model, "system": SYSTEM, "messages": messages, "max_tokens": 32, "temperature": 0}
        counted = generated = None
        error = None
        try:
            request = _build_request(model, kwargs)
            if thinking_off_via == "reasoning_effort":
                request["reasoning_effort"] = "none"
            fit = await guard.check(model, request)
            counted = fit.prompt_tokens
            loaded = fit.loaded_context
            message = await client.messages.create(**kwargs)
            generated = message.usage.input_tokens
        except LocalContextError as exc:
            error = f"refused: {exc.code} {exc.summary()}"
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:200]}"
        report["cases"][name] = judge_fitting(counted, generated, error)

    report["loaded_context"] = loaded
    if loaded is None:
        loaded = await guard.loaded_context(model)
        report["loaded_context"] = loaded
    words = int((loaded or 32768) * 1.5)
    oversized = cases(oversize_words=words)["oversized"]
    before_client, before_log = calls["n"], logged_generations(log_path)

    cloud = {"n": 0}

    class _Cloud:
        class messages:  # noqa: N801 — mirrors the adapter's attribute name
            @staticmethod
            async def create(**kw):
                cloud["n"] += 1
                raise RuntimeError("cloud provider must not be called")

    failover = router.FailoverClient(settings)
    failover._adapter = lambda name: client if name == "local" else _Cloud()
    code = None
    try:
        await failover.messages.create(model=model, system=SYSTEM, messages=oversized, max_tokens=32, temperature=0)
        code = "not_refused"
    except LocalContextError as exc:
        code = exc.code
    except Exception as exc:
        code = f"error_{type(exc).__name__}"
    after_log = logged_generations(log_path)
    report["cases"]["oversized"] = judge_oversized(
        code, calls["n"] - before_client,
        None if after_log is None or before_log is None else after_log - before_log, cloud["n"])
    report["live_order"] = failover._live_order()
    statuses = [c["status"] for c in report["cases"].values()]
    report["status"] = "PASS" if all(s in ("PASS", "NOT_APPLICABLE") for s in statuses) else "FAIL"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--model", required=True)
    parser.add_argument("--thinking-off-via", default="", choices=["", "reasoning_effort"])
    parser.add_argument("--ollama-log", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?/", args.url):
        raise SystemExit("Refusing to run: loopback Ollama only.")
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://probe:probe@127.0.0.1/unused")
    report = asyncio.run(run(args.url, args.model, args.thinking_off_via, args.ollama_log))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}), flush=True)
    for name, case in report["cases"].items():
        print(f"{name}: {case['status']} {case.get('reason', '')}", flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
