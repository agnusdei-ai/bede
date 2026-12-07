"""Bede campus offline-first encrypted PostgreSQL backup.

Requires only the existing PyCryptodome dependency and docker compose already
used by Bede. No external provider/SDK/network service is required.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import zlib

from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes

MAGIC = b"BEDEBK01"
SALT_SIZE = 16
NONCE_SIZE = 12
TAG_SIZE = 16
HEADER_SIZE = len(MAGIC) + SALT_SIZE + NONCE_SIZE
CHUNK_SIZE = 1024 * 1024

SCRIPTS = Path(__file__).resolve().parent

# A backup made by the backup setup wizard is protected by a recovery key of
# the form BEDE-XXXXX-XXXXX-XXXXX-XXXXX-XXXXX. A key copied by hand may differ
# in spaces, case or a confused letter (O for 0); it is read as its canonical
# form. Any other passphrase is used exactly as given, as before.
sys.path.insert(0, str(SCRIPTS / "backup_wizard"))
try:
    import recovery_key as _recovery_key  # noqa: E402
except ImportError:  # copied without the wizard: plain passphrases only
    _recovery_key = None


def canonical_passphrase(secret: str) -> str:
    if _recovery_key is not None:
        key = _recovery_key.normalize(secret)
        if key is not None and secret.strip().upper().replace(" ", "").startswith(_recovery_key.PREFIX):
            return key
    return secret

# The settings that make a restored database readable: without MASTER_SECRET
# the wrapped data key in encryption_config cannot be opened, so a database
# restored onto a new computer would be unreadable. The wizard writes them to
# a companion file encrypted the same way as the backup, with the same key.
SETTINGS_MAGIC_LINE = "BEDE-BACKUP-SETTINGS 1"
SETTINGS_NAMES = ("MASTER_SECRET", "SECRET_KEY")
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
# Replays the dump as the owner, leaving out grant lines for database users
# this install does not have (they would abort the single transaction); the
# remaining arguments go to psql.
RESTORE_COMMAND = ["bash", str(SCRIPTS / "db_restore.sh"), "-X",
                   "--set", "ON_ERROR_STOP=1", "--single-transaction"]


def _key(secret: str, salt: bytes) -> bytes:
    if len(secret) < 20:
        raise ValueError("Backup passphrase must be at least 20 characters")
    return hashlib.scrypt(secret.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=128 * 1024 * 1024)


class Encryptor:
    """Writes one BEDEBK01 file a piece at a time: the same bytes
    encrypt_stream writes, for a caller that produces its data in pieces."""

    def __init__(self, dest, secret: str):
        salt, nonce = get_random_bytes(SALT_SIZE), get_random_bytes(NONCE_SIZE)
        header = MAGIC + salt + nonce
        self.dest = dest
        dest.write(header)
        self.cipher = AES.new(_key(secret, salt), AES.MODE_GCM, nonce=nonce)
        self.cipher.update(header)

    def write(self, data: bytes) -> int:
        self.dest.write(self.cipher.encrypt(data))
        return len(data)

    def finish(self) -> None:
        self.dest.write(self.cipher.digest())


def encrypt_stream(src, dest, secret: str) -> None:
    enc = Encryptor(dest, secret)
    while block := src.read(CHUNK_SIZE):
        enc.write(block)
    enc.finish()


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


# A backup made by the backup setup wizard is gzip-compressed SQL, cut into
# parts of bounded size, each part its own BEDEBK01 file:
#     bede-backup-<time>.enc                  one part
#     bede-backup-<time>.part01.enc, part02…  several parts
# A backup made before (or by `backup` below) is one file of plain SQL. Both
# open the same way: name any part (normally the first) and the rest are
# found beside it.
PART_RE = re.compile(r"^(?P<base>.+)\.part(?P<n>\d{2,})\.enc$")
GZIP_MAGIC = b"\x1f\x8b"


def backup_parts(path: Path) -> list:
    match = PART_RE.match(path.name)
    if not match:
        return [path]
    base, parts, n = match.group("base"), [], 1
    while True:
        part = path.with_name(f"{base}.part{n:02d}.enc")
        if not part.exists():
            break
        parts.append(part)
        n += 1
    later = sorted(int(m.group("n")) for p in path.parent.iterdir()
                   if (m := PART_RE.match(p.name)) and m.group("base") == base and int(m.group("n")) > n)
    if later:
        raise ValueError(f"Part {n} of this backup is missing")
    if not parts:
        raise ValueError("Part 1 of this backup is missing")
    return parts


class _Unzip:
    """Passes plain SQL through unchanged; decompresses a gzip backup, and
    refuses one that ends before its compressed data does (a missing or
    cut-short last part)."""

    def __init__(self, out):
        self.out, self.head, self.inflate = out, b"", None

    def write(self, data: bytes) -> int:
        if self.inflate is None and len(self.head) < 2:
            self.head += data
            if len(self.head) < 2:
                return len(data)
            data, self.head = self.head, b"\x00\x00"
            if data[:2] == GZIP_MAGIC:
                self.inflate = zlib.decompressobj(31)
            else:
                self.inflate = False
        if self.inflate:
            try:
                plain = self.inflate.decompress(data)
            except zlib.error:
                # Damaged data is caught here before its tag is checked;
                # either way it is the same answer: this backup is damaged.
                raise ValueError("This backup is damaged and cannot be opened") from None
            self.out.write(plain)
        else:
            self.out.write(data)
        return len(data)

    def close(self) -> None:
        if self.inflate is None and self.head not in (b"", b"\x00\x00"):
            self.out.write(self.head)
        if self.inflate and not self.inflate.eof:
            raise ValueError("This backup is incomplete: its last part is missing or cut short")


def open_backup(path: Path, secret: str, out) -> None:
    """Decrypts every part of a backup, in order, into `out` as SQL."""
    sink = _Unzip(out)
    for part in backup_parts(path):
        with part.open("rb") as f:
            decrypt_stream(f, sink, secret)
    sink.close()


def verified_backup(path: Path, secret: str) -> None:
    # Fail closed before ever writing database SQL to psql: every part's tag,
    # and (for a compressed backup) that its data is complete.
    open_backup(path, secret, _Null())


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


def read_settings(path: Path, secret: str) -> dict:
    """The settings in a companion file, after its tag is verified."""
    import io
    sink = io.BytesIO()
    with path.open("rb") as f:
        decrypt_stream(f, sink, secret)
    lines = sink.getvalue().decode("utf-8").splitlines()
    if not lines or lines[0] != SETTINGS_MAGIC_LINE:
        raise ValueError("Not a Bede backup settings file")
    values = {}
    for line in lines[1:]:
        name, _, value = line.partition("=")
        if name in SETTINGS_NAMES and value:
            values[name] = value
    missing = [n for n in SETTINGS_NAMES if n not in values]
    if missing:
        raise ValueError("Backup settings file is missing " + ", ".join(missing))
    return values


def settings_bytes(values: dict, extra: list | None = None) -> bytes:
    """The settings file's contents. `extra` lines (which parts the backup
    has, and their digests) are read by the wizard's check; read_settings
    ignores them, so a file without them still opens."""
    lines = [SETTINGS_MAGIC_LINE] + [f"{n}={values[n]}" for n in SETTINGS_NAMES] + list(extra or [])
    return ("\n".join(lines) + "\n").encode("utf-8")


def restore_settings(path: Path, secret: str, env_path: Path, *, acknowledge: bool) -> None:
    """Puts a backup's MASTER_SECRET and SECRET_KEY into env_path, keeping the
    previous file beside it (permissions 600) so nothing is lost."""
    if not acknowledge:
        raise ValueError("Restoring settings needs explicit --ack-replace-settings")
    values = read_settings(path, secret)
    old = env_path.read_text() if env_path.exists() else ""
    if old:
        keep = env_path.with_name(env_path.name + ".before-restore")
        fd = os.open(keep, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)  # an existing file keeps its mode on O_TRUNC
        with os.fdopen(fd, "w") as f:
            f.write(old)
    kept = [line for line in old.splitlines()
            if line.split("=", 1)[0] not in SETTINGS_NAMES]
    kept += [f"{n}={values[n]}" for n in SETTINGS_NAMES]
    fd = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)  # an existing file keeps its mode on O_TRUNC
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(kept) + "\n")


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
            open_backup(path, secret, proc.stdin)
        finally:
            proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("Database restore failed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    subprocess.run(MIGRATE_COMMAND, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Bede local encrypted campus backup")
    parser.add_argument("action", choices=("backup", "verify", "restore", "restore-settings"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--ack-replace-local-db", action="store_true")
    parser.add_argument("--ack-replace-settings", action="store_true")
    parser.add_argument("--env", type=Path, default=Path(".env"))
    args = parser.parse_args()
    secret = os.environ.get("BEDE_BACKUP_PASSPHRASE", "")
    if not secret:
        parser.error("Set BEDE_BACKUP_PASSPHRASE using a protected secret source")
    secret = canonical_passphrase(secret)
    if args.action == "restore-settings":
        restore_settings(args.path, secret, args.env, acknowledge=args.ack_replace_settings)
    elif args.action == "backup":
        backup(args.path, secret)
    elif args.action == "verify":
        verified_backup(args.path, secret)
    else:
        restore(args.path, secret, acknowledge=args.ack_replace_local_db)
    print(f"{args.action} completed successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
