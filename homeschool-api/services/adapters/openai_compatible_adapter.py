"""OpenAI-compatible adapter — one class for every non-Anthropic provider.

A single `OpenAICompatibleClient`, parameterized by `base_url` + `api_key` +
`model`, presents the Anthropic `.messages.stream()`/`.messages.create()`
surface ai_service.py expects, implemented on top of OpenAI's
`/v1/chat/completions` via the `openai` SDK's `AsyncOpenAI` (with `base_url`
overridden). Because vLLM, Mistral, Together, HF TGI, LM Studio, etc. all
expose that same OpenAI-compatible endpoint, this one class covers:

  * OpenAI itself (default base_url)
  * a self-hosted vLLM server (recommended model
    mistralai/Mistral-Small-3.2-24B-Instruct-2506; start vLLM with
    `--tool-call-parser mistral --enable-auto-tool-choice` so it emits tool
    calls in the OpenAI `tool_calls` shape this adapter reads back)
  * Ollama's OpenAI-compatible endpoint, which is what the installers set up
  * Mistral's API
  * any other OpenAI-compatible or HF Inference endpoint

The translation is symmetric:

  request  (Anthropic → OpenAI):  system block(s) → a `system` role message;
           `tools`(input_schema) → `tools`(function.parameters); `tool_choice`
           auto/any/tool → auto/required/named-function; `max_tokens` passthrough;
           a user turn's `{"type":"image",...}` block (invite_handwriting's
           drawing submissions) → `{"type":"image_url",...}` — requires a
           vision-capable model on the far end (OpenAI's default gpt-4.1-mini
           is; a non-vision local/self-hosted model configured here is not,
           and would receive an image part it can't use).
  response (OpenAI → Anthropic):  streamed text deltas → `content_block_delta`
           `text_delta`; streamed `tool_calls` → a `content_block_start`
           `tool_use` + `input_json_delta` + `content_block_stop` triple per
           call; `usage.prompt_tokens`/`completion_tokens` →
           `.usage.input_tokens`/`.output_tokens`.

`openai` is imported lazily inside `__init__` so a deployment that never
configures a non-Anthropic provider (the default) doesn't need the package
installed or imported at all.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

from .context_guard import (
    ContextGuard,
    LocalContextError,
    LocalContextTooSmallError,
    is_context_refusal,
)
from .base import (
    AdapterMessage,
    AdapterUsage,
    StreamEvent,
    TextBlock,
    ToolUseBlock,
    _Delta,
)

log = logging.getLogger(__name__)


# ── The local model's name when LOCAL_LLM_MODEL is not set ───────────────────
# docs/DECISIONS.md entry 43. LOCAL_LLM_MODEL has no default model name any
# more (core/config.py): an empty value means "not set". An explicitly set
# name is always used unchanged. When it is not set, the local server is
# asked which models it serves (GET /models, which only lists: it never
# downloads, replaces or deletes anything). Exactly one model is an
# unambiguous older setup, from before the default changed, and that model
# is used. Several, none, or a server that cannot be reached is never
# guessed at: the local adapter fails with a configuration error that names
# the setting to add.

LOCAL_MODEL_FIX = "add LOCAL_LLM_MODEL=<the model your server serves> to .env and restart Bede"


class LocalModelNotConfiguredError(RuntimeError):
    """LOCAL_LLM_MODEL is not set and the local server does not name exactly
    one model, so Bede will not guess which one to use."""

    fix = LOCAL_MODEL_FIX


class LocalModelUnreachableError(LocalModelNotConfiguredError, ConnectionError):
    """LOCAL_LLM_MODEL is not set and the local server could not be asked
    which model it serves. Also a ConnectionError, so failover treats it
    exactly as it already treats an unreachable local server."""


# base_url -> the one model that server was found to serve. Shared by every
# client in the process (ordinary tutoring, resolve_local_only's fresh
# clients, the Locuto listener) so the server is asked once and the finding
# is logged once.
_DISCOVERED_MODELS: Dict[str, str] = {}
_LOGGED_PROBLEMS: set = set()


def backend_failure_detail(exc: BaseException) -> str:
    """What an AI_BACKEND_FAILURE audit detail says about `exc`: its type,
    and for a local-model configuration error the setting to add, so the
    alert a parent receives names the fix instead of a bare failure. Never
    the exception message, which on other paths can echo a child's words."""
    detail = f"error={type(exc).__name__}"
    fix = getattr(exc, "fix", None)
    if isinstance(exc, LocalModelNotConfiguredError) and fix:
        detail += f" fix={fix}"
    if isinstance(exc, LocalContextError):
        # Counts, the model name and the server kind only: never the request.
        detail += f" {exc.summary()} fix={exc.fix}"
    return detail


