"""The local model lineup: non-Chinese by default, Qwen only when asked for.

docs/DECISIONS.md entry 43 (owner ruling 2026-11-16). The same facts live in
several files: two installer tables (packaging/unix/install.sh and
packaging/windows/Setup-Bede.ps1), the Mac helper
(packaging/bundle/record-local-ai.sh), the recommended vLLM model in core/config.py and
docker-compose.yml, the setup wizard's hint, the Spanish probe's lineup, and
the tables in docs/UNIX_INSTALLER.md, docs/WINDOWS_INSTALLER.md,
docs/PARENT_SETUP.md, docs/PROVIDER_ADAPTERS.md and docs/DECISIONS.md. This
file checks that they agree, and it RUNS the installers' tier code rather
than reading it: the bash region under bash, the PowerShell region under
pwsh (CI sets BEDE_REQUIRE_PWSH so a missing pwsh fails instead of
skipping).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = ROOT / "packaging" / "unix" / "install.sh"
SETUP_PS1 = ROOT / "packaging" / "windows" / "Setup-Bede.ps1"
MAC_HELPER = ROOT / "packaging" / "bundle" / "record-local-ai.sh"
WIZARD = ROOT / "scripts" / "setup_wizard" / "wizard.py"
PROBE = ROOT / "homeschool-api" / "scripts" / "spanish_local_model_probe.py"
COMPOSE = ROOT / "docker-compose.yml"
API_ENV_EXAMPLE = ROOT / "homeschool-api" / ".env.example"
UNIX_DOC = ROOT / "docs" / "UNIX_INSTALLER.md"
WINDOWS_DOC = ROOT / "docs" / "WINDOWS_INSTALLER.md"
PARENT_DOC = ROOT / "docs" / "PARENT_SETUP.md"
PROVIDER_DOC = ROOT / "docs" / "PROVIDER_ADAPTERS.md"
DECISIONS_DOC = ROOT / "docs" / "DECISIONS.md"
SECURITY_DOC = ROOT / "docs" / "SECURITY.md"
TEST_WORKFLOW = ROOT / ".github" / "workflows" / "test.yml"

TIERS = ("gpu20", "gpu10", "gpu5", "gpu_small", "ram16", "ram_small")

# The Qwen tiers exactly as they were before the ruling. The Qwen option must
# keep returning these, so this is the one table here written out by hand: it
# is the old behaviour being preserved, not a copy of the new one.
QWEN_TIERS_BEFORE_THE_RULING = {
    "gpu20": "qwen3:32b",
    "gpu10": "qwen3:14b",
    "gpu5": "qwen3:8b",
    "gpu_small": "qwen3:4b",
    "ram16": "qwen3:4b",
    "ram_small": "qwen3:1.7b",
}

# How each docs table row names a tier.
DOC_ROW_TIER = {
    "≥20GB VRAM": "gpu20",
    "≥10GB VRAM": "gpu10",
    "≥5GB VRAM": "gpu5",
    "GPU present but <5GB VRAM": "gpu_small",
    "No usable GPU, ≥16GB RAM": "ram16",
    "No usable GPU, <16GB RAM": "ram_small",
}

_REGION_SH = re.compile(r"^# region local-model-tiers\n(.*?)^# endregion local-model-tiers$",
                        re.MULTILINE | re.DOTALL)
_REGION_PS = re.compile(r"^#region local-model-tiers\n(.*?)^#endregion local-model-tiers$",
                        re.MULTILINE | re.DOTALL)


def _bash_region() -> str:
    match = _REGION_SH.search(INSTALL_SH.read_text(encoding="utf-8"))
    assert match, "install.sh lost its '# region local-model-tiers' block"
    return match.group(1)


def _ps_region() -> str:
    match = _REGION_PS.search(SETUP_PS1.read_text(encoding="utf-8"))
    assert match, "Setup-Bede.ps1 lost its '#region local-model-tiers' block"
    return match.group(1)


def _bash(snippet: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", _bash_region() + "\n" + snippet],
                          capture_output=True, text=True, timeout=30)


def _bash_out(snippet: str) -> str:
    result = _bash(snippet)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _bash_table(family: str) -> dict[str, str]:
    return {t: _bash_out(f'ollama_model_for_tier {family} {t}') for t in TIERS}


def _ps_table_static(family: str) -> dict[str, str]:
    """Read $OllamaModelTiers without running PowerShell, so this half of the
    comparison runs everywhere, not only where pwsh is installed."""
    region = _ps_region()
    block = re.search(rf"^\s*{family} = @\{{\n(.*?)^\s*\}}", region, re.MULTILINE | re.DOTALL)
    assert block, f"$OllamaModelTiers has no '{family}' block"
    return dict(re.findall(r"^\s*(\w+)\s*=\s*'([^']+)'", block.group(1), re.MULTILINE))


def _doc_table(doc: Path, heading: str) -> dict[str, tuple[str, str]]:
    """{tier: (model, size)} from the first table after `heading`."""
    text = doc.read_text(encoding="utf-8")
    start = text.index(heading)
    rows: dict[str, tuple[str, str]] = {}
    for line in text[start:].splitlines()[1:]:
        if rows and not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[0] in DOC_ROW_TIER:
            rows[DOC_ROW_TIER[cells[0]]] = (cells[1].strip("`"), cells[-1])
    assert set(rows) == set(TIERS), f"{doc.name}: table under {heading!r} is missing tiers"
    return rows


DEFAULT = _bash_table("default")


# ── The default lineup is non-Qwen at every tier, in both installers ─────────

def test_the_default_lineup_is_non_qwen_at_every_tier():
    for tier, model in DEFAULT.items():
        assert model and "qwen" not in model.lower(), f"default {tier} picks {model}"


def test_the_qwen_option_returns_the_tiers_from_before_the_ruling():
    assert _bash_table("qwen") == QWEN_TIERS_BEFORE_THE_RULING


def test_both_installers_hold_the_same_table():
    assert _ps_table_static("default") == DEFAULT
    assert _ps_table_static("qwen") == QWEN_TIERS_BEFORE_THE_RULING


def test_the_installers_pick_only_plain_ollama_library_tags():
    """docs/SECURITY.md says the installers can only pull plain library tags:
    no other registry, and no Ollama cloud model (which would run on Ollama's
    servers, off the computer)."""
    for family in ("default", "qwen"):
        for model in _bash_table(family).values():
            assert re.fullmatch(r"[a-z0-9][a-z0-9.\-]*:[a-z0-9.\-]+", model), model
            assert "cloud" not in model and "/" not in model, model


@pytest.mark.parametrize("vram,ram,tier", [
    ("25000", 8, "gpu20"), ("20000", 8, "gpu20"), ("19999", 64, "gpu10"),
    ("10000", 8, "gpu10"), ("9999", 8, "gpu5"), ("5000", 8, "gpu5"),
    ("4999", 64, "gpu_small"), ("2048", 8, "gpu_small"),
    ("", 16, "ram16"), ("", 64, "ram16"), ("", 15, "ram_small"), ("", 4, "ram_small"),
])
def test_hardware_tier_boundaries(vram, ram, tier):
    assert _bash_out(f'hardware_tier "{vram}" {ram}') == tier


def test_an_unknown_family_or_tier_is_refused_not_guessed():
    assert _bash("ollama_model_for_tier chinese gpu20").returncode != 0
    assert _bash("ollama_model_for_tier default gpu99").returncode != 0
    assert _bash("resolve_model_family qwen3").returncode != 0
    assert _bash_out("resolve_model_family ''") == "default"
    assert _bash_out("resolve_model_family qwen") == "qwen"


def test_install_sh_refuses_an_unknown_family_before_doing_anything(tmp_path):
    """The option is parsed before Docker, git or Ollama is touched, so a typo
    stops the installer instead of installing the wrong lineup. HOME is a
    throwaway folder so a regression could not touch the real one."""
    env = {**os.environ, "HOME": str(tmp_path)}
    for args, extra in ((["--model-family", "qwen3"], {}), (["--bogus"], {}),
                        ([], {"BEDE_MODEL_FAMILY": "chinese"})):
        result = subprocess.run(["bash", str(INSTALL_SH), *args], env={**env, **extra},
                                capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        assert result.returncode != 0, (args, extra)
        assert "==>" not in result.stdout, "the installer started a step before refusing"
    assert not any(tmp_path.iterdir())


# ── An existing installation keeps its model ─────────────────────────────────

def test_an_existing_configured_and_installed_model_is_kept(tmp_path):
    env = tmp_path / ".env"
    env.write_text("PARENT_PASSWORD=x\nLOCAL_LLM_MODEL=qwen3:8b\n")
    configured = _bash_out(f'configured_local_model "{env}"')
    assert configured == "qwen3:8b"
    installed = "granite3.3:8b\nqwen3:8b"
    assert _bash_out(f'model_to_keep "{configured}" "{installed}"') == "qwen3:8b"


@pytest.mark.parametrize("env_text,installed", [
    ("LOCAL_LLM_MODEL=qwen3:8b\n", "granite3.3:8b"),       # gone from Ollama: pick again
    ("OTHER=1\n", "qwen3:8b"),                             # never configured
    ("LOCAL_LLM_MODEL=bad name;rm\n", "bad name;rm"),      # not a plain model name
])
def test_nothing_is_kept_that_is_not_both_configured_and_installed(tmp_path, env_text, installed):
    env = tmp_path / ".env"
    env.write_text(env_text)
    configured = _bash_out(f'configured_local_model "{env}"')
    assert _bash_out(f'model_to_keep "{configured}" "{installed}"') == ""


def test_setup_local_ai_keeps_a_model_only_when_no_family_was_asked_for():
    """Invocation guard: the keep logic is useless unless setup_local_ai calls
    it, and only on the no-explicit-family path, before any pull."""
    body = INSTALL_SH.read_text(encoding="utf-8")
    fn = body[body.index("setup_local_ai() {"):]
    fn = fn[:fn.index("\n}\n")]
    keep = fn.index('model_to_keep "$(configured_local_model "$APP_DIR/.env")"')
    assert fn.index('if [ -z "$MODEL_FAMILY_REQUESTED" ]') < keep < fn.index('ollama pull "$model"')
    ps = SETUP_PS1.read_text(encoding="utf-8")
    ps_fn = ps[ps.index("function Set-LocalAI {"):]
    ps_keep = ps_fn.index("Select-ModelToKeep -Configured (Get-ConfiguredLocalModel")
    assert ps_fn.index("if (-not $ModelFamilyRequested)") < ps_keep < ps_fn.index("& ollama pull $model")


def test_recommended_model_uses_the_resolved_family():
    body = INSTALL_SH.read_text(encoding="utf-8")
    fn = body[body.index("recommended_ollama_model() {"):]
    fn = fn[:fn.index("\n}\n")]
    assert 'ollama_model_for_tier "$MODEL_FAMILY" "$(hardware_tier "$vram_mb" "$ram_gb")"' in fn
    ps = SETUP_PS1.read_text(encoding="utf-8")
    ps_fn = ps[ps.index("function Get-RecommendedOllamaModel {"):]
    ps_fn = ps_fn[:ps_fn.index("\n}\n")]
    assert "Get-OllamaModelForTier -Family $ResolvedModelFamily -Tier (Get-HardwareTier" in ps_fn


# ── The PowerShell region, run for real ──────────────────────────────────────

_PWSH = shutil.which("pwsh")


@pytest.fixture
def pwsh():
    if _PWSH is None:
        if os.environ.get("BEDE_REQUIRE_PWSH") == "1":
            pytest.fail("BEDE_REQUIRE_PWSH=1 but pwsh is not installed")
        pytest.skip("pwsh not installed (CI sets BEDE_REQUIRE_PWSH=1 and runs this)")
    return _PWSH


def _ps_json(pwsh: str, body: str):
    script = _ps_region() + "\n" + body
    result = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_powershell_tiers_and_tables_match_bash(pwsh):
    cases = [(v or 0, r, t) for v, r, t in [
        (25000, 8, "gpu20"), (19999, 64, "gpu10"), (9999, 8, "gpu5"), (4999, 64, "gpu_small"),
        (0, 16, "ram16"), (0, 15, "ram_small")]]
    calls = "; ".join(f"Get-HardwareTier -VramMB {v} -RamGB {r}" for v, r, _ in cases)
    got = _ps_json(pwsh, f"@({calls}) | ConvertTo-Json -Compress")
    assert got == [t for _, _, t in cases]
    for family, expected in (("default", DEFAULT), ("qwen", QWEN_TIERS_BEFORE_THE_RULING)):
        calls = "; ".join(f"Get-OllamaModelForTier -Family {family} -Tier {t}" for t in TIERS)
        got = _ps_json(pwsh, f"@({calls}) | ConvertTo-Json -Compress")
        assert dict(zip(TIERS, got)) == expected


def test_powershell_family_and_keep_logic(pwsh, tmp_path):
    env = tmp_path / ".env"
    env.write_text("LOCAL_LLM_MODEL=qwen3:8b\n")
    got = _ps_json(pwsh, f"""
        $r = [ordered]@{{}}
        $r.def = Resolve-ModelFamily ''
        $r.qwen = Resolve-ModelFamily 'qwen'
        try {{ Resolve-ModelFamily 'qwen3' | Out-Null; $r.bad = 'accepted' }} catch {{ $r.bad = 'refused' }}
        $c = Get-ConfiguredLocalModel '{env}'
        $r.configured = $c
        $r.kept = Select-ModelToKeep -Configured $c -Installed @('granite3.3:8b', 'qwen3:8b')
        $r.gone = Select-ModelToKeep -Configured $c -Installed @('granite3.3:8b')
        $r | ConvertTo-Json -Compress
    """)
    assert got == {"def": "default", "qwen": "qwen", "bad": "refused",
                   "configured": "qwen3:8b", "kept": "qwen3:8b", "gone": None}


def test_ci_requires_pwsh_for_the_backend_tests():
    workflow = TEST_WORKFLOW.read_text(encoding="utf-8")
    step = workflow[workflow.index("- name: Run affected backend tests and record evidence"):]
    step = step[:step.index("- name:", 10)]
    assert "BEDE_REQUIRE_PWSH: '1'" in step


# ── The Mac helper agrees with install.sh's RAM tiers ────────────────────────

def _fake_ollama(models):
    payload = json.dumps({"models": [{"name": m} for m in models]}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.parametrize("family", ["default", "qwen"])
@pytest.mark.parametrize("ram_gib,tier", [(16, "ram16"), (8, "ram_small")])
def test_the_mac_helper_records_the_installers_model_for_this_ram(tmp_path, family, ram_gib, tier):
    table = _bash_table(family)
    other = _bash_table("qwen" if family == "default" else "default")
    server = _fake_ollama([table[tier], other[tier], "something-else:1b"])
    env = {**os.environ, "BEDE_OLLAMA_URL": f"http://127.0.0.1:{server.server_address[1]}",
           "BEDE_HOST_RAM_BYTES": str(ram_gib * 1073741824)}
    if family == "qwen":
        env["BEDE_MODEL_FAMILY"] = "qwen"
    else:
        env.pop("BEDE_MODEL_FAMILY", None)
    try:
        subprocess.run(["bash", str(MAC_HELPER), str(tmp_path)], env=env, check=True, timeout=20)
    finally:
        server.shutdown()
    marker = json.loads((tmp_path / "local-ai.json").read_text())
    assert marker["model"] == table[tier]


# ── The recommended vLLM model in config, compose and docs ─────────────────────────────

def test_the_recommended_vllm_model_is_non_qwen_and_never_a_silent_default():
    """The recommended vLLM model is not Qwen, and it is not the Settings or
    compose default either: an unset LOCAL_LLM_MODEL is discovered or refused
    (tests/test_local_model_unset.py), so no update can switch a deployment
    to it."""
    from core import config

    assert "qwen" not in config.LOCAL_LLM_DEFAULT_MODEL.lower()
    assert config.Settings.model_fields["local_llm_model"].default == ""
    compose = COMPOSE.read_text(encoding="utf-8")
    defaults = re.findall(r"LOCAL_LLM_MODEL=\$\{LOCAL_LLM_MODEL:-([^}]*)\}", compose)
    assert defaults and set(defaults) == {""}
    assert f"# LOCAL_LLM_MODEL={config.LOCAL_LLM_DEFAULT_MODEL}" in API_ENV_EXAMPLE.read_text()
    assert f"Recommended for vLLM: `{config.LOCAL_LLM_DEFAULT_MODEL}`" in PROVIDER_DOC.read_text()


def test_the_docs_and_config_state_the_same_vllm_requirement():
    """One fact (the recommended vLLM model needs about 55 GB of GPU memory and vLLM
    0.9.1 or later) in config and four documents."""
    from core import config

    gb = config.LOCAL_LLM_DEFAULT_GPU_MEMORY_GB
    vllm = config.LOCAL_LLM_DEFAULT_MIN_VLLM
    phrase_gb = f"about {gb} GB"
    phrase_vllm = f"vLLM {vllm} or later"
    for doc in (PROVIDER_DOC, DECISIONS_DOC):
        text = re.sub(r"\s+", " ", doc.read_text(encoding="utf-8"))
        assert phrase_gb in text and phrase_vllm in text, doc.name
        assert config.LOCAL_LLM_DEFAULT_MODEL in text, doc.name
    env_text = re.sub(r"\s+", " ", API_ENV_EXAMPLE.read_text(encoding="utf-8"))
    assert f"about {gb} GB" in env_text and f"vLLM {vllm} or later" in env_text
    # Nothing states a different figure for it.
    for doc in (PROVIDER_DOC, DECISIONS_DOC, API_ENV_EXAMPLE):
        for other in re.findall(r"about (\d+) GB of GPU memory", doc.read_text(encoding="utf-8")):
            assert int(other) == gb, (doc.name, other)


# ── The docs name the same models the scripts pick ───────────────────────────

@pytest.mark.parametrize("doc", [UNIX_DOC, WINDOWS_DOC], ids=lambda p: p.name)
def test_installer_docs_tables_match_the_scripts(doc):
    default = _doc_table(doc, "**Default lineup**")
    qwen = _doc_table(doc, "**Qwen lineup (optional)**")
    assert {t: m for t, (m, _) in default.items()} == DEFAULT
    assert {t: m for t, (m, _) in qwen.items()} == QWEN_TIERS_BEFORE_THE_RULING


def test_every_doc_gives_each_model_the_same_size():
    sizes: dict[str, set[str]] = {}
    for doc in (UNIX_DOC, WINDOWS_DOC):
        for heading in ("**Default lineup**", "**Qwen lineup (optional)**"):
            for model, size in _doc_table(doc, heading).values():
                sizes.setdefault(model, set()).add(size)
    for line in PARENT_DOC.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| `([^`]+)`[^|]*\| (~[\d.]+GB) \|$", line)
        if m:
            sizes.setdefault(m.group(1), set()).add(m.group(2))
    for model, found in sizes.items():
        assert len(found) == 1, f"{model} is given different sizes: {found}"


def test_parent_setup_and_the_decision_name_the_default_lineup():
    parent = PARENT_DOC.read_text(encoding="utf-8")
    parent_models = set(re.findall(r"^\| `([^`]+)`", parent, re.MULTILINE))
    assert set(DEFAULT.values()) <= parent_models
    assert not any("qwen" in m for m in parent_models)
    entry = DECISIONS_DOC.read_text(encoding="utf-8")
    entry = entry[entry.index("## 43. "):]
    table = set(re.findall(r"^\| [^|]+ \| `([^`]+)` \|", entry, re.MULTILINE))
    assert table == set(DEFAULT.values())


def test_the_wizard_hint_names_a_default_model():
    text = WIZARD.read_text(encoding="utf-8")
    placeholder = re.search(r'name="local_model"[^>]*placeholder="([^"]+)"', text).group(1)
    hint = re.search(r"e\.g\. (\S+) for Ollama", text).group(1)
    assert placeholder == hint and placeholder in DEFAULT.values()


def test_the_spanish_probe_checks_the_default_lineup():
    namespace: dict = {}
    source = PROBE.read_text(encoding="utf-8")
    block = re.search(r"^DEFAULT_LINEUP = \((.*?)^\)", source, re.MULTILINE | re.DOTALL).group(0)
    exec(block, namespace)
    expected = tuple(dict.fromkeys(DEFAULT[t] for t in TIERS))
    assert namespace["DEFAULT_LINEUP"] == expected


def test_security_doc_states_what_is_enforced_and_what_is_not():
    text = SECURITY_DOC.read_text(encoding="utf-8")
    section = text[text.index("## Local model files and network"):text.index("## Known open gaps")]
    for rule in ("GGUF and safetensors only", "No China-hosted AI APIs",
                 "the model runs offline; only the download reaches the library",
                 "| Enforced | Recommended only |", "ollama pull"):
        assert rule in section, rule
    # Ollama serving GGUF and running no model code is Ollama's behaviour,
    # not something Bede enforces, so it must not sit in an Enforced cell.
    for line in section.splitlines():
        if line.startswith("| ") and not line.startswith("| Enforced") and not line.startswith("|---"):
            enforced_cell = line.split(" | ")[0]
            assert "GGUF" not in enforced_cell, enforced_cell
            assert "runs no code" not in enforced_cell and "does not run code" not in enforced_cell


# ── The user's own choice: recommended, Qwen, or any open-weight model ──────

@pytest.mark.parametrize("name,ok", [
    ("llama3.1:8b", True), ("gemma3:12b", True), ("phi4", True), ("library/mistral:7b", True),
    ("bad name", False), ("x;rm -rf", False), ("", False), (":nothing", False), ("a" * 129, False),
])
def test_a_custom_model_name_is_checked_like_the_wizard_checks_it(name, ok):
    assert (_bash(f'valid_ollama_model_name "{name}"').returncode == 0) is ok


def test_install_sh_refuses_a_bad_or_conflicting_custom_model_before_doing_anything(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path)}
    for args in (["--model", "bad name"], ["--model", "phi4", "--model-family", "qwen"], ["--model"]):
        result = subprocess.run(["bash", str(INSTALL_SH), *args], env=env, capture_output=True,
                                text=True, timeout=30, stdin=subprocess.DEVNULL)
        assert result.returncode != 0, args
        assert "==>" not in result.stdout, "the installer started a step before refusing"
    assert not any(tmp_path.iterdir())


def _menu(tmp_path, answers):
    """Run the installer's real menu function with scripted answers."""
    body = INSTALL_SH.read_text(encoding="utf-8")
    fn = body[body.index("choose_model_interactively() {"):]
    fn = fn[:fn.index("\n}\n") + 3]
    answers_file = tmp_path / "answers"
    answers_file.write_text(answers)
    script = (_bash_region() + "\nrecommended_ollama_model() { MODEL_FAMILY=$MODEL_FAMILY ollama_model_for_tier \"$MODEL_FAMILY\" gpu10; }\n"
              + 'MODEL_FAMILY=default; MODEL_FAMILY_REQUESTED=""; MODEL_CUSTOM=""\n' + fn +
              '\nchoose_model_interactively\necho "family=$MODEL_FAMILY_REQUESTED custom=$MODEL_CUSTOM"\n')
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30,
                            stdin=subprocess.DEVNULL, env={**os.environ, "BEDE_PROMPT_INPUT": str(answers_file)})
    assert result.returncode == 0, result.stderr
    return result.stdout.strip(), result.stderr


