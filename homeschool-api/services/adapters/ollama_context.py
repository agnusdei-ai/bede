"""Make sure a local Ollama model runs with enough context for Bede.

Bede's first tutoring turn is about 17,000 to 19,000 tokens before the
conversation starts (its rules and constitution, about 8,500, plus the tool
descriptions, about 8,800; measured with Mistral's own tokenizer on the real
stream_tutor_response call for grades K, 3, 6 and 10, English and Spanish).
Ollama gives a model 4,096 tokens of context by default on any machine with
less than 24 GiB of GPU memory (docs.ollama.com/context-length), which is
every family machine below the largest tier, and nothing in Bede raised it.
The OpenAI-compatible endpoint Bede talks to has no way to ask for more:
Ollama's own documentation says to create a model with
`PARAMETER num_ctx` and call that model instead
(docs.ollama.com/api/openai-compatibility, "Setting the local context size").

So, once per model and server, this asks Ollama (POST /api/show) what context
the model runs with. When that is below CONTEXT_TOKENS it creates a derived
model, the same weights under a new tag with `num_ctx` set
(POST /api/create with "from" and "parameters"), and Bede sends that name.
Nothing is downloaded, replaced or deleted: a derived model shares the base
model's files, shows in `ollama list` as `<model>-bede-ctx32k`, and can be
removed with `ollama rm`. A server that is not Ollama (vLLM, LM Studio) has
no /api/show, so nothing is changed there; vLLM uses the model's full
context unless told otherwise.

When Ollama has said the model runs with too little context and Bede cannot
give it more (the copy cannot be made, or the copy still reports too little),
the lesson is refused with ContextUnavailableError instead of being sent with
the start of its prompt, which holds the constitution, cut off. The turn then
takes the ordinary AI-backend-failure path: the child hears the fixed
"let a grown-up know" line, AI_BACKEND_FAILURE is audited and a parent is
alerted. Cases that are NOT protected here, because Bede cannot tell: a server
that is not Ollama (vLLM and LM Studio use the model's own context) and a
server that could not be asked at all (the chat request then fails too).
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, Optional, Tuple

import httpx

from services.adapters.openai_compatible_adapter import LocalModelNotConfiguredError

log = logging.getLogger(__name__)

# 32K tokens: the first turn is about 19K, and a subject's conversation,
# tool results and Bede's reply must fit beside it.
CONTEXT_TOKENS = 32768
# Below this the first turn (about 19,000 tokens) cannot fit at all.
MIN_PROMPT_TOKENS = 20480
SUFFIX = "-bede-ctx"

_NAME_RULE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_DERIVED = re.compile(r"^(?P<base>.+)" + re.escape(SUFFIX) + r"\d+k$")

# (server root, base model) -> the name to send. Shared by every client in
# the process, like the discovered-model cache beside it.
_READY: Dict[Tuple[str, str], str] = {}
_LOCKS: Dict[Tuple[str, str], asyncio.Lock] = {}
_LOGGED: set = set()


def server_root(base_url: str) -> str:
    """The Ollama server root for an OpenAI-compatible base URL
    (http://host:11434/v1 -> http://host:11434)."""
    root = base_url.rstrip("/")
    return root[: -len("/v1")] if root.endswith("/v1") else root


class ContextUnavailableError(LocalModelNotConfiguredError):
    """The local Ollama model runs with too little context for Bede's prompt
    and Bede could not raise it. Refusing is safer than sending a prompt whose
    start (the constitution) the server would silently drop."""

    fix = ("run `ollama create <model>-bede-ctx32k` from a Modelfile with "
           "`FROM <model>` and `PARAMETER num_ctx 32768`, set LOCAL_LLM_MODEL to it, "
           "and restart Bede")


def derived_name(model: str, context: int) -> str:
    """`ministral-3:3b` -> `ministral-3:3b-bede-ctx32k`; a name with no tag
    gets Ollama's own `latest` first, so the result is still one name:tag."""
    name, _, tag = model.rpartition(":")
    if not name or "/" in tag:          # no tag (a ":" inside a registry host is not a tag)
        name, tag = model, "latest"
    return f"{name}:{tag}{SUFFIX}{context // 1024}k"


def base_of(model: str) -> Optional[str]:
    """The base a derived name was made from, or None for any other name.
    Only the tag carries the suffix, so the base is name:tag."""
    m = _DERIVED.match(model)
    if not m:
        return None
    base = m.group("base")
    return base[: -len(":latest")] if base.endswith(":latest") else base


def without_derived(names: set) -> set:
    """A served-model list with Bede's own derived models folded into their
    bases, so creating one never turns "one model served" into two."""
    out = set()
    for n in names:
        b = base_of(n)
        served = b if b in names else (f"{b}:latest" if b and f"{b}:latest" in names else None)
        out.add(served or n)
    return out


def _context_from_show(show: Dict[str, Any]) -> Tuple[Optional[int], Optional[int]]:
    """(num_ctx the model is set to run with, the model's own trained maximum)."""
    set_ctx = None
    for line in str(show.get("parameters") or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "num_ctx" and parts[1].isdigit():
            set_ctx = int(parts[1])
    trained = None
    for key, value in (show.get("model_info") or {}).items():
        if key.endswith(".context_length") and isinstance(value, int) and value > 0:
            trained = value
    return set_ctx, trained


def _log_once(key: tuple, level: int, message: str, *args: Any) -> None:
    if key not in _LOGGED:
        _LOGGED.add(key)
        log.log(level, message, *args)


# A reply to /api/show is Ollama's only when it carries Ollama's own fields;
# a server that answers every POST alike is not mistaken for one.
_OLLAMA_SHOW_KEYS = frozenset({"modelfile", "parameters", "model_info", "details", "template"})


class _AskAgain(Exception):
    """An answer that may be different next time (a server error, or Ollama
    not having the model yet): nothing is cached."""


async def _show(http: httpx.AsyncClient, root: str, model: str) -> Optional[Dict[str, Any]]:
    """Ollama's description of `model`; None when this server has no
    /api/show at all (vLLM, LM Studio). Raises _AskAgain when Ollama does
    not have the model or the server failed."""
    resp = await http.post(f"{root}/api/show", json={"model": model})
    try:
        body = resp.json()
    except ValueError:
        body = None
    if resp.status_code == 200 and isinstance(body, dict) and _OLLAMA_SHOW_KEYS & body.keys():
        return body
    if resp.status_code == 404 and isinstance(body, dict) and "not found" in str(body.get("error", "")):
        raise _AskAgain("model not found")       # Ollama's own answer: no such model yet
    if resp.status_code in (404, 405, 501) or resp.status_code == 200:
        return None                              # no Ollama API on this server
    raise _AskAgain(f"HTTP {resp.status_code}")


async def ensure_context(base_url: str, model: str, *,
                         http: Optional[httpx.AsyncClient] = None) -> str:
    """The model name to send for `model` on the server at `base_url`: the
    model itself when it already runs with enough context or the server is
    not Ollama, otherwise a derived model with CONTEXT_TOKENS of context.
    Raises ContextUnavailableError when the model is known to have too little
    context and cannot be given more; an unreachable server is retried on the
    next turn with the base model."""
    if not model or not _NAME_RULE.match(model) or base_of(model):
        return model
    root = server_root(base_url)
    key = (root, model)
    if key in _READY:
        return _READY[key]
    lock = _LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        if key in _READY:
            return _READY[key]
        own = http is None
        from core.config import settings
        # A local server: through no proxy but Bede's own gate, and no redirect.
        client = http or httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=5.0), trust_env=False, follow_redirects=False,
            proxy=settings.bede_egress_proxy or None,
        )
        try:
            name = await _ensure(client, root, model)
        except ContextUnavailableError:
            raise                                # refuse the lesson; asked again next turn
        except Exception as exc:  # noqa: BLE001 — never worse than sending the base model
            _log_once((root, model, "unreachable"), logging.WARNING,
                      "Could not ask the local model server at %s what context %s runs "
                      "with (%s); will ask again on the next turn.", root, model, type(exc).__name__)
            return model
        finally:
            if own:
                await client.aclose()
        _READY[key] = name
        return name


