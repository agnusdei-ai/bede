"""Two bounded local-model runtime settings (core/config.py).

LOCAL_LLM_THINKING_OFF_VIA asks a thinking-capable local model to answer
without thinking first, through exactly the mechanism it names, and sends
nothing when empty (the default), so an existing install's requests do not
change. MODERATION_TIMEOUT_SECONDS sets how long the fail-closed moderation
check (docs/DECISIONS.md entry 51) waits, within 1-15 seconds.
"""
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from core.config import Settings
from services.adapters import router
from services.adapters.openai_compatible_adapter import OpenAICompatibleClient, _apply_thinking_switch


class _FakeStream:
    def __init__(self, chunks=()):
        self._chunks = list(chunks)

    async def __aiter__(self):
        for c in self._chunks:
            yield c

    async def close(self):
        pass


class _Completions:
    def __init__(self):
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("stream"):
            return _FakeStream()
        message = SimpleNamespace(content='{"ok": true}', tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")],
                               usage=None, model="m")


def _client(switch):
    client = OpenAICompatibleClient(base_url="http://127.0.0.1:11434/v1", api_key="x",
                                    model="m", thinking_off_via=switch)
    completions = _Completions()
    client._openai = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return client, completions


async def _send_both(client):
    await client.messages.create(model="ignored", max_tokens=10,
                                 messages=[{"role": "user", "content": "hi"}])
    async with client.messages.stream(model="ignored", max_tokens=10,
                                      messages=[{"role": "user", "content": "hi"}]) as stream:
        async for _ in stream:
            pass


@pytest.mark.asyncio
async def test_empty_sends_nothing_extra():
    client, completions = _client("")
    await _send_both(client)
    assert len(completions.calls) == 2
    for call in completions.calls:
        assert "reasoning_effort" not in call
        assert "extra_body" not in call


@pytest.mark.asyncio
async def test_reasoning_effort_sends_none_on_every_call():
    client, completions = _client("reasoning_effort")
    await _send_both(client)
    for call in completions.calls:
        assert call["reasoning_effort"] == "none"
        assert "extra_body" not in call


@pytest.mark.asyncio
async def test_chat_template_kwargs_turns_thinking_off_on_every_call():
    client, completions = _client("chat_template_kwargs")
    await _send_both(client)
    for call in completions.calls:
        assert call["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
        assert "reasoning_effort" not in call


def test_existing_extra_body_is_kept():
    request = {"extra_body": {"chat_template_kwargs": {"other": 1}, "top_k": 20}}
    _apply_thinking_switch(request, "chat_template_kwargs")
    assert request["extra_body"] == {
        "chat_template_kwargs": {"other": 1, "enable_thinking": False}, "top_k": 20,
    }


def test_an_unknown_switch_is_refused_by_the_client():
    with pytest.raises(ValueError):
        OpenAICompatibleClient(base_url="http://127.0.0.1:11434/v1", api_key="x", model="m",
                               thinking_off_via="think")


def _settings(**overrides):
    base = dict(
        local_llm_base_url="http://127.0.0.1:11434/v1", local_llm_model="m",
        openai_api_key="sk-test", mistral_api_key="mk-test",
        local_llm_thinking_off_via="reasoning_effort", bede_offline_installation=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base, openai_model="gpt-4.1-mini", mistral_model="mistral-small-latest",
                           local_llm_api_key="not-needed", anthropic_api_key="",
                           anthropic_workspace_id="")


def test_only_the_local_adapter_gets_the_switch():
    s = _settings()
    assert router._build("local", s)._thinking_off_via == "reasoning_effort"
    assert router._build("openai", s)._thinking_off_via == ""
    assert router._build("mistral", s)._thinking_off_via == ""


@pytest.mark.parametrize("value", ["", "reasoning_effort", "chat_template_kwargs", "  reasoning_effort "])
def test_known_switches_are_accepted(value):
    assert Settings(local_llm_thinking_off_via=value).local_llm_thinking_off_via == value.strip()


@pytest.mark.parametrize("value", ["think", "false", "none", "REASONING_EFFORT"])
def test_unknown_switches_stop_startup(value):
    with pytest.raises(ValidationError):
        Settings(local_llm_thinking_off_via=value)


def test_the_moderation_timeout_defaults_to_three_seconds():
    assert Settings().moderation_timeout_seconds == 3.0


@pytest.mark.parametrize("value", [1.0, 3.0, 8.5, 15.0])
def test_moderation_timeouts_in_range_are_accepted(value):
    assert Settings(moderation_timeout_seconds=value).moderation_timeout_seconds == value


@pytest.mark.parametrize("value", [0.0, 0.5, 15.5, 60.0, -1.0])
def test_moderation_timeouts_out_of_range_stop_startup(value):
    with pytest.raises(ValidationError):
        Settings(moderation_timeout_seconds=value)


def test_the_moderation_check_uses_the_setting():
    import services.moderation as moderation
    from core.config import settings
    assert moderation._TIMEOUT_SECONDS == settings.moderation_timeout_seconds
