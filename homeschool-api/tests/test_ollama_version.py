"""An outdated Ollama is pointed out to an adult and never gets in the way.

The comparison exists four times (Python, the Unix installer, the Mac bundle,
the Windows installer), because each runs where the others cannot. The same
cases go through every copy that can run here, and the number is compared."""
import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from services import model_readiness, ollama_version

REPO = Path(__file__).resolve().parents[2]
UNIX = REPO / "packaging/unix/install.sh"
BUNDLE = REPO / "packaging/bundle/model-readiness.sh"
WINDOWS = REPO / "packaging/windows/Setup-Bede.ps1"

CASES = [
    ("0.34.4", True), ("0.14.3", True), ("v0.34.9", True), ("0.35.0-rc0", True), ("0.9.99", True),
    ("0.35.0", False), ("0.35.1", False), ("0.40.21", False), ("1.0.0", False), ("0.36.0-rc1", False),
    # Nothing to say: a source build, or text that is not a version.
    ("0.0.0", False), ("", False), ("nightly", False), ("0.34", False), ("0.34.4; rm -rf /", False),
]


@pytest.fixture(autouse=True)
def _fresh():
    ollama_version._reset_for_tests()
    yield
    ollama_version._reset_for_tests()


def _settings(url="http://host.docker.internal:11434/v1"):
    return SimpleNamespace(local_llm_base_url=url, bede_egress_proxy="")


def _server(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("version,old", CASES)
def test_python_comparison(version, old):
    assert bool(ollama_version.is_outdated(version)) is old


def _region(path: Path) -> str:
    return re.search(r"^# ?region ollama-version\n(.*?)^# ?endregion ollama-version$|^#region ollama-version\n(.*?)^#endregion ollama-version$",
                     path.read_text(encoding="utf-8"), re.M | re.S).group(0)


@pytest.mark.parametrize("path", [UNIX, BUNDLE], ids=["unix", "bundle"])
def test_bash_comparison(path):
    script = "set -euo pipefail\n" + _region(path) + '''
for v in "$@"; do if ollama_outdated "$v" 0.35.0; then echo yes; else echo no; fi; done
'''
    out = subprocess.run(["bash", "-c", script, "x", *[v for v, _ in CASES]], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["yes" if old else "no" for _, old in CASES]


def test_powershell_comparison():
    pwsh = shutil.which("pwsh")
    if pwsh is None:
        if os.environ.get("BEDE_REQUIRE_PWSH") == "1":
            pytest.fail("BEDE_REQUIRE_PWSH=1 but pwsh is not installed")
        pytest.skip("pwsh not installed (CI sets BEDE_REQUIRE_PWSH=1 and runs this)")
    calls = "; ".join(f"Test-OllamaOutdated '{v}' '0.35.0'" for v, _ in CASES)
    out = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command",
                          _region(WINDOWS) + f"\n@({calls}) | ConvertTo-Json -Compress"],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [old for _, old in CASES]


def test_every_copy_names_the_same_version():
    want = ollama_version.MINIMUM
    for path in (UNIX, BUNDLE):
        assert f'OLLAMA_MINIMUM="{want}"' in path.read_text(encoding="utf-8"), path.name
    assert f"$OllamaMinimum = '{want}'" in WINDOWS.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_an_old_ollama_is_reported_with_both_versions():
    asked = []

    def handler(request):
        asked.append(str(request.url))
        return httpx.Response(200, json={"version": "0.34.1"})

    got = await ollama_version.refresh(_settings(), _server(handler))
    assert asked == ["http://host.docker.internal:11434/api/version"]
    assert got == ollama_version.current() == {"installed": "0.34.1", "minimum": "0.35.0", "update_needed": True}
    # Updated since: the notice goes by itself.
    got = await ollama_version.refresh(_settings(), _server(lambda r: httpx.Response(200, json={"version": "0.40.21"})))
    assert got["update_needed"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(404, json={"error": "not found"}),       # vLLM, LM Studio
    lambda r: httpx.Response(200, text="<html>"),
    lambda r: httpx.Response(200, json=["0.1.0"]),
    lambda r: httpx.Response(200, json={"version": 3}),
])
async def test_anything_else_says_nothing(handler):
    assert await ollama_version.refresh(_settings(), _server(handler)) is None


@pytest.mark.asyncio
async def test_a_stopped_server_is_not_an_error():
    def refuse(request):
        raise httpx.ConnectError("refused")
    assert await ollama_version.refresh(_settings(), _server(refuse)) is None
    assert await ollama_version.refresh(_settings(url="")) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("state,asks", [(model_readiness.READY, 1), (model_readiness.NOT_CHECKED, 0),
                                        (model_readiness.NOT_READY, 0)])
async def test_the_running_loop_asks_once_an_hour_and_only_a_local_model(monkeypatch, state, asks):
    """The real loop, three turns: a cloud model is never asked, and the
    lesson-readiness answer is the same whatever Ollama's version is."""
    calls = []

    async def refresh(settings, http=None):
        calls.append(settings)

    async def check_once(settings=None, probe=None):
        return model_readiness.Readiness(state=state)

    turns = iter(range(3))

    async def sleep(_):
        if next(turns, None) == 2:
            raise asyncio.CancelledError

    async def alert(_):
        pass

    monkeypatch.setattr(ollama_version, "refresh", refresh)
    monkeypatch.setattr(model_readiness, "check_once", check_once)
    settings = _settings()
    with pytest.raises(asyncio.CancelledError):
        await model_readiness.run(settings, sleep=sleep, alert=alert)
    assert calls == [settings] * asks


def test_the_installers_only_advise():
    """The call is made, and nothing after the comparison stops or replaces
    Ollama."""
    unix = UNIX.read_text(encoding="utf-8")
    assert re.search(r"^  warn_if_ollama_outdated$", unix, re.M)
    body = unix[unix.index("warn_if_ollama_outdated() {"):]
    body = body[:body.index("\n}\n")]
    assert "die " not in body and "install_ollama" not in body and "exit" not in body
    windows = WINDOWS.read_text(encoding="utf-8")
    assert re.search(r"^    Show-OllamaUpdateNotice$", windows, re.M)
    body = windows[windows.index("function Show-OllamaUpdateNotice"):]
    body = body[:body.index("\n}\n")]
    assert "throw" not in body and "Install-Ollama" not in body
    assert "bede_ollama_update_message en" in (REPO / "packaging/bundle/start.sh").read_text(encoding="utf-8")
