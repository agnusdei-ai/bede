"""Getting records back from a backup: the work behind the backup tool's
"Get my records back" pages (owner direction 2026-12-07).

The order, and what each step may change:

1. find      Lists the backups on a drive or folder. Reads file names, sizes and
             each file's unencrypted format header; nothing protected.
2. unlock    Opens the backup's settings file with the recovery key the adult
             types. A wrong key changes nothing.
3. check     Verifies every part against the digest the backup recorded, opens
             every part, loads the whole backup into an isolated temporary
             database inside this tool (unix socket, deleted after), checks the
             saved settings unlock it, and compares its tables and columns with
             this computer's Bede. Changes nothing on this computer.
   stage     Loads the backup again, into a NEW database beside the live one on
             this computer's database server, and checks every table's count
             matches the isolated copy. The live database is not touched.
4. replace   Only after the adult confirms, and only with Bede's app stopped
             (no other connection to either database): renames the live
             database to a kept recovery point, renames the staged database to
             the live name, and replaces MASTER_SECRET and SECRET_KEY in .env,
             keeping the previous .env beside it. Each rename is atomic.
   verify    With Bede's app started again: every table's count equals the
             checked count, the data key opens with this computer's settings,
             and Bede's app answers. A failure puts everything back.

Nothing here deletes the backup, the records that were on this computer, or
a recovery point. The only database it ever drops is its own staged copy,
before any replacement, or after an interrupted replacement was undone.

Interruption: every step is recorded in a journal (backups/.recovery.json,
no key and no learner data) before and after it runs, and every start of the
tool reads the journal and the databases that actually exist, then finishes
undoing or carries on. Between the two renames no database has the live name;
Bede's app is stopped then, and the next start puts the old one back.

The tool runs in a container and cannot stop or start Bede's app. When it
needs that, it exits with EXIT_STOP_APP or EXIT_START_APP; launch.sh does it
and starts the tool again, which carries on from the journal.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import backup_core as core
import campus_backup

EXIT_STOP_APP = 10   # launch.sh: stop Bede's app, then start this tool again
EXIT_START_APP = 11  # launch.sh: run the migrator, start Bede's app, then this tool
EXIT_READBACK = 12   # launch.sh: have Bede's app open every saved learner plan, then this tool
READBACK_NAME = ".recovery-readback.json"
READBACK_MARK = "BEDE-READBACK "
OTHERS_SETTLE_SECONDS = 15.0   # how long a just-stopped app's connections may take to close

JOURNAL_NAME = ".recovery.json"
NAME_RE = re.compile(r"^bede-backup-(?P<stamp>\d{8}-\d{6})(?:\.part01)?\.enc$")
TERMINAL = ("done", "rolled_back", "cancelled")
# The only database name this tool may drop: its own staged copy. A kept
# recovery point (_before_restore_) or a set-aside restored copy
# (_failed_restore_) never matches.
STAGED_RE = re.compile(r"^(?!.*_(?:before|failed)_restore_\d{14}$).+_restore_\d{14}$")


class RecoveryError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code        # a stable word the page turns into words
        self.detail = detail    # never a key, path or learner data


# ── 1. Finding backups ───────────────────────────────────────────────────────

@dataclass
class Candidate:
    id: str
    place: str
    folder: Path
    first: Path
    settings: Path | None
    stamp: str                  # YYYYmmdd-HHMMSS, UTC, from the file name
    files: int = 0
    size: int = 0
    problem: str = ""           # empty when it looks complete

    @property
    def when(self) -> datetime:
        return datetime.strptime(self.stamp, "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)


def _magic_ok(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(len(campus_backup.MAGIC)) == campus_backup.MAGIC
    except OSError:
        return False


def find_backups(places: list) -> list[Candidate]:
    """Every backup in each place's "Bede backups" folder and at its top
    level. `places` is [(label, Path)]. Newest first."""
    found: list[Candidate] = []
    seen: set = set()
    for label, root in places:
        for folder in (Path(root) / core.SUBFOLDER, Path(root)):
            try:
                names = sorted(p.name for p in folder.iterdir())
            except OSError:
                continue
            for name in names:
                m = NAME_RE.match(name)
                if not m:
                    continue
                first = folder / name
                real = str(first.resolve())
                if real in seen:
                    continue
                seen.add(real)
                stamp = m.group("stamp")
                settings = folder / f"bede-backup-{stamp}.settings.enc"
                c = Candidate(id=hashlib.sha256(real.encode()).hexdigest()[:12], place=label,
                              folder=folder, first=first,
                              settings=settings if settings.exists() else None, stamp=stamp)
                try:
                    parts = campus_backup.backup_parts(first)
                except ValueError:
                    parts, c.problem = [first], "part_missing"
                try:
                    c.files = len(parts) + (1 if c.settings else 0)
                    c.size = sum(p.stat().st_size for p in parts if p.exists())
                except OSError:
                    c.problem = c.problem or "unreadable"
                if not c.problem:
                    if c.settings is None:
                        c.problem = "no_settings"
                    elif not all(_magic_ok(p) for p in [*parts, c.settings]):
                        c.problem = "not_bede"
                found.append(c)
    return sorted(found, key=lambda c: c.stamp, reverse=True)


# ── 2. Unlocking ─────────────────────────────────────────────────────────────

@dataclass
class Unlocked:
    key: str
    settings: dict              # MASTER_SECRET, SECRET_KEY
    parts: list                 # [name, sha256, bytes] the backup recorded; [] if none


def unlock(c: Candidate, typed: str) -> Unlocked:
    """Raises RecoveryError('wrong_key') if the key does not open the settings
    file, or 'damaged' if it opens but is not a Bede settings file."""
    if c.settings is None:
        raise RecoveryError("no_settings")
    key = campus_backup.canonical_passphrase(typed.strip())
    sink = io.BytesIO()
    try:
        with c.settings.open("rb") as f:
            campus_backup.decrypt_stream(f, sink, key)
    except FileNotFoundError:
        raise RecoveryError("disconnected") from None
    except OSError:
        raise RecoveryError("disconnected") from None
    except ValueError:
        # AES-GCM cannot tell a wrong key from a changed file; the page says both.
        raise RecoveryError("wrong_key") from None
    lines = sink.getvalue().decode("utf-8", errors="replace").splitlines()
    if not lines or lines[0] != campus_backup.SETTINGS_MAGIC_LINE:
        raise RecoveryError("damaged", "settings magic")
    values, parts = {}, []
    for line in lines[1:]:
        name, _, value = line.partition("=")
        if name in campus_backup.SETTINGS_NAMES and value:
            values[name] = value
        elif name == "PART":
            pname, sha, size = value.split("|")
            parts.append([pname, sha, int(size)])
    if any(n not in values for n in campus_backup.SETTINGS_NAMES):
        raise RecoveryError("damaged", "settings incomplete")
    return Unlocked(key, values, parts)


# ── Databases ────────────────────────────────────────────────────────────────

SCHEMA_SQL = (
    "SELECT c.relname || '|' || a.attname || '|' || format_type(a.atttypid, a.atttypmod) "
    "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
    "JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('r','p') AND a.attnum > 0 "
    "AND NOT a.attisdropped ORDER BY 1"
)


def _schema_from(lines: list) -> dict:
    schema: dict = {}
    for line in lines:
        if line.count("|") < 2:
            continue
        table, col, typ = line.split("|", 2)
        schema.setdefault(table, {})[col] = typ
    return schema


def _counts_from(lines: list) -> dict:
    counts = {}
    for line in lines:
        name, _, n = line.rpartition("|")
        if name:
            counts[name] = int(n)
    return counts


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class LiveServer:
    """This computer's Postgres, reached as the database owner (the
    migrator's credentials from .env, as every restore already uses)."""

    def __init__(self, env: dict):
        url = core.owner_url(env)
        parts = urlsplit(url) if url else None
        if not parts or not parts.username:
            raise RecoveryError("no_owner", "MIGRATOR_DATABASE_URL missing")
        self.live = os.environ.get("BEDE_LIVE_PGDATABASE") or (parts.path.lstrip("/") or "bede")
        self.base = {
            "PGHOST": os.environ.get("BEDE_LIVE_PGHOST", parts.hostname or "db"),
            "PGPORT": os.environ.get("BEDE_LIVE_PGPORT", str(parts.port or 5432)),
            "PGUSER": unquote(parts.username),
            "PGPASSWORD": unquote(parts.password or ""),
            "PGCONNECT_TIMEOUT": "10",
        }

    def conn(self, db: str) -> dict:
        return {**self.base, "PGDATABASE": db}

    def sql(self, sql: str, db: str = "postgres", *, timeout: int = 120) -> list:
        out = subprocess.run([core._pg("psql"), "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1"],
                             input=sql + "\n", env=core._clean_env(self.conn(db)),
                             capture_output=True, text=True, timeout=timeout)
        if out.returncode != 0:
            err = out.stderr.lower()
            if "could not connect" in err or "connection refused" in err or "no such file" in err \
                    or "connection to server" in err \
                    or "could not translate host" in err or "timeout" in err:
                raise RecoveryError("database_unreachable", "connect")
            raise RecoveryError("database_error", "query failed")
        return [l for l in out.stdout.splitlines() if l]

    def reachable(self) -> bool:
        try:
            return self.sql("SELECT 1") == ["1"]
        except (RecoveryError, OSError, subprocess.SubprocessError):
            return False

    def exists(self, name: str) -> bool:
        return bool(self.sql(f"SELECT 1 FROM pg_database WHERE datname = '{name}'"))

    def schema(self, db: str) -> dict:
        return _schema_from(self.sql(SCHEMA_SQL, db))

    def counts(self, db: str) -> dict:
        return _counts_from(self.sql(core.COUNT_SQL, db, timeout=600))

    def roles(self) -> set:
        return set(self.sql("SELECT rolname FROM pg_roles"))

    def others(self, names: list, *, settle: float | None = None) -> int:
        """Client connections to these databases, other than this one. Only
        client backends count: Postgres's own background workers are not
        Bede. A connection from an app that has just stopped can stay listed
        for a moment, so this waits up to `settle` seconds for them to go
        before answering (a running app keeps its connections and is still
        counted)."""
        quoted = ", ".join(f"'{n}'" for n in names)
        query = (f"SELECT count(*) FROM pg_stat_activity WHERE datname IN ({quoted}) "
                 "AND pid <> pg_backend_pid() AND backend_type = 'client backend'")
        wait = OTHERS_SETTLE_SECONDS if settle is None else settle
        deadline = time.monotonic() + wait
        while True:
            n = int(self.sql(query)[0])
            if n == 0 or time.monotonic() >= deadline:
                return n
            time.sleep(0.5)

    def owner_of(self, db: str) -> str:
        return self.sql(f"SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '{db}'")[0]

    def rename(self, old: str, new: str) -> None:
        self.sql(f"ALTER DATABASE {_ident(old)} RENAME TO {_ident(new)}")

    def drop_staged(self, name: str) -> None:
        """Only ever the tool's own staged copy (its name says so)."""
        if not STAGED_RE.match(name):
            raise RecoveryError("refused", "not a staged database")
        self.sql(f"DROP DATABASE IF EXISTS {_ident(name)} WITH (FORCE)")


