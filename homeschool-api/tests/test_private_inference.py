"""The qualified-configuration rules (core/private_inference.py) and the
committed list they read (owner ruling 2026-12-06: Bede's family and school
releases require a qualified local inference configuration; an unqualified
one is never rescued by an online provider)."""
import json
import re
from pathlib import Path

import pytest

from core import private_inference as pi

ROOT = Path(__file__).resolve().parents[2]
LIST = ROOT / "packaging" / "local-ai" / "qualified-configurations.json"
DIGEST = "ab" * 32
ENTRY = {
    "id": "t", "profile": "home", "role": "this_computer", "platform": "macos", "arch": "arm64",
    "min_memory_gb": 24, "runtime": "ollama", "runtime_versions": ["0.40.21"],
    "model": "m:1", "model_digest": DIGEST, "num_ctx": 32768, "register_entry": 0, "evidence": ["x"],
}
HOST = {"platform": "macos", "arch": "arm64", "memory_gb": 24}
RUNTIME = {"name": "ollama", "version": "0.40.21", "models": {"m:1": DIGEST}}


def test_a_matching_computer_is_eligible():
    v = pi.evaluate("home", HOST, RUNTIME, [ENTRY])
    assert v.eligible and v.entry["id"] == "t" and v.reason is None


@pytest.mark.parametrize("entries,host,runtime,code,phrase", [
    ([], HOST, RUNTIME, "BEDE-S101", "No home configuration has been qualified yet"),
    ([{**ENTRY, "profile": "school"}], HOST, RUNTIME, "BEDE-S101", "No home configuration"),
    ([ENTRY], {**HOST, "arch": "x86_64"}, RUNTIME, "BEDE-S102", "this kind of computer"),
    ([ENTRY], HOST, {"name": "", "version": "", "models": {}}, "BEDE-S103", "No AI software was found"),
    ([ENTRY], HOST, {**RUNTIME, "name": "vllm"}, "BEDE-S104", "runs vllm"),
    ([ENTRY], HOST, {**RUNTIME, "version": "0.40.20"}, "BEDE-S105", "the qualified version is 0.40.21"),
    ([ENTRY], HOST, {**RUNTIME, "models": {}}, "BEDE-S106", "is not installed"),
    ([ENTRY], HOST, {**RUNTIME, "models": {"m:1": "cd" * 32}}, "BEDE-S107", "different build"),
    ([ENTRY], {**HOST, "memory_gb": 16}, RUNTIME, "BEDE-S108", "at least 24 GB"),
    ([ENTRY], {**HOST, "memory_gb": None}, RUNTIME, "BEDE-S109", "unknown amount"),
])
def test_each_cause_has_its_own_code(entries, host, runtime, code, phrase):
    v = pi.evaluate("home", host, runtime, entries)
    assert not v.eligible and v.code == code and phrase in v.detail
    assert v.reason == pi.CODES[code][0] and v.reason in pi.REASONS


def test_server_causes_have_their_own_codes():
    server = {**ENTRY, "role": "lan_server"}
    assert pi.evaluate_server("home", RUNTIME, [ENTRY]).code == "BEDE-S204"
    assert pi.evaluate_server("home", {"name": "", "version": "", "models": {}}, [server]).code == "BEDE-S202"
    assert pi.evaluate_server("home", {**RUNTIME, "version": "0.1"}, [server]).code == "BEDE-S203"


def test_every_code_is_documented_for_engineers_exactly_as_defined():
    doc = (ROOT / "docs" / "SETUP_ERROR_CODES.md").read_text()
    rows = {m.group(1): (m.group(2).strip(), m.group(3).strip(), m.group(4).strip())
            for m in re.finditer(r"^\| (BEDE-S\d{3}) \| `([a-z_]+)` \| ([^|]+) \| ([^|]+) \|$", doc, re.M)}
    assert set(rows) == set(pi.CODES)
    for code, (reason, family, engineer) in pi.CODES.items():
        assert rows[code] == (reason, family, engineer), code


def test_the_summary_carries_nothing_personal():
    line = pi.diagnostic_summary("BEDE-S106", "home", HOST, RUNTIME, [ENTRY], "2026-12-06T00:00:00Z")
    assert line == "BEDE-S106 | profile=home | computer=macos/arm64/24GB | ai=ollama 0.40.21 | models=1 (m:1) | qualified_entries=1 | 2026-12-06T00:00:00Z"
    for personal in ("@", "192.168", ".lan", "password", "key"):
        assert personal not in line


