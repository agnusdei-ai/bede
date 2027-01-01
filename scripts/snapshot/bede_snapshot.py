"""Seal and open a full Bede snapshot. Runs inside the Bede API image.

A snapshot is a tar of one folder (database dump, settings and keys, the local
certificate authority), encrypted to a public key. The matching private key is
derived from the restore code the family wrote down and is stored nowhere, so
making a snapshot needs no password and reading one needs the code.

    newkey                         print a new restore code and its public key
    seal FOLDER FILE PUBLIC_KEY    write an encrypted snapshot of FOLDER
    public                         BEDE_SNAPSHOT_CODE -> print its public key
    open FILE FOLDER               BEDE_SNAPSHOT_CODE -> extract into FOLDER
    summary FOLDER                 date and record counts of an opened folder

Nothing is extracted unless the whole file authenticates. The public key is
deliberately not written into the file, so someone holding only the drive
cannot forge a snapshot that opens.
"""
from __future__ import annotations

import base64
import os
import secrets
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"BEDESNAP1\n"
NONCE = 12
TAG = 16
HEADER = len(MAGIC) + 32 + NONCE
CHUNK = 1024 * 1024
WRONG_CODE = 3


def _derive(material: bytes, salt: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(material)


def _raw(public: X25519PublicKey) -> bytes:
    return public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def code_bytes(code: str) -> bytes:
    # Forgive the characters people confuse when copying by hand.
    cleaned = "".join(c for c in code.upper() if c.isalnum()).translate(str.maketrans("018", "OIB"))
    if len(cleaned) != 32:
        raise ValueError("A restore code has 32 letters and numbers")
    return base64.b32decode(cleaned)


def private_key(code: str) -> X25519PrivateKey:
    return X25519PrivateKey.from_private_bytes(_derive(code_bytes(code), b"bede-snapshot", b"private-key"))


def public_hex(code: str) -> str:
    return _raw(private_key(code).public_key()).hex()


def new_code() -> str:
    text = base64.b32encode(secrets.token_bytes(20)).decode()
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))


class _Sealer:
    def __init__(self, out, encryptor):
        self.out, self.encryptor = out, encryptor

    def write(self, data):
        self.out.write(self.encryptor.update(data))
        return len(data)


def seal(folder: Path, target: Path, recipient_hex: str) -> None:
    recipient = bytes.fromhex(recipient_hex.strip())
    ephemeral = X25519PrivateKey.generate()
    ephemeral_public = _raw(ephemeral.public_key())
    key = _derive(ephemeral.exchange(X25519PublicKey.from_public_bytes(recipient)),
                  ephemeral_public, b"bede-snapshot-v1" + recipient)
    nonce = secrets.token_bytes(NONCE)
    header = MAGIC + ephemeral_public + nonce
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(header)
    partial = target.with_name(target.name + ".part")
    with open(partial, "wb") as out:
        out.write(header)
        with tarfile.open(mode="w|", fileobj=_Sealer(out, encryptor)) as tar:
            for item in sorted(folder.iterdir()):
                tar.add(item, arcname=item.name)
        out.write(encryptor.finalize() + encryptor.tag)
        out.flush()
        os.fsync(out.fileno())
    os.replace(partial, target)


def open_snapshot(source: Path, folder: Path, code: str) -> None:
    size = source.stat().st_size
    with open(source, "rb") as f:
        header = f.read(HEADER)
        if len(header) != HEADER or not header.startswith(MAGIC) or size < HEADER + TAG:
            raise ValueError("This is not a Bede snapshot")
        private = private_key(code)
        ephemeral_public = header[len(MAGIC):len(MAGIC) + 32]
        key = _derive(private.exchange(X25519PublicKey.from_public_bytes(ephemeral_public)),
                      ephemeral_public, b"bede-snapshot-v1" + _raw(private.public_key()))
        f.seek(size - TAG)
        tag = f.read(TAG)
        f.seek(HEADER)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(header[-NONCE:], tag)).decryptor()
        decryptor.authenticate_additional_data(header)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder) as plain:
            left = size - HEADER - TAG
            while left:
                block = f.read(min(CHUNK, left))
                if not block:
                    raise ValueError("The snapshot is cut short")
                left -= len(block)
                plain.write(decryptor.update(block))
            decryptor.finalize()  # InvalidTag: wrong code, or a changed file
            plain.seek(0)
            with tarfile.open(mode="r:", fileobj=plain) as tar:
                for member in tar.getmembers():
                    name = PurePosixPath(member.name)
                    if name.is_absolute() or ".." in name.parts or not (member.isfile() or member.isdir()):
                        raise ValueError("The snapshot holds something it should not")
                tar.extractall(folder, filter="data")


# Logs grow on their own, and a restore ends every sign-in, so counting these
# would make two equal copies look different.
UNCOUNTED = {"audit_log", "api_usage_events", "open_sessions", "signin_gate"}


def summary(folder: Path) -> dict[str, str]:
    """Counts only: no name and no content of any record is read out."""
    rows: dict[str, int] = {}
    table = None
    with open(folder / "db.sql", encoding="utf-8", errors="replace") as dump:
        for line in dump:
            if table is None:
                if line.startswith("COPY ") and line.rstrip().endswith("FROM stdin;"):
                    table = line.split()[1].split(".")[-1].strip('"')
                    rows.setdefault(table, 0)
            elif line.rstrip("\n") == "\\.":
                table = None
            else:
                rows[table] += 1
    made = folder / "made"
    release = folder / "release"
    return {
        "made": made.read_text().strip() if made.is_file() else "",
        "release": release.read_text().strip() if release.is_file() else "",
        "children": str(rows.get("student_configs", 0)),
        "records": str(sum(n for name, n in rows.items() if name not in UNCOUNTED)),
    }


def main(argv: list[str]) -> int:
    os.umask(0o077)
    if argv[:1] == ["newkey"]:
        code = new_code()
        print(code)
        print(public_hex(code))
    elif argv[:1] == ["seal"] and len(argv) == 4:
        seal(Path(argv[1]), Path(argv[2]), argv[3])
    elif argv[:1] == ["summary"] and len(argv) == 2:
        for key, value in summary(Path(argv[1])).items():
            print(f"{key}={value}")
    elif argv[:1] == ["public"]:
        try:
            print(public_hex(os.environ.get("BEDE_SNAPSHOT_CODE", "")))
        except ValueError:
            return WRONG_CODE
    elif argv[:1] == ["open"] and len(argv) == 3:
        try:
            open_snapshot(Path(argv[1]), Path(argv[2]), os.environ.get("BEDE_SNAPSHOT_CODE", ""))
        except (InvalidTag, ValueError) as exc:
            print(f"snapshot not opened: {type(exc).__name__}", file=sys.stderr)
            return WRONG_CODE
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
