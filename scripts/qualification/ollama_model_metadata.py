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
    ("ministral-3", "3b-instruct-2512-q4_K_M", "1814c22fd82af275b2aa88073a99ba71c9030a11b7449571d407a4594d68034e",
     ("910e4bf4e2338f181e99796d7452404e85c1b6bbbf8cd0bb094672cf9b6f2f22", "43070e2d4e532684de521b885f385d0841030efa2b1a20bafb76133a5e1379c1", "e0daf17ff83eace4813f9e8554b262f6cc33ad880ff8df41a156ff9ef5522ddb", "24c6226aca35b16350187fb9125e7cb4e746795c78edd3cb1de45654c7e77181")),
    ("gemma4", "e2b-it-qat", "07ea59a474013479c8b6b802bef095c40e964a1d776ba02f264c0e30e1aede0c",
     ("3646b4c147cd235a44d91df1546d3b7d8e29b547dbe4e1f80856419aa455e6fd", "0d542e0c8804e39aa7f37eb00da5a762149dc682d7829451287e11b938e94594", "56380ca2ab89f1f68c283f4d50863c0bcab52ae3f1b9a88e4ab5617b176f71a3", "58c187648007cab392bd5678b87e862c3e8794017deb945feea2cf256195e96a")),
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
#: The whole budget: two manifests and at most six small files, refused
#: before the request is made, never after.
MAX_MANIFEST_REQUESTS = 2
MAX_SMALL_FILE_REQUESTS = 6
MAX_REDIRECTS = 2
#: Where a registry request may be redirected: HTTPS only, the registry
#: itself or Cloudflare R2 (where registry.ollama.ai keeps blobs). Anything
#: else stops the run.
REDIRECT_HOST_SUFFIXES = (".r2.cloudflarestorage.com",)


class Stop(Exception):
    """An unexpected destination, size or request count: the run stops here."""


class _Budget:
    def __init__(self, base: str, allow_loopback: bool):
        self.base_host = urllib.parse.urlparse(base).hostname or ""
        self.allow_loopback = allow_loopback
        self.counts = {"manifest": 0, "small_file": 0}
        self.log: list[dict] = []          # hosts and paths only; never a query string

    def allowed(self, url: str) -> bool:
        u = urllib.parse.urlparse(url)
        host = (u.hostname or "").lower()
        if self.allow_loopback and host == self.base_host and u.scheme in ("http", "https"):
            return True
        return u.scheme == "https" and (host == "registry.ollama.ai"
                                        or any(host.endswith(sfx) for sfx in REDIRECT_HOST_SUFFIXES))

    def take(self, kind: str) -> None:
        limit = MAX_MANIFEST_REQUESTS if kind == "manifest" else MAX_SMALL_FILE_REQUESTS
        if self.counts[kind] >= limit:
            raise Stop(f"request budget reached: {limit} {kind} requests")
        self.counts[kind] += 1


def _where(url: str) -> dict:
    u = urllib.parse.urlparse(url)
    return {"host": u.hostname, "path": u.path}


def _opener(budget: _Budget, hops: list):
    class Redirects(urllib.request.HTTPRedirectHandler):
        max_redirections = MAX_REDIRECTS

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            target = urllib.parse.urljoin(req.full_url, newurl)
            hops.append({"status": code, "from": _where(req.full_url), "to": _where(target)})
            if not budget.allowed(target):
                raise Stop(f"redirect to an unexpected destination: {urllib.parse.urlparse(target).hostname}")
            if len(hops) > MAX_REDIRECTS:
                raise Stop("too many redirects")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return urllib.request.build_opener(Redirects)


_BUDGET: _Budget | None = None


def _get(url: str, accept: str, limit: int, kind: str = "manifest") -> tuple[bytes, dict]:
    budget = _BUDGET
    if budget is None:
        raise Stop("no request budget set")
    if not budget.allowed(url):
        raise Stop(f"unexpected destination: {urllib.parse.urlparse(url).hostname}")
    budget.take(kind)
    hops: list = []
    entry = {"kind": kind, "request": _where(url), "redirects": hops}
    budget.log.append(entry)
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "bede-model-metadata/1"})
    with _opener(budget, hops).open(req, timeout=60) as resp:
        final = resp.geturl()
        entry["final"] = _where(final)
        entry["status"] = resp.status
        if not budget.allowed(final):
            raise Stop(f"answered from an unexpected destination: {urllib.parse.urlparse(final).hostname}")
        declared = resp.headers.get("Content-Length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise Stop(f"declared size {declared} is over the {limit}-byte limit")
        data = resp.read(limit + 1)
        headers = {k.lower(): v for k, v in resp.headers.items()}
    entry["bytes"] = len(data)
    if len(data) > limit:
        raise Stop(f"response larger than {limit} bytes")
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


def fetch(base: str, out: Path, allow_loopback: bool = False) -> dict:
    global _BUDGET
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"Refusing to write into {out}: it already holds files. Use a new folder.")
    out.mkdir(parents=True, exist_ok=True)
    _BUDGET = _Budget(base, allow_loopback)
    report: dict = {"registry": base, "models": [], "problems": [], "requests": _BUDGET.log}
    try:
        _fetch_models(base, out, report)
    except (Stop, OSError, ValueError) as exc:
        report["problems"].append(f"stopped: {exc}")
    report["request_counts"] = dict(_BUDGET.counts)
    (out / "metadata.json").write_text(json.dumps(report, indent=2))
    return report


def _fetch_models(base: str, out: Path, report: dict) -> None:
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
                blob, _ = _get(f"{base}/v2/library/{name}/blobs/{ldigest}", "*/*", MAX_TEXT_LAYER_BYTES,
                               kind="small_file")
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--registry", default=REGISTRY, help=argparse.SUPPRESS)  # tests only
    ap.add_argument("--allow-loopback-registry", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _registry_ok(args.registry, args.allow_loopback_registry)
    report = fetch(args.registry, Path(args.out), args.allow_loopback_registry)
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