def test_a_server_matches_only_its_qualified_runtime_and_model():
    server = {**ENTRY, "role": "lan_server"}
    assert pi.evaluate_server("home", RUNTIME, [server]).eligible
    assert not pi.evaluate_server("home", {**RUNTIME, "models": {"m:1": "cd" * 32}}, [server]).eligible
    assert pi.evaluate_server("home", RUNTIME, [ENTRY]).reason == "lan_server_not_qualified"
    # A server entry never qualifies this computer, nor the reverse.
    assert not pi.evaluate("home", HOST, RUNTIME, [server]).eligible


def test_a_bad_or_missing_list_qualifies_nothing(tmp_path):
    assert pi.load(tmp_path / "missing.json") == []
    (tmp_path / "bad.json").write_text("{not json")
    assert pi.load(tmp_path / "bad.json") == []
    (tmp_path / "mixed.json").write_text(json.dumps({"configurations": [
        ENTRY, {**ENTRY, "model_digest": "short"}, {**ENTRY, "num_ctx": 8192}, {"id": "x"}]}))
    assert [e["id"] for e in pi.load(tmp_path / "mixed.json")] == ["t"]


def test_model_lists_keep_only_full_digests():
    assert pi.parse_models(f"a:1@{DIGEST},b:2@short,,c@{DIGEST}") == {"a:1": DIGEST, "c": DIGEST}


# ── The committed list ────────────────────────────────────────────────────

def _register_numbers():
    text = (ROOT / "docs" / "DECISIONS.md").read_text()
    return {int(n) for n in re.findall(r"^#{2,3}\s+(\d+)\.", text, re.M)}


def test_the_committed_list_is_well_formed_and_every_entry_is_evidenced():
    data = json.loads(LIST.read_text())
    entries = data["configurations"]
    numbers = _register_numbers()
    for e in entries:
        assert pi.entry_problems(e) == [], e.get("id")
        assert e["register_entry"] in numbers, f"{e['id']}: register entry {e['register_entry']} not found"
        for ref in e["evidence"]:
            assert (ROOT / ref.split("#")[0]).exists(), f"{e['id']}: evidence {ref} not found"
    assert len({e["id"] for e in entries}) == len(entries)
    # Every entry the file holds survives loading: none is silently dropped.
    assert len(pi.load(LIST)) == len(entries)


def test_the_setup_image_carries_the_rules_and_the_list():
    dockerfile = (ROOT / "scripts" / "setup_wizard" / "Dockerfile").read_text()
    assert "homeschool-api/core/private_inference.py" in dockerfile
    assert "COPY packaging/local-ai/qualified-configurations.json /app/qualified-configurations.json" in dockerfile


def test_both_launchers_read_the_computer_and_its_ai():
    assert "detect-ai.sh" in (ROOT / "scripts" / "setup-gui-common.sh").read_text()
    assert "detect-ai.ps1" in (ROOT / "setup-gui.bat").read_text()


def test_the_setup_command_never_contacts_a_public_address(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request.OpenerDirector, "open",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("contacted")))
    out = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a))))
    assert pi.main(["server", "8.8.8.8"], {"BEDE_QUALIFIED_LIST": str(LIST)}) == 3
    assert "ELIGIBLE=no" in out and any("not on your home or school network" in o for o in out)


def test_the_setup_command_reports_this_computer(tmp_path, monkeypatch):
    lst = tmp_path / "q.json"
    lst.write_text(json.dumps({"configurations": [ENTRY]}))
    out = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a))))
    env = {"BEDE_QUALIFIED_LIST": str(lst), "HOST_PLATFORM": "macos", "HOST_ARCH": "arm64", "HOST_MEMORY_GB": "24",
           "HOST_AI_RUNTIME": "ollama", "HOST_AI_VERSION": "0.40.21", "HOST_AI_MODELS": f"m:1@{DIGEST}"}
    assert pi.main(["check"], env) == 0
    assert out == ["ELIGIBLE=yes", "REASON=", "DETAIL=", "ENTRY=t", "MODEL=m:1",
                   "BASE_URL=http://host.docker.internal:11434/v1", "CODE="]
    out.clear()
    assert pi.main(["check"], {**env, "HOST_MEMORY_GB": "16"}) == 3
    assert "REASON=insufficient_memory_for_model" in out and "CODE=BEDE-S108" in out
    assert any(o.startswith("SUMMARY=BEDE-S108 | profile=home | computer=macos/arm64/16GB") for o in out)
