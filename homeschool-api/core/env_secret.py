"""
Sign-in secrets kept in `.env` as one-way hashes.

PARENT_PASSWORD, CHILD_PIN and SANDBOX_PIN may hold `pbkdf2:<iterations>:<salt>:<hash>`
instead of the value itself, so reading the file does not reveal what to type.
Colons, not `$`, because Docker Compose would interpolate a `$`. A plain value
still works, for an install made before this existed; convert it with

    python3 homeschool-api/core/env_secret.py .env

Standard library only: setup and the setup wizard run this without the API's
dependencies. A short PIN can still be guessed offline by someone holding the
file, which is why the disk it sits on should be encrypted.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sys

_PREFIX = "pbkdf2:"
_ITERATIONS = 200_000
KEYS = ("PARENT_PASSWORD", "CHILD_PIN", "SANDBOX_PIN")


def is_hashed(value: str) -> bool:
    return value.startswith(_PREFIX)


def hash_env_secret(value: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", value.encode("utf-8"), salt, _ITERATIONS)
    return f"{_PREFIX}{_ITERATIONS}:{salt.hex()}:{digest.hex()}"


def matches_env_secret(submitted: str, configured: str) -> bool:
    """False for an unset secret: nothing, not even nothing, matches it."""
    if not configured or not submitted:
        return False
    if not is_hashed(configured):
        return hmac.compare_digest(submitted.encode("utf-8"), configured.encode("utf-8"))
    try:
        _, iterations, salt, digest = configured.split(":")
        candidate = hashlib.pbkdf2_hmac(
            "sha256", submitted.encode("utf-8"), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(candidate, bytes.fromhex(digest))
    except (ValueError, OverflowError):
        return False


def _acceptable(key: str, value: str) -> bool:
    """A weak or published value stays plain, so the API's own start-up check
    still sees it and refuses it."""
    try:
        from core.pin_policy import is_published_credential, pin_is_strong
    except ImportError:  # run as a script from core/
        from pin_policy import is_published_credential, pin_is_strong
    if is_published_credential(value):
        return False
    return len(value) >= 8 if key == "PARENT_PASSWORD" else pin_is_strong(value)


def hash_env_file(path: str) -> list[str]:
    """Replaces plain values of KEYS in place and returns the keys changed.
    Every other byte of the file is kept."""
    with open(path, encoding="utf-8", newline="") as handle:
        lines = handle.readlines()
    changed = []
    for index, line in enumerate(lines):
        body = line.rstrip("\r\n")
        key, separator, value = body.partition("=")
        if key not in KEYS or not separator:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not value or is_hashed(value) or not _acceptable(key, value):
            continue
        lines[index] = f"{key}={hash_env_secret(value)}{line[len(body):]}"
        changed.append(key)
    if changed:
        temporary = path + ".hashing"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.writelines(lines)
        os.replace(temporary, path)
    return changed


if __name__ == "__main__":
    names = hash_env_file(sys.argv[1] if len(sys.argv) > 1 else ".env")
    if names:
        print("Stored as one-way hashes: " + ", ".join(names))
