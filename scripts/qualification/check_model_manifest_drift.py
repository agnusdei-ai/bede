#!/usr/bin/env python3
"""Has the registry changed a pinned model since it was pinned? Manifest only.

    python3 -I scripts/qualification/check_model_manifest_drift.py

Reads the pins from the MODELS block of .github/workflows/local-model-compare.yml
(the one place they live), makes ONE small GET per model for its manifest from
registry.ollama.ai (a few kilobytes of JSON), and compares it with the pin by
model_pin.check. It never requests a model file, a licence, a template or any
other layer, downloads nothing else, sends no credential and no learner data,
and calls no paid service.

Why it exists: the comparison run used to be the first thing to notice that the
registry had republished a manifest, and it noticed only after the runner was
up and the pull had finished. This asks the same question for the price of two
small requests, so a drift is seen on its own and a re-pin is a planned,
reviewed commit rather than a stopped run.

Exit 0: every manifest is the pinned one. Exit 1: something differs, and each
line says what (a layer, the config, or only the manifest file). Exit 2: the
registry could not be asked (it never reports "no drift" because it could not
look).

The registry's bytes are not always the bytes a pulled model's file holds
(Ollama writes its own manifest file after a pull), so a registry manifest that
equals an earlier recorded state is named, never silently accepted: the line
tells you which recorded state it is.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_pin  # noqa: E402

LINEUP = Path(__file__).resolve().parents[2] / "homeschool-api" / "data" / "approved_local_models.json"
WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "local-model-compare.yml"
REGISTRY = "https://registry.ollama.ai"
ACCEPT = "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json"
MAX_MANIFEST_BYTES = 65_536
TIMEOUT_S = 30


def read_block(text: str, key: str) -> list[str]:
    """The lines of a `KEY: |` block scalar in the workflow's env section."""
    m = re.search(rf"^(\s+){re.escape(key)}: \|\n((?:\1[ ]+.*\n?)+)", text, re.M)
    if not m:
        raise SystemExit(f"{key} block not found in {WORKFLOW}")
    return [ln.strip() for ln in m.group(2).splitlines() if ln.strip() and not ln.strip().startswith("#")]


def pins(text: str) -> list[dict]:
    configs = dict(ln.split("|", 1) for ln in read_block(text, "MODEL_CONFIG_PINS"))
    out = []
    for ln in read_block(text, "MODELS"):
        tag, _switch, manifest, layers, *_ = ln.split("|")
        # The registry request is judged against the registry's own bytes, not
        # the on-disk file the run's gate pins (model_pin.REGISTRY_MANIFEST).
        out.append({"tag": tag, "manifest": model_pin.REGISTRY_MANIFEST.get(tag, manifest),
                    "on_disk_manifest": manifest, "layers": layers.split(","),
                    "config": configs.get(tag, "")})
    return out


class _SameHostOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.URLError(f"unexpected redirect to {newurl.split('?')[0]}")


def fetch_manifest(tag: str) -> bytes:
    name, _, ref = tag.partition(":")
    req = urllib.request.Request(f"{REGISTRY}/v2/library/{name}/manifests/{ref}", headers={"Accept": ACCEPT})
    with urllib.request.build_opener(_SameHostOnly).open(req, timeout=TIMEOUT_S) as resp:
        data = resp.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise urllib.error.URLError("manifest larger than the limit")
    return data


def judge(pin: dict, data: bytes) -> tuple[bool, str]:
    code, detail = model_pin.check(data, pin["manifest"], pin["layers"], pin["config"])
    if code == "OK":
        return True, f"{pin['tag']} DRIFT_NONE {detail}"
    full = model_pin.sha256_hex(data)
    known = dict(model_pin.PIN_HISTORY.get(pin["tag"], ()))
    seen = f" This is a recorded state: {known[full]}." if full in known else " Not a recorded state."
    return False, f"{pin['tag']} DRIFT {code}: {detail}.{seen}"


def lineup_pins(path: Path = LINEUP) -> list[dict]:
    """The reviewed local model lineup (docs/DECISIONS.md entry 59), in failover
    order, as the same pin dicts the comparison pins produce. Every layer, the
    config and the manifest are pinned whole (64 hex characters)."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    return [{"tag": m["ollama_tag"], "manifest": m["manifest_sha256"],
             "layers": [layer["digest"] for layer in m["layers"]],
             "config": m["config"]["digest"]} for m in doc["models"]]


def testing_pins(path: Path = LINEUP) -> list[dict]:
    """Models pinned for testing only (``pinned_for_testing``): measured, never
    in the failover lineup and never approved for an install. Same pin dicts."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    return [{"tag": m["ollama_tag"], "manifest": m["manifest_sha256"],
             "layers": [layer["digest"] for layer in m["layers"]],
             "config": m["config"]["digest"]} for m in doc.get("pinned_for_testing", [])]


def main(argv: list[str] = ()) -> int:
    argv = list(argv)
    if argv and argv[0] == "--testing":
        chosen = testing_pins()
        if argv[1:] != [p["tag"] for p in chosen]:
            print(f"TESTING_MISMATCH the workflow lists {argv[1:]} but approved_local_models.json lists "
                  f"{[p['tag'] for p in chosen]}")
            return 1
        return run(chosen)
    if argv and argv[0] == "--lineup":
        # The workflow names the tags it checks; they must be exactly the ones
        # in the data file, in order, so the two lists cannot drift apart.
        chosen = lineup_pins()
        if argv[1:] != [p["tag"] for p in chosen]:
            print(f"LINEUP_MISMATCH the workflow lists {argv[1:]} but approved_local_models.json lists "
                  f"{[p['tag'] for p in chosen]}")
            return 1
        return run(chosen)
    return run(pins(WORKFLOW.read_text()))


def run(to_check: list[dict]) -> int:
    ok = True
    for pin in to_check:
        try:
            data = fetch_manifest(pin["tag"])
        except (urllib.error.URLError, OSError, TimeoutError) as err:
            print(f"{pin['tag']} NOT_CHECKED the registry could not be asked ({type(err).__name__})")
            return 2
        good, line = judge(pin, data)
        print(line)
        ok = ok and good
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