async def _ensure(http: httpx.AsyncClient, root: str, model: str) -> str:
    show = await _show(http, root, model)
    if show is None:
        _log_once((root, "not-ollama"), logging.INFO,
                  "The local model server at %s does not answer Ollama's /api/show; "
                  "its context length is left as the server sets it.", root)
        return model
    set_ctx, trained = _context_from_show(show)
    target = min(CONTEXT_TOKENS, trained) if trained else CONTEXT_TOKENS
    if set_ctx and set_ctx >= target:
        return model
    if trained and trained < CONTEXT_TOKENS:
        if trained < MIN_PROMPT_TOKENS:
            _log_once((root, model, "short"), logging.ERROR,
                      "The local model %s was trained for only %d tokens of context; Bede's "
                      "first turn alone is about 19,000, so Bede will not run lessons on it. "
                      "Choose a model with a longer context.", model, trained)
            raise ContextUnavailableError(f"{model} context {trained} is too short")
        _log_once((root, model, "short"), logging.WARNING,
                  "The local model %s was trained for only %d tokens of context; lessons "
                  "may be cut short. Choose a model with a longer context.", model, trained)
    derived = derived_name(model, target)
    try:
        existing = await _show(http, root, derived)
    except _AskAgain:
        existing = None                          # not created yet: the usual case
    if existing is not None and (_context_from_show(existing)[0] or 0) >= target:
        return derived
    resp = await http.post(f"{root}/api/create", json={
        "model": derived, "from": model, "parameters": {"num_ctx": target}, "stream": False,
    })
    created = resp.status_code == 200 and '"error"' not in resp.text
    if created:
        # Trust what the server reports now, not that the request returned 200.
        try:
            seen = _context_from_show(await _show(http, root, derived) or {})[0]
        except _AskAgain:
            seen = None
        created = bool(seen and seen >= target)
    if created:
        log.info("The local model %s ran with %s tokens of context; Bede created %s with %d "
                 "(same files, nothing downloaded) and uses it.", model,
                 set_ctx or "Ollama's default", derived, target)
        return derived
    _log_once((root, model, "create"), logging.ERROR,
              "The local model %s runs with %s tokens of context, too few for Bede (about "
              "19,000 on the first turn), and Bede could not create %s (HTTP %d). Fix: run "
              "`ollama create %s` from a Modelfile with `FROM %s` and `PARAMETER num_ctx %d`, "
              "then set LOCAL_LLM_MODEL=%s.", model, set_ctx or "Ollama's default (4,096 "
              "below 24 GB of GPU memory)", derived, resp.status_code, derived, model, target, derived)
    raise ContextUnavailableError(f"could not give {model} {target} tokens of context")


def _reset_for_tests() -> None:
    _READY.clear()
    _LOCKS.clear()
    _LOGGED.clear()
