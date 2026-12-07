"""The request the native installers measure to size a new local model's
context, and the installer code that measures it (docs/DECISIONS.md entry
52; scripts/context_sizing_request.py; packaging/unix/install.sh's and
packaging/windows/Setup-Bede.ps1's local-context-sizing regions).

Nothing here runs Ollama. The bash region is run for real under bash and the
PowerShell region under pwsh (CI sets BEDE_REQUIRE_PWSH=1); the end-to-end
measurement on a real installation has not been run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "packaging" / "local-ai" / "context-sizing-request.json"
INSTALL_SH = REPO / "packaging" / "unix" / "install.sh"
SETUP_PS1 = REPO / "packaging" / "windows" / "Setup-Bede.ps1"
SCRIPT = REPO / "homeschool-api" / "scripts" / "context_sizing_request.py"


def _generated() -> str:
    """The script's output, in a fresh process so this test's own settings
    and stubs cannot change it."""
    out = subprocess.run(
        [sys.executable, "-c", (
            "import importlib.util, sys;"
            f"spec = importlib.util.spec_from_file_location('csr', {str(SCRIPT)!r});"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m);"
            "m._prepare_environment(); sys.stdout.write(m.render())"
        )],
        capture_output=True, text=True, timeout=600, env={k: v for k, v in os.environ.items()
                                                         if not k.startswith(("LOCALE", "BEDE_"))},
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return out.stdout


def test_the_checked_in_request_is_exactly_what_the_script_writes():
    """A prompt or tool change that grows a lesson must also grow what the
    installers measure. Regenerate with
    `python scripts/context_sizing_request.py` from homeschool-api/."""
    assert FIXTURE.read_text(encoding="utf-8") == _generated()


def test_the_request_is_a_whole_lesson_request():
    from services import ai_service

    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    messages = body["messages"]
    assert messages[0]["role"] == "system"
    assert "constitution" in messages[0]["content"].lower()
    assert len(messages) - 1 == ai_service._HISTORY_WINDOW
    assert body["max_tokens"] == 500
    assert {t["function"]["name"] for t in body["tools"]} <= {
        t["name"] for t in ai_service.TUTOR_TOOLS
    }
    assert len(body["tools"]) >= 10
    assert "model" not in body  # the installer adds the model it pulled


# ── The bash region, run for real ────────────────────────────────────────

_REGION_SH = re.compile(r"^# region local-context-sizing\n(.*?)^# endregion local-context-sizing$",
                        re.MULTILINE | re.DOTALL)
_REGION_PS = re.compile(r"^#region local-context-sizing\n(.*?)^#endregion local-context-sizing$",
                        re.MULTILINE | re.DOTALL)


def _bash(snippet: str) -> str:
    region = _REGION_SH.search(INSTALL_SH.read_text())
    assert region, "install.sh lost its local-context-sizing region"
    result = subprocess.run(["bash", "-c", region.group(1) + "\n" + snippet],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("prompt,reply,expected", [
    (19000, 500, 24576),   # 19500 * 1.25 = 24375 -> next multiple of 4096
    (3000, 500, 8192),
    (26214, 554, 36864),   # exactly a multiple stays put
    (1, 0, 4096),
])
def test_the_context_is_the_measured_need_plus_a_quarter_rounded_up(prompt, reply, expected):
    assert _bash(f"bede_context_length {prompt} {reply}").strip() == str(expected)


@pytest.mark.parametrize("model,alias", [
    ("ministral-3:8b-instruct-2512-q4_K_M", "bede/ministral-3:8b-instruct-2512-q4_K_M-ctx24576"),
    ("granite3.3:2b", "bede/granite3.3:2b-ctx24576"),
    ("library/phi4", "bede/phi4:latest-ctx24576"),
])
def test_bedes_copy_has_its_own_name_and_never_replaces_the_pulled_model(model, alias):
    got = _bash(f"bede_context_alias {model} 24576").strip()
    assert got == alias
    assert got != model
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", got)  # the wizard's rule


def test_the_measurement_asks_ollama_to_refuse_rather_than_truncate(tmp_path):
    fixture = tmp_path / "f.json"
    fixture.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    body = json.loads(_bash(f"sizing_request_body granite3.3:2b 32768 {fixture}"))
    assert body["model"] == "granite3.3:2b"
    assert body["truncate"] is False and body["shift"] is False
    assert body["options"] == {"num_ctx": 32768, "num_predict": 1}
    fixture_body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert body["messages"] == fixture_body["messages"]
    assert body["tools"] == fixture_body["tools"]


def test_only_a_model_this_run_downloaded_is_sized():
    """An existing installation keeps exactly what it had: sizing sits in
    the branch that pulls, never the one that keeps."""
    text = INSTALL_SH.read_text()
    func = text[text.index("setup_local_ai() {"):]
    func = func[: func.index("\n}\n")]
    keep, pull = func.split('if [ -n "$model" ]; then', 1)[1].split("else", 1)
    assert "size_local_context" not in keep
    assert 'model="$(size_local_context "$model")"' in pull
    ps = SETUP_PS1.read_text()
    set_local = ps[ps.index("function Set-LocalAI {"):]
    keep_ps, pull_ps = set_local.split("if ($model) {", 1)[1].split("} else {", 1)
    assert "Get-SizedLocalModel" not in keep_ps
    assert "$model = Get-SizedLocalModel -Model $model -AppDir $AppDir" in pull_ps.split("$marker")[0]


def test_the_installers_never_touch_ollamas_own_settings():
    """Bede's context lives in its own model, so a separately managed
    Ollama service and every other program using it are left alone."""
    for path in (INSTALL_SH, SETUP_PS1):
        text = path.read_text()
        assert "OLLAMA_CONTEXT_LENGTH" not in text.replace("# ", "")
        assert "systemctl edit" not in text and "SetEnvironmentVariable" not in text
        assert "/api/create" in text


def test_the_installers_read_the_checked_in_request():
    assert FIXTURE.exists()
    for path in (INSTALL_SH, SETUP_PS1):
        assert "packaging/local-ai/context-sizing-request.json" in path.read_text()


def test_install_sh_checksum_is_current():
    import hashlib

    recorded = (INSTALL_SH.parent / "install.sh.sha256").read_text().split()[0]
    assert recorded == hashlib.sha256(INSTALL_SH.read_bytes()).hexdigest()


# ── The PowerShell region, run for real ──────────────────────────────────

_PWSH = shutil.which("pwsh")


@pytest.fixture
def pwsh():
    if _PWSH is None:
        if os.environ.get("BEDE_REQUIRE_PWSH") == "1":
            pytest.fail("BEDE_REQUIRE_PWSH=1 but pwsh is not installed")
        pytest.skip("pwsh not installed (CI sets BEDE_REQUIRE_PWSH=1 and runs this)")
    return _PWSH


def test_powershell_sizing_matches_bash(pwsh):
    region = _REGION_PS.search(SETUP_PS1.read_text())
    assert region, "Setup-Bede.ps1 lost its local-context-sizing region"
    cases = [(19000, 500), (3000, 500), (26214, 554), (1, 0)]
    calls = "; ".join(f"Get-BedeContextLength -PromptTokens {p} -ReplyAllowance {r}" for p, r in cases)
    aliases = "; ".join(
        f"Get-BedeContextAlias -Model '{m}' -Context 24576"
        for m in ("ministral-3:8b-instruct-2512-q4_K_M", "granite3.3:2b", "library/phi4")
    )
    script = region.group(1) + f"\n@(@({calls}), @({aliases})) | ConvertTo-Json -Compress"
    result = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    lengths, names = json.loads(result.stdout)
    assert [str(n) for n in lengths] == [_bash(f"bede_context_length {p} {r}").strip() for p, r in cases]
    assert names == [
        _bash(f"bede_context_alias {m} 24576").strip()
        for m in ("ministral-3:8b-instruct-2512-q4_K_M", "granite3.3:2b", "library/phi4")
    ]


