"""The local model comparison's pins: exact artifacts, and drift seen before a run.

Run 47940674655 (2026-12-07) stopped at Ministral 3 with ARTIFACT_MISMATCH:
the four layers matched their pins and the manifest file did not (received
1814c22f..., pinned f04aa1c7...). These tests hold the repair:

* the manifest pin is the received digest and every layer pin is unchanged;
* the run's check says WHICH kind of difference it saw (a layer, the config,
  or only the manifest file) and still stops on every one of them;
* a read-only drift check, which asks the registry for two small manifests and
  nothing else, reads its pins from the same workflow block the run does.

Nothing here reaches the network.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qualification"))
import check_model_manifest_drift as drift  # noqa: E402
import model_pin  # noqa: E402

COMPARE = ROOT / ".github" / "workflows" / "local-model-compare.yml"
DRIFT = ROOT / ".github" / "workflows" / "local-model-drift.yml"

MINISTRAL = "ministral-3:3b-instruct-2512-q4_K_M"
REGISTRY_MINISTRAL = "f04aa1c738f64e13c625b82ae92504fc0260fa6723b509ed1ece0fa188179b1d"
MINISTRAL_MANIFEST = "1814c22fd82af275b2aa88073a99ba71c9030a11b7449571d407a4594d68034e"
MINISTRAL_LAYERS = [
    "910e4bf4e2338f181e99796d7452404e85c1b6bbbf8cd0bb094672cf9b6f2f22",   # weights
    "43070e2d4e532684de521b885f385d0841030efa2b1a20bafb76133a5e1379c1",   # licence
    "e0daf17ff83eace4813f9e8554b262f6cc33ad880ff8df41a156ff9ef5522ddb",   # params
    "24c6226aca35b16350187fb9125e7cb4e746795c78edd3cb1de45654c7e77181",   # template
]
CONFIG12 = "12d848b3c47b"


def _wf() -> dict:
    return yaml.safe_load(COMPARE.read_text())


def _models() -> list[dict]:
    return drift.pins(COMPARE.read_text())


def _manifest(layers=None, config=CONFIG12 + "0" * 52, indent=None, extra=None) -> bytes:
    body = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
        "config": {"mediaType": "application/vnd.docker.container.image.v1+json",
                   "digest": f"sha256:{config}", "size": 514},
        "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": f"sha256:{d}", "size": 1}
                   for d in (MINISTRAL_LAYERS if layers is None else layers)],
    }
    if extra:
        body.update(extra)
    return json.dumps(body, indent=indent).encode()


# ---- the pin itself ---------------------------------------------------------

def test_the_ministral_manifest_pin_is_the_received_digest_and_the_layers_did_not_move():
    ministral = next(m for m in _models() if m["tag"] == MINISTRAL)
    # The run's gate pins the file Ollama wrote on disk; the drift check
    # compares the registry's own bytes. Two facts, never one.
    assert ministral["on_disk_manifest"] == MINISTRAL_MANIFEST
    assert ministral["manifest"] == REGISTRY_MINISTRAL != MINISTRAL_MANIFEST
    assert ministral["layers"] == MINISTRAL_LAYERS
    assert ministral["config"] == CONFIG12


def test_gemma_is_untouched_by_the_ministral_repin():
    gemma = next(m for m in _models() if m["tag"] == "gemma4:e2b-it-qat")
    assert gemma["manifest"] == "07ea59a474013479c8b6b802bef095c40e964a1d776ba02f264c0e30e1aede0c"
    assert gemma["config"] == ""


def test_the_history_ends_in_the_current_pin_and_keeps_the_old_one():
    for m in _models():
        assert model_pin.PIN_HISTORY[m["tag"]][-1][0] == m["on_disk_manifest"] == model_pin.ON_DISK_MANIFEST.get(m["tag"], m["on_disk_manifest"]), m["tag"]
        assert m["manifest"] == model_pin.REGISTRY_MANIFEST[m["tag"]]
        assert m["manifest"] in [d for d, _ in model_pin.PIN_HISTORY[m["tag"]]]
    old = [d for d, _ in model_pin.PIN_HISTORY[MINISTRAL]]
    assert old[0].startswith("f04aa1c738f6") and old[-1] == MINISTRAL_MANIFEST
    assert all(len(d) == 64 and re.fullmatch(r"[0-9a-f]{64}", d) for t in model_pin.PIN_HISTORY.values() for d, _ in t)


# ---- the check names what moved, and still stops on all of it ---------------

def test_exact_manifest_passes():
    data = _manifest()
    code, _ = model_pin.check(data, hashlib.sha256(data).hexdigest(), MINISTRAL_LAYERS, CONFIG12)
    assert code == "OK"


def test_a_missing_layer_is_a_layer_change():
    data = _manifest(layers=MINISTRAL_LAYERS[:3])
    code, detail = model_pin.check(data, hashlib.sha256(data).hexdigest(), MINISTRAL_LAYERS, CONFIG12)
    assert code == "layer_set_changed" and MINISTRAL_LAYERS[3][:12] in detail


def test_an_extra_layer_is_a_layer_change():
    data = _manifest(layers=MINISTRAL_LAYERS + ["f" * 64])
    code, detail = model_pin.check(data, hashlib.sha256(data).hexdigest(), MINISTRAL_LAYERS, CONFIG12)
    assert code == "layer_set_changed" and "ffffffffffff" in detail


def test_a_replaced_weights_layer_is_a_layer_change_even_if_the_rest_matches():
    swapped = ["a" * 64] + MINISTRAL_LAYERS[1:]
    data = _manifest(layers=swapped)
    assert model_pin.check(data, hashlib.sha256(data).hexdigest(), MINISTRAL_LAYERS, CONFIG12)[0] == "layer_set_changed"


def test_a_different_config_is_a_config_change():
    data = _manifest(config="b" * 64)
    code, _ = model_pin.check(data, hashlib.sha256(data).hexdigest(), MINISTRAL_LAYERS, CONFIG12)
    assert code == "config_changed"


def test_a_manifest_that_only_differs_as_a_file_is_named_and_still_not_ok():
    same_content_other_bytes = _manifest(indent=2, extra={"annotations": {"x": "y"}})
    code, detail = model_pin.check(same_content_other_bytes, MINISTRAL_MANIFEST, MINISTRAL_LAYERS, CONFIG12)
    assert code == "manifest_only"
    assert hashlib.sha256(same_content_other_bytes).hexdigest() in detail and MINISTRAL_MANIFEST in detail


def test_unreadable_input_is_not_ok():
    assert model_pin.check(b"<html>", MINISTRAL_MANIFEST, MINISTRAL_LAYERS)[0] == "unreadable_manifest"
    assert model_pin.check(b"[]", MINISTRAL_MANIFEST, MINISTRAL_LAYERS)[0] == "unreadable_manifest"


def test_a_twelve_character_pin_is_still_compared_by_prefix():
    data = _manifest()
    assert model_pin.check(data, hashlib.sha256(data).hexdigest()[:12], MINISTRAL_LAYERS, "")[0] == "OK"
    assert model_pin.check(data, "0" * 12, MINISTRAL_LAYERS, "")[0] == "manifest_only"


def test_the_command_line_the_workflow_uses_reads_every_argument(tmp_path):
    """The call site, not just the function: a changed layer or config must reach the check."""
    script = ROOT / "scripts" / "qualification" / "model_pin.py"

    def run(data: bytes, layers: list[str], cfg: str):
        f = tmp_path / "m.json"
        f.write_bytes(data)
        return subprocess.run(
            [sys.executable, "-I", str(script), "--manifest", str(f), "--manifest-pin",
             hashlib.sha256(data).hexdigest(), "--layers", ",".join(layers), "--config-pin", cfg],
            capture_output=True, text=True)

    ok = run(_manifest(), MINISTRAL_LAYERS, CONFIG12)
    assert ok.returncode == 0 and ok.stdout.startswith("OK:")
    layer = run(_manifest(layers=MINISTRAL_LAYERS[:2]), MINISTRAL_LAYERS, CONFIG12)
    assert layer.returncode == 1 and layer.stdout.startswith("layer_set_changed:")
    cfg = run(_manifest(config="c" * 64), MINISTRAL_LAYERS, CONFIG12)
    assert cfg.returncode == 1 and cfg.stdout.startswith("config_changed:")


def test_the_run_calls_the_check_with_the_pinned_values_and_reports_the_reason():
    step = next(s for s in _wf()["jobs"]["compare"]["steps"] if "ollama pull" in s.get("run", ""))["run"]
    assert "scripts/qualification/model_pin.py" in step
    for arg in ('--manifest-pin "$manifest_id"', '--layers "$layers"', '--config-pin "$cfgpin"'):
        assert arg in step
    assert "ARTIFACT_MISMATCH reason=" in step
    # The old presence-only test (a layer anywhere in the file, nothing else checked) is gone.
    assert 'grep -q "sha256:${layer}"' not in step
    # A failed check still stops everything that follows.
    assert re.search(r'if \[ "\$ok" != yes \]; then echo "\$tag ARTIFACT_MISMATCH[^;]*;[^;]*touch "\$ev/STOP"', step)


def test_the_comparison_is_still_dispatch_only_on_a_pinned_runner():
    wf = yaml.safe_load(COMPARE.read_text())
    assert list(wf[True]) == ["workflow_dispatch"]
    assert wf["jobs"]["compare"]["runs-on"] == "ubuntu-24.04"
    assert wf["jobs"]["compare"]["env"]["OLLAMA_TAG"] == "v0.40.21"


# ---- the drift check --------------------------------------------------------

def test_the_drift_check_reads_the_same_pins_the_run_does():
    rows = [r.split("|") for r in _wf()["jobs"]["compare"]["env"]["MODELS"].strip().splitlines()]
    assert [(m["tag"], m["on_disk_manifest"], m["layers"]) for m in _models()] == [(r[0], r[2], r[3].split(",")) for r in rows]


def test_drift_is_none_for_the_pinned_manifest_and_named_otherwise():
    pin = {"tag": MINISTRAL, "manifest": "", "layers": MINISTRAL_LAYERS, "config": CONFIG12}
    data = _manifest()
    pin["manifest"] = hashlib.sha256(data).hexdigest()
    assert drift.judge(pin, data) == (True, f"{MINISTRAL} DRIFT_NONE manifest {pin['manifest'][:12]} config {CONFIG12} layers 4")
    ok, line = drift.judge(pin, _manifest(layers=MINISTRAL_LAYERS[:3]))
    assert not ok and "layer_set_changed" in line and "Not a recorded state" in line


def test_a_registry_manifest_equal_to_a_recorded_state_says_which(monkeypatch):
    """Not silently accepted (still drift), but never a mystery either."""
    data = _manifest()
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setitem(model_pin.PIN_HISTORY, MINISTRAL, ((digest, "a state someone recorded"),))
    pin = {"tag": MINISTRAL, "manifest": MINISTRAL_MANIFEST, "layers": MINISTRAL_LAYERS, "config": CONFIG12}
    ok, line = drift.judge(pin, data)
    assert not ok and "manifest_only" in line and "a state someone recorded" in line


def test_an_unreachable_registry_is_never_reported_as_no_drift(monkeypatch, capsys):
    def boom(tag):
        raise urllib.error.URLError("unreachable")
    monkeypatch.setattr(drift, "fetch_manifest", boom)
    assert drift.main() == 2
    assert "NOT_CHECKED" in capsys.readouterr().out


def test_the_drift_check_makes_only_manifest_requests(monkeypatch):
    seen = []

    class Resp:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            return self.data[:n]

    class Opener:
        def open(self, req, timeout=None):
            seen.append((req.get_method(), req.full_url, req.data))
            return Resp(_manifest())

    monkeypatch.setattr(drift.urllib.request, "build_opener", lambda *h: Opener())
    drift.fetch_manifest(MINISTRAL)
    assert seen == [("GET", "https://registry.ollama.ai/v2/library/ministral-3/manifests/3b-instruct-2512-q4_K_M", None)]


def test_the_drift_script_has_no_way_to_ask_for_a_blob_or_send_data():
    src = (ROOT / "scripts" / "qualification" / "check_model_manifest_drift.py").read_text()
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))
    assert "/blobs/" not in code and "data=" not in code and "POST" not in code
    assert code.count("urlopen") == 0 and code.count("/manifests/") == 1


def test_the_drift_workflow_is_read_only_scheduled_and_pinned():
    wf = yaml.safe_load(DRIFT.read_text())
    assert set(wf[True]) == {"schedule", "workflow_dispatch"}
    assert wf["permissions"] == {"contents": "read"}
    job = wf["jobs"]["drift"]
    assert job["runs-on"] == "ubuntu-24.04" and job["timeout-minutes"] <= 10
    text = DRIFT.read_text()
    assert "ollama" not in re.sub(r"(?m)^\s*#.*$", "", text).lower().replace("scripts/qualification/check_model_manifest_drift.py", "")
    for step in job["steps"]:
        assert "run" in step or re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", step["uses"]), step
    # Four read-only steps: the optional print mode (manifests only), the
    # comparison's pins, the approved lineup and the testing pins
    # (tests/test_local_model_lineup.py).
    assert [s["run"] for s in job["steps"] if "run" in s] == [
        "python3 -I scripts/qualification/print_model_manifests.py $PRINT_TAGS",
        "python3 -I scripts/qualification/check_model_manifest_drift.py",
        "python3 -I scripts/qualification/check_model_manifest_drift.py --lineup gpt-oss:20b ministral-3:14b gemma4:26b-a4b-it-qat",
        "python3 -I scripts/qualification/check_model_manifest_drift.py --testing ministral-3:8b",
    ]
    assert all(v == "" for k, v in job["env"].items() if k.endswith("_API_KEY"))
