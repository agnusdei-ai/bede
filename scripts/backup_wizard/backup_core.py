"""What the backup setup wizard does, without its pages.

One backup is two files written next to each other in the destination the
adult chose:

    bede-backup-<UTC time>.enc            the database (scripts/campus_backup.py's
                                          BEDEBK01 format: AES-256-GCM, key from
                                          the recovery key by scrypt)
    bede-backup-<UTC time>.settings.enc   MASTER_SECRET and SECRET_KEY, in the same
                                          format under the same key

The database part is exactly what `campus_backup.py restore` reads, so the
existing recovery path opens it. The settings file is what makes a database
restored onto a new computer readable (`campus_backup.py restore-settings`).
The recovery key itself is never written to either file or anywhere else.

Checks, kept apart because they prove different things:

  written     the files were read back from the destination in full
  decrypted   both files open with the recovery key and their tags verify
  restored    the database loaded into a separate temporary Postgres, run
              only for this check, and every table holds the rows the live
              database held at the moment of the backup
  readable    the saved MASTER_SECRET opens the restored data key, so the
              learner records in the restored database could be read

Nothing here changes the live database: it is read through the read-only
backup role. The temporary database is created in a private directory,
listens on no network address, and is removed afterwards.
"""
from __future__ import annotations

import errno
import hashlib
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import campus_backup  # noqa: E402  (scripts/campus_backup.py)

BACKUP_GLOB = "bede-backup-*.enc"
PARTIAL_PREFIX = ".bede-backup-"
KEY_FILE_PATTERN = re.compile(r"bede.*recovery.*key", re.IGNORECASE)
PG_BIN = os.environ.get("BEDE_PG_BIN", "")


def _pg(tool: str) -> str:
    return str(Path(PG_BIN) / tool) if PG_BIN else tool


# ── Settings this install has ────────────────────────────────────────────────