# ── 3. Checking ──────────────────────────────────────────────────────────────

@dataclass
class Step:
    code: str
    passed: bool
    detail: str = ""


@dataclass
class CheckResult:
    steps: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    schema: dict = field(default_factory=dict)
    size_bytes: int = 0
    missing_tables: list = field(default_factory=list)   # in this Bede, not in the backup
    failure: str = ""

    @property
    def passed(self) -> bool:
        return not self.failure and all(s.passed for s in self.steps)


def compatibility(backup: dict, live: dict) -> tuple[list, list]:
    """(problems, missing_tables). A backup is refused if it has a table this
    Bede does not know, or a table whose columns differ from this Bede's: it
    is from a different version, and nothing here converts it. Tables this
    Bede has that the backup lacks (a newer Bede than the backup) are listed:
    the migrator creates them empty, and the review page says so."""
    problems = []
    for table in sorted(backup):
        if table not in live:
            problems.append(f"table {table} is not in this version of Bede")
        elif backup[table] != live[table]:
            problems.append(f"table {table} has different columns")
    return problems, sorted(set(live) - set(backup))


class _IsolatedPostgres(core._TemporaryPostgres):
    def schema(self) -> dict:
        return _schema_from(self._sql(SCHEMA_SQL, db="bede").splitlines())

    def size(self) -> int:
        return int(self._sql("SELECT pg_database_size('bede')").strip() or 0)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(core.READ_CHUNK):
            h.update(block)
    return h.hexdigest()


