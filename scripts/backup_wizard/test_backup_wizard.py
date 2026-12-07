"""Backup setup: the four pages, the recovery key, destinations, the backup
and its checks, all against a temporary local Postgres with Bede's real schema
(made by core.db_migrate) and sample learners stored through Bede's own
encryption code. Destinations are temporary folders. Nothing here uses real
records, a real drive or the network.

The database tests need Postgres 16's programs (initdb, pg_ctl, pg_dump,
psql), asyncpg, and a user other than root (initdb refuses root). Without
them they are skipped, and BEDE_REQUIRE_BACKUP_PG=1 turns that skip into a
failure, as CI sets it.
"""
from __future__ import annotations

import errno
import http.client
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
API = REPO / "homeschool-api"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import backup_core as core  # noqa: E402
import campus_backup  # noqa: E402
import recovery_key  # noqa: E402
import wizard  # noqa: E402

SAMPLE_NAMES = ("Sample Learner One", "Sample Learner Two")
SAMPLE_CONTENT = "SAMPLE-LEARNER-CONTENT-7Q"


def _pg_bin() -> Path | None:
    for candidate in (os.environ.get("BEDE_PG_BIN"), "/usr/lib/postgresql/16/bin"):
        if candidate and (Path(candidate) / "initdb").exists():
            return Path(candidate)
    found = shutil.which("initdb")
    return Path(found).parent if found else None


def _db_unavailable() -> str:
    if os.geteuid() == 0:
        return "Postgres's initdb refuses to run as root"
    if _pg_bin() is None:
        return "Postgres 16 programs are not installed"
    try:
        import asyncpg  # noqa: F401
    except ImportError:
        return "asyncpg is not installed"
    return ""


_why = _db_unavailable()
if _why and os.environ.get("BEDE_REQUIRE_BACKUP_PG") == "1":
    raise RuntimeError(f"BEDE_REQUIRE_BACKUP_PG=1 but {_why}")
needs_db = pytest.mark.skipif(bool(_why), reason=_why or "ok")


# ── A live database like a family's, made with Bede's own code ──────────────

SEED = f"""
import asyncio, os
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from core import encryption
from core.database import StudentConfig
async def main():
    eng = create_async_engine(os.environ["DATABASE_URL"])
    make = async_sessionmaker(eng, expire_on_commit=False)
    async with make() as db:
        await encryption.initialize_encryption(os.environ["MASTER_SECRET"], db)
    async with make() as db:
        for name in {SAMPLE_NAMES!r}:
            db.add(StudentConfig(student_name=name, config_enc=encryption.encrypt_json(
                {{"grade": "3", "note": "{SAMPLE_CONTENT}"}},
                aad=encryption.aad_for("student_configs", "config_enc", name))))
        await db.commit()
    await eng.dispose()
asyncio.run(main())
"""