def read_env(path: Path) -> dict:
    values: dict = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def setup_type(env: dict) -> str:
    """'school' for a school pilot (what the pilot rules already read), else
    'home'. Only the words on the pages depend on it."""
    pilot = env.get("EDUCATOR_PILOT_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
    return "school" if (env.get("BEDE_LOCATION_ID", "").strip() or pilot) else "home"


def live_connection(env: dict) -> dict:
    """libpq settings for the live database as the read-only backup role."""
    return {
        "PGHOST": os.environ.get("BEDE_LIVE_PGHOST", "db"),
        "PGPORT": os.environ.get("BEDE_LIVE_PGPORT", "5432"),
        "PGDATABASE": os.environ.get("BEDE_LIVE_PGDATABASE", "bede"),
        "PGUSER": env.get("BEDE_BACKUP_DB_USER") or "bede_backup",
        "PGPASSWORD": env.get("BEDE_BACKUP_DB_PASSWORD", ""),
        "PGCONNECT_TIMEOUT": "10",
    }


def owner_url(env: dict) -> str:
    """The migrator's (owner's) connection, used only to record setup status."""
    url = os.environ.get("BEDE_STATUS_DATABASE_URL") or env.get("MIGRATOR_DATABASE_URL", "")
    return re.sub(r"^postgresql\+\w+://", "postgresql://", url)


def _clean_env(extra: dict) -> dict:
    base = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    base.update(extra)
    return base


# ── Destinations ─────────────────────────────────────────────────────────────

@dataclass
class Destination:
    id: str
    kind: str          # this_computer | removable | network | cloud_folder | folder
    label: str
    path: str
    same_disk: bool = False

    @property
    def separate(self) -> bool:
        """A copy that survives losing this computer. A cloud folder sits on
        this computer's disk but the person's own app copies it away."""
        if self.kind == "cloud_folder":
            return True
        return self.kind != "this_computer" and not self.same_disk


def parse_destinations(text: str, bede_dir: Path) -> list[Destination]:
    """The launcher's list (kind|label|path|same_disk;...), plus this computer."""
    found = [Destination("local", "this_computer", "This computer (Bede folder)",
                         str(bede_dir / "backups"), True)]
    for i, item in enumerate(filter(None, (text or "").split(";")), start=1):
        parts = item.split("|")
        if len(parts) < 3:
            continue
        kind, label, path = parts[0], parts[1], parts[2]
        same = len(parts) > 3 and parts[3] == "1"
        if kind not in ("removable", "network", "cloud_folder", "folder"):
            continue
        found.append(Destination(f"d{i}", kind, friendly_name(label)[:80], path, same))
    return found


def friendly_name(label: str) -> str:
    """A drive's name as a person reads it: names that arrive in capitals
    ("BACKUP DRIVE", "NO NAME") are shown in sentence case."""
    label = " ".join((label or "").split())
    if label and label.upper() == label and any(c.isalpha() for c in label):
        return label[0].upper() + label[1:].lower()
    return label


def scan_removable(roots_spec: str, exclude: set | None = None) -> list[Destination]:
    """Drives plugged in right now, found by looking, so one plugged in while
    the pages are open appears without starting again.

    `roots_spec` lists the folders backup-setup.sh shares with this program,
    each "path|mode" separated by ";":
      volumes  every folder in it is a drive (macOS /Volumes)
      mounts   folders up to two levels down that are mount points (Linux
               /media and /run/media, shared so later mounts show through)
    `exclude` names folders that are not removable drives (the startup disk,
    network shares listed separately)."""
    exclude = exclude or set()
    found: list = []
    for spec in filter(None, (roots_spec or "").split(";")):
        root_text, _, mode = spec.partition("|")
        root = Path(root_text)
        try:
            entries = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
        except OSError:
            continue
        candidates = []
        if mode == "volumes":
            candidates = entries
        else:
            for p in entries:
                if os.path.ismount(p):
                    candidates.append(p)
                    continue
                try:
                    candidates += sorted(q for q in p.iterdir() if q.is_dir() and os.path.ismount(q))
                except OSError:
                    pass
        for p in candidates:
            if p.name in exclude:
                continue
            found.append(Destination("r:" + p.name, "removable", friendly_name(p.name)[:80], str(p), False))
    return found


SUBFOLDER = "Bede backups"


def folder_for(dest: "Destination") -> Path:
    """Where the files go: the Bede folder's own backups/ directory, or a
    "Bede backups" folder at the top of the chosen drive or folder."""
    return Path(dest.path) if dest.kind == "this_computer" else Path(dest.path) / SUBFOLDER


@dataclass
class DestinationCheck:
    ok: bool
    problem: str = ""        # missing | not_folder | read_only | full | inside_bede | error
    free_bytes: int = 0
    key_files: list = field(default_factory=list)


def check_destination(dest: Destination, need_bytes: int, bede_dir: Path) -> DestinationCheck:
    path = Path(dest.path)
    if dest.kind == "this_computer":
        try:
            path.mkdir(mode=0o700, exist_ok=True)
        except OSError as exc:
            return DestinationCheck(False, _problem_for(exc))
    elif _inside(path, bede_dir):
        return DestinationCheck(False, "inside_bede")
    try:
        if not path.exists():
            return DestinationCheck(False, "missing")
        if not path.is_dir():
            return DestinationCheck(False, "not_folder")
        stats = os.statvfs(path)
    except OSError as exc:
        return DestinationCheck(False, _problem_for(exc))
    free = stats.f_bavail * stats.f_frsize
    target = folder_for(dest)
    # The "Bede backups" folder is made only when a backup is saved, so
    # looking at a drive changes nothing on it but one test file, removed
    # at once.
    probe = (target if target.is_dir() else path) / f"{PARTIAL_PREFIX}probe-{os.getpid()}"
    try:
        with open(probe, "wb") as f:
            f.write(b"bede")
            f.flush()
            os.fsync(f.fileno())
    except OSError as exc:
        return DestinationCheck(False, _problem_for(exc), free)
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    if free < need_bytes:
        return DestinationCheck(False, "full", free)
    try:
        key_files = sorted(p.name for folder in {path, target} if folder.is_dir()
                           for p in folder.iterdir() if KEY_FILE_PATTERN.search(p.name))
    except OSError:
        key_files = []
    return DestinationCheck(True, "", free, key_files)


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def _problem_for(exc: OSError) -> str:
    if exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM):
        return "read_only"
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return "full"
    if exc.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO, errno.EIO, errno.ESTALE):
        return "missing"
    return "error"


