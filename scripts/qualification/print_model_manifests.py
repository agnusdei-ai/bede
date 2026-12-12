#!/usr/bin/env python3
"""Print the registry manifest facts for a list of Ollama tags. Manifest only.

    python3 -I scripts/qualification/print_model_manifests.py gpt-oss:20b gemma4:26b-a4b-it-qat

One small GET per tag for its manifest (a few kilobytes of JSON) from
registry.ollama.ai, and optionally one GET per model name for its list of tags.
It never requests a model file, licence, template or any other layer, sends no
credential and no learner data, and runs no model. Each tag prints, to the log:

    TAG <tag> manifest_sha256=<64 hex> bytes=<n> content_type=<registry header>
    CONFIG <tag> digest=sha256:<64 hex> size=<n> mediaType=<...>
    LAYER <tag> <n> mediaType=<...> digest=sha256:<64 hex> size=<n>

so the reviewed pins in homeschool-api/data/approved_local_models.json are
copied from what the registry said, never typed from memory. Exit 2 when the
registry could not be asked.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.request

REGISTRY = "https://registry.ollama.ai"
ACCEPT = "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json"
MAX_BYTES = 65_536
TIMEOUT_S = 30


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.URLError(f"unexpected redirect to {newurl.split('?')[0]}")


def _get(path: str, accept: str) -> tuple[bytes, str]:
    req = urllib.request.Request(f"{REGISTRY}{path}", headers={"Accept": accept})
    with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT_S) as resp:
        data = resp.read(MAX_BYTES + 1)
        ctype = resp.headers.get("Content-Type", "")
    if len(data) > MAX_BYTES:
        raise urllib.error.URLError("response larger than the limit")
    return data, ctype


def describe(tag: str, data: bytes, ctype: str) -> list[str]:
    lines = [f"TAG {tag} manifest_sha256={hashlib.sha256(data).hexdigest()} bytes={len(data)} content_type={ctype}"]
    m = json.loads(data)
    c = m.get("config") or {}
    lines.append(f"CONFIG {tag} digest={c.get('digest')} size={c.get('size')} mediaType={c.get('mediaType')}")
    for i, layer in enumerate(m.get("layers") or [], 1):
        lines.append(f"LAYER {tag} {i} mediaType={layer.get('mediaType')} digest={layer.get('digest')} size={layer.get('size')}")
    return lines


def main(argv: list[str]) -> int:
    tags = [a for a in argv if not a.startswith("--")]
    names = sorted({t.partition(":")[0] for t in tags})
    for name in names:
        try:
            data, _ = _get(f"/v2/library/{name}/tags/list", "application/json")
            print(f"TAGLIST {name} {json.dumps(json.loads(data).get('tags'))}")
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as err:
            print(f"TAGLIST {name} unavailable ({type(err).__name__})")
    status = 0
    for tag in tags:
        name, _, ref = tag.partition(":")
        try:
            data, ctype = _get(f"/v2/library/{name}/manifests/{ref}", ACCEPT)
            for ln in describe(tag, data, ctype):
                print(ln)
        except urllib.error.HTTPError as err:
            print(f"{tag} NOT_FOUND_OR_REFUSED http={err.code}")
            status = max(status, 1)
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as err:
            print(f"{tag} NOT_CHECKED the registry could not be asked ({type(err).__name__})")
            return 2
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