def test_the_menu_offers_all_three_and_enter_keeps_the_recommended_model(tmp_path):
    out, shown = _menu(tmp_path, "\n")
    assert out == "family= custom="
    for text in ("1) Recommended", "2) Qwen", "3) Another open-weight model", "tool calling"):
        assert text in shown


def test_the_menu_can_choose_qwen_or_a_named_model(tmp_path):
    assert _menu(tmp_path, "2\n")[0] == "family=qwen custom="
    assert _menu(tmp_path, "3\nllama3.1:8b\n")[0] == "family= custom=llama3.1:8b"
    out, shown = _menu(tmp_path, "3\nbad name\n")
    assert out == "family= custom=" and "using the recommended model" in shown


def test_a_custom_model_is_what_gets_pulled_and_a_menu_only_appears_when_nothing_was_asked():
    body = INSTALL_SH.read_text(encoding="utf-8")
    fn = body[body.index("setup_local_ai() {"):]
    fn = fn[:fn.index("\n}\n")]
    menu = fn.index("choose_model_interactively")
    assert fn.index('if [ -z "$model" ] && [ -z "$MODEL_FAMILY_REQUESTED" ] && [ -z "$MODEL_CUSTOM" ]') < menu
    assert menu < fn.index('model="$MODEL_CUSTOM"') < fn.index('ollama pull "$model"')


