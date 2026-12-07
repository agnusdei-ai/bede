"""Check that a whole request fits the local model's loaded context before
the model sees it.

Why this exists (docs/LOCAL_MODEL_COMPARISON.md, "Context length"). Static
prompt measurements indicate a likely context-capacity mismatch under the
documented default configuration: Ollama loads 4,096 tokens of context below
24 GiB of VRAM unless OLLAMA_CONTEXT_LENGTH is set, and Bede's tutoring
prompt alone is many times that. Actual truncation, its location, and its
effects on Bede have not yet been verified on an installed system.

Read from Ollama's source (commit 5823000c, 2026-12-04; not reproduced on a
running server): the OpenAI-compatible endpoint Bede talks to sends no
`truncate` or `shift` field, so both default to true. The server first drops
older conversation messages until the prompt fits, always keeping system
messages and the newest message. When even those do not fit, a text-only
model's runner discards tokens from the front of the prompt and keeps the
first four and the tail, which is where Bede's constitution is not. A model
with an image projector (most of the shipped lineup) cannot context-shift and
answers 400 instead. Either way nothing tells Bede, and the first is silent.

What this guard does, per call, on the local adapter only:

1. Asks the server what it is. Ollama answers ``GET /api/version``; vLLM's
   ``/v1/models`` carries ``max_model_len``. Anything else cannot be checked
   and the turn is refused (`LocalContextUnverifiedError`), never let through
   as though the check had passed.
2. Ollama (0.12.6 or later, the first release with ``truncate`` and
   ``shift`` on /api/chat): sends the same messages and tools to the native
   ``/api/chat`` with ``truncate: false`` and ``shift: false`` and one token
   to generate. The server renders the request through the model's own chat
   template and counts it with the model's own tokenizer, tools and template
   overhead included, and refuses rather than truncating when it does not
   fit. ``prompt_eval_count`` is that exact count. Then ``GET /api/ps`` gives
   the context the server actually loaded for this model (not the setting,
   not the model's advertised maximum). The request fits when the count plus
   the call's ``max_tokens`` is within it.
3. vLLM: ``max_model_len`` is the loaded context. ``POST /tokenize`` with the
   chat messages, tools and the same ``chat_template_kwargs`` as the real
   call gives the count. A server that does not answer it with a whole
   number (no /tokenize, an error, a malformed reply) is refused as
   unverified, like Ollama without a count: vLLM's own 400 for a prompt
   plus ``max_tokens`` beyond ``max_model_len`` still backs the check up,
   but a refusal from the server after the call is not a check before it.

A request that does not fit raises `LocalContextTooSmallError`; the failover
router stops there (it never moves the turn to a cloud provider), and the
adult is told what to change. The child's words never appear in anything
this module logs or raises: only counts, the model name and the server kind.

Cost, not measured: on Ollama every local call is preceded by one call that
processes the prompt and generates one token. With one server slot the real
call that follows reuses the processed prompt, so the added cost should be
close to one generated token; with several slots or several children at once
it can be a second full prompt evaluation. This is recorded as unmeasured in
docs/LOCAL_TOKEN_COMPACTION.md.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

#: First Ollama release whose /api/chat honours ``truncate`` and ``shift``
#: (ollama/ollama commit 6544e147, "Reapply add truncate and shift
#: parameters", first tagged v0.12.6). An older server silently ignores both
#: fields, so its count could be of an already-truncated prompt.
OLLAMA_MIN_VERSION: Tuple[int, int, int] = (0, 12, 6)

#: Reply allowance used when a call names no max_tokens. Every call Bede
#: makes today names one; this only keeps the check meaningful if one does not.
DEFAULT_REPLY_ALLOWANCE = 1024

_SERVER_KIND_TTL_SECONDS = 300.0
_QUICK_TIMEOUT_SECONDS = 5.0
#: A count on a slow computer evaluates the whole prompt; give it the same
#: room the real call gets (openai_compatible_adapter's strict transport).
_COUNT_TIMEOUT_SECONDS = 600.0

_CONTEXT_REFUSAL_WORDS = ("context length", "context window", "maximum context", "exceeds")

#: What the adult is told, in Setup and in the alert email. Static, so it can
#: never carry a child's words; the counts go in the audit detail.
TOO_SMALL_FIX = (
    "The local model server loaded less context than one lesson needs, so Bede "
    "stopped the lesson instead of letting the model see part of it. On the "
    "computer running Ollama, set OLLAMA_CONTEXT_LENGTH to at least the number "
    "in the alert (context_needed), restart Ollama, and try again; on vLLM, "
    "raise --max-model-len. A model with a smaller memory footprint leaves "
    "room for more context on the same computer."
)
UNVERIFIED_FIX = (
    "This local model setup is unsupported or could not be verified: Bede could "
    "not confirm that the server holds a whole lesson, so it stopped the lesson "
    "instead of risking a cut-off prompt. The lesson itself is kept. Bede can "
    "verify Ollama 0.12.6 or later and vLLM. Update Ollama, or check that the "
    "server is running and LOCAL_LLM_BASE_URL points at it, then press Check in "
    "Setup's AI provider card."
)


class LocalContextError(RuntimeError):
    """The request was not sent to the local model because it could not be
    shown to fit. Deliberately not a ConnectionError: the failover router
    stops on it instead of trying a cloud provider."""

    code = "context_unverified"
    fix = UNVERIFIED_FIX

    def __init__(
        self, reason: str, *, server: str = "", model: str = "",
        needed: Optional[int] = None, loaded: Optional[int] = None,
    ) -> None:
        self.reason = reason
        self.server = server
        self.model = model
        self.needed = needed
        self.loaded = loaded
        super().__init__(self.summary())

    def summary(self) -> str:
        parts = [f"reason={self.reason}"]
        if self.server:
            parts.append(f"server={self.server}")
        if self.needed is not None:
            parts.append(f"context_needed={self.needed}")
        if self.loaded is not None:
            parts.append(f"context_loaded={self.loaded}")
        return " ".join(parts)


class LocalContextTooSmallError(LocalContextError):
    code = "context_too_small"
    fix = TOO_SMALL_FIX


class LocalContextUnverifiedError(LocalContextError):
    code = "context_unverified"
    fix = UNVERIFIED_FIX


@dataclass(frozen=True)
class FitReport:
    server: str
    prompt_tokens: Optional[int]
    reply_allowance: int
    loaded_context: int

    @property
    def needed(self) -> Optional[int]:
        if self.prompt_tokens is None:
            return None
        return self.prompt_tokens + self.reply_allowance


def _parse_version(text: str) -> Optional[Tuple[int, int, int]]:
    match = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", text or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def server_root(base_url: str) -> str:
    """The server address without the OpenAI-compatible ``/v1`` suffix."""
    root = (base_url or "").rstrip("/")
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    return root


#: The data-URL prefixes Ollama's OpenAI-compatible endpoint accepts for a
#: picture (openai.decodeImageURL); anything else it refuses, so the count
#: must not accept it either.
_OLLAMA_IMAGE_PREFIXES = tuple(f"data:image/{t};base64," for t in ("jpeg", "jpg", "png", "webp")) + (
    "data:;base64,",
)


def _unsupported(what: str) -> "LocalContextUnverifiedError":
    return LocalContextUnverifiedError(f"request_shape_unsupported_{what}", server="ollama")


def _native_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The messages Ollama builds from Bede's OpenAI-shaped request.

    The real lesson call goes to Ollama's OpenAI-compatible endpoint, which
    converts it with ``openai.FromChatRequest`` and hands the result to the
    same chat handler, template and tokenizer as native ``/api/chat``. The
    count is only of the right prompt if this produces what that conversion
    produces, so it follows it for every shape Bede sends: a string content is
    one message; a list content becomes one message per part, in order, a
    text part as its text and a picture as a message with no text and the
    picture in ``images`` (the parts are NOT joined, which would render a
    different prompt). ``tests/test_ollama_message_parity.py`` holds this to
    vectors produced by Ollama's own conversion code.

    Shapes Bede never sends (assistant tool calls, tool-role messages, audio
    parts, a picture by web address, an unknown part) are refused rather than
    approximated: a count of a different prompt is not a check.
    """
    out: List[Dict[str, Any]] = []
    for message in messages:
        role = str(message.get("role", "user")).lower()
        if message.get("tool_calls") or role == "tool":
            raise _unsupported("tool_message")
        content = message.get("content", "")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if not isinstance(content, list):
            raise _unsupported("content_type")
        for part in content:
            kind = part.get("type") if isinstance(part, dict) else None
            if kind == "text" and isinstance(part.get("text"), str):
                out.append({"role": role, "content": part["text"]})
            elif kind == "image_url":
                ref = part.get("image_url")
                url = ref.get("url") if isinstance(ref, dict) else ref
                if not isinstance(url, str):
                    raise _unsupported("image")
                prefix = next((p for p in _OLLAMA_IMAGE_PREFIXES if url.startswith(p)), None)
                if prefix is None:
                    raise _unsupported("image")
                out.append({"role": role, "content": "", "images": [url[len(prefix):]]})
            else:
                raise _unsupported("part")
    return out


