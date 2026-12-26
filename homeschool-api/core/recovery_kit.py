"""The family's one Recovery Kit: 8 groups of 4 letters and numbers.

The server keeps only a one-way hash of it, for getting back in, and the public
half of the key pair it derives, for sealing backups. Neither opens a backup.
The derivation must match scripts/snapshot/bede_snapshot.py, which opens them
(tests/test_recovery_kit.py holds the two together).
"""
from __future__ import annotations

import base64
import hashlib
import secrets

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def new_kit() -> str:
    return _grouped(base64.b32encode(secrets.token_bytes(20)).decode())


def normalize(text: str) -> str | None:
    """The written form of what was typed, or None if it is not a Kit of this
    length. Forgives case, spacing and the characters people confuse."""
    cleaned = "".join(c for c in text.upper() if c.isalnum()).translate(str.maketrans("018", "OIB"))
    if len(cleaned) != 32 or set(cleaned) - set("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"):
        return None
    return _grouped(cleaned)


def public_hex(kit: str) -> str:
    raw = base64.b32decode(kit.replace("-", ""))
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"bede-snapshot", info=b"private-key").derive(raw)
    public = X25519PrivateKey.from_private_bytes(key).public_key()
    return public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def kit_id(public: str) -> str:
    """Not secret: printed on the card so it can be matched to a backup."""
    return hashlib.sha256(bytes.fromhex(public)).hexdigest()[:6].upper()


def _grouped(text: str) -> str:
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))