def test_an_explicit_model_is_never_overridden_by_the_one_already_kept():
    body = INSTALL_SH.read_text(encoding="utf-8")
    assert ('if [ -z "$MODEL_FAMILY_REQUESTED" ] && [ -z "$MODEL_CUSTOM" ]; then\n'
            '    model="$(model_to_keep') in body


# ── Apple silicon: memory shared with the GPU (the context fix's sizing) ──────

@pytest.mark.parametrize("ram,tier", [
    (64, "gpu20"), (48, "gpu20"), (47, "gpu10"), (32, "gpu10"), (31, "gpu5"),
    (24, "gpu5"), (23, "ram16"), (16, "ram16"), (15, "ram_small"), (8, "ram_small"),
])
def test_apple_silicon_tier_boundaries(ram, tier):
    assert _bash_out(f"apple_silicon_tier {ram}") == tier


def test_the_16_gb_pilot_mac_keeps_its_model():
    """The pilot Mac is a 16 GB Mac mini: its model does not change."""
    assert _bash_out("ollama_model_for_tier default $(apple_silicon_tier 16)") == "ministral-3:3b"


def _recommended_on(tmp_path, *, os_name, arm64, ram_gib, vram_mb=""):
    """Run install.sh's real recommended_ollama_model with a stand-in sysctl
    (and nvidia-smi when vram_mb is given) on PATH."""
    body = INSTALL_SH.read_text(encoding="utf-8")
    fn = body[body.index("recommended_ollama_model() {"):]
    fn = fn[:fn.index("\n}\n") + 3]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "sysctl").write_text(
        "#!/bin/sh\ncase \"$2\" in hw.memsize) echo %d ;; hw.optional.arm64) echo %s ;; *) exit 1 ;; esac\n"
        % (ram_gib * 1073741824, "1" if arm64 else "0"))
    if vram_mb:
        (bin_dir / "nvidia-smi").write_text(f"#!/bin/sh\necho {vram_mb}\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    snippet = (_bash_region() + "\nhave() { command -v \"$1\" >/dev/null 2>&1; }\n"
               f"OS={os_name}; MODEL_FAMILY=default\n" + fn + "\nrecommended_ollama_model\n")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    r = subprocess.run(["bash", "-c", snippet], capture_output=True, text=True, timeout=30, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize("ram,model", [
    (64, "mistral-small3.2:24b"), (32, "ministral-3:14b"), (24, "granite3.3:8b"),
    (16, "ministral-3:3b"), (8, "granite3.3:2b"),
])
def test_an_apple_silicon_mac_is_sized_by_its_shared_memory(tmp_path, ram, model):
    assert _recommended_on(tmp_path, os_name="macos", arm64=True, ram_gib=ram) == model


def test_an_intel_mac_and_a_pc_without_a_gpu_keep_the_ram_tiers(tmp_path):
    assert _recommended_on(tmp_path, os_name="macos", arm64=False, ram_gib=64) == "ministral-3:3b"


def test_a_linux_pc_is_still_sized_by_its_nvidia_card(tmp_path):
    """sysctl answering arm64 on Linux (it cannot, but nothing should depend on
    that) never moves a PC onto the Mac table."""
    assert _recommended_on(tmp_path, os_name="linux", arm64=True, ram_gib=64,
                           vram_mb="12288") == "ministral-3:14b"


@pytest.mark.parametrize("family", ["default", "qwen"])
@pytest.mark.parametrize("ram_gib", [8, 16, 24, 32, 48, 64])
@pytest.mark.parametrize("apple", ["1", "0"])
def test_the_mac_helper_agrees_with_the_installer_at_every_size(tmp_path, family, ram_gib, apple):
    """record-local-ai.sh keeps its own copy of the Mac rule (the bundle does
    not ship install.sh); this holds the two to the same answer."""
    tier = _bash_out(f"apple_silicon_tier {ram_gib}") if apple == "1" else _bash_out(f'hardware_tier "" {ram_gib}')
    expected = _bash_out(f"ollama_model_for_tier {family} {tier}")
    server = _fake_ollama([expected, "something-else:1b"])
    env = {**os.environ, "BEDE_OLLAMA_URL": f"http://127.0.0.1:{server.server_address[1]}",
           "BEDE_HOST_RAM_BYTES": str(ram_gib * 1073741824), "BEDE_HOST_APPLE_SILICON": apple}
    if family == "qwen":
        env["BEDE_MODEL_FAMILY"] = "qwen"
    else:
        env.pop("BEDE_MODEL_FAMILY", None)
    try:
        subprocess.run(["bash", str(MAC_HELPER), str(tmp_path)], env=env, check=True, timeout=20)
    finally:
        server.shutdown()
    assert json.loads((tmp_path / "local-ai.json").read_text())["model"] == expected
