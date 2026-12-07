#!/usr/bin/env python3
"""Fetch the two comparison models' registry metadata. No model weights.

    python3 -I scripts/qualification/ollama_model_metadata.py --out ./model-metadata

Run it once, from any computer that can reach registry.ollama.ai (the
environment Bede is built in cannot). It needs only Python 3.9 or later and
writes into --out, nothing else. It makes these requests and no others:

  1. GET the manifest of each model in MODELS below from
     https://registry.ollama.ai/v2/library/<name>/manifests/<tag>.
     The manifest is a small JSON file listing every layer by full SHA-256.
  2. GET only the small text layers named in a manifest (licence, parameters,
     chat template, system prompt), each refused if it is not one of those
     kinds or is larger than MAX_TEXT_LAYER_BYTES. Model weights and the
     vision projector are never requested.

It checks each manifest's own SHA-256 against the 12-character id the
comparison workflow pins, that every pinned layer prefix is present, and each
downloaded text layer against its full digest. It writes metadata.json (full
digests, media types, sizes, what matched) and each text layer as a file, and
exits non-zero on any mismatch. Nothing is uploaded or sent anywhere.

What to do with the output: send metadata.json and the licence files back.
The full digests replace the 12-character pins in
.github/workflows/local-model-compare.yml (a new commit, so a new approval),
and the licence files are what gets read for the licence review.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

REGISTRY = "https://registry.ollama.ai"

#: name, tag, pinned manifest id, pinned layer id prefixes. These are the same
#: values as the MODELS block of .github/workflows/local-model-compare.yml;
#: tests/test_local_model_comparison.py keeps the two in step.
MODELS = (
    ("ministral-3", "3b-instruct-2512-q4_K_M", "f04aa1c738f6",
     ("910e4bf4e233", "43070e2d4e53", "e0daf17ff83e", "24c6226aca35")),
    ("gemma4", "e2b-it-qat", "07ea59a47401",
     ("3646b4c147cd", "0d542e0c8804", "56380ca2ab89", "58c187648007")),
)

MANIFEST_ACCEPT = ("application/vnd.docker.distribution.manifest.v2+json, "
                   "application/vnd.oci.image.manifest.v1+json")

#: The only layer kinds fetched. Weights (image.model) and the vision
#: projector (image.projector) are never in this set.
TEXT_LAYERS = {
    "application/vnd.ollama.image.license": "license",
    "application/vnd.ollama.image.params": "params",
    "application/vnd.ollama.image.template": "template",
    "application/vnd.ollama.image.system": "system",
}
MAX_TEXT_LAYER_BYTES = 1_048_576
MAX_MANIFEST_BYTES = 65_536


def _get(url: str, accept: str, limit: int) -> tuple[bytes, dict]:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "bede-model-metadata/1"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read(limit + 1)
        headers = {k.lower(): v for k, v in resp.headers.items()}
    if len(data) > limit:
        raise ValueError(f"response larger than {limit} bytes")
    return data, headers


def _registry_ok(base: str, allow_loopback: bool) -> None:
    parsed = urllib.parse.urlparse(base)
    if base == REGISTRY:
        return
    host = parsed.hostname or ""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not (allow_loopback and loopback):
        raise SystemExit(f"Refusing registry {base!r}: only {REGISTRY} (or a loopback test server).")


def fetch(base: str, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"registry": base, "models": [], "problems": []}
    for name, tag, pinned_manifest, pinned_layers in MODELS:
        entry: dict = {"model": f"{name}:{tag}", "pinned_manifest_id": pinned_manifest}
        url = f"{base}/v2/library/{name}/manifests/{tag}"
        raw, headers = _get(url, MANIFEST_ACCEPT, MAX_MANIFEST_BYTES)
        digest = hashlib.sha256(raw).hexdigest()
        entry["manifest_sha256"] = digest
        entry["docker_content_digest"] = headers.get("docker-content-digest")
        entry["manifest_matches_pin"] = digest.startswith(pinned_manifest)
        slug = f"{name}_{tag}".replace(":", "_").replace("/", "_")
        (out / f"manifest-{slug}.json").write_bytes(raw)
        manifest = json.loads(raw)
        layers = []
        for layer in manifest.get("layers", []) + ([manifest["config"]] if manifest.get("config") else []):
            media, ldigest, size = layer.get("mediaType", ""), layer.get("digest", ""), layer.get("size")
            row = {"media_type": media, "digest": ldigest, "size": size}
            kind = TEXT_LAYERS.get(media)
            if kind and isinstance(size, int) and size <= MAX_TEXT_LAYER_BYTES and ldigest.startswith("sha256:"):
                blob, _ = _get(f"{base}/v2/library/{name}/blobs/{ldigest}", "*/*", MAX_TEXT_LAYER_BYTES)
                got = "sha256:" + hashlib.sha256(blob).hexdigest()
                row["fetched"] = True
                row["verified"] = got == ldigest
                if row["verified"]:
                    (out / f"{kind}-{slug}.txt").write_bytes(blob)
                else:
                    report["problems"].append(f"{name}:{tag} {kind} layer does not match its digest")
            else:
                row["fetched"] = False  # weights, projector, or anything unexpected: never requested
            layers.append(row)
        entry["layers"] = layers
        hexes = [r["digest"].removeprefix("sha256:") for r in layers]
        entry["pinned_layers_present"] = {p: any(h.startswith(p) for h in hexes) for p in pinned_layers}
        if not entry["manifest_matches_pin"]:
            report["problems"].append(f"{name}:{tag} manifest sha256 does not start with {pinned_manifest}")
        for p, ok in entry["pinned_layers_present"].items():
            if not ok:
                report["problems"].append(f"{name}:{tag} has no layer starting {p}")
        report["models"].append(entry)
    (out / "metadata.json").write_text(json.dumps(report, indent=2))
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--registry", default=REGISTRY, help=argparse.SUPPRESS)  # tests only
    ap.add_argument("--allow-loopback-registry", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _registry_ok(args.registry, args.allow_loopback_registry)
    report = fetch(args.registry, Path(args.out))
    for m in report["models"]:
        print(f"{m['model']}: manifest sha256 {m['manifest_sha256']}")
        for layer in m["layers"]:
            mark = "fetched, verified" if layer.get("verified") else ("fetched, MISMATCH" if layer["fetched"] else "not fetched")
            print(f"  {layer['media_type']}  {layer['digest']}  {layer['size']}  ({mark})")
    for p in report["problems"]:
        print("PROBLEM:", p)
    print("Wrote", Path(args.out) / "metadata.json")
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
