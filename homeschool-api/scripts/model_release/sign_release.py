#!/usr/bin/env python3
"""Sign a local-model release. Run this on the owner's own computer or
private release server, never on a family's computer and never in CI.

    # once: make the signing key (keep the .pem offline and backed up)
    python sign_release.py --new-key ~/bede-release-key.pem
    # prints the public key to paste into services/model_release.py

    # each release: a folder holding the model files (and their licence)
    python sign_release.py --key ~/bede-release-key.pem --folder ./release-3 \\
        --name bede-tutor-small --version 3 --ollama-model bede/tutor-small:3 \\
        --template ./template.txt --days 90

It writes manifest.json (every file pinned by SHA-256) and manifest.sig.
Only release a folder that passed the capability check
(scripts/local_model_check) on the same files. See
docs/LOCAL_MODEL_UPDATES.md.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from services import model_release as mr  # noqa: E402


def build_manifest(folder: Path, name: str, version: int, ollama_model: str, template: str,
                   parameters: dict, issued: date, days: int) -> bytes:
    files = [
        {"path": p.name, "sha256": mr.sha256_of(p), "size": p.stat().st_size}
        for p in sorted(folder.iterdir())
        if p.is_file() and p.name not in (mr.MANIFEST, mr.SIGNATURE)
    ]
    manifest = {
        "format": mr.FORMAT, "name": name, "version": version,
        "issued": issued.isoformat(), "expires": (issued + timedelta(days=days)).isoformat(),
        "ollama_model": ollama_model, "template": template,
        "parameters": parameters, "files": files,
    }
    raw = json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n"
    mr.parse(raw)  # refuse to sign anything the updater would refuse to install
    return raw


def sign(raw: bytes, key: ECC.EccKey) -> bytes:
    return base64.b64encode(eddsa.new(key, "rfc8032").sign(raw)) + b"\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--new-key", type=Path)
    ap.add_argument("--key", type=Path)
    ap.add_argument("--folder", type=Path)
    ap.add_argument("--name")
    ap.add_argument("--version", type=int)
    ap.add_argument("--ollama-model")
    ap.add_argument("--template", type=Path)
    ap.add_argument("--parameters", default=json.dumps({"num_ctx": mr.MIN_CONTEXT, "temperature": 0.15}))
    ap.add_argument("--days", type=int, default=90)
    a = ap.parse_args(argv)
    if a.new_key:
        if a.new_key.exists():
            ap.error(f"{a.new_key} already exists; not overwriting a signing key")
        key = ECC.generate(curve="ed25519")
        a.new_key.write_text(key.export_key(format="PEM"))
        a.new_key.chmod(0o600)
        print(key.public_key().export_key(format="PEM"))
        return 0
    if not all([a.key, a.folder, a.name, a.version, a.ollama_model, a.template]):
        ap.error("--key, --folder, --name, --version, --ollama-model and --template are needed to sign")
    raw = build_manifest(a.folder, a.name, a.version, a.ollama_model, a.template.read_text(),
                         json.loads(a.parameters), date.today(), a.days)
    key = ECC.import_key(a.key.read_text())
    (a.folder / mr.MANIFEST).write_bytes(raw)
    (a.folder / mr.SIGNATURE).write_bytes(sign(raw, key))
    print(f"Signed {a.name} version {a.version}: {len(json.loads(raw)['files'])} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