def check(c: Candidate, u: Unlocked, *, live_schema: dict | None, workdir: Path | None) -> CheckResult:
    r = CheckResult()

    # The parts, against the digests the backup recorded when it was made.
    try:
        parts = campus_backup.backup_parts(c.first)
    except ValueError:
        r.failure = "part_missing"
        return r
    except OSError:
        r.failure = "disconnected"
        return r
    if u.parts:
        try:
            ok = ([p.name for p in parts] == [n for n, _, _ in u.parts]
                  and all(_sha256(p) == sha for p, (_, sha, _) in zip(parts, u.parts)))
        except OSError:
            r.failure = "disconnected"
            return r
        r.steps.append(Step("digests", ok))
        if not ok:
            r.failure = "damaged"
            return r
    else:
        r.steps.append(Step("digests", True, "not recorded"))

    # Every part opens with the key, and the compressed data is complete.
    sink = core._CountingSink()
    try:
        campus_backup.open_backup(c.first, u.key, sink)
    except OSError:
        r.failure = "disconnected"
        return r
    except ValueError:
        r.steps.append(Step("opened", False))
        r.failure = "damaged"
        return r
    r.steps.append(Step("opened", True))

    # The whole backup in an isolated temporary database.
    try:
        with _IsolatedPostgres(workdir) as pg:
            try:
                pg.prepare(sink.roles)
                pg.load(c.first, u.key)
                r.counts = pg.counts()
                r.schema = pg.schema()
                r.size_bytes = pg.size()
            except core.BackupError:
                r.steps.append(Step("loaded", False))
                r.failure = "no_room_here" if _low_space(workdir) else "damaged"
                return r
            r.steps.append(Step("loaded", True, f"{len(r.counts)} kinds of record, {sum(r.counts.values())} entries in all"))
            try:
                salt, wrapped = pg.encryption_rows()
                core.data_key_opens(u.settings["MASTER_SECRET"], salt, wrapped)
                r.steps.append(Step("readable", True))
            except (core.BackupError, ValueError):
                r.steps.append(Step("readable", False))
                r.failure = "unreadable"
                return r
    except core.BackupError:
        r.failure = "no_room_here" if _low_space(workdir) else "check_unavailable"
        return r

    # Against this computer's Bede.
    if live_schema is None:
        r.steps.append(Step("compatible", False, "this computer's database is not running"))
        r.failure = "database_unreachable"
        return r
    problems, r.missing_tables = compatibility(r.schema, live_schema)
    r.steps.append(Step("compatible", not problems, "; ".join(problems[:3])))
    if problems:
        r.failure = "incompatible"
    return r