def size_words(n: int) -> str:
    for unit, scale in (("GB", 1024**3), ("MB", 1024**2)):
        if n >= scale:
            value = n / scale
            return f"{value:.0f} {unit}" if value >= 10 else f"{value:.1f} {unit}"
    return "less than 1 MB"


# Which kind of place suits which install best: a home keeps a drive it can
# carry away; a school usually has a network drive that its own IT backs up.
# A cloud folder is last because it depends on the person's own app and
# account, and this computer is never a recommendation at all.
_ORDER = {
    "home": ("removable", "network", "folder", "cloud_folder"),
    "school": ("network", "removable", "folder", "cloud_folder"),
}


@dataclass
class Suggestion:
    dest_id: str | None
    text: str


def recommend(dests: list, checks: dict, kind_of_install: str, need: int) -> Suggestion:
    """The best ready place for this install, and what to tell the adult.
    Pure: everything it needs is an argument."""
    order = _ORDER.get(kind_of_install, _ORDER["home"])
    ready = [d for d in dests if d.separate and checks.get(d.id) and checks[d.id].ok and d.kind in order]
    ready.sort(key=lambda d: (order.index(d.kind), -checks[d.id].free_bytes))
    if not ready:
        return Suggestion(None, (
            f"No separate drive is ready. The simplest fix: plug in a USB drive with at least "
            f"{size_words(need)} free, wait for it to appear, then choose Check again. Until then you "
            "can keep a copy on this computer (limited) or set up later."))
    best = ready[0]
    if best.kind == "removable":
        text = (f"Suggested: {best.label}. After the backup, keep the drive away from this computer, "
                "ideally in another room or another house, so one accident cannot take both.")
        if kind_of_install == "school":
            text += " Store it under your school's own procedure for records."
    elif best.kind == "network":
        text = (f"Suggested: {best.label}, a network drive. Ask whoever looks after it to include the "
                "Bede backups folder in its own backups.")
    elif best.kind == "cloud_folder":
        text = (f"Suggested: {best.label}. Your own cloud app uploads the encrypted backup; Bede cannot "
                "see when the upload finishes. A USB drive is an alternative that needs no account.")
    else:
        text = f"Suggested: {best.label}."
    return Suggestion(best.id, text)


# ── Taking the backup ────────────────────────────────────────────────────────

class BackupError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code        # a stable word for the page, never a secret
        self.detail = detail    # for the engineer line: no paths, keys or data