def _log_problem_once(base_url: str, kind: str, message: str) -> None:
    key = (base_url, kind)
    if key not in _LOGGED_PROBLEMS:
        _LOGGED_PROBLEMS.add(key)
        log.error("%s", message)


# ── request translation: Anthropic Messages shape → OpenAI chat shape ────────

def _flatten_system(system: Any) -> Optional[str]:
    """Anthropic `system` is either a plain string (summary/profile calls) or a
    list of `{"type":"text","text":...,"cache_control":...}` blocks (the tutor's
    cached static+subject prompt). OpenAI has no separate system field or
    cache_control concept — collapse either form to one system-role string."""
    if system is None:
        return None
    if isinstance(system, str):
        return system
    parts: List[str] = []
    for block in system:
        if isinstance(block, dict):
            text = block.get("text", "")
        else:
            text = getattr(block, "text", "")
        if text:
            parts.append(text)
    return "\n\n".join(parts) if parts else None


def _translate_content(content: Any) -> Any:
    """ai_service passes string message content, but Anthropic content can
    also be a list of blocks — most notably the drawing_image turn built in
    stream_tutor_response for invite_handwriting submissions, an
    {"type":"image",...} block alongside a {"type":"text",...} caption (see
    ai_service.py's "Multimodal turn" comment). A list with NO image
    collapses to a single string, same as before this function existed. A
    list WITH an image must stay a list of parts — OpenAI's vision format
    requires content to be [{"type":"text",...}, {"type":"image_url",...}]
    rather than a flattened string, or the model never receives the image at
    all (sacred_rules #12 — "name a specific, genuine detail" from a
    submitted drawing — is otherwise unfulfillable through this adapter)."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content)

    parts: List[Dict[str, Any]] = []
    has_image = False
    for block in content:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type")
        if block_type == "text":
            parts.append({"type": "text", "text": block.get("text", "")})
        elif block_type == "tool_result":
            inner = block.get("content", "")
            text = inner if isinstance(inner, str) else json.dumps(inner)
            parts.append({"type": "text", "text": text})
        elif block_type == "image":
            has_image = True
            source = block.get("source", {})
            media_type = source.get("media_type", "image/png")
            data = source.get("data", "")
            parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{media_type};base64,{data}"},
            })

    if has_image:
        return parts
    return "\n".join(p["text"] for p in parts if p.get("type") == "text")


def _translate_messages(system: Any, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    system_text = _flatten_system(system)
    if system_text:
        out.append({"role": "system", "content": system_text})
    for m in messages:
        role = m.get("role", "user")
        out.append({"role": role, "content": _translate_content(m.get("content", ""))})
    return out


def _translate_tools(tools: Optional[List[Dict[str, Any]]]) -> Optional[List[Dict[str, Any]]]:
    if not tools:
        return None
    out: List[Dict[str, Any]] = []
    for t in tools:
        # Strip Anthropic-only cache_control; map input_schema → parameters.
        out.append(
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema", {"type": "object", "properties": {}}),
                },
            }
        )
    return out


def _translate_tool_choice(tool_choice: Optional[Dict[str, Any]]) -> Optional[Any]:
    if not tool_choice:
        return None
    kind = tool_choice.get("type")
    if kind == "auto":
        return "auto"
    if kind == "any":
        return "required"
    if kind == "tool" and tool_choice.get("name"):
        return {"type": "function", "function": {"name": tool_choice["name"]}}
    return None


def _build_request(model: str, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    req: Dict[str, Any] = {
        "model": model,
        "messages": _translate_messages(kwargs.get("system"), kwargs.get("messages", [])),
    }
    if "max_tokens" in kwargs and kwargs["max_tokens"] is not None:
        req["max_tokens"] = kwargs["max_tokens"]
    if "temperature" in kwargs and kwargs["temperature"] is not None:
        req["temperature"] = kwargs["temperature"]
    tools = _translate_tools(kwargs.get("tools"))
    if tools:
        req["tools"] = tools
    tc = _translate_tool_choice(kwargs.get("tool_choice"))
    if tc is not None:
        req["tool_choice"] = tc
    return req


# ── response translation: OpenAI → Anthropic ─────────────────────────────────

_FINISH_REASON_MAP = {
    "stop": "end_turn",
    "length": "max_tokens",
    "tool_calls": "tool_use",
    "content_filter": "refusal",
    "function_call": "tool_use",
}


class _StreamContext:
    """Async context manager mirroring the Anthropic SDK's stream object.

    Text deltas are re-emitted live (so the child still sees Bede type in real
    time). Tool calls are accumulated across OpenAI chunks by index, then
    replayed at end-of-stream as one clean
    start → input_json_delta → stop triple per call — which is exactly the
    sequence ai_service's tool buffer expects (it only acts on
    content_block_stop, and its input_json_delta handler assumes a single open
    block, so emitting each tool's triple in full before the next keeps that
    invariant)."""

    def __init__(self, client: "OpenAICompatibleClient", request: Dict[str, Any]) -> None:
        self._client = client
        self._request = request
        self._raw = None
        self._final: Optional[AdapterMessage] = None

    async def __aenter__(self) -> "_StreamContext":
        self._request["model"] = await self._client._resolved_model()
        await self._client._check_context(self._request)
        try:
            self._raw = await self._client._openai.chat.completions.create(
                stream=True,
                stream_options={"include_usage": True},
                **self._request,
            )
        except Exception as exc:
            self._client._raise_if_context_refusal(exc)
            raise
        return self

    async def __aexit__(self, *exc: Any) -> None:
        close = getattr(self._raw, "close", None)
        if close is not None:
            try:
                await close()
            except Exception as exc:
                # Closing a finished stream must never fail the turn, but a
                # close that keeps failing is a leak worth being able to see.
                log.debug("Closing the model stream failed: %s", type(exc).__name__)

    async def __aiter__(self):
        text_parts: List[str] = []
        # index → {"id","name","args"} preserving first-seen order
        tool_calls: "Dict[int, Dict[str, str]]" = {}
        usage = AdapterUsage()
        finish_reason: Optional[str] = None

        async for chunk in self._raw:
            ch_usage = getattr(chunk, "usage", None)
            if ch_usage is not None:
                usage = AdapterUsage(
                    input_tokens=getattr(ch_usage, "prompt_tokens", 0) or 0,
                    output_tokens=getattr(ch_usage, "completion_tokens", 0) or 0,
                )
            if not getattr(chunk, "choices", None):
                continue
            choice = chunk.choices[0]
            if getattr(choice, "finish_reason", None):
                finish_reason = choice.finish_reason
            delta = getattr(choice, "delta", None)
            if delta is None:
                continue

            text = getattr(delta, "content", None)
            if text:
                text_parts.append(text)
                yield StreamEvent(
                    type="content_block_delta",
                    delta=_Delta(type="text_delta", text=text),
                )

            for tc in getattr(delta, "tool_calls", None) or []:
                idx = getattr(tc, "index", 0) or 0
                slot = tool_calls.setdefault(idx, {"id": "", "name": "", "args": ""})
                if getattr(tc, "id", None):
                    slot["id"] = tc.id
                fn = getattr(tc, "function", None)
                if fn is not None:
                    if getattr(fn, "name", None):
                        slot["name"] = fn.name
                    if getattr(fn, "arguments", None):
                        slot["args"] += fn.arguments

        # Replay accumulated tool calls as clean Anthropic event triples.
        content_blocks: List[Any] = []
        if text_parts:
            content_blocks.append(TextBlock("".join(text_parts)))

        for idx in sorted(tool_calls):
            slot = tool_calls[idx]
            if not slot["name"]:
                continue
            call_id = slot["id"] or f"call_{idx}"
            yield StreamEvent(
                type="content_block_start",
                index=idx,
                content_block=ToolUseBlock(id=call_id, name=slot["name"], input={}),
            )
            if slot["args"]:
                yield StreamEvent(
                    type="content_block_delta",
                    index=idx,
                    delta=_Delta(type="input_json_delta", partial_json=slot["args"]),
                )
            yield StreamEvent(type="content_block_stop", index=idx)
            try:
                parsed = json.loads(slot["args"]) if slot["args"] else {}
            except json.JSONDecodeError:
                parsed = {}
            content_blocks.append(ToolUseBlock(id=call_id, name=slot["name"], input=parsed))

        self._final = AdapterMessage(
            content=content_blocks,
            usage=usage,
            stop_reason=_FINISH_REASON_MAP.get(finish_reason or "", finish_reason),
            model=self._request.get("model", ""),
        )

    async def get_final_message(self) -> AdapterMessage:
        if self._final is None:
            self._final = AdapterMessage(content=[], usage=AdapterUsage())
        return self._final


def _apply_thinking_switch(request: Dict[str, Any], switch: str) -> Dict[str, Any]:
    """Ask a thinking-capable model to answer without thinking first, using
    exactly the mechanism LOCAL_LLM_THINKING_OFF_VIA names (core/config.py).
    Empty adds nothing, so the request is byte-for-byte what it was before."""
    if switch == "reasoning_effort":
        request["reasoning_effort"] = "none"
    elif switch == "chat_template_kwargs":
        extra = dict(request.get("extra_body") or {})
        kwargs = dict(extra.get("chat_template_kwargs") or {})
        kwargs["enable_thinking"] = False
        extra["chat_template_kwargs"] = kwargs
        request["extra_body"] = extra
    return request


class _Messages:
    def __init__(self, client: "OpenAICompatibleClient") -> None:
        self._client = client

    def _request(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        return _apply_thinking_switch(
            _build_request(self._client._model, kwargs), self._client._thinking_off_via,
        )

    def stream(self, **kwargs: Any) -> _StreamContext:
        request = self._request(kwargs)
        return _StreamContext(self._client, request)

    async def create(self, **kwargs: Any) -> AdapterMessage:
        request = self._request(kwargs)
        request["model"] = await self._client._resolved_model()
        await self._client._check_context(request)
        try:
            resp = await self._client._openai.chat.completions.create(**request)
        except Exception as exc:
            self._client._raise_if_context_refusal(exc)
            raise
        choice = resp.choices[0]
        msg = choice.message

        content_blocks: List[Any] = []
        if getattr(msg, "content", None):
            content_blocks.append(TextBlock(msg.content))
        for tc in getattr(msg, "tool_calls", None) or []:
            fn = getattr(tc, "function", None)
            if fn is None:
                continue
            try:
                parsed = json.loads(fn.arguments) if fn.arguments else {}
            except json.JSONDecodeError:
                parsed = {}
            content_blocks.append(
                ToolUseBlock(id=getattr(tc, "id", "") or "", name=fn.name, input=parsed)
            )

        ch_usage = getattr(resp, "usage", None)
        usage = AdapterUsage(
            input_tokens=getattr(ch_usage, "prompt_tokens", 0) or 0 if ch_usage else 0,
            output_tokens=getattr(ch_usage, "completion_tokens", 0) or 0 if ch_usage else 0,
        )
        return AdapterMessage(
            content=content_blocks,
            usage=usage,
            stop_reason=_FINISH_REASON_MAP.get(
                choice.finish_reason or "", choice.finish_reason
            ),
            model=getattr(resp, "model", request.get("model", "")),
        )


class OpenAICompatibleClient:
    """Anthropic-shaped `_client` backed by any OpenAI-compatible endpoint.

    `base_url` empty ⇒ real OpenAI; set it to e.g.
    `http://gpu-box.lan:8000/v1` for a self-hosted vLLM server. `api_key` is
    still required by the OpenAI SDK even for a keyless local server — pass any
    non-empty placeholder (see `local_llm_api_key`'s default)."""

    def __init__(
        self, *, base_url: str = "", api_key: str = "", model: str = "",
        strict_local_transport: bool = False, discover_model: bool = False,
        thinking_off_via: str = "", context_guard: bool = False,
    ) -> None:
        # Enforce at the adapter construction boundary too, not just the
        # router. A direct caller must not bypass school-pilot egress policy
        # by omitting strict_local_transport or selecting an experiment URL.
        from core.coppa_provider_policy import (
            enforcement_enabled, require_qualified_local_endpoint,
        )
        enforced = enforcement_enabled()
        if strict_local_transport and not enforced:
            raise PermissionError("Strict local transport requires active egress policy")
        if enforced:
            require_qualified_local_endpoint(base_url)
            strict_local_transport = True

        # Lazy import: keeps `openai` off the import path for Anthropic-only
        # (default) deployments — see this module's docstring.
        from openai import AsyncOpenAI

        client_kwargs: Dict[str, Any] = {"api_key": api_key or "not-needed"}
        if base_url:
            client_kwargs["base_url"] = base_url
        if strict_local_transport:
            # The SDK's default HTTP client can inherit HTTP(S)_PROXY and
            # follow server redirects. Both defeat an address-only local
            # endpoint check. Use an explicit isolated transport for the
            # institutional pilot, shared by streaming and nonstreaming calls.
            import httpx
            client_kwargs["http_client"] = httpx.AsyncClient(
                follow_redirects=False,
                trust_env=False,
                # Match the SDK's long inference timeout; the default httpx
                # 5-second read timeout would break normal local generation.
                timeout=httpx.Timeout(600.0, connect=5.0),
            )
        self._openai = AsyncOpenAI(**client_kwargs)
        self._base_url = base_url
        self._model = (model or "").strip()
        # Only the local adapter discovers its model (router._build passes
        # it). Every other provider keeps sending exactly what it was given.
        self._discover_model = discover_model
        # Only the local adapter is given one (router._build). See
        # _apply_thinking_switch.
        if thinking_off_via not in ("", "reasoning_effort", "chat_template_kwargs"):
            raise ValueError(f"Unknown thinking switch {thinking_off_via!r}")
        self._thinking_off_via = thinking_off_via
        # Only the local adapter checks that a request fits the context the
        # server loaded (router._build); see context_guard.py.
        self._context_guard: Optional[ContextGuard] = (
            ContextGuard(base_url) if context_guard else None
        )
        self.messages = _Messages(self)

    async def _check_context(self, request: Dict[str, Any]) -> None:
        if self._context_guard is not None:
            await self._context_guard.check(request["model"], request)

    def _raise_if_context_refusal(self, exc: BaseException) -> None:
        """The server itself refused the request as longer than its context
        (vLLM does this for prompt plus max_tokens). Report it as the same
        context error the guard raises, so it is never failed over."""
        if self._context_guard is not None and is_context_refusal(exc):
            raise LocalContextTooSmallError(
                "server_refused_length", model=str(self._model),
            ) from exc

    async def _resolved_model(self) -> str:
        """The model name to send. An explicit name is used unchanged; see
        LocalModelNotConfiguredError above for what happens without one."""
        if self._model or not self._discover_model:
            return self._model
        known = _DISCOVERED_MODELS.get(self._base_url)
        if known:
            self._model = known
            return known
        try:
            listing = await asyncio.wait_for(self._openai.models.list(), timeout=10.0)
            served = sorted({m.id for m in listing.data if getattr(m, "id", None)})
        except Exception as exc:
            message = (
                f"LOCAL_LLM_MODEL is not set, and the local model server at "
                f"{self._base_url} could not be reached to ask which model it serves "
                f"({type(exc).__name__}). Start the server, or {LOCAL_MODEL_FIX}."
            )
            _log_problem_once(self._base_url, "unreachable", message)
            raise LocalModelUnreachableError(message) from exc
        if len(served) != 1:
            shown = ", ".join(served[:5]) + (", ..." if len(served) > 5 else "")
            message = (
                f"LOCAL_LLM_MODEL is not set, and the local model server at "
                f"{self._base_url} serves {len(served)} models"
                f"{' (' + shown + ')' if served else ''}, so Bede will not guess "
                f"which one to use: {LOCAL_MODEL_FIX}."
            )
            _log_problem_once(self._base_url, f"count={len(served)}", message)
            raise LocalModelNotConfiguredError(message)
        model = served[0]
        _DISCOVERED_MODELS[self._base_url] = model
        log.info(
            "LOCAL_LLM_MODEL is not set; the local model server at %s serves exactly "
            "one model, %s, so Bede is using it. Add LOCAL_LLM_MODEL=%s to .env to "
            "make this explicit.", self._base_url, model, model,
        )
        self._model = model
        return model

    async def is_reachable(self, timeout_seconds: float = 5.0) -> bool:
        """
        Lightweight reachability check — GETs the server's /models list (the
        one OpenAI-compatible endpoint every real target here exposes: vLLM,
        Ollama's compat layer, LM Studio, a real OpenAI/Mistral endpoint)
        instead of a real chat completion, so this costs no tokens and never
        touches the actual model. Used only for main.py's periodic local-
        adapter health check — never on the request path itself, where a
        slow/dead server is already caught by the existing stall timeout and
        FailoverClient's circuit breaker. AsyncOpenAI's own default timeout
        is minutes long (fine for a real tutoring call, far too slow for a
        background health probe), hence the explicit short override here
        rather than relying on the client's construction-time default.
        """
        try:
            await asyncio.wait_for(self._openai.models.list(), timeout=timeout_seconds)
            return True
        except Exception:
            return False
