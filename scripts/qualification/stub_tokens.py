"""What the qualification model stubs say about prompt size.

Both stubs (``ai_stub.py`` and ``browser_journeys/model_stub.py``) answer the
context guard's vLLM path: ``GET /v1/models`` with ``max_model_len`` and
``POST /tokenize`` with a count. They are test fixtures and say so: every
reply names ``STUB_IDENTITY``, and nothing here is a real tokenizer.

The count is an estimate of the same shape a real one has, so the guard's
decisions are exercised for real: about four characters of text a token,
plus a fixed ``IMAGE_PART_TOKENS`` for each picture. A picture is counted
as a fixed cost, never by the length of its base64 data, because a vision
model's tokenizer counts an image by its pixels, and counting the encoded
bytes made every page photo look like hundreds of thousands of tokens (the
guard then refused every Practice Coach read, which is how this was found).

What this establishes: the harness and the guard agree on the wire. What it
does not: that any real tokenizer, vLLM or Ollama, counts these requests
the same way. That needs the real runtime.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

#: Named in every stub reply so no report can mistake a stub for a model.
STUB_IDENTITY = "qualification-stub"

#: The context the stubs say they have loaded, the way vLLM reports it.
MAX_MODEL_LEN = 32768

#: A picture's fixed cost in the stub's count. Real vision models spend
#: roughly this order for a page photo; the exact figure is the model's.
IMAGE_PART_TOKENS = 1024

_IMAGE_TYPES = ("image_url", "image", "input_image")


def prompt_tokens(messages: Optional[List[Dict[str, Any]]], tools: Optional[List[Any]] = None) -> int:
    """The stub's count for one request: text by length, each picture fixed."""
    chars = 0
    images = 0
    for message in messages or []:
        if not isinstance(message, dict):
            chars += len(json.dumps(message))
            continue
        content = message.get("content")
        rest = {k: v for k, v in message.items() if k != "content"}
        chars += len(json.dumps(rest))
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in _IMAGE_TYPES:
                    images += 1
                else:
                    chars += len(json.dumps(part))
        else:
            chars += len(json.dumps(content))
    chars += len(json.dumps(tools or []))
    return chars // 4 + 1 + images * IMAGE_PART_TOKENS


def tokenize_reply(body: Dict[str, Any]) -> Dict[str, Any]:
    """The whole /tokenize answer, vLLM-shaped, naming the stub."""
    return {"count": prompt_tokens(body.get("messages"), body.get("tools")),
            "max_model_len": MAX_MODEL_LEN, "stub": STUB_IDENTITY}


def models_entry(model_id: str = "sample-stub") -> Dict[str, Any]:
    """The /v1/models entry, vLLM-shaped, naming the stub."""
    return {"id": model_id, "object": "model", "owned_by": STUB_IDENTITY,
            "max_model_len": MAX_MODEL_LEN}


def template_kwargs(body: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The chat-template settings a request carried, for the request log.

    Logged by both stubs for /tokenize and for completions, so a test can
    show the count and the answer used the same template settings. Never
    the message text.
    """
    value = body.get("chat_template_kwargs")
    return value if isinstance(value, dict) else None
