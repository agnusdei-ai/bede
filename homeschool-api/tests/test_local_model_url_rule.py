"""LOCAL_LLM_BASE_URL is reported to the parent as a local model, so in every
mode it must be this computer or the home network (core/offline_boundary
local_model_url_problem). LOCAL_LLM_ALLOW_REMOTE=true allows a model server
run elsewhere, which /admin/status then reports as remote."""
from __future__ import annotations

import re
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.offline_boundary import is_remote_model_url, local_model_url_problem, offline_problems
from services.adapters import router


def _resolver(addresses):
    def resolve(host, port, *a, **k):
        if host not in addresses:
            raise socket.gaierror("no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addresses[host]]
    return resolve


NAMES = _resolver({"gpu-box.lan": ["192.168.1.40"], "openrouter.ai": ["104.18.2.115"],
                   "mixed.example": ["192.168.1.9", "93.184.216.34"]})


@pytest.mark.parametrize("url", [
    "http://localhost:11434/v1", "http://127.0.0.1:11434/v1", "http://host.docker.internal:11434/v1",
    "http://ollama:11434/v1", "http://192.168.1.40:8000/v1", "http://10.0.0.5:8000/v1",
    "http://gpu-box.lan:8000/v1",
    "http://model-box-that-is-off.lan:8000/v1",   # does not resolve now: not refused
])
def test_this_computer_and_the_home_network_are_local(url):
    assert local_model_url_problem(url, NAMES) is None
    assert not is_remote_model_url(url, NAMES)


@pytest.mark.parametrize("url", [
    "https://openrouter.ai/api/v1",           # a cloud router, by name
    "http://104.18.2.115/v1",                 # a public address
    "http://mixed.example:8000/v1",           # one public address among private ones
    "http://user:secret@192.168.1.40:8000/v1",
    "ftp://192.168.1.40/v1",
    "not a url",
])
def test_a_server_outside_the_home_is_refused_and_names_the_setting(url):
    problem = local_model_url_problem(url, NAMES)
    assert problem and "LOCAL_LLM_BASE_URL" in problem and "LOCAL_LLM_ALLOW_REMOTE=true" in problem
    assert is_remote_model_url(url, NAMES)


def _settings(url, allow_remote=False):
    return SimpleNamespace(
        bede_offline_installation=False, local_llm_base_url=url, local_llm_api_key="not-needed",
        local_llm_model="m", local_llm_allow_remote=allow_remote, local_llm_fallback_model_list=(),
        local_llm_picture_model="", bede_adapter_order="local",
    )


def test_the_router_refuses_a_cloud_service_as_the_local_model(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", NAMES)
    with pytest.raises(PermissionError, match="LOCAL_LLM_ALLOW_REMOTE"):
        router._build("local", _settings("https://openrouter.ai/api/v1"))


def test_the_router_builds_a_home_network_model(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", NAMES)
    assert router._build("local", _settings("http://gpu-box.lan:8000/v1")) is not None


def test_allow_remote_lets_an_own_model_server_through(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", NAMES)
    assert router._build("local", _settings("https://openrouter.ai/api/v1", allow_remote=True)) is not None


def test_keep_everything_on_this_computer_refuses_allow_remote():
    problems = offline_problems({"LOCAL_LLM_BASE_URL": "http://localhost:11434/v1",
                                 "LOCAL_LLM_ALLOW_REMOTE": "true", "UVICORN_LOOP": "asyncio"})
    assert any("LOCAL_LLM_ALLOW_REMOTE" in p for p in problems)


@pytest.mark.parametrize("url", ["http://user:s3cret@192.168.1.40:8000/v1", "https://user:s3cret@openrouter.ai/v1"])
def test_the_refusal_never_repeats_a_password(url):
    assert "s3cret" not in local_model_url_problem(url, NAMES)


def test_docker_passes_the_setting_to_the_api():
    """docker-compose.yml names every setting it passes; one left out is ignored."""
    compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8")
    api = re.search(r"^  api:\n(.*?)^  [a-z-]+:\n", compose, re.S | re.M).group(1)
    assert "- LOCAL_LLM_ALLOW_REMOTE=${LOCAL_LLM_ALLOW_REMOTE:-false}" in api