def _low_space(workdir: Path | None) -> bool:
    try:
        return shutil.disk_usage(workdir or "/tmp").free < 64 * 1024 * 1024
    except OSError:
        return False


# ── The journal ──────────────────────────────────────────────────────────────

def journal_path(bede_dir: Path) -> Path:
    return bede_dir / "backups" / JOURNAL_NAME


def load_journal(bede_dir: Path) -> dict:
    try:
        data = json.loads(journal_path(bede_dir).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_journal(bede_dir: Path, data: dict) -> None:
    """Written whole, fsynced, then renamed into place: a reader sees either
    the previous journal or this one."""
    path = journal_path(bede_dir)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(JOURNAL_NAME + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    dirfd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)


def archive_journal(bede_dir: Path) -> None:
    j = load_journal(bede_dir)
    if not j:
        return
    path = journal_path(bede_dir)
    os.replace(path, path.with_name(f".recovery-{j.get('id', 'old')}.json"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── Staging ──────────────────────────────────────────────────────────────────

class _GrantFilter:
    """Leaves out grant, revoke and default-privilege lines naming a role this
    server does not have, as scripts/db_restore.sh does; table data passes
    through untouched."""

    def __init__(self, out, roles: set):
        self.out, self.roles, self.buf, self.in_copy = out, roles | {"PUBLIC"}, b"", False

    def write(self, data: bytes) -> int:
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        for raw in lines:
            self._line(raw)
        return len(data)

    def _line(self, raw: bytes) -> None:
        line = raw.decode("utf-8", errors="surrogateescape")
        if self.in_copy:
            if line == "\\.":
                self.in_copy = False
        elif line.startswith("COPY ") and line.endswith("FROM stdin;"):
            self.in_copy = True
        elif line.startswith(("GRANT ", "REVOKE ", "ALTER DEFAULT PRIVILEGES ")):
            for m in core._CountingSink.ROLE.finditer(line):
                role = m.group(1)
                role = role[1:-1].replace('""', '"') if role.startswith('"') else role
                if role not in self.roles and role.upper() != "PUBLIC":
                    return
        self.out.write(raw + b"\n")

    def close(self) -> None:
        if self.buf:
            self._line(self.buf)


def free_bytes_on_server() -> int | None:
    """Free space where Bede's database keeps its files, measured by
    launch.sh when the tool starts. None when it could not be measured."""
    value = os.environ.get("BEDE_DB_FREE_BYTES", "").strip()
    return int(value) if value.isdigit() else None


# Space rules (decision packet G5). On a Mac the tool's temporary check copy,
# the staged copy and the live database all live on Docker Desktop's one disk,
# so filling it could stop the live database. The free space is therefore
# required to be KNOWN and large enough before anything is copied while the
# live database is running. Nothing is ever deleted to make room.
SPACE_MARGIN = 512 * 1024 * 1024   # left free for the live database's own writes
CHECK_EXPANSION = 4                 # restored size per byte of backup file, an over-estimate


def room_needed(size_bytes: int) -> int:
    return int(max(size_bytes, 32 * 1024 * 1024) * 1.5)


def room_for_check(backup_bytes: int) -> int:
    """Before the isolated check: its copy and, later, the staged copy."""
    estimate = max(backup_bytes * CHECK_EXPANSION, 32 * 1024 * 1024)
    return 2 * int(estimate * 1.5) + SPACE_MARGIN


def ensure_room(need: int) -> None:
    free = free_bytes_on_server()
    if free is None:
        raise RecoveryError("space_unknown")
    if free < need:
        raise RecoveryError("no_room_server", str(need))


def stage(bede_dir: Path, server: LiveServer, c: Candidate, u: Unlocked, r: CheckResult, *,
          load_hook=None) -> dict:
    """Loads the backup into a new database beside the live one and checks
    it. The live database is not touched; on any failure the staged copy is
    dropped and nothing else has changed."""
    ensure_room(room_needed(r.size_bytes) + SPACE_MARGIN)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    names = {
        "live": server.live,
        "staged": f"{server.live}_restore_{stamp}",
        "before": f"{server.live}_before_restore_{stamp}",
        "failed": f"{server.live}_failed_restore_{stamp}",
    }
    journal = {"id": stamp, "state": "staging", "started_at": _now(), "names": names,
               "backup": {"stamp": c.stamp, "place": c.place, "name": c.first.name},
               "counts": r.counts, "missing_tables": r.missing_tables,
               "env_before": f".env.before-restore-{stamp}"}
    save_journal(bede_dir, journal)
    try:
        owner = server.owner_of(server.live)
        server.sql(f"CREATE DATABASE {_ident(names['staged'])} OWNER {_ident(owner)} "
                   "TEMPLATE template0 ENCODING 'UTF8'")
        roles = server.roles()
        proc = subprocess.Popen([core._pg("psql"), "-X", "-q", "-v", "ON_ERROR_STOP=1",
                                 "--single-transaction"],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                env=core._clean_env(server.conn(names["staged"])))
        try:
            assert proc.stdin is not None
            filt = _GrantFilter(proc.stdin, roles)
            try:
                if load_hook:
                    load_hook()
                campus_backup.open_backup(c.first, u.key, filt)
                filt.close()
            except (BrokenPipeError, ValueError):
                pass
            except OSError:
                raise RecoveryError("disconnected") from None
            finally:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
            if proc.wait(timeout=3600) != 0:
                raise RecoveryError("stage_failed", "load")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if server.counts(names["staged"]) != r.counts:
            raise RecoveryError("stage_failed", "counts")
    except BaseException:
        try:
            server.drop_staged(names["staged"])
        except Exception:
            pass
        journal["state"] = "cancelled"
        journal["outcome"] = "stage_failed"
        save_journal(bede_dir, journal)
        raise
    journal["state"] = "staged"
    save_journal(bede_dir, journal)
    _write_private(bede_dir / "backups" / f".recovery-settings-{stamp}",
                   "\n".join(f"{n}={u.settings[n]}" for n in campus_backup.SETTINGS_NAMES) + "\n")
    return journal


def cancel(bede_dir: Path, server: LiveServer, outcome: str = "cancelled") -> None:
    j = load_journal(bede_dir)
    if j.get("state") not in ("staging", "staged"):
        return
    server.drop_staged(j["names"]["staged"])
    _forget_staged_settings(bede_dir, j)
    j["state"], j["outcome"] = "cancelled", outcome
    save_journal(bede_dir, j)


def confirm(bede_dir: Path) -> None:
    j = load_journal(bede_dir)
    if j.get("state") != "staged":
        raise RecoveryError("not_ready")
    j["state"], j["confirmed_at"] = "confirmed", _now()
    save_journal(bede_dir, j)


# ── 4. Replacing, verifying, putting back ───────────────────────────────────

def _env_lines_with(settings: dict, current: str) -> str:
    kept = [l for l in current.splitlines() if l.split("=", 1)[0].strip() not in campus_backup.SETTINGS_NAMES]
    kept += [f"{n}={settings[n]}" for n in campus_backup.SETTINGS_NAMES]
    return "\n".join(kept) + "\n"


def _fsync_dir(folder: Path) -> None:
    """A rename or a new file is durable only once its folder is synced
    (decision packet D1). This orders the writes; it does not by itself make
    the whole sequence safe against a power cut, which is not tested."""
    dirfd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)


def _write_private(path: Path, text: str, *, before_rename=None) -> None:
    tmp = path.with_name(path.name + ".recovery-tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if before_rename:
        before_rename()
    os.replace(tmp, path)
    _fsync_dir(path.parent)


def _create_private_once(path: Path, text: str) -> None:
    """A recovery point that is never overwritten: a new name per attempt."""
    if path.exists():
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    _fsync_dir(path.parent)


# The two settings the restored records need are kept from staging until the
# replacement (in backups/.recovery-settings-<id>, permissions 600): the key is
# not kept, so the restarted tool cannot reopen the backup. Same protection as
# .env, which holds them in the same form. Removed on replace, undo or cancel.


def _staged_settings(bede_dir: Path, j: dict) -> dict:
    return core.read_env(bede_dir / "backups" / f".recovery-settings-{j['id']}")


def _forget_staged_settings(bede_dir: Path, j: dict) -> None:
    (bede_dir / "backups" / f".recovery-settings-{j['id']}").unlink(missing_ok=True)


def replace(bede_dir: Path, server: LiveServer, *, between_hook=None, after_swap_hook=None,
            settings_hook=None, undo_hook=None) -> None:
    """Bede's app must be stopped. Renames, then settings; journal first.
    Every table's count is compared with the checked backup right after the
    swap, while nothing else can write (the app writes as it starts); a
    mismatch puts the old records back at once."""
    j = load_journal(bede_dir)
    if j.get("state") != "confirmed":
        raise RecoveryError("not_ready")
    n = j["names"]
    if server.others([n["live"], n["staged"]]):
        raise RecoveryError("still_running")
    if not server.exists(n["staged"]):
        raise RecoveryError("stage_failed", "staged copy gone")
    settings = _staged_settings(bede_dir, j)
    if any(k not in settings for k in campus_backup.SETTINGS_NAMES):
        raise RecoveryError("stage_failed", "settings gone")
    env_path = bede_dir / ".env"
    before_env = bede_dir / j["env_before"]

    # The recovery point for .env first (never overwritten: a new name per attempt).
    _create_private_once(before_env, env_path.read_text() if env_path.exists() else "")

    j["state"] = "swapping"
    save_journal(bede_dir, j)
    server.rename(n["live"], n["before"])          # the recovery point
    if between_hook:
        between_hook()
    server.rename(n["staged"], n["live"])
    if after_swap_hook:
        after_swap_hook()
    live_counts = server.counts(n["live"])
    counts_ok = all(live_counts.get(t) == c for t, c in j["counts"].items())
    j["verification"] = [Step("counts", counts_ok, f"{len(j['counts'])} tables").__dict__]
    if not counts_ok:
        j["state"], j["outcome"] = "rollback_needed", "verify_failed"
        save_journal(bede_dir, j)
        undo(bede_dir, server, between_hook=undo_hook)
        return
    current = env_path.read_text() if env_path.exists() else ""
    _write_private(env_path, _env_lines_with(settings, current), before_rename=settings_hook)
    j["state"], j["replaced_at"] = "replaced", _now()
    save_journal(bede_dir, j)
    _forget_staged_settings(bede_dir, j)


def _restore_env(bede_dir: Path, j: dict) -> None:
    before_env = bede_dir / j["env_before"]
    if before_env.exists():
        _write_private(bede_dir / ".env", before_env.read_text())


def undo(bede_dir: Path, server: LiveServer, *, between_hook=None) -> None:
    """Puts the records that were on this computer back under the live name,
    whatever point an interruption or failure left things at. Bede's app must
    be stopped. Keeps the restored copy (as `failed`) if it had replaced them.
    It decides from the databases that exist, so running it again after it
    was itself interrupted finishes it (decision packet T3)."""
    j = load_journal(bede_dir)
    n = j["names"]
    if server.others([n["live"], n["before"], n["staged"]]):
        raise RecoveryError("still_running")
    live, before, staged = (server.exists(n["live"]), server.exists(n["before"]),
                            server.exists(n["staged"]))
    if before:
        if live:
            server.rename(n["live"], n["failed"])
        if between_hook:
            between_hook()
        server.rename(n["before"], n["live"])
    if staged:
        server.drop_staged(n["staged"])
    _restore_env(bede_dir, j)
    # A settings write cut short leaves its temporary file: never kept (T2).
    (bede_dir / ".env.recovery-tmp").unlink(missing_ok=True)
    _forget_staged_settings(bede_dir, j)
    j["state"], j["outcome"], j["undone_at"] = "rolled_back", j.get("outcome") or "interrupted", _now()
    j["needs_start"] = True
    save_journal(bede_dir, j)


@dataclass
class Verification:
    steps: list = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.steps) and all(s.passed for s in self.steps)


def app_answers(url: str, *, wait: float = 90.0) -> bool:
    deadline = time.monotonic() + wait
    while True:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 (Bede's own app)
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(2)


def readback_path(bede_dir: Path) -> Path:
    return bede_dir / "backups" / READBACK_NAME


def read_readback(bede_dir: Path) -> dict | None:
    """What Bede's app reported when it opened every saved learner plan
    (homeschool-api/scripts/recovery_readback.py, run by launch.sh), or None
    when there is no report."""
    try:
        lines = readback_path(bede_dir).read_text().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if line.startswith(READBACK_MARK):
            try:
                data = json.loads(line[len(READBACK_MARK):])
            except ValueError:
                return None
            return data if isinstance(data, dict) else None
    return None


def records_step(bede_dir: Path, j: dict) -> Step:
    """Every learner plan in the checked backup was opened by Bede's own app.
    An empty backup (no plans) passes only when the app reports none and no
    failure: it is verified, and the result page says it held no learner
    records (decision packet, "Empty backup")."""
    expected = int((j.get("counts") or {}).get("student_configs", 0))
    rb = read_readback(bede_dir)
    if rb is None or rb.get("error"):
        return Step("records", False, "Bede's app did not report")
    ok = rb.get("failed") == 0 and rb.get("plans") == expected and rb.get("opened") == expected
    return Step("records", ok, "none in this backup" if expected == 0 and ok
                else f"{rb.get('opened', 0)} of {expected}")


def verify(bede_dir: Path, server: LiveServer, env: dict) -> Verification:
    """With Bede's app running on the restored records."""
    j = load_journal(bede_dir)
    v = Verification()
    v.steps = [Step(**s) for s in j.get("verification", [])]     # the counts, from the swap
    try:
        salt_hex = server.sql("SELECT encode(value, 'hex') FROM encryption_config WHERE key = 'device_salt'",
                              j["names"]["live"])
        key_hex = server.sql("SELECT encode(value, 'hex') FROM encryption_config WHERE key = 'data_key'",
                             j["names"]["live"])
        try:
            core.data_key_opens(env.get("MASTER_SECRET", ""), bytes.fromhex(salt_hex[0]), bytes.fromhex(key_hex[0]))
            v.steps.append(Step("readable", True))
        except (ValueError, IndexError):
            v.steps.append(Step("readable", False))
    except RecoveryError:
        v.steps.append(Step("readable", False, "database did not answer"))
    url = os.environ.get("BEDE_API_HEALTH_URL", "http://api:8000/health")
    if url:
        v.steps.append(Step("app", app_answers(url, wait=float(os.environ.get("BEDE_API_WAIT", "90")))))
    else:
        v.steps.append(Step("app", True, "not checked"))
    v.steps.append(records_step(bede_dir, j))
    return v


# ── What to do when the tool starts ─────────────────────────────────────────

def on_start(bede_dir: Path, env: dict, *, resumed: bool) -> int | None:
    """Carries an unfinished recovery forward from the journal and the
    databases that exist. Returns an exit code when launch.sh must stop or
    start Bede's app first, None when the pages can be shown."""
    j = load_journal(bede_dir)
    state = j.get("state")
    if not state:
        return None
    if state in TERMINAL:
        if not resumed or not j.get("needs_start"):
            if not resumed:
                archive_journal(bede_dir)
            return None
        if j.get("needs_start") and not j.get("start_requested"):
            j["start_requested"] = True
            save_journal(bede_dir, j)
            return EXIT_START_APP
        return None
    server = LiveServer(env)
    if state in ("staging", "staged"):
        # Stopped before anything changed: the staged copy is the tool's own.
        cancel(bede_dir, server, "stopped_before_change")
        return None
    if state in ("confirmed", "swapping", "rollback_needed"):
        try:
            if server.others([j["names"]["live"], j["names"]["staged"], j["names"]["before"]]):
                if j.get("stop_requested", 0) >= 2:
                    raise RecoveryError("still_running")
                j["stop_requested"] = j.get("stop_requested", 0) + 1
                save_journal(bede_dir, j)
                return EXIT_STOP_APP
            if state == "confirmed":
                replace(bede_dir, server)
            else:
                undo(bede_dir, server)
        except RecoveryError as exc:
            if exc.code == "still_running":
                j = load_journal(bede_dir)
                j["outcome"] = "still_running"
                save_journal(bede_dir, j)
                return None
            raise
        j = load_journal(bede_dir)
        j["start_requested"] = True
        save_journal(bede_dir, j)
        return EXIT_START_APP
    if state == "replaced":
        if not j.get("start_requested"):
            j["start_requested"] = True
            save_journal(bede_dir, j)
            return EXIT_START_APP
        if not j.get("readback_requested"):
            # Bede's own app, running on the restored records, opens every
            # saved learner plan before anything is called "back" (D3).
            readback_path(bede_dir).unlink(missing_ok=True)
            j["readback_requested"] = True
            save_journal(bede_dir, j)
            return EXIT_READBACK
        v = verify(bede_dir, server, core.read_env(bede_dir / ".env"))
        j = load_journal(bede_dir)
        j["verification"] = [s.__dict__ for s in v.steps]
        if v.passed:
            j["state"], j["outcome"], j["done_at"] = "done", "restored", _now()
            save_journal(bede_dir, j)
            return None
        j["state"], j["outcome"] = "rollback_needed", "verify_failed"
        j["stop_requested"] = 0
        j["start_requested"] = False
        save_journal(bede_dir, j)
        return EXIT_STOP_APP
    return None