def reply_allowance(request: Dict[str, Any]) -> int:
    value = request.get("max_tokens")
    return int(value) if isinstance(value, int) and value > 0 else DEFAULT_REPLY_ALLOWANCE


def _names_model(entry: Dict[str, Any], model: str) -> bool:
    names = {str(entry.get("name", "")), str(entry.get("model", ""))}
    wanted = {model, model if ":" in model else f"{model}:latest"}
    return bool(names & wanted)


def _model_limit(value: Any) -> Optional[int]:
    """A vLLM ``max_model_len`` as a whole positive number, or None.

    bool is an int in Python, so ``true`` would otherwise read as a context of
    one token and be refused as too small instead of as unverified; a limit
    that is not a number is not a limit (owner direction 2026-12-06: a missing
    or malformed model-limit response fails closed as unverified)."""
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


class ContextGuard:
    """One per local adapter client. Holds a small HTTP client that never
    reads proxy settings and never follows redirects, like the adapter's own
    strict transport."""

    def __init__(self, base_url: str, *, http: Any = None) -> None:
        self._base_url = (base_url or "").rstrip("/")
        self._root = server_root(base_url)
        self._http = http
        self._kind: Optional[Tuple[str, Any]] = None
        self._kind_at = 0.0

    def _client(self) -> Any:
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(
                follow_redirects=False, trust_env=False,
                timeout=httpx.Timeout(_COUNT_TIMEOUT_SECONDS, connect=5.0),
            )
        return self._http

    async def _get_json(self, url: str) -> Tuple[int, Any]:
        resp = await self._client().get(url, timeout=_QUICK_TIMEOUT_SECONDS)
        try:
            return resp.status_code, resp.json()
        except ValueError:
            return resp.status_code, None

    async def server_kind(self) -> Tuple[str, Any]:
        """("ollama", version tuple), ("vllm", models listing) or ("unknown", None).
        Cached for a few minutes; the listing is re-read on every check."""
        now = time.monotonic()
        if self._kind is not None and now - self._kind_at < _SERVER_KIND_TTL_SECONDS:
            return self._kind
        kind: Tuple[str, Any] = ("unknown", None)
        try:
            status, body = await self._get_json(f"{self._root}/api/version")
            if status == 200 and isinstance(body, dict) and "version" in body:
                kind = ("ollama", _parse_version(str(body["version"])))
        except Exception as exc:
            log.debug("Ollama version probe failed: %s", type(exc).__name__)
        if kind[0] == "unknown":
            try:
                status, body = await self._get_json(f"{self._base_url}/models")
                data = body.get("data") if isinstance(body, dict) else None
                if status == 200 and isinstance(data, list) and any(
                    isinstance(e, dict) and "max_model_len" in e for e in data
                ):
                    kind = ("vllm", None)
            except Exception as exc:
                log.debug("vLLM models probe failed: %s", type(exc).__name__)
        self._kind, self._kind_at = kind, now
        return kind

    async def check(self, model: str, request: Dict[str, Any]) -> FitReport:
        kind, info = await self.server_kind()
        if kind == "ollama":
            return await self._check_ollama(model, request, info)
        if kind == "vllm":
            return await self._check_vllm(model, request)
        raise LocalContextUnverifiedError("server_not_recognised", model=model)

    async def loaded_context(self, model: str) -> Optional[int]:
        """The context the server has this model loaded with, or None."""
        kind, _ = await self.server_kind()
        if kind == "ollama":
            return await self._ollama_loaded_context(model)
        if kind == "vllm":
            status, body = await self._get_json(f"{self._base_url}/models")
            for entry in (body or {}).get("data") or [] if status == 200 else []:
                if isinstance(entry, dict) and entry.get("id") == model:
                    return _model_limit(entry.get("max_model_len"))
        return None

    # ── Ollama ────────────────────────────────────────────────────────────

    async def _check_ollama(
        self, model: str, request: Dict[str, Any], version: Optional[Tuple[int, int, int]],
    ) -> FitReport:
        if version is None or version < OLLAMA_MIN_VERSION:
            raise LocalContextUnverifiedError("ollama_too_old", server="ollama", model=model)
        allowance = reply_allowance(request)
        body: Dict[str, Any] = {
            "model": model,
            "messages": _native_messages(request.get("messages", [])),
            "stream": False,
            # Refuse rather than drop history or shift the prompt: the count
            # must be of the whole request, and an over-long one must fail.
            "truncate": False,
            "shift": False,
            "options": {"num_predict": 1},
        }
        if request.get("tools"):
            body["tools"] = request["tools"]
        if request.get("reasoning_effort") == "none":
            # The real call turns thinking off this way; the template renders
            # differently with it, so the count must use the same choice.
            body["think"] = False
        try:
            resp = await self._client().post(f"{self._root}/api/chat", json=body)
        except Exception as exc:
            raise LocalContextUnverifiedError(
                f"count_failed_{type(exc).__name__}", server="ollama", model=model,
            ) from exc
        loaded = await self._ollama_loaded_context(model)
        if resp.status_code != 200:
            text = (resp.text or "").lower()
            if resp.status_code in (400, 413) and any(w in text for w in _CONTEXT_REFUSAL_WORDS):
                raise LocalContextTooSmallError(
                    "prompt_longer_than_context", server="ollama", model=model, loaded=loaded,
                )
            raise LocalContextUnverifiedError(
                f"count_status_{resp.status_code}", server="ollama", model=model,
            )
        try:
            count = int(resp.json().get("prompt_eval_count"))
        except (ValueError, TypeError, AttributeError):
            raise LocalContextUnverifiedError("count_missing", server="ollama", model=model) from None
        if loaded is None:
            raise LocalContextUnverifiedError(
                "loaded_context_unknown", server="ollama", model=model, needed=count + allowance,
            )
        report = FitReport("ollama", count, allowance, loaded)
        if report.needed > loaded:
            raise LocalContextTooSmallError(
                "reply_does_not_fit", server="ollama", model=model,
                needed=report.needed, loaded=loaded,
            )
        return report

    async def _ollama_loaded_context(self, model: str) -> Optional[int]:
        try:
            status, body = await self._get_json(f"{self._root}/api/ps")
        except Exception:
            return None
        if status != 200 or not isinstance(body, dict):
            return None
        for entry in body.get("models") or []:
            if isinstance(entry, dict) and _names_model(entry, model):
                value = entry.get("context_length")
                return int(value) if isinstance(value, int) and value > 0 else None
        return None

    # ── vLLM ──────────────────────────────────────────────────────────────

    async def _check_vllm(self, model: str, request: Dict[str, Any]) -> FitReport:
        allowance = reply_allowance(request)
        try:
            status, body = await self._get_json(f"{self._base_url}/models")
        except Exception as exc:
            raise LocalContextUnverifiedError(
                f"models_failed_{type(exc).__name__}", server="vllm", model=model,
            ) from exc
        loaded = None
        for entry in (body or {}).get("data") or [] if status == 200 else []:
            if isinstance(entry, dict) and entry.get("id") == model:
                loaded = _model_limit(entry.get("max_model_len"))
        if loaded is None:
            raise LocalContextUnverifiedError("loaded_context_unknown", server="vllm", model=model)
        count: Optional[int] = None
        reason = "count_missing"
        try:
            payload: Dict[str, Any] = {
                "model": model,
                "messages": request.get("messages", []),
                "add_generation_prompt": True,
            }
            if request.get("tools"):
                payload["tools"] = request["tools"]
            kwargs = (request.get("extra_body") or {}).get("chat_template_kwargs")
            if kwargs:
                # The real call turns thinking off through the template; the
                # count must render the same template.
                payload["chat_template_kwargs"] = kwargs
            resp = await self._client().post(
                f"{self._root}/tokenize", json=payload, timeout=_QUICK_TIMEOUT_SECONDS * 6,
            )
            if resp.status_code != 200:
                reason = f"tokenize_status_{resp.status_code}"
            else:
                body = resp.json()
                value = body.get("count") if isinstance(body, dict) else None
                # bool is an int in Python; a count of True is not a count.
                if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                    count = value
                else:
                    reason = "count_malformed"
        except Exception as exc:
            log.debug("vLLM tokenize failed: %s", type(exc).__name__)
            reason = f"tokenize_failed_{type(exc).__name__}"
        if count is None:
            # Fail closed: a turn whose length could not be counted is not
            # sent. vLLM's own 400 (mapped to LocalContextTooSmallError by
            # openai_compatible_adapter) remains a second line, not the check.
            raise LocalContextUnverifiedError(reason, server="vllm", model=model)
        report = FitReport("vllm", count, allowance, loaded)
        if report.needed is not None and report.needed > loaded:
            raise LocalContextTooSmallError(
                "reply_does_not_fit", server="vllm", model=model,
                needed=report.needed, loaded=loaded,
            )
        return report


def is_context_refusal(exc: BaseException) -> bool:
    """A model server's own 400 saying the request is longer than its
    context (vLLM's "maximum context length", Ollama's "longer than the
    context length"). Reads the server's message, never the request."""
    status = getattr(exc, "status_code", None)
    if status not in (400, 413):
        return False
    text = " ".join(str(exc).split()).lower()
    return "context length" in text or "maximum context" in text or "context window" in text