class _Psql:
    """One psql session held open, for an exported snapshot."""

    MARK = "__bede_end__"

    def __init__(self, conn: dict):
        self.proc = subprocess.Popen(
            [_pg("psql"), "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=_clean_env(conn), text=True)

    def run(self, sql: str) -> list[str]:
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(sql + f"\n\\echo {self.MARK}\n")
        self.proc.stdin.flush()
        lines = []
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise BackupError("database_unreachable", "psql ended")
            line = line.rstrip("\n")
            if line == self.MARK:
                return lines
            lines.append(line)

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


COUNT_SQL = (
    "SELECT format('SELECT %L || ''|'' || count(*) FROM %I.%I', c.relname, n.nspname, c.relname) "
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind IN ('r','p') AND n.nspname = 'public' ORDER BY c.relname \\gexec"
)


def database_size(conn: dict) -> int:
    out = subprocess.run([_pg("psql"), "-X", "-A", "-t", "-c",
                          "SELECT pg_database_size(current_database())"],
                         env=_clean_env(conn), capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise BackupError("database_unreachable", "size query failed")
    return int(out.stdout.strip() or 0)


def keys_present(conn: dict) -> bool:
    """Whether Bede has created its encryption keys, which happens the first
    time it starts. A backup of an installation that never started could not
    be unlocked, so none is made (decision packet, "Empty backup")."""
    out = subprocess.run([_pg("psql"), "-X", "-A", "-t", "-c",
                          "SELECT count(*) FROM encryption_config WHERE key IN ('device_salt', 'data_key')"],
                         env=_clean_env(conn), capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        err = out.stderr.lower()
        if "does not exist" in err:
            return False
        raise BackupError("database_unreachable", "key query failed")
    return out.stdout.strip() == "2"


def need_bytes(db_bytes: int) -> int:
    """Room to ask for: the database's size (a plain dump of Bede's tables is
    smaller than the database on disk, which also holds indexes), at least
    64 MB, plus a fifth."""
    return int(max(db_bytes, 64 * 1024 * 1024) * 1.2)


@dataclass
class BackupResult:
    backup_name: str          # the first part (the only one for most families)
    settings_name: str
    created_at: str
    counts: dict
    size_bytes: int
    sha256: str               # of the first part
    parts: list = field(default_factory=list)   # [name, sha256, bytes] for every part


# Parts are cut at this many bytes of compressed data, so no single file is
# huge: a USB stick formatted FAT32 refuses files over 4 GB, cloud apps
# upload big files slowly and restart them on any hiccup, and a failure costs
# only the part being written. Each part is its own encrypted, authenticated
# file. BEDE_BACKUP_PART_BYTES changes it (the tests use a small size).
PART_BYTES = int(os.environ.get("BEDE_BACKUP_PART_BYTES", str(256 * 1024 * 1024)))
READ_CHUNK = 1024 * 1024


class _PartWriter:
    """Encrypts a stream into hidden numbered part files of at most
    `part_bytes` each."""

    def __init__(self, folder: Path, stamp: str, key: str, part_bytes: int, writer_hook=None):
        self.folder, self.stamp, self.key = folder, stamp, key
        self.part_bytes, self.writer_hook = max(part_bytes, 1024), writer_hook
        self.files: list = []
        self.fh = self.enc = None
        self.size = 0

    def _open(self) -> None:
        path = self.folder / f"{PARTIAL_PREFIX}{self.stamp}.part{len(self.files) + 1:02d}.partial"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        self.files.append(path)
        self.fh = os.fdopen(fd, "wb")
        target = self.writer_hook(self.fh) if self.writer_hook else self.fh
        self.enc = campus_backup.Encryptor(target, self.key)
        self.size = 0

    def _close(self) -> None:
        self.enc.finish()
        self.fh.flush()
        os.fsync(self.fh.fileno())
        self.fh.close()
        self.fh = self.enc = None

    def write(self, data: bytes) -> None:
        while data:
            if self.enc is None:
                self._open()
            room = self.part_bytes - self.size
            piece, data = data[:room], data[room:]
            self.enc.write(piece)
            self.size += len(piece)
            if self.size >= self.part_bytes:
                self._close()

    def finish(self) -> list:
        if self.enc is not None:
            self._close()
        return self.files

    def abort(self) -> None:
        try:
            if self.fh:
                self.fh.close()
        except OSError:
            pass
        _remove(*self.files)


def take_backup(env: dict, dest: Destination, key: str, *,
                writer_hook=None, dump_hook=None, part_bytes: int | None = None) -> BackupResult:
    """Dumps the live database through an exported snapshot, counts every
    table inside that same snapshot, compresses the dump and writes it as
    encrypted parts plus a settings file, under hidden names, renaming them
    only once all are complete and read back. On any failure nothing with a
    backup's name is left behind."""
    conn = live_connection(env)
    if not conn["PGPASSWORD"]:
        raise BackupError("no_backup_role", "BEDE_BACKUP_DB_PASSWORD missing")
    master, secret_key = env.get("MASTER_SECRET", ""), env.get("SECRET_KEY", "")
    if not master or not secret_key:
        raise BackupError("no_settings", "MASTER_SECRET or SECRET_KEY missing")
    if not keys_present(conn):
        raise BackupError("not_set_up", "no encryption keys yet")
    folder = folder_for(dest)
    try:
        folder.mkdir(mode=0o700, parents=False, exist_ok=True)
    except OSError as exc:
        raise BackupError(_problem_for(exc), f"folder: errno {exc.errno}") from None
    # Hidden files an interrupted run of this tool left: unfinished and
    # encrypted, never a usable backup. Removed so they do not pile up.
    _remove(*unfinished_files(folder))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = f"bede-backup-{stamp}"
    final_settings = folder / f"{base}.settings.enc"
    if any(p.name.startswith(base) for p in folder.iterdir()):
        raise BackupError("exists", "a backup with this name already exists")
    partial_settings = folder / f"{PARTIAL_PREFIX}{stamp}.settings.partial"
    writer = _PartWriter(folder, stamp, key, part_bytes or PART_BYTES, writer_hook)

    session = _Psql(conn)
    try:
        session.run("BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;")
        snapshot = session.run("SELECT pg_export_snapshot();")[0]
        try:
            _write_compressed_dump(conn, snapshot, writer, dump_hook)
            counts = {}
            for line in session.run(COUNT_SQL):
                name, _, n = line.rpartition("|")
                if name:
                    counts[name] = int(n)
            session.run("COMMIT;")
        except BaseException:
            writer.abort()
            raise
    finally:
        session.close()

    partials = writer.files
    finals = ([folder / f"{base}.enc"] if len(partials) == 1
              else [folder / f"{base}.part{i:02d}.enc" for i in range(1, len(partials) + 1)])
    try:
        parts = [[f.name, _read_back(p), p.stat().st_size] for p, f in zip(partials, finals)]
        extra = ["FORMAT=gzip-parts", f"PARTS={len(parts)}"] + [f"PART={n}|{h}|{b}" for n, h, b in parts]
        _write_file(partial_settings,
                    lambda out: campus_backup.encrypt_stream(
                        io.BytesIO(campus_backup.settings_bytes(
                            {"MASTER_SECRET": master, "SECRET_KEY": secret_key}, extra)), out, key))
        _read_back(partial_settings)
        for p, f in zip(partials, finals):
            _publish(p, f)
        _publish(partial_settings, final_settings)
    except OSError as exc:
        _remove(*partials, partial_settings, *finals, final_settings)
        raise BackupError(_problem_for(exc), f"write failed: errno {exc.errno}") from None
    except BaseException:
        _remove(*partials, partial_settings, *finals, final_settings)
        raise
    return BackupResult(finals[0].name, final_settings.name,
                        datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        counts, sum(b for _, _, b in parts), parts[0][1], parts)


def _write_compressed_dump(conn, snapshot, writer: _PartWriter, dump_hook):
    cmd = [_pg("pg_dump"), "--no-password", f"--snapshot={snapshot}", "--clean", "--if-exists"]
    if dump_hook:
        cmd = dump_hook(cmd)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=_clean_env(conn))
    squeeze = zlib.compressobj(6, zlib.DEFLATED, 31)
    try:
        try:
            assert proc.stdout is not None
            while block := proc.stdout.read(READ_CHUNK):
                writer.write(squeeze.compress(block))
            writer.write(squeeze.flush())
            writer.finish()
        except OSError as exc:
            raise BackupError(_problem_for(exc), f"write failed: errno {exc.errno}") from None
        if proc.wait() != 0:
            raise BackupError("dump_failed", "pg_dump exited with an error")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def _write_file(path: Path, fill) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        fill(out)
        out.flush()
        os.fsync(out.fileno())


def _read_back(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _publish(partial: Path, final: Path) -> None:
    """Gives a complete file its real name without replacing anything.
    os.link fails where the file system has no hard links (FAT, exFAT, many
    network shares); there the name was just checked to be free."""
    try:
        os.link(partial, final)
        os.unlink(partial)
    except OSError as exc:
        if exc.errno == errno.EEXIST:
            raise
        if final.exists():
            raise OSError(errno.EEXIST, "exists") from None
        os.rename(partial, final)


def _remove(*paths: Path) -> None:
    for p in paths:
        try:
            p.unlink()
        except OSError:
            pass


def unfinished_files(folder: Path) -> list[Path]:
    """Hidden files an interrupted backup left (names this tool alone uses)."""
    try:
        return sorted(p for p in folder.iterdir()
                      if p.name.startswith(PARTIAL_PREFIX) and p.name.endswith(".partial"))
    except OSError:
        return []


# ── Checking it ──────────────────────────────────────────────────────────────

@dataclass
class CheckReport:
    written: bool = False
    decrypted: bool = False
    restored: bool = False
    readable: bool = False
    tables: int = 0
    rows: int = 0
    mismatched: list = field(default_factory=list)
    failure: str = ""        # the first check that failed, as a word

    @property
    def level(self) -> str:
        if self.readable:
            return "restore_check_passed"
        if self.decrypted:
            return "decrypt_check_passed"
        return "not_checked"


class _CountingSink:
    """Reads the decrypted SQL once, for the roles it names. Learner rows pass
    through and are dropped; nothing is kept but role names."""

    ROLE = re.compile(r"(?:OWNER TO|\bTO|\bFROM|FOR ROLE) (\"(?:[^\"]|\"\")+\"|[A-Za-z_][A-Za-z0-9_]*)")

    def __init__(self):
        self.buf = b""
        self.roles: set = set()
        self.in_copy = False

    def write(self, data: bytes) -> int:
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        for raw in lines:
            line = raw.decode("utf-8", errors="replace")
            if self.in_copy:
                if line == "\\.":
                    self.in_copy = False
                continue
            if line.startswith("COPY ") and line.endswith("FROM stdin;"):
                self.in_copy = True
                continue
            if line.startswith(("ALTER ", "GRANT ", "REVOKE ")):
                for m in self.ROLE.finditer(line):
                    role = m.group(1)
                    if role.startswith('"'):
                        role = role[1:-1].replace('""', '"')
                    if role.upper() != "PUBLIC":
                        self.roles.add(role)
        return len(data)


def check_backup(folder: Path, result: BackupResult, key: str, *,
                 workdir: Path | None = None) -> CheckReport:
    report = CheckReport()
    db_file, settings_file = folder / result.backup_name, folder / result.settings_name
    parts = result.parts or [[result.backup_name, result.sha256, result.size_bytes]]
    try:
        if any(_read_back(folder / name) != sha for name, sha, _ in parts) or not settings_file.exists():
            report.failure = "written"
            return report
        if [p.name for p in campus_backup.backup_parts(db_file)] != [name for name, _, _ in parts]:
            report.failure = "written"
            return report
        report.written = True
        sink = _CountingSink()
        campus_backup.open_backup(db_file, key, sink)
        settings = campus_backup.read_settings(settings_file, key)
        report.decrypted = True
    except (OSError, ValueError):
        report.failure = report.failure or ("decrypted" if report.written else "written")
        return report

    with _TemporaryPostgres(workdir) as pg:
        try:
            pg.prepare(sink.roles)
            pg.load(db_file, key)
            restored = pg.counts()
        except BackupError:
            report.failure = "restored"
            return report
        report.tables = len(result.counts)
        report.rows = sum(result.counts.values())
        report.mismatched = sorted(
            t for t in set(result.counts) | set(restored)
            if result.counts.get(t) != restored.get(t))
        if report.mismatched or not result.counts:
            report.failure = "restored"
            return report
        report.restored = True
        try:
            salt, wrapped = pg.encryption_rows()
            data_key_opens(settings["MASTER_SECRET"], salt, wrapped)
            report.readable = True
        except (BackupError, ValueError):
            report.failure = "readable"
    return report


def data_key_opens(master_secret: str, salt: bytes, wrapped: bytes) -> None:
    """The same unwrap core/encryption.py performs at startup: PBKDF2-SHA256
    (600,000 rounds) over the device salt, then AES-GCM (a v1 envelope, no
    associated data). Raises ValueError if the secret does not open it."""
    from Crypto.Cipher import AES
    from Crypto.Hash import SHA256
    from Crypto.Protocol.KDF import PBKDF2
    kek = PBKDF2(master_secret.encode("utf-8"), salt, dkLen=32, count=600_000,
                 hmac_hash_module=SHA256)
    if len(wrapped) < 38 or wrapped[:4] != b"SAGE" or wrapped[4] != 1:
        raise ValueError("unexpected data key envelope")
    nonce, tag, body = wrapped[5:21], wrapped[21:37], wrapped[37:]
    AES.new(kek, AES.MODE_GCM, nonce=nonce, mac_len=16).decrypt_and_verify(body, tag)


class _TemporaryPostgres:
    """A Postgres cluster made for one check: its own directory, a unix
    socket inside it, no TCP listener, removed on exit."""

    def __init__(self, workdir: Path | None):
        self.root = Path(tempfile.mkdtemp(prefix="bede-restore-check-", dir=workdir))
        os.chmod(self.root, 0o700)
        self.data = self.root / "data"
        self.sock = self.root / "sock"
        self.sock.mkdir(mode=0o700)
        self.started = False

    def __enter__(self):
        init = subprocess.run([_pg("initdb"), "-D", str(self.data), "-U", "bedecheck",
                               "--auth=trust", "-E", "UTF8", "--no-instructions"],
                              capture_output=True, text=True, timeout=120)
        if init.returncode != 0:
            raise BackupError("restore_unavailable", "initdb failed")
        start = subprocess.run(
            [_pg("pg_ctl"), "start", "-D", str(self.data), "-w", "-t", "60", "-l", str(self.root / "log"),
             "-o", f"-c listen_addresses='' -k {self.sock} -c fsync=off"],
            capture_output=True, text=True, timeout=90)
        if start.returncode != 0:
            raise BackupError("restore_unavailable", "temporary database did not start")
        self.started = True
        return self

    def __exit__(self, *exc):
        if self.started:
            subprocess.run([_pg("pg_ctl"), "-D", str(self.data), "-m", "immediate", "-w", "stop"],
                           capture_output=True, timeout=60)
        shutil.rmtree(self.root, ignore_errors=True)
        return False

    def _env(self, db="postgres"):
        return _clean_env({"PGHOST": str(self.sock), "PGUSER": "bedecheck", "PGDATABASE": db})

    def _sql(self, sql: str, db="postgres") -> str:
        out = subprocess.run([_pg("psql"), "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", sql],
                             env=self._env(db), capture_output=True, text=True, timeout=120)
        if out.returncode != 0:
            raise BackupError("restore_failed", "temporary database query failed")
        return out.stdout

    def prepare(self, roles: set) -> None:
        for role in sorted(roles):
            if role == "bedecheck":
                continue
            quoted = '"' + role.replace('"', '""') + '"'
            self._sql(f"DO $$BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = "
                      f"'{role.replace(chr(39), chr(39) * 2)}') THEN CREATE ROLE {quoted} NOLOGIN; "
                      f"END IF; END$$;")
        self._sql("CREATE DATABASE bede;")

    def load(self, db_file: Path, key: str) -> None:
        proc = subprocess.Popen([_pg("psql"), "-X", "-q", "-v", "ON_ERROR_STOP=1",
                                 "--single-transaction"],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=self._env("bede"))
        try:
            assert proc.stdin is not None
            try:
                campus_backup.open_backup(db_file, key, proc.stdin)
            except (BrokenPipeError, ValueError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
            if proc.wait(timeout=600) != 0:
                raise BackupError("restore_failed", "the backup did not load")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def counts(self) -> dict:
        out = subprocess.run([_pg("psql"), "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1"],
                             input=COUNT_SQL + "\n", env=self._env("bede"),
                             capture_output=True, text=True, timeout=300)
        if out.returncode != 0:
            raise BackupError("restore_failed", "count failed")
        counts = {}
        for line in out.stdout.splitlines():
            name, _, n = line.rpartition("|")
            if name:
                counts[name] = int(n)
        return counts

    def encryption_rows(self) -> tuple[bytes, bytes]:
        out = self._sql("SELECT key || '|' || encode(value, 'hex') FROM encryption_config "
                        "WHERE key IN ('device_salt', 'data_key') ORDER BY key", db="bede")
        rows = dict(line.split("|", 1) for line in out.split() if "|" in line)
        if "device_salt" not in rows or "data_key" not in rows:
            raise BackupError("restore_failed", "no data key in the backup")
        return bytes.fromhex(rows["device_salt"]), bytes.fromhex(rows["data_key"])


# ── Recording status for the parent page ────────────────────────────────────

STATES = ("incomplete", "this_computer_only", "configured")


def record_status(env: dict, *, state: str, kind: str = "", key_confirmed_at: str = "",
                  last_backup_at: str = "", last_check: str = "", attempt: str = "",
                  keep_state: bool = False) -> bool:
    """One row the parent page reads (table backup_setup_status). Holds no
    path, key, verifier or learner data. Returns False when it could not be
    written; the wizard then says so rather than claim the page is current.

    keep_state=True (confirming a key, setting up later) changes nothing about
    the last checked backup either: an earlier backup still opens with its own
    key, so the card must keep saying so.

    attempt="failed" records a backup that did not pass its check as the most
    recent attempt ONLY: the state, destination, last backup and its check
    stay those of the last backup that passed, so a failed attempt can never
    make the card claim less, or more, than the last checked backup proves
    (decision packet D2). attempt="passed" marks the attempt that produced
    last_backup_at."""
    url = owner_url(env)
    if not url or state not in STATES or attempt not in ("", "passed", "failed"):
        return False
    kind = kind if kind in ("", "this_computer", "removable", "network", "cloud_folder", "folder") else ""
    check = last_check if last_check in ("", "restore_check_passed", "decrypt_check_passed", "not_checked") else ""
    values = {
        "state": state, "setup_type": setup_type(env), "destination_kind": kind,
        "key_confirmed_at": key_confirmed_at, "last_backup_at": last_backup_at,
        "last_check": check, "attempt": attempt,
        "attempt_at": datetime.now(timezone.utc).isoformat() if attempt else "",
        "keep": "1" if keep_state or attempt == "failed" else "0",
    }
    sql = (
        "INSERT INTO backup_setup_status (key, state, setup_type, destination_kind, "
        "key_confirmed_at, last_backup_at, last_check, last_attempt_at, last_attempt_result, updated_at) "
        "VALUES ('install', :'state', :'setup_type', NULLIF(:'destination_kind', ''), "
        "NULLIF(:'key_confirmed_at', '')::timestamptz, NULLIF(:'last_backup_at', '')::timestamptz, "
        "NULLIF(:'last_check', ''), NULLIF(:'attempt_at', '')::timestamptz, NULLIF(:'attempt', ''), now()) "
        "ON CONFLICT (key) DO UPDATE SET "
        # A failed attempt leaves everything about the last checked backup as it was.
        "state = CASE WHEN :'keep' = '1' THEN backup_setup_status.state "
        "ELSE EXCLUDED.state END, setup_type = EXCLUDED.setup_type, "
        "destination_kind = CASE WHEN :'keep' = '1' "
        "THEN backup_setup_status.destination_kind ELSE EXCLUDED.destination_kind END, "
        "key_confirmed_at = COALESCE(EXCLUDED.key_confirmed_at, backup_setup_status.key_confirmed_at), "
        "last_backup_at = COALESCE(EXCLUDED.last_backup_at, backup_setup_status.last_backup_at), "
        "last_check = CASE WHEN :'keep' = '1' THEN backup_setup_status.last_check "
        "ELSE COALESCE(EXCLUDED.last_check, backup_setup_status.last_check) END, "
        "last_attempt_at = COALESCE(EXCLUDED.last_attempt_at, backup_setup_status.last_attempt_at), "
        "last_attempt_result = COALESCE(EXCLUDED.last_attempt_result, backup_setup_status.last_attempt_result), "
        "updated_at = now();"
    )
    args = [_pg("psql"), "-X", "-q", "-v", "ON_ERROR_STOP=1", url]
    for name, value in values.items():
        args += ["-v", f"{name}={value}"]
    try:
        out = subprocess.run(args, input=sql, env=_clean_env({"PGCONNECT_TIMEOUT": "10"}),
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0
