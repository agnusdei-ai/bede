"""Bede campus offline-first encrypted PostgreSQL backup.

Requires only the existing PyCryptodome dependency and docker compose already
used by Bede. No external provider/SDK/network service is required.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes

MAGIC = b"BEDEBK01"
SALT_SIZE = 16
NONCE_SIZE = 12
TAG_SIZE = 16
HEADER_SIZE = len(MAGIC) + SALT_SIZE + NONCE_SIZE
CHUNK_SIZE = 1024 * 1024

SCRIPTS = Path(__file__).resolve().parent
# scripts/db_dump.sh brings an older .env up to date and runs the migrator,
# then dumps through docker-compose.yml's `backup` service as the read-only
# backup role (only that role's credential reaches that container). An install
# with no backup role is dumped as the owner, as every backup was before, with
# one note. The remaining arguments go to pg_dump.
BACKUP_COMMAND = ["bash", str(SCRIPTS / "db_dump.sh"), "--clean", "--if-exists"]
# Brings an older .env up to date before the migrator reads it.
CONVERT_COMMAND = ["bash", str(SCRIPTS / "db_runtime_role_env.sh"), ".env"]
# The migrator, before a restore so the roles the dump grants to exist (a
# restore onto a new machine), and after, to put every grant back.
MIGRATE_COMMAND = ["docker", "compose", "run", "--rm", "migrate"]
# The backup's sign-ins, and any pause on sign-in, are of the day it was made.
AFTER_RESTORE_COMMAND = ["docker", "compose", "run", "--rm", "--no-deps", "-T", "--entrypoint", "python",
                         "api", "-m", "scripts.signin_gate", "after-restore"]
# Replays the dump as the owner, leaving out grant lines for database users
# this install does not have (they would abort the single transaction); the
# remaining arguments go to psql.
RESTORE_COMMAND = ["bash", str(SCRIPTS / "db_restore.sh"), "-X",
                   "--set", "ON_ERROR_STOP=1", "--single-transaction"]


def _key(secret: str, salt: bytes) -> bytes:
    if len(secret) < 20:
        raise ValueError("Backup passphrase must be at least 20 characters")
    return hashlib.scrypt(secret.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=128 * 1024 * 1024)


def encrypt_stream(src, dest, secret: str) -> None:
    salt, nonce = get_random_bytes(SALT_SIZE), get_random_bytes(NONCE_SIZE)
    header = MAGIC + salt + nonce
    dest.write(header)
    cipher = AES.new(_key(secret, salt), AES.MODE_GCM, nonce=nonce)
    cipher.update(header)
    while block := src.read(CHUNK_SIZE):
        dest.write(cipher.encrypt(block))
    dest.write(cipher.digest())


def decrypt_stream(src, dest, secret: str) -> None:
    header = src.read(HEADER_SIZE)
    if len(header) != HEADER_SIZE or not header.startswith(MAGIC):
        raise ValueError("Unknown or truncated encrypted backup")
    cipher = AES.new(_key(secret, header[len(MAGIC):len(MAGIC) + SALT_SIZE]), AES.MODE_GCM,
                     nonce=header[-NONCE_SIZE:])
    cipher.update(header)
    # Keep the trailing 16-byte authentication tag out of ciphertext.
    tail = b""
    while block := src.read(CHUNK_SIZE):
        tail += block
        if len(tail) > TAG_SIZE:
            body, tail = tail[:-TAG_SIZE], tail[-TAG_SIZE:]
            dest.write(cipher.decrypt(body))
    if len(tail) != TAG_SIZE:
        raise ValueError("Encrypted backup missing authentication tag")
    cipher.verify(tail)


class _Null:
    def write(self, data):
        return len(data)


def verified_backup(path: Path, secret: str) -> None:
    # Fail closed before ever writing database SQL to psql.
    with path.open("rb") as f:
        decrypt_stream(f, _Null(), secret)


def backup(path: Path, secret: str) -> None:
    if path.exists():
        raise FileExistsError("Refusing to overwrite an existing backup")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp_name = None
    try:
        fd, temp_name = tempfile.mkstemp(prefix=".bede-backup-", dir=path.parent)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as out:
            # See BACKUP_COMMAND. No plaintext SQL is written to host disk.
            proc = subprocess.Popen(BACKUP_COMMAND, stdout=subprocess.PIPE)
            try:
                assert proc.stdout is not None
                encrypt_stream(proc.stdout, out, secret)
                if proc.wait() != 0:
                    raise RuntimeError("pg_dump failed: backup discarded")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            out.flush()
            os.fsync(out.fileno())
        verified_backup(Path(temp_name), secret)
        os.link(temp_name, path)  # atomic no-overwrite publication
        os.unlink(temp_name)
        temp_name = None
    finally:
        if temp_name is not None:
            Path(temp_name).unlink(missing_ok=True)


def restore(path: Path, secret: str, *, acknowledge: bool) -> None:
    if not acknowledge:
        raise ValueError("Restore needs explicit --ack-replace-local-db")
    verified_backup(path, secret)
    subprocess.run(CONVERT_COMMAND, check=True)
    subprocess.run(MIGRATE_COMMAND, check=True)
    proc = subprocess.Popen(RESTORE_COMMAND, stdin=subprocess.PIPE)
    try:
        assert proc.stdin is not None
        try:
            with path.open("rb") as stream:
                decrypt_stream(stream, proc.stdin, secret)
        finally:
            proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("Database restore failed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    subprocess.run(MIGRATE_COMMAND, check=True)
    subprocess.run(AFTER_RESTORE_COMMAND, check=True)


def use_bedes_engine() -> None:
    """On a Mac, Bede's own engine and no other, as the Makefile does."""
    if sys.platform != "darwin":
        return
    if not Path(".bede-engine").exists():
        raise SystemExit("Run this from Bede's folder. This Bede was not set up with its own engine, so nothing was done.")
    home = Path.home() / ".bede-engine"
    os.environ.update(DOCKER_HOST=f"unix://{home}/vm/bede/docker.sock", DOCKER_CONFIG=str(home / "docker"),
                      PATH=f"{home}/tools/bin:{os.environ.get('PATH', '')}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bede local encrypted campus backup")
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--ack-replace-local-db", action="store_true")
    args = parser.parse_args()
    secret = os.environ.get("BEDE_BACKUP_PASSPHRASE", "")
    if not secret:
        parser.error("Set BEDE_BACKUP_PASSPHRASE using a protected secret source")
    if args.action != "verify":
        use_bedes_engine()
    if args.action == "backup":
        backup(args.path, secret)
    elif args.action == "verify":
        verified_backup(args.path, secret)
    else:
        restore(args.path, secret, acknowledge=args.ack_replace_local_db)
    print(f"{args.action} completed successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
