"""Bede's backup recovery key: made once, shown to the adult, never stored.

A recovery key is 25 random symbols from Crockford's base32 alphabet (125
bits), written as five groups of five after a fixed prefix:

    BEDE-7K2QM-9XW4D-R8HTN-3CJVA-PE6YB

The written form is exactly the passphrase `scripts/campus_backup.py` reads
(BEDE_BACKUP_PASSPHRASE), so a backup made by the backup setup wizard opens
through that existing recovery path with no conversion. It has nothing to do
with any login password: changing a parent's password cannot affect it.

Nothing here writes a key anywhere. `verifier()` produces a salted scrypt
digest the wizard keeps so that, after an interruption, it can tell whether a
key the adult types is the one they confirmed; a 125-bit random key cannot be
recovered from it.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets

PREFIX = "BEDE"
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford: no I, L, O, U
GROUPS = 5
GROUP_SIZE = 5
_SCRYPT = dict(n=2**15, r=8, p=1, dklen=32, maxmem=128 * 1024 * 1024)

# Letters people confuse when copying by hand, read the way Crockford's
# alphabet defines them.
_CONFUSED = str.maketrans({"I": "1", "L": "1", "O": "0"})
_SHAPE = re.compile(rf"^{PREFIX}([{ALPHABET}]{{{GROUPS * GROUP_SIZE}}})$")


def generate() -> str:
    body = "".join(secrets.choice(ALPHABET) for _ in range(GROUPS * GROUP_SIZE))
    return format_key(body)


def format_key(body: str) -> str:
    parts = [body[i:i + GROUP_SIZE] for i in range(0, len(body), GROUP_SIZE)]
    return "-".join([PREFIX, *parts])


def groups(key: str) -> list[str]:
    """The five groups of a canonical key, without the prefix."""
    return key.split("-")[1:]


def normalize(text: str) -> str | None:
    """The canonical key for what someone typed or pasted, or None.

    Spaces, dashes and letter case are ignored, and the letters people confuse
    with digits are read as Crockford reads them, so a key copied by hand still
    matches. Anything that is not a whole key returns None rather than a guess.
    """
    squashed = re.sub(r"[\s\-_.]", "", (text or "").upper()).translate(_CONFUSED)
    # A key typed without its prefix is accepted too.
    if not squashed.startswith(PREFIX):
        squashed = PREFIX + squashed
    match = _SHAPE.match(squashed)
    return format_key(match.group(1)) if match else None


def normalize_group(text: str) -> str:
    return re.sub(r"[\s\-_.]", "", (text or "").upper()).translate(_CONFUSED)


def pick_check_positions(rng: secrets.SystemRandom | None = None) -> list[int]:
    """Two different groups (1-based) the adult is asked to type back."""
    rng = rng or secrets.SystemRandom()
    return sorted(rng.sample(range(1, GROUPS + 1), 2))


def verifier(key: str, salt: bytes | None = None) -> dict:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(key.encode(), salt=salt, **_SCRYPT)
    return {"salt": salt.hex(), "scrypt": digest.hex()}


def matches(key: str, stored: dict) -> bool:
    try:
        salt = bytes.fromhex(stored["salt"])
        expected = bytes.fromhex(stored["scrypt"])
    except (KeyError, ValueError, TypeError):
        return False
    digest = hashlib.scrypt(key.encode(), salt=salt, **_SCRYPT)
    return hmac.compare_digest(digest, expected)
