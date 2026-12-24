"""Prepare a fresh staging build context before the existing Docker builds."""
import base64
import hashlib
import os
from pathlib import Path


def configure(api: Path, spki: str, expected: str):
    der = base64.b64decode(spki, validate=True)
    if (len(der) != 44 or not der.startswith(bytes.fromhex("302a300506032b6570032100"))
            or base64.b64encode(der).decode() != spki
            or hashlib.sha256(der).hexdigest() != expected):
        raise ValueError("Missing or mismatched staging public identity")
    if spki in (api / "core/licensing.py").read_text():
        raise ValueError("Staging must not use the production identity")
    profile = api / "core/family_profile.py"
    source = profile.read_text()
    placeholder = 'STAGING_SPKI = ""'
    if source.count(placeholder) != 1:
        raise ValueError("Expected a clean family build context")
    profile.write_text(source.replace(placeholder, f'STAGING_SPKI = "{spki}"'))


if __name__ == "__main__":
    configure(Path("homeschool-api"), os.environ["STAGING_SPKI"], os.environ["STAGING_SPKI_SHA256"])
