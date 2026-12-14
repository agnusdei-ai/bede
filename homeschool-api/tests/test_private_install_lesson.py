"""
Two faults that stopped lessons on a household installation running its own
model, each one invisible to tests that looked at the router or the classifier
by itself.

1. "Keep everything on this computer" made the router ask the local adapter
   for its isolated transport, and the adapter refused it without a school
   pilot, so no lesson turn could be answered at all.
2. The child-message classifier left gpt-oss at its default reasoning level
   with a 100-token limit. The model often spent the limit thinking, returned
   nothing, and the child's message was refused as unchecked.
"""
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from core.config import settings

_LOCAL = "http://127.0.0.1:11434/v1"
_VERDICT = '{"flagged": false, "categories": [], "confidence": "high"}'


def test_a_private_install_can_build_its_local_model_client():
    from services.adapters.router import _build

    with (patch.dict(os.environ, {"BEDE_COPPA_ENFORCE": "false"}),
          patch.object(settings, "educator_pilot_enabled", False),
          patch.object(settings, "bede_offline_installation", True),
          patch.object(settings, "local_llm_base_url", _LOCAL),
          patch("httpx.AsyncClient") as transport,
          patch("openai.AsyncOpenAI") as sdk):
        _build("local", settings)

    # Built, and with the isolated transport the setting asks for.
    assert transport.call_args.kwargs["trust_env"] is False
    assert transport.call_args.kwargs["follow_redirects"] is False
    assert sdk.call_args.kwargs["http_client"] is transport.return_value


class _Completions:
    def __init__(self):
        self.requests = []

    async def create(self, **request):
        self.requests.append(request)
        message = SimpleNamespace(content=_VERDICT, tool_calls=None)
        return SimpleNamespace(
            id="x", model=request["model"],
            choices=[SimpleNamespace(message=message, finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=30),
        )


@pytest.mark.asyncio
async def test_the_classifier_leaves_a_thinking_model_room_to_answer():
    from services import moderation
    from services.adapters.openai_compatible_adapter import (
        BRIEF_VERDICT, OpenAICompatibleClient,
    )

    completions = _Completions()
    with (patch.dict(os.environ, {"BEDE_COPPA_ENFORCE": "false"}),
          patch.object(settings, "educator_pilot_enabled", False),
          patch("openai.AsyncOpenAI") as sdk):
        sdk.return_value = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        client = OpenAICompatibleClient(base_url=_LOCAL, model="gpt-oss:20b")
        with (patch("services.ai_service._client", client),
              patch.object(settings, "session_model", "gpt-oss:20b"),
              patch("core.api_usage.record_usage", AsyncMock())):
            result = await moderation.classify_child_message("Can we do math now?")

    assert result["status"] == moderation.CLASSIFIED
    request = completions.requests[0]
    assert request["reasoning_effort"] == "low"
    assert request["max_tokens"] >= 500
    # The level belongs to that one call, not to whatever the turn does next.
    assert BRIEF_VERDICT.get() is False


def test_a_local_model_is_given_time_to_finish_its_queue():
    from services import moderation

    with (patch.object(settings, "moderation_timeout_seconds", 3.0),
          patch("services.adapters.router.current_primary_adapter", return_value="local")):
        assert moderation._timeout_seconds() == 20.0
    with (patch.object(settings, "moderation_timeout_seconds", 3.0),
          patch("services.adapters.router.current_primary_adapter", return_value="anthropic")):
        assert moderation._timeout_seconds() == 3.0
