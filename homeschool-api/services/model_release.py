"""Checking a local-model release before it reaches a family's Ollama.

Bede's local model is updated the way a Red Hat Satellite server updates
machines on a private network: one server the owner runs holds the
releases, every release is signed with a key that never leaves the owner's
own computer, and a family computer accepts nothing that is not signed with
it. Unlike Satellite, a family computer never registers, holds no account,
certificate or licence key, and reports nothing back: it either reads a
release from a folder (a USB stick, the most private path, with no network
at all) or downloads it anonymously from that one server. See
docs/LOCAL_MODEL_UPDATES.md.

A release is a folder:

    manifest.json   what the release is (below)
    manifest.sig    base64 of two signatures, Ed25519 then ML-DSA-65, each over
                    SIGNED_PREFIX + the exact bytes of manifest.json
    <files>         the model files the manifest names, each pinned by SHA-256

Both signatures must verify. Ed25519 is the long-proven one; ML-DSA-65
(FIPS 204) is the one meant to survive a quantum computer. Forging a release
takes breaking both, and there is no setting that accepts only one.

This module only reads and checks; scripts/model_update.py does the
fetching and hands the checked files to Ollama. Nothing here touches the
network, so every rule can be tested on its own.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath
from typing import Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

# Public halves of the owner's model-release signing key: two PEM blocks,
# Ed25519 then ML-DSA-65. Empty until the owner makes the key on their own
# computer (scripts/model_release/sign_release.py --new-key) and pastes both
# blocks here. While it is empty every release
# is refused: an updater that accepts unsigned models is worse than none.
RELEASE_PUBLIC_KEY_PEM = ""

FORMAT = 1
MANIFEST = "manifest.json"
SIGNATURE = "manifest.sig"
# Signed ahead of the manifest, so a signature made for anything else can
# never pass as one for a model release.
SIGNED_PREFIX = b"bede-model-release-v1\0"
ED25519_SIG_BYTES = 64
MLDSA65_SIG_BYTES = 3309
MAX_SIGNATURE_FILE_BYTES = 8192  # the pair is about 4,500 characters in base64
# Bede's first turn needs about 19K tokens (services/adapters/ollama_context.py);
# a release that would run with less is refused rather than installed broken.
MIN_CONTEXT = 32768
MAX_FILE_BYTES = 64 * 1024 ** 3

_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_OLLAMA_MODEL = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,95}:[A-Za-z0-9._-]{1,63}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
# Ollama parameters a release may set. Anything else is refused, so a
# release cannot quietly change what the model is allowed to do.
_PARAMETERS = {"num_ctx", "temperature", "top_p", "top_k", "min_p", "repeat_penalty", "stop", "num_predict"}


class ReleaseRefused(Exception):
    """A release that must not be installed; the message says why in plain words."""


@dataclass(frozen=True)
class ReleaseFile:
    path: str
    sha256: str
    size: int


@dataclass(frozen=True)
class Release:
    name: str
    version: int
    issued: date
    expires: date
    ollama_model: str
    files: List[ReleaseFile]
    template: str
    parameters: Dict[str, object]
    raw: bytes

    @property
    def model_files(self) -> List[ReleaseFile]:
        """Files Ollama loads (licence and notice files travel alongside)."""
        return [f for f in self.files if f.path.endswith(".gguf")]


def split_pem(pem: str) -> List[bytes]:
    """The PEM blocks in a key file, in order."""
    return [m.group(0).encode() for m in re.finditer(r"-----BEGIN ([A-Z ]+)-----.*?-----END \1-----", pem, re.S)]


def _public_keys(pem: str) -> Tuple[Ed25519PublicKey, MLDSA65PublicKey]:
    """Exactly one Ed25519 key then one ML-DSA-65 key; anything else is an
    error, so a half-pasted key can never mean a half-checked release."""
    classical, post_quantum = (load_pem_public_key(block) for block in split_pem(pem))
    if not isinstance(classical, Ed25519PublicKey) or not isinstance(post_quantum, MLDSA65PublicKey):
        raise ValueError("expected an Ed25519 key followed by an ML-DSA-65 key")
    return classical, post_quantum


def verify_signature(manifest: bytes, signature_b64: bytes, public_key_pem: Optional[str] = None) -> None:
    pem = RELEASE_PUBLIC_KEY_PEM if public_key_pem is None else public_key_pem
    if not pem.strip():
        raise ReleaseRefused("No release key is set up in this copy of Bede, so no model update can be trusted.")
    try:
        classical, post_quantum = _public_keys(pem)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise ReleaseRefused("The release key in this copy of Bede is incomplete or unusable.") from exc
    signed = SIGNED_PREFIX + manifest
    try:
        sig = base64.b64decode(signature_b64.strip(), validate=True)
        if len(sig) != ED25519_SIG_BYTES + MLDSA65_SIG_BYTES:
            raise ValueError("wrong signature length")
        classical.verify(sig[:ED25519_SIG_BYTES], signed)
        post_quantum.verify(sig[ED25519_SIG_BYTES:], signed)
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError) as exc:
        raise ReleaseRefused("The release is not signed with Bede's release key.") from exc


def parse(manifest: bytes) -> Release:
    """Read a manifest whose signature has already been checked."""
    try:
        d = json.loads(manifest.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseRefused("The release description could not be read.") from exc
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise ReleaseRefused("This release was made for a different version of the updater.")
    try:
        name, version = d["name"], d["version"]
        issued, expires = date.fromisoformat(d["issued"]), date.fromisoformat(d["expires"])
        model, template, params, files = d["ollama_model"], d["template"], d["parameters"], d["files"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ReleaseRefused("The release description is missing something it needs.") from exc
    if not (isinstance(name, str) and _NAME.match(name)):
        raise ReleaseRefused("The release has an unusable name.")
    if not (isinstance(version, int) and not isinstance(version, bool) and version > 0):
        raise ReleaseRefused("The release has an unusable version number.")
    if not (isinstance(model, str) and _OLLAMA_MODEL.match(model)):
        raise ReleaseRefused("The release names an unusable model.")
    if not isinstance(template, str) or not template.strip():
        raise ReleaseRefused("The release has no chat template, which tool calls need.")
    if not isinstance(params, dict) or set(params) - _PARAMETERS:
        raise ReleaseRefused("The release sets a model setting the updater does not allow.")
    ctx = params.get("num_ctx")
    if not (isinstance(ctx, int) and ctx >= MIN_CONTEXT):
        raise ReleaseRefused(f"The release would run with less than {MIN_CONTEXT} tokens of context.")
    out: List[ReleaseFile] = []
    for f in files if isinstance(files, list) else []:
        try:
            p, sha, size = f["path"], f["sha256"], f["size"]
        except (KeyError, TypeError) as exc:
            raise ReleaseRefused("A file in the release is described incompletely.") from exc
        # Only plain file names: a path like ../../.ssh/x must never be written.
        if not (isinstance(p, str) and _FILE.match(p) and PurePosixPath(p).name == p):
            raise ReleaseRefused("A file in the release has an unsafe name.")
        if not (isinstance(sha, str) and _SHA.match(sha)):
            raise ReleaseRefused("A file in the release has no usable SHA-256.")
        if not (isinstance(size, int) and 0 < size <= MAX_FILE_BYTES):
            raise ReleaseRefused("A file in the release has an unusable size.")
        out.append(ReleaseFile(p, sha, size))
    if len({f.path for f in out}) != len(out):
        raise ReleaseRefused("A file is listed twice in the release.")
    rel = Release(name, version, issued, expires, model, out, template, dict(params), manifest)
    if not rel.model_files:
        raise ReleaseRefused("The release contains no model file.")
    return rel


def check_fresh(rel: Release, today: date) -> None:
    """A downloaded release must be current: an expired one could be an old
    release replayed by someone between this computer and the server."""
    if rel.expires < today:
        raise ReleaseRefused(f"This release expired on {rel.expires.isoformat()}; ask for a current one.")


def check_newer(rel: Release, installed: Optional[Dict[str, object]], allow_same: bool = False) -> None:
    """Never go back to an older release unless the family chooses to on this
    computer (scripts/model_update.py --rollback), so a replayed old release
    cannot undo a fix."""
    if not installed or installed.get("name") != rel.name:
        return
    have = installed.get("version")
    if isinstance(have, int) and (rel.version < have or (rel.version == have and not allow_same)):
        raise ReleaseRefused(f"Version {rel.version} is not newer than the installed version {have}.")


def sha256_of(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_file(path, expected: ReleaseFile) -> None:
    import os

    if os.path.getsize(path) != expected.size or sha256_of(path) != expected.sha256:
        raise ReleaseRefused(f"{expected.path} does not match the release; it may be damaged or changed.")


def create_request(rel: Release) -> Dict[str, object]:
    """The body for Ollama's POST /api/create: the checked files by digest,
    the release's own template and settings. Nothing is fetched by Ollama."""
    return {
        "model": rel.ollama_model,
        "files": {f.path: f"sha256:{f.sha256}" for f in rel.model_files},
        "template": rel.template,
        "parameters": rel.parameters,
        "stream": False,
    }
