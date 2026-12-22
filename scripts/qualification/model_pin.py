#!/usr/bin/env python3
"""Check one Ollama model manifest against the pins in local-model-compare.yml.

The comparison workflow pins each model as an exact artifact. A manifest is a
small JSON file: a config blob plus a list of layers (weights, licence,
parameters, template), each named by its SHA-256. Two different things can
move without the weights moving, and the old gate could only say "the
manifest is not what was pinned" for all of them:

  * a layer or the config changed (a different file, or different behaviour:
    the template and the parameters change what the model does), or
  * every layer and the config are the same bytes, and only the manifest
    file itself differs (how it was written, a field the registry added).

This module tells them apart and names which it saw, so a person reads one
line and knows whether a re-pin is a routine record or a different model. It
does NOT soften the gate: any difference is still a stop. The point is that
the next difference is understood in one line, and is seen by
check_model_manifest_drift.py (a read-only manifest request, no weights)
before a run, not during one.

Standard library only. Run it as `python3 -I`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

#: Every manifest this tool has been told about, newest last, and where each
#: came from. A digest here is a fact someone observed, not a trust list: the
#: workflow's MODELS block is the only thing a run is gated on. The drift
#: check uses this to say which of the known states the registry is in.
PIN_HISTORY = {
    "ministral-3:3b-instruct-2512-q4_K_M": (
        ("f04aa1c738f64e13c625b82ae92504fc0260fa6723b509ed1ece0fa188179b1d",
         "registry bytes, read by ollama_model_metadata.py on 2026-12-07 (pinned in 16b39885)"),
        ("1814c22fd82af275b2aa88073a99ba71c9030a11b7449571d407a4594d68034e",
         "file Ollama v0.40.21 wrote after the pull, run 47940674655 on 2026-12-07 at 23:08Z; "
         "all four layers matched the earlier pin"),
    ),
    "gemma4:e2b-it-qat": (
        ("07ea59a474013479c8b6b802bef095c40e964a1d776ba02f264c0e30e1aede0c",
         "registry bytes, read by ollama_model_metadata.py on 2026-12-07 (pinned in 16b39885)"),
    ),
}


#: Two different facts, kept apart (docs/DECISIONS.md entry 43, amendment
#: 2026-12-11). The REGISTRY's manifest is the bytes registry.ollama.ai serves
#: for a tag: the read-only drift check compares against these. The ON-DISK
#: manifest is the file Ollama writes into its own store after a pull, which is
#: not always the same bytes (same layers and config, a differently written
#: file): the comparison run's gate compares against the workflow's MODELS pin.
#: Neither is a mistake. A tag with no on-disk entry has not been pulled and
#: observed yet; a first pull records it, and nothing here is invented.
REGISTRY_MANIFEST = {
    "ministral-3:3b-instruct-2512-q4_K_M": "f04aa1c738f64e13c625b82ae92504fc0260fa6723b509ed1ece0fa188179b1d",
    "gemma4:e2b-it-qat": "07ea59a474013479c8b6b802bef095c40e964a1d776ba02f264c0e30e1aede0c",
}
ON_DISK_MANIFEST = {
    "ministral-3:3b-instruct-2512-q4_K_M": "1814c22fd82af275b2aa88073a99ba71c9030a11b7449571d407a4594d68034e",
}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digests(manifest: dict) -> tuple[str, list[str]]:
    """The config digest and the layer digests (hex, no 'sha256:'), in file order."""
    def bare(d: str) -> str:
        return d.split(":", 1)[1] if ":" in d else d
    cfg = bare((manifest.get("config") or {}).get("digest", ""))
    return cfg, [bare(layer.get("digest", "")) for layer in manifest.get("layers") or []]


def check(manifest_bytes: bytes, manifest_pin: str, layer_pins: list[str],
          config_pin: str = "") -> tuple[str, str]:
    """Return (code, detail). Only code "OK" lets a run go on.

    Order matters: content first (what the model IS), then the manifest file.
      layer_set_changed          a pinned layer is missing or an unpinned one is present
      config_changed             the config blob is not the pinned one
      manifest_only              every layer and the config match, the manifest file differs
      unreadable_manifest        not JSON, or not a manifest
    """
    full = sha256_hex(manifest_bytes)
    try:
        manifest = json.loads(manifest_bytes)
        cfg, layers = digests(manifest)
    except (ValueError, AttributeError):
        return "unreadable_manifest", f"received manifest sha256 {full}"
    missing = sorted(set(layer_pins) - set(layers))
    extra = sorted(set(layers) - set(layer_pins))
    if missing or extra or len(layers) != len(set(layers)):
        return "layer_set_changed", (
            f"missing={[m[:12] for m in missing]} unpinned={[e[:12] for e in extra]} "
            f"received manifest sha256 {full}")
    if config_pin and not cfg.startswith(config_pin):
        return "config_changed", (
            f"config {cfg[:12]} is not the pinned {config_pin[:12]}; "
            f"received manifest sha256 {full}")
    if not full.startswith(manifest_pin):
        return "manifest_only", (
            f"every pinned layer is present, nothing else is listed and the config is "
            f"{cfg[:12]}; the manifest file itself is {full}, not {manifest_pin}")
    return "OK", f"manifest {full[:12]} config {cfg[:12]} layers {len(layers)}"


def _main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--manifest", required=True, type=Path, help="the manifest file to check")
    p.add_argument("--manifest-pin", required=True)
    p.add_argument("--layers", required=True, help="comma-separated full layer digests")
    p.add_argument("--config-pin", default="")
    a = p.parse_args(argv)
    code, detail = check(a.manifest.read_bytes(), a.manifest_pin,
                         [x for x in a.layers.split(",") if x], a.config_pin)
    print(f"{code}: {detail}")
    return 0 if code == "OK" else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