@pytest.fixture(scope="session")
def live(tmp_path_factory):
    if _why:
        pytest.skip(_why)
    bin_dir = _pg_bin()
    root = tmp_path_factory.mktemp("live-pg")
    data, sock = root / "data", root / "sock"
    sock.mkdir()
    owner_pw = secrets.token_hex(12)
    (root / "pw").write_text(owner_pw)
    subprocess.run([bin_dir / "initdb", "-D", data, "-U", "sage", "--pwfile", root / "pw",
                    "--auth-local=trust", "--auth-host=scram-sha-256", "--no-instructions"],
                   check=True, capture_output=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    subprocess.run([bin_dir / "pg_ctl", "start", "-D", data, "-w", "-l", root / "log", "-o",
                    f"-c listen_addresses=127.0.0.1 -p {port} -k {sock}"], check=True, capture_output=True)
    subprocess.run([bin_dir / "psql", "-h", sock, "-p", str(port), "-U", "sage", "-d", "postgres",
                    "-c", "CREATE DATABASE bede"], check=True, capture_output=True)
    owner_url = f"postgresql+asyncpg://sage:{owner_pw}@127.0.0.1:{port}/bede"
    env = {
        "MASTER_SECRET": secrets.token_hex(32),
        "SECRET_KEY": secrets.token_hex(32),
        "BEDE_APP_DB_PASSWORD": secrets.token_hex(16),
        "BEDE_BACKUP_DB_PASSWORD": secrets.token_hex(16),
        "MIGRATOR_DATABASE_URL": owner_url,
        "COMPOSE_PROFILES": "local-db",
    }
    run_env = {**os.environ, "DATABASE_URL": owner_url, **env}
    subprocess.run([sys.executable, "-m", "core.db_migrate"], cwd=API, env=run_env,
                   check=True, capture_output=True)
    subprocess.run([sys.executable, "-c", SEED], cwd=API, env=run_env, check=True, capture_output=True)
    old = {k: os.environ.get(k) for k in ("BEDE_LIVE_PGHOST", "BEDE_LIVE_PGPORT", "BEDE_PG_BIN")}
    os.environ.update({"BEDE_LIVE_PGHOST": "127.0.0.1", "BEDE_LIVE_PGPORT": str(port),
                       "BEDE_PG_BIN": str(bin_dir)})
    core.PG_BIN = str(bin_dir)
    info = {"env": env, "port": port, "sock": sock, "bin": bin_dir, "owner_pw": owner_pw}
    yield info
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    subprocess.run([bin_dir / "pg_ctl", "-D", data, "-m", "immediate", "-w", "stop"], capture_output=True)


def _owner_sql(live, sql: str) -> str:
    out = subprocess.run([live["bin"] / "psql", "-X", "-A", "-t", "-h", live["sock"], "-p", str(live["port"]),
                          "-U", "sage", "-d", "bede", "-c", sql], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def _live_fingerprint(live) -> str:
    """Every row of every table, as the owner sees it: equal before and after
    means the live database was not changed."""
    out = subprocess.run([live["bin"] / "pg_dump", "-h", str(live["sock"]), "-p", str(live["port"]),
                          "-U", "sage", "-d", "bede", "--data-only", "--exclude-table=backup_setup_status"],
                         capture_output=True, check=True)
    import hashlib
    # pg_dump 16.10 and later writes a random \\restrict token into every
    # dump; it is not data.
    lines = [l for l in out.stdout.splitlines() if not l.startswith((b"\\restrict ", b"\\unrestrict "))]
    return hashlib.sha256(b"\n".join(lines)).hexdigest()


# ── Driving the wizard ───────────────────────────────────────────────────────

class Wizard:
    def __init__(self, bede_dir: Path, env: dict, destinations: list):
        wizard.BEDE_DIR = bede_dir
        wizard.reset(env=env, destinations=destinations)
        wizard._exit["code"] = wizard.EXIT_LATER
        self.log = io.StringIO()
        self._stderr = sys.stderr
        sys.stderr = self.log
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), wizard.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        sys.stderr = self._stderr

    def get(self, path, host="localhost"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        c.request("GET", path, headers={"Host": host})
        r = c.getresponse()
        return r.status, r.getheader("Location"), r.read().decode("utf-8", "replace")

    def post(self, path, fields=None, token=True, host="localhost"):
        data = dict(fields or {})
        if token:
            data["t"] = wizard._TOKEN
        body = urlencode(data)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        c.request("POST", path, body=body, headers={
            "Host": host, "Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        return r.status, r.getheader("Location"), r.read().decode("utf-8", "replace")

    def follow(self, status, location, body):
        if status == 303:
            return self.get(location)
        return status, location, body

    def confirm_key(self):
        self.post("/start")
        parts = recovery_key.groups(wizard.S["key"])
        a, b = wizard.S["positions"]
        return self.post("/key/check", {f"g{a}": parts[a - 1].lower(), f"g{b}": " " + parts[b - 1] + " "})


@pytest.fixture
def bede_dir(tmp_path):
    d = tmp_path / "bede"
    d.mkdir()
    return d


@pytest.fixture
def dest(tmp_path):
    d = tmp_path / "usb"
    d.mkdir()
    return core.Destination("d1", "removable", "BACKUP DRIVE", str(d), False)


def _local(bede_dir):
    return core.parse_destinations("", bede_dir)[0]


@pytest.fixture
def run(bede_dir, dest):
    made = []

    def start(env=None, destinations=None):
        w = Wizard(bede_dir, env if env is not None else {}, destinations or [_local(bede_dir), dest])
        made.append(w)
        return w
    yield start
    for w in made:
        w.close()


# ── 1. The recovery key ──────────────────────────────────────────────────────

def test_a_key_is_random_canonical_and_opens_backups_through_the_existing_tool():
    keys = {recovery_key.generate() for _ in range(50)}
    assert len(keys) == 50
    key = keys.pop()
    assert re.fullmatch(r"BEDE(-[0-9A-HJKMNP-TV-Z]{5}){5}", key)
    assert recovery_key.normalize(key.lower().replace("-", " ")) == key
    assert recovery_key.normalize(key.replace("0", "O").replace("1", "I")) == key
    assert recovery_key.normalize(key[:-1]) is None
    # The written key is the passphrase campus_backup.py already reads.
    assert campus_backup.canonical_passphrase(key.lower()) == key
    src, out = io.BytesIO(b"select 1;\n"), io.BytesIO()
    campus_backup.encrypt_stream(src, out, key)
    back = io.BytesIO()
    campus_backup.decrypt_stream(io.BytesIO(out.getvalue()), back, key)
    assert back.getvalue() == b"select 1;\n"


def test_an_existing_passphrase_is_used_exactly_as_before():
    legacy = "correct horse battery staple, our campus phrase"
    assert campus_backup.canonical_passphrase(legacy) == legacy
    # A passphrase that only happens to be 25 base32 letters, with no BEDE
    # prefix, is not rewritten either.
    plain = "7K2QM9XW4DR8HTN3CJVAPE6YB"
    assert campus_backup.canonical_passphrase(plain) == plain


def test_the_verifier_tells_the_confirmed_key_from_any_other():
    key = recovery_key.generate()
    stored = recovery_key.verifier(key)
    assert recovery_key.matches(key, stored)
    assert not recovery_key.matches(recovery_key.generate(), stored)
    assert key not in json.dumps(stored)


# ── 2. Pages, navigation and resume ──────────────────────────────────────────

def test_the_introduction_offers_set_up_and_later(run):
    w = run()
    status, _, body = w.get("/")
    assert status == 200
    assert "Set up backups" in body and "Set up later" in body
    assert "Step 1 of 4" in body


def test_set_up_later_leaves_a_visible_incomplete_status(run, bede_dir):
    w = run()
    status, loc, body = w.follow(*w.post("/later"))
    assert "Backup setup incomplete" in body
    assert "parent page" in body
    assert wizard._exit["code"] == wizard.EXIT_LATER
    saved = json.loads((bede_dir / "backups" / wizard.STATE_NAME).read_text())
    assert saved["deferred_at"]
    # The next run shows it on the first page too.
    w2 = run()
    assert "Backup setup incomplete" in w2.get("/")[2]


def test_school_installs_say_administrator(run):
    w = run(env={"BEDE_LOCATION_ID": "sample-campus"})
    assert "administrator page" in w.follow(*w.post("/later"))[2]


def test_back_and_continue_never_change_the_key(run):
    w = run()
    w.post("/start")
    key, positions = wizard.S["key"], wizard.S["positions"]
    shown = w.get("/key")[2].replace("</span> <span>", "-").replace("<span>", "").replace("</span>", "")
    assert key.lower() in shown and key not in shown   # shown in lowercase, no capitals
    w.get("/")                      # Back to the introduction
    w.post("/start")                # Set up backups again
    w.post("/key/next")             # Continue
    w.get("/key")                   # Show the key again
    assert wizard.S["key"] == key and wizard.S["positions"] == positions


def test_a_wrong_part_is_refused_and_can_be_corrected(run):
    w = run()
    w.post("/start")
    key = wizard.S["key"]
    a, b = wizard.S["positions"]
    parts = recovery_key.groups(key)
    wrong = "ZZZZZ" if parts[b - 1] != "ZZZZZ" else "YYYYY"
    status, _, body = w.post("/key/check", {f"g{a}": parts[a - 1], f"g{b}": wrong})
    assert status == 422
    assert f"Part {b} does not match" in body
    assert 'role="alert"' in body and "Show the key again" in body
    assert wizard.S.get("key_confirmed_at") is None and wizard.S["key"] == key
    status, loc, _ = w.post("/key/check", {f"g{a}": parts[a - 1], f"g{b}": parts[b - 1]})
    assert status == 303 and loc == "/destination"
    assert wizard.S["key_confirmed_at"] and wizard.S["key"] == key


def test_saving_or_printing_proves_nothing_until_parts_are_typed(run):
    w = run()
    w.post("/start")
    status, _, text = w.get(f"/key.txt?t={wizard._TOKEN}")
    assert status == 200 and wizard.S["key"].lower() in text
    # Pressing Save or Print (or cancelling either) does not confirm the key.
    assert wizard.S.get("key_confirmed_at") is None
    status, loc, _ = w.get("/destination")
    assert status == 303 and loc == "/"
    # The file is not handed out without the page's own token.
    assert w.get("/key.txt")[0] == 404


def test_an_unconfirmed_key_is_never_reused_after_an_interruption(run, bede_dir):
    w = run()
    w.post("/start")
    first = wizard.S["key"]
    w.close()
    saved = (bede_dir / "backups" / wizard.STATE_NAME).read_text()
    assert first not in saved and first.split("-", 1)[1] not in saved
    w2 = run()
    w2.post("/start")
    assert wizard.S["key"] != first
    assert "This is a new key" in w2.get("/key")[2]


def test_after_confirming_a_resumed_run_asks_for_the_same_key(run, live, bede_dir, dest):
    w = run(env=live["env"])
    w.confirm_key()
    key = wizard.S["key"]
    w.close()
    w2 = run(env=live["env"])
    assert wizard.S.get("key") is None
    body = w2.get("/key")[2]
    assert "You confirmed your recovery key on" in body
    w2.post("/destination", {"dest": dest.id})
    status, _, body = w2.post("/create", {"key": recovery_key.generate()})
    assert status == 422 and "not the recovery key you confirmed" in body
    status, loc, _ = w2.post("/create", {"key": key.lower().replace("-", " ")})
    assert status == 303 and loc == "/result"
    assert wizard.S["report"].readable


def test_pages_refuse_other_hosts_and_forms_without_the_token(run):
    w = run()
    assert w.get("/", host="evil.example")[0] == 403
    assert w.post("/start", token=False)[0] == 403
    assert wizard.S.get("key") is None


# ── 3. Destinations ──────────────────────────────────────────────────────────

def test_destination_problems_are_named(tmp_path, bede_dir):
    need = 1024
    gone = core.Destination("x", "removable", "GONE", str(tmp_path / "unplugged"))
    assert core.check_destination(gone, need, bede_dir).problem == "missing"
    afile = tmp_path / "file"
    afile.write_text("x")
    assert core.check_destination(core.Destination("x", "folder", "F", str(afile)), need, bede_dir).problem == "not_folder"
    inside = core.Destination("x", "folder", "IN", str(bede_dir))
    assert core.check_destination(inside, need, bede_dir).problem == "inside_bede"
    roomy = tmp_path / "roomy"
    roomy.mkdir()
    assert core.check_destination(core.Destination("x", "folder", "R", str(roomy)), 10**18, bede_dir).problem == "full"
    if os.geteuid() != 0:
        ro = tmp_path / "ro"
        ro.mkdir()
        ro.chmod(0o555)
        try:
            assert core.check_destination(core.Destination("x", "folder", "RO", str(ro)), need, bede_dir).problem == "read_only"
        finally:
            ro.chmod(0o755)


def test_a_saved_key_beside_the_backups_is_flagged(tmp_path, bede_dir):
    d = tmp_path / "usb"
    d.mkdir()
    (d / "bede-recovery-key.txt").write_text("x")
    check = core.check_destination(core.Destination("x", "removable", "U", str(d)), 1, bede_dir)
    assert check.ok and check.key_files == ["bede-recovery-key.txt"]


def test_no_separate_destination_offers_deferral_and_never_counts_as_recovery(run, live, bede_dir, tmp_path):
    gone = core.Destination("d1", "removable", "GONE", str(tmp_path / "unplugged"))
    w = run(env=live["env"], destinations=[_local(bede_dir), gone])
    w.confirm_key()
    body = w.get("/destination")[2]
    assert "No separate drive is ready" in body
    assert "Not connected" in body
    assert "Set up later" in body
    w.post("/destination", {"dest": "local"})
    w.follow(*w.post("/create"))
    body = w.get("/result")[2]
    assert "on this computer only" in body and "Disaster recovery is not set up" in body
    assert _owner_sql(live, "SELECT state FROM backup_setup_status") == "this_computer_only"


def test_a_cloud_folder_needs_its_own_tick(run, live, tmp_path, bede_dir):
    cloud_dir = tmp_path / "icloud"
    cloud_dir.mkdir()
    cloud = core.Destination("d1", "cloud_folder", "iCloud Drive", str(cloud_dir))
    w = run(env=live["env"], destinations=[_local(bede_dir), cloud])
    w.confirm_key()
    status, _, body = w.post("/destination", {"dest": "d1"})
    assert status == 422 and "tick the box" in body
    assert w.post("/destination", {"dest": "d1", "cloud_ok": "1"})[0] == 303


def test_a_destination_unplugged_before_create_is_reported(run, live, dest):
    w = run(env=live["env"])
    w.confirm_key()
    w.post("/destination", {"dest": dest.id})
    shutil.rmtree(dest.path)
    status, _, body = w.post("/create")
    assert status == 422 and "no longer connected" in body and "Create again" in body
    assert "Check again" not in body  # that button is on the previous page


# ── 4. Create and check ──────────────────────────────────────────────────────

def test_setup_end_to_end_checks_the_backup_without_touching_live_data(run, live, dest, bede_dir):
    before = _live_fingerprint(live)
    w = run(env=live["env"])
    w.confirm_key()
    key = wizard.S["key"]
    w.post("/destination", {"dest": dest.id})
    status, loc, _ = w.post("/create")
    assert (status, loc) == (303, "/result")
    rep = wizard.S["report"]
    assert rep.written and rep.decrypted and rep.restored and rep.readable
    assert rep.tables >= 50 and rep.rows >= len(SAMPLE_NAMES)
    body = w.get("/result")[2]
    for phrase in ("Saved 2 files", "Opened every file", "separate temporary database",
                   "unlock the restored records", "Recovery checked", "Not checked",
                   "Restoring onto a different computer"):
        assert phrase in body
    assert _live_fingerprint(live) == before
    files = sorted(p.name for p in (Path(dest.path) / core.SUBFOLDER).iterdir())
    assert len(files) == 2 and files[0].endswith(".enc") and files[1].endswith(".settings.enc")
    row = _owner_sql(live, "SELECT state || '|' || last_check || '|' || destination_kind || '|' || setup_type "
                           "FROM backup_setup_status")
    assert row == "configured|restore_check_passed|removable|home"
    assert wizard._exit["code"] == wizard.EXIT_DONE
    # No temporary database or plaintext is left behind.
    assert not list(Path(dest.path).rglob("*.partial"))
    assert key  # used below in the leak test through the same flow


def test_new_backups_open_through_the_existing_recovery_path(run, live, dest, tmp_path):
    w = run(env=live["env"])
    w.confirm_key()
    key = wizard.S["key"]
    w.post("/destination", {"dest": dest.id})
    w.post("/create")
    folder = Path(dest.path) / core.SUBFOLDER
    db_file = next(folder.glob("*[0-9].enc"))
    settings_file = next(folder.glob("*.settings.enc"))
    env = {**os.environ, "BEDE_BACKUP_PASSPHRASE": key}
    verify = subprocess.run([sys.executable, str(REPO / "scripts" / "campus_backup.py"), "verify", str(db_file)],
                            env=env, capture_output=True, text=True)
    assert verify.returncode == 0, verify.stderr
    target = tmp_path / "restored.env"
    target.write_text("PARENT_PASSWORD=keep-me\nMASTER_SECRET=old\n")
    rs = subprocess.run([sys.executable, str(REPO / "scripts" / "campus_backup.py"), "restore-settings",
                         str(settings_file), "--env", str(target), "--ack-replace-settings"],
                        env=env, capture_output=True, text=True)
    assert rs.returncode == 0, rs.stderr
    restored = core.read_env(target)
    assert restored["MASTER_SECRET"] == live["env"]["MASTER_SECRET"]
    assert restored["SECRET_KEY"] == live["env"]["SECRET_KEY"]
    assert restored["PARENT_PASSWORD"] == "keep-me"
    assert oct(target.stat().st_mode & 0o777) == "0o600"
    assert "MASTER_SECRET=old" in (tmp_path / "restored.env.before-restore").read_text()


def test_an_older_campus_backup_still_verifies_and_opens(live, tmp_path):
    legacy = "an existing campus passphrase, twenty plus"
    dump = subprocess.run([live["bin"] / "pg_dump", "-h", str(live["sock"]), "-p", str(live["port"]),
                           "-U", "sage", "-d", "bede", "--clean", "--if-exists"], capture_output=True, check=True)
    path = tmp_path / "old-campus.enc"
    with open(path, "wb") as out:
        campus_backup.encrypt_stream(io.BytesIO(dump.stdout), out, legacy)
    env = {**os.environ, "BEDE_BACKUP_PASSPHRASE": legacy}
    ok = subprocess.run([sys.executable, str(REPO / "scripts" / "campus_backup.py"), "verify", str(path)],
                        env=env, capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    back = io.BytesIO()
    with open(path, "rb") as f:
        campus_backup.decrypt_stream(f, back, legacy)
    assert back.getvalue() == dump.stdout


def test_a_full_destination_mid_write_leaves_nothing_that_looks_like_a_backup(live, dest):
    class Full(io.RawIOBase):
        def __init__(self, inner):
            self.inner, self.n = inner, 0

        def write(self, data):
            self.n += len(data)
            if self.n > 4096:
                raise OSError(errno.ENOSPC, "No space left on device")
            return self.inner.write(data)
    with pytest.raises(core.BackupError) as caught:
        core.take_backup(live["env"], dest, recovery_key.generate(), writer_hook=lambda out: Full(out))
    assert caught.value.code == "full"
    assert list((Path(dest.path) / core.SUBFOLDER).iterdir()) == []


def test_an_interrupted_backup_never_leaves_a_finished_name(live, dest, tmp_path):
    """A run killed mid-write (SIGKILL, no cleanup) leaves only a hidden
    .partial file; the next run removes it and makes a good backup."""
    key = recovery_key.generate()
    script = tmp_path / "slow.py"
    script.write_text(
        "import sys, time, json, os\n"
        f"sys.path[:0] = [{str(HERE)!r}, {str(HERE.parent)!r}]\n"
        "import backup_core as core\n"
        "core.PG_BIN = os.environ['BEDE_PG_BIN']\n"
        "class Slow:\n"
        "    def __init__(self, inner): self.inner = inner\n"
        "    def write(self, data):\n"
        "        print('writing', flush=True); time.sleep(30); return self.inner.write(data)\n"
        f"env = json.loads({json.dumps(json.dumps(live['env']))})\n"
        f"d = core.Destination('d1', 'removable', 'U', {dest.path!r})\n"
        f"core.take_backup(env, d, {key!r}, writer_hook=lambda out: Slow(out))\n")
    proc = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "writing"
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait()
    folder = Path(dest.path) / core.SUBFOLDER
    left = [p.name for p in folder.iterdir()]
    assert left and all(n.startswith(".bede-backup-") and n.endswith(".partial") for n in left)
    result = core.take_backup(live["env"], dest, key)
    names = sorted(p.name for p in folder.iterdir())
    assert names == sorted([result.backup_name, result.settings_name])


def test_failed_verification_is_reported_and_not_counted(run, live, dest, monkeypatch):
    real = core.take_backup

    def corrupt(*a, **kw):
        result = real(*a, **kw)
        path = Path(dest.path) / core.SUBFOLDER / result.backup_name
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 0x01
        path.write_bytes(bytes(data))
        result.parts[0][1] = core._read_back(path)  # the file reads back; it must fail to open
        return result
    monkeypatch.setattr(core, "take_backup", corrupt)
    # The shared sample database may already hold an earlier good backup.
    before = _owner_sql(live, "SELECT coalesce((SELECT state FROM backup_setup_status), 'incomplete') || '|' "
                              "|| coalesce((SELECT last_check FROM backup_setup_status), '-')")
    w = run(env=live["env"])
    w.confirm_key()
    w.post("/destination", {"dest": dest.id})
    w.post("/create")
    rep = wizard.S["report"]
    assert rep.written and not rep.decrypted and rep.failure == "decrypted"
    body = w.get("/result")[2]
    assert "did not pass its check" in body and "did not open with the recovery key" in body
    assert "Choose another place" in body and "Try again" in body
    # A first failure is something the adult can act on: no contact address yet.
    assert "bede@agnusdei.ai" not in body and "BEDE-B200" not in body
    assert "Not checked, because the step above failed" in body
    names = [p.name for p in (Path(dest.path) / core.SUBFOLDER).iterdir()]
    assert names and all(n.endswith(".check-failed") for n in names)
    # D2: the failed attempt is recorded as such; the last good backup's
    # state and check are exactly what they were.
    state, check = before.split("|")
    assert _owner_sql(live, "SELECT state || '|' || last_attempt_result || '|' || coalesce(last_check, '-') "
                            "FROM backup_setup_status") == f"{state}|failed|{check}"
    assert wizard._exit["code"] == wizard.EXIT_LATER


def test_a_later_failed_attempt_never_changes_the_last_checked_backup(live):
    """D2: the parent's card keeps the last backup that passed; the failed one
    is recorded only as the most recent attempt."""
    assert core.record_status(live["env"], state="configured", kind="removable",
                              last_backup_at="2026-12-01T10:00:00+00:00",
                              last_check="restore_check_passed", attempt="passed")
    assert core.record_status(live["env"], state="incomplete", kind="network", attempt="failed")
    row = _owner_sql(live, "SELECT state || '|' || destination_kind || '|' || last_check || '|' "
                           "|| last_attempt_result || '|' || (last_backup_at < last_attempt_at) "
                           "FROM backup_setup_status")
    assert row == "configured|removable|restore_check_passed|failed|true"
    # A new good backup replaces both.
    assert core.record_status(live["env"], state="configured", kind="removable",
                              last_backup_at="2026-12-08T10:00:00+00:00",
                              last_check="restore_check_passed", attempt="passed")
    assert _owner_sql(live, "SELECT last_attempt_result FROM backup_setup_status") == "passed"
    # Confirming a new key (setup run again) keeps the last checked backup on the card.
    assert core.record_status(live["env"], state="incomplete", key_confirmed_at="2026-12-09T10:00:00+00:00",
                              keep_state=True)
    assert _owner_sql(live, "SELECT state || '|' || last_check FROM backup_setup_status") \
        == "configured|restore_check_passed"


def test_each_deeper_check_fails_on_its_own(live, dest):
    key = recovery_key.generate()
    result = core.take_backup(live["env"], dest, key)
    folder = Path(dest.path) / core.SUBFOLDER
    # A restore that does not match the live counts is not a restore check.
    wrong = core.BackupResult(**{**result.__dict__, "counts": {**result.counts, "student_configs": 99}})
    rep = core.check_backup(folder, wrong, key)
    assert rep.decrypted and not rep.restored and rep.mismatched == ["student_configs"]
    # Settings that do not open the data key are caught.
    settings = folder / result.settings_name
    settings.unlink()
    with open(settings, "wb") as out:
        campus_backup.encrypt_stream(io.BytesIO(campus_backup.settings_bytes(
            {"MASTER_SECRET": "not-the-right-secret", "SECRET_KEY": "x"})), out, key)
    rep = core.check_backup(folder, result, key)
    assert rep.restored and not rep.readable and rep.failure == "readable"
    assert rep.level == "decrypt_check_passed"


# ── Leaks: the key, secrets and learner content ──────────────────────────────

def test_no_key_secret_or_learner_content_reaches_logs_state_status_or_destination(run, live, dest, bede_dir):
    w = run(env=live["env"])
    w.confirm_key()
    key = wizard.S["key"]
    body_part = key.split("-", 1)[1]
    w.post("/destination", {"dest": dest.id})
    w.post("/create")
    w.get("/result")
    w.close()
    secrets_seen = [key, key.lower(), body_part, body_part.lower(), live["env"]["MASTER_SECRET"], live["env"]["SECRET_KEY"],
                    live["env"]["BEDE_BACKUP_DB_PASSWORD"], SAMPLE_CONTENT, *SAMPLE_NAMES]
    log = w.log.getvalue()
    assert log, "the request log should exist"
    places = {"request log": log,
              "state file": (bede_dir / "backups" / wizard.STATE_NAME).read_text(),
              "status row": _owner_sql(live, "SELECT row_to_json(s)::text FROM backup_setup_status s"),
              "engineer line": wizard._engineer_line()}
    for path in (Path(dest.path) / core.SUBFOLDER).iterdir():
        places[f"destination {path.name}"] = path.read_bytes().decode("latin-1")
    for where, text in places.items():
        for s in secrets_seen:
            assert s not in text, f"{s[:6]}… found in {where}"
    # Nothing but the destination's backup folder and the state file was written.
    assert sorted(p.name for p in (bede_dir / "backups").iterdir()) == [wizard.STATE_NAME]


def test_the_wizard_opens_no_network_connection_but_the_local_database(run, live, dest):
    seen = []

    def hook(event, args):
        if event == "socket.connect":
            seen.append(args[1])
    sys.addaudithook(hook)
    w = run(env=live["env"])
    w.confirm_key()
    w.post("/destination", {"dest": dest.id})
    w.post("/create")
    w.close()
    allowed = {("127.0.0.1", w.port)}
    outside = [a for a in seen if isinstance(a, tuple) and a not in allowed]
    assert outside == [], outside


# ── Parts, compression and older backups ─────────────────────────────────────

def test_a_backup_is_split_into_bounded_parts_that_restore_together(live, dest, tmp_path):
    key = recovery_key.generate()
    result = core.take_backup(live["env"], dest, key, part_bytes=2048)
    folder = Path(dest.path) / core.SUBFOLDER
    assert len(result.parts) >= 3
    for name, _, size in result.parts:
        assert re.fullmatch(r"bede-backup-\d{8}-\d{6}\.part\d{2}\.enc", name)
        assert size <= 2048 + campus_backup.HEADER_SIZE + campus_backup.TAG_SIZE
    rep = core.check_backup(folder, result, key)
    assert rep.readable, rep.failure
    # The existing recovery tool opens it from the first part.
    env = {**os.environ, "BEDE_BACKUP_PASSPHRASE": key}
    ok = subprocess.run([sys.executable, str(REPO / "scripts" / "campus_backup.py"), "verify",
                         str(folder / result.parts[0][0])], env=env, capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    # It is compressed: smaller than the plain dump it holds.
    sql = io.BytesIO()
    campus_backup.open_backup(folder / result.parts[0][0], key, sql)
    assert sql.getvalue().startswith(b"--") and result.size_bytes < len(sql.getvalue())


def test_a_missing_part_is_named_and_never_restored(live, dest):
    key = recovery_key.generate()
    result = core.take_backup(live["env"], dest, key, part_bytes=2048)
    folder = Path(dest.path) / core.SUBFOLDER
    first, middle, last = (folder / result.parts[i][0] for i in (0, 1, -1))
    hold = middle.read_bytes()
    middle.unlink()
    with pytest.raises(ValueError, match="Part 2 of this backup is missing"):
        campus_backup.verified_backup(first, key)
    middle.write_bytes(hold)
    last.unlink()
    with pytest.raises(ValueError, match="incomplete"):
        campus_backup.verified_backup(first, key)
    assert not core.check_backup(folder, result, key).written


def test_a_plain_backup_from_before_still_opens_unchanged(tmp_path):
    sql = b"-- PostgreSQL database dump\nSELECT 1;\n" * 50
    path = tmp_path / "old.enc"
    with open(path, "wb") as out:
        campus_backup.encrypt_stream(io.BytesIO(sql), out, "an older campus passphrase here")
    back = io.BytesIO()
    campus_backup.open_backup(path, "an older campus passphrase here", back)
    assert back.getvalue() == sql


# ── Suggestions for each situation ───────────────────────────────────────────

def _ok(free=10**10):
    return core.DestinationCheck(True, "", free)


def test_a_home_is_steered_to_a_drive_and_a_school_to_its_network_drive():
    usb = core.Destination("u", "removable", "USB", "/x")
    nas = core.Destination("n", "network", "NAS", "/y")
    cloud = core.Destination("c", "cloud_folder", "iCloud Drive", "/z", same_disk=True)
    checks = {"u": _ok(), "n": _ok(), "c": _ok()}
    home = core.recommend([cloud, nas, usb], checks, "home", 10**8)
    school = core.recommend([cloud, usb, nas], checks, "school", 10**8)
    assert home.dest_id == "u" and "another room or another house" in home.text
    assert school.dest_id == "n" and "network drive" in school.text
    only_cloud = core.recommend([cloud], {"c": _ok()}, "home", 10**8)
    assert only_cloud.dest_id == "c" and "USB drive is an alternative" in only_cloud.text


def test_with_nothing_separate_ready_it_says_what_to_plug_in():
    local = core.Destination("local", "this_computer", "This computer", "/b", True)
    gone = core.Destination("g", "removable", "USB", "/x")
    tip = core.recommend([local, gone], {"local": _ok(), "g": core.DestinationCheck(False, "missing")},
                         "home", 300 * 1024**2)
    assert tip.dest_id is None
    assert "plug in a USB drive with at least 300 MB free" in tip.text and "set up later" in tip.text


def test_the_page_shows_the_suggestion_and_how_much_room_each_place_has(run, live, dest):
    w = run(env=live["env"])
    w.confirm_key()
    body = w.get("/destination")[2]
    assert "Suggested: BACKUP DRIVE" in body and 'class="badge">Suggested' in body
    assert " free." in body
    w.post("/destination", {"dest": dest.id})
    assert "in files of at most 256 MB" in w.get("/create")[2]


# ── Self-service first; the contact address only for serious problems ───────

def test_a_problem_the_adult_can_fix_never_shows_the_contact_address(run, live, dest, monkeypatch):
    def unreachable(*a, **kw):
        raise core.BackupError("database_unreachable")
    monkeypatch.setattr(core, "take_backup", unreachable)
    w = run(env=live["env"])
    w.confirm_key()
    w.post("/destination", {"dest": dest.id})
    for _ in range(3):
        status, _, body = w.post("/create")
        assert status == 422 and "Check that Bede is running" in body
        assert "bede@agnusdei.ai" not in body


def test_a_repeated_failure_points_to_bede_with_a_safe_summary(run, live, dest, monkeypatch):
    def broken(*a, **kw):
        raise core.BackupError("dump_failed")
    monkeypatch.setattr(core, "take_backup", broken)
    w = run(env=live["env"])
    w.confirm_key()
    w.post("/destination", {"dest": dest.id})
    first = w.post("/create")[2]
    assert "Choose Create again" in first and "bede@agnusdei.ai" not in first
    second = w.post("/create")[2]
    assert "This needs help from Bede" in second and "mailto:bede@agnusdei.ai" in second
    assert "still cannot copy its database" in second
    assert "BEDE-B200" in second and "error=dump_failed" in second
    assert wizard.S["key"] not in second and wizard.S["key"].lower() not in second


def test_missing_settings_go_straight_to_bede(run, live, dest):
    env = {k: v for k, v in live["env"].items() if k != "MASTER_SECRET"}
    w = run(env=env)
    w.confirm_key()
    w.post("/destination", {"dest": dest.id})
    body = w.post("/create")[2]
    assert "missing part of its settings" in body and "bede@agnusdei.ai" in body


def test_a_successful_backup_shows_no_contact_or_engineer_line(run, live, dest):
    w = run(env=live["env"])
    w.confirm_key()
    w.post("/destination", {"dest": dest.id})
    w.post("/create")
    body = w.get("/result")[2]
    assert "Recovery checked" in body and "bede@agnusdei.ai" not in body and "BEDE-B200" not in body


def test_a_damaged_compressed_backup_is_refused_not_crashed_on(live, dest):
    key = recovery_key.generate()
    result = core.take_backup(live["env"], dest, key)
    path = Path(dest.path) / core.SUBFOLDER / result.backup_name
    data = bytearray(path.read_bytes())
    data[campus_backup.HEADER_SIZE + 40] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(ValueError):
        campus_backup.verified_backup(path, key)


# ── Drives recognised when plugged in; names without capitals ───────────────

def test_capitalised_drive_names_are_shown_in_sentence_case():
    assert core.friendly_name("BACKUP DRIVE") == "Backup drive"
    assert core.friendly_name("NO NAME") == "No name"
    assert core.friendly_name("Kristian's USB") == "Kristian's USB"
    assert core.friendly_name("  SAMPLE   USB ") == "Sample usb"
    assert core.friendly_name("2024") == "2024"


def test_drives_are_found_by_looking_and_the_startup_disk_is_left_out(tmp_path, monkeypatch):
    volumes = tmp_path / "Volumes"
    for name in ("Macintosh HD", "BACKUP DRIVE", ".hidden"):
        (volumes / name).mkdir(parents=True)
    found = core.scan_removable(f"{volumes}|volumes", {"Macintosh HD"})
    assert [(d.label, d.kind, d.separate) for d in found] == [("Backup drive", "removable", True)]
    # Linux: only mount points count, one or two levels down.
    media = tmp_path / "media"
    (media / "sample" / "USB STICK").mkdir(parents=True)
    (media / "sample" / "not-a-drive").mkdir()
    mounted = {str(media / "sample" / "USB STICK")}
    monkeypatch.setattr(core.os.path, "ismount", lambda p: str(p) in mounted)
    assert [d.label for d in core.scan_removable(f"{media}|mounts")] == ["Usb stick"]
    assert core.scan_removable(f"{tmp_path / 'gone'}|volumes") == []


@pytest.fixture
def volumes(tmp_path, monkeypatch):
    root = tmp_path / "Volumes"
    root.mkdir()
    monkeypatch.setenv("BEDE_REMOVABLE_ROOTS", f"{root}|volumes")
    monkeypatch.setenv("BEDE_REMOVABLE_EXCLUDE", "Macintosh HD")
    return root


def test_a_drive_plugged_in_while_the_page_is_open_appears_and_can_be_used(run, live, bede_dir, volumes):
    w = run(env=live["env"], destinations=[_local(bede_dir)])
    w.confirm_key()
    body = w.get("/destination")[2]
    assert "appears here by itself" in body and 'aria-live="polite"' in body
    live_url = f"/destination/live?t={wizard._TOKEN}"
    assert json.loads(w.get(live_url)[2])["names"] == []
    (volumes / "TRAVEL USB").mkdir()                     # plugged in
    assert json.loads(w.get(live_url)[2])["names"] == ["Travel usb"]
    full = json.loads(w.get(live_url + "&full=1")[2])
    assert "Removable drive: Travel usb" in full["html"] and "Suggested" in full["html"]
    status, loc, _ = w.post("/destination", {"dest": "r:TRAVEL USB"})
    assert (status, loc) == (303, "/create")
    w.post("/create")
    assert wizard.S["report"].readable
    assert list((volumes / "TRAVEL USB" / core.SUBFOLDER).glob("*.enc"))


def test_watching_drives_changes_nothing_on_them(run, live, bede_dir, volumes):
    drive = volumes / "SAMPLE DRIVE"
    drive.mkdir()
    (drive / "photos").mkdir()
    w = run(env=live["env"], destinations=[_local(bede_dir)])
    w.confirm_key()
    w.get("/destination")
    for _ in range(5):
        w.get(f"/destination/live?t={wizard._TOKEN}")
        w.get(f"/destination/live?t={wizard._TOKEN}&full=1")
    assert sorted(p.name for p in drive.iterdir()) == ["photos"]


def test_the_live_list_needs_the_pages_token_and_a_confirmed_key(run, volumes):
    w = run()
    assert w.get("/destination/live?t=" + wizard._TOKEN)[0] == 404    # key not confirmed yet
    w.confirm_key()
    assert w.get("/destination/live?t=wrong")[0] == 404
    assert w.get("/destination/live?t=" + wizard._TOKEN)[0] == 200


def test_an_unplugged_chosen_drive_is_reported_at_create(run, live, bede_dir, volumes):
    (volumes / "TRAVEL USB").mkdir()
    w = run(env=live["env"], destinations=[_local(bede_dir)])
    w.confirm_key()
    w.post("/destination", {"dest": "r:TRAVEL USB"})
    shutil.rmtree(volumes / "TRAVEL USB")                 # unplugged
    status, _, body = w.post("/create")
    assert status == 422 and "no longer connected" in body and "Back to pick another place" in body
