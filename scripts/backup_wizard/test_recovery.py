"""Getting records back: the backup tool's "Get my records back" task, against
disposable Bede installations made with Bede's own code.

Each installation is its own database on one temporary Postgres 16 cluster,
created by core.db_migrate, with sample learners saved and read back THROUGH
Bede's own app (evidence/app_records.py runs the real FastAPI app under
uvicorn and signs in as the parent over HTTP). Backups are made by the real
backup code into temporary folders. Bede's app being stopped and started by
launch.sh is played here by `Host`, which stops or starts that same app.
Nothing here uses real records, a real drive or the network.

Needs what test_backup_wizard.py needs (Postgres 16's programs, a non-root
user) plus the API's own dependencies; BEDE_REQUIRE_BACKUP_PG=1 turns a skip
into a failure.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
API = REPO / "homeschool-api"
APP = HERE / "evidence" / "app_records.py"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import backup_core as core  # noqa: E402
import recovery_core as rc  # noqa: E402
import recovery_key  # noqa: E402
import wizard  # noqa: E402
from test_backup_wizard import Wizard, _pg_bin, _why  # noqa: E402

pytestmark = pytest.mark.skipif(bool(_why), reason=_why or "ok")

APP_PW, BACKUP_PW = secrets.token_hex(12), secrets.token_hex(12)
PARENT_PW = "sample-parent-" + secrets.token_hex(6)


# ── A Postgres cluster standing in for the database container ───────────────

@pytest.fixture(scope="module")
def cluster(tmp_path_factory):
    if _why:
        pytest.skip(_why)
    yield from start_cluster(tmp_path_factory.mktemp("recovery-pg"))


def start_cluster(root: Path):
    """A disposable cluster (also used by evidence/serve_recovery_sample.py)."""
    bin_dir = _pg_bin()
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
    core.PG_BIN = str(bin_dir)
    saved = {k: os.environ.get(k) for k in ("BEDE_LIVE_PGHOST", "BEDE_LIVE_PGPORT", "BEDE_PG_BIN",
                                            "BEDE_API_HEALTH_URL", "BEDE_API_WAIT", "BEDE_DB_FREE_BYTES",
                                            "BEDE_LIVE_PGDATABASE")}
    os.environ.update({"BEDE_LIVE_PGHOST": "127.0.0.1", "BEDE_LIVE_PGPORT": str(port),
                       "BEDE_PG_BIN": str(bin_dir), "BEDE_API_WAIT": "60"})
    yield {"bin": bin_dir, "port": port, "sock": sock, "owner_pw": owner_pw}
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    subprocess.run([bin_dir / "pg_ctl", "-D", data, "-m", "immediate", "-w", "stop"], capture_output=True)


def sql(cluster, db, statement):
    out = subprocess.run([cluster["bin"] / "psql", "-X", "-A", "-t", "-h", cluster["sock"],
                          "-p", str(cluster["port"]), "-U", "sage", "-d", db, "-c", statement],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def databases(cluster) -> set:
    return set(sql(cluster, "postgres", "SELECT datname FROM pg_database").split())


def fingerprint(cluster, db) -> str:
    out = subprocess.run([cluster["bin"] / "pg_dump", "-h", str(cluster["sock"]), "-p", str(cluster["port"]),
                          "-U", "sage", "-d", db, "--data-only"], capture_output=True, check=True)
    lines = [l for l in out.stdout.splitlines() if not l.startswith((b"\\restrict ", b"\\unrestrict "))]
    import hashlib
    return hashlib.sha256(b"\n".join(lines)).hexdigest()


# ── Installations ────────────────────────────────────────────────────────────

class Install:
    """A Bede folder (with its .env) and its database."""

    def __init__(self, cluster, root: Path, db: str):
        self.cluster, self.db = cluster, db
        self.dir = root / db
        (self.dir / "backups").mkdir(parents=True)
        url = f"postgresql+asyncpg://sage:{cluster['owner_pw']}@127.0.0.1:{cluster['port']}/{db}"
        self.write_env({
            "COMPOSE_PROFILES": "local-db",
            "DATABASE_URL": url, "MIGRATOR_DATABASE_URL": url,
            "MASTER_SECRET": secrets.token_hex(32), "SECRET_KEY": secrets.token_hex(32),
            "PARENT_PASSWORD": PARENT_PW, "CHILD_PIN": "482915",
            "BEDE_APP_DB_PASSWORD": APP_PW, "BEDE_BACKUP_DB_PASSWORD": BACKUP_PW,
            "TTS_PROVIDER": "none",
        })
        sql(cluster, "postgres", f"CREATE DATABASE {db}")
        self.migrate()
        self.app = None

    def write_env(self, values: dict):
        (self.dir / ".env").write_text("# sample install\n" + "".join(f"{k}={v}\n" for k, v in values.items()))
        os.chmod(self.dir / ".env", 0o600)

    @property
    def env(self) -> dict:
        return core.read_env(self.dir / ".env")

    def _run_env(self, extra=None) -> dict:
        base = {k: v for k, v in os.environ.items()
                if not k.startswith(("BEDE_", "PG", "SSL_CERT", "REQUESTS_CA"))}
        base.update(self.env)
        base.update(extra or {})
        return base

    def migrate(self):
        subprocess.run([sys.executable, "-m", "core.db_migrate"], cwd=API, env=self._run_env(),
                       check=True, capture_output=True)

    def app_records(self, what: str, suffix: str = "") -> list:
        out = subprocess.run([sys.executable, str(APP), what], cwd=API, capture_output=True, text=True,
                             env=self._run_env({"APP_SAMPLE_SUFFIX": suffix}), timeout=300)
        assert out.returncode == 0, out.stdout[-500:] + out.stderr[-2000:]
        return json.loads(out.stdout.strip().splitlines()[-1])

    def start_app(self):
        self.app = subprocess.Popen([sys.executable, str(APP), "serve"], cwd=API, env=self._run_env(),
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for line in self.app.stdout:                 # the app logs to stdout too
            if line.startswith('{"url"'):
                url = json.loads(line)["url"]
                break
        else:
            raise AssertionError("the app did not start")
        # Keep reading its output so the app never blocks on a full pipe.
        import threading
        threading.Thread(target=lambda out: [None for _ in out], args=(self.app.stdout,), daemon=True).start()
        os.environ["BEDE_API_HEALTH_URL"] = url + "/health"
        return url

    def stop_app(self):
        if self.app is not None:
            self.app.terminate()
            self.app.wait(timeout=30)
            self.app = None


class Host:
    """What launch.sh does on the tool's exit codes."""

    def __init__(self, install: Install):
        self.install, self.steps = install, []

    def __call__(self, code: int):
        self.steps.append(code)
        if code == rc.EXIT_STOP_APP:
            self.install.stop_app()
        elif code == rc.EXIT_START_APP:
            self.install.migrate()
            self.install.start_app()

    def run_to_end(self, first: int, *, limit: int = 8):
        code = first
        while code is not None and limit:
            self(code)
            code = rc.on_start(self.install.dir, self.install.env, resumed=True)
            limit -= 1
        assert code is None, f"still asking for host steps: {self.steps}"


def backup_of(install: Install, folder: Path, key: str) -> core.BackupResult:
    os.environ["BEDE_LIVE_PGDATABASE"] = install.db
    try:
        dest = core.Destination("d1", "removable", "BACKUP DRIVE", str(folder), False)
        return core.take_backup(install.env, dest, key)
    finally:
        os.environ.pop("BEDE_LIVE_PGDATABASE", None)


@pytest.fixture
def world(cluster, tmp_path):
    """Install A with two sample learners, a backup of it on a 'drive', and
    an empty install B (a new computer) with its own settings."""
    tag = secrets.token_hex(3)
    a = Install(cluster, tmp_path, f"a_{tag}")
    assert a.app_records("seed") == [["Sample Learner One", "SAMPLE-UNIT-ONE"],
                                     ["Sample Learner Two", "SAMPLE-UNIT-TWO"]]
    drive = tmp_path / "drive"
    drive.mkdir()
    key = recovery_key.generate()
    backup_of(a, drive, key)
    b = Install(cluster, tmp_path, f"b_{tag}")
    yield {"a": a, "b": b, "drive": drive, "key": key}
    a.stop_app()
    b.stop_app()
    os.environ.pop("BEDE_DB_FREE_BYTES", None)


def tool(install: Install, drive: Path, host: Host | None = None) -> Wizard:
    w = Wizard(install.dir, install.env,
               core.parse_destinations("", install.dir)
               + [core.Destination("d1", "removable", "Backup drive", str(drive), False)])
    # The page hands over to launch.sh by exiting; here the test plays the host.
    wizard.HAND_TO_HOST = lambda code: None
    return w


def choose_and_unlock(w: Wizard, key: str, *, pick: str | None = None):
    st, _, body = w.get("/recover/choose")
    assert st == 200
    ids = re.findall(r'name="backup" value="([0-9a-f]+)"', body)
    st, loc, body = w.post("/recover/choose", {"backup": pick or ids[0]})
    assert st == 303 and loc == "/recover/unlock", body
    return w.post("/recover/unlock", {"key": key})


def restore_through_pages(world, install: Install, *, key=None):
    host = Host(install)
    w = tool(install, world["drive"], host)
    try:
        st, loc, body = choose_and_unlock(w, (key or world["key"]).lower())
        assert (st, loc) == (303, "/recover/check"), body
        st, loc, body = w.post("/recover/check")
        assert (st, loc) == (303, "/recover/review"), body
        st, _, review = w.get("/recover/review")
        st, _, progress = w.post("/recover/confirm")
        assert host.steps == [] and wizard._exit["code"] == rc.EXIT_STOP_APP
        hand = rc.EXIT_STOP_APP
        host.run_to_end(hand)
        _, _, result = w.get("/recover/result")
        return review, result, host, w
    finally:
        w.close()


# ── Restoring ────────────────────────────────────────────────────────────────

def test_restore_onto_a_fresh_installation_shows_the_records_in_the_app(world, cluster):
    a, b = world["a"], world["b"]
    old_b_secret = b.env["MASTER_SECRET"]
    assert b.app_records("read") == []                      # a new computer: no learners
    review, result, host, _ = restore_through_pages(world, b)

    assert "This replaces the learning records currently on this computer with the records from" in review
    assert "It does not merge them" in review
    assert host.steps == [rc.EXIT_STOP_APP, rc.EXIT_START_APP]
    assert "Your records are back" in result
    # Through Bede's own app, on B: A's learners, decrypted with the restored settings.
    b.stop_app()
    assert b.app_records("read") == [["Sample Learner One", "SAMPLE-UNIT-ONE"],
                                     ["Sample Learner Two", "SAMPLE-UNIT-TWO"]]
    assert b.env["MASTER_SECRET"] == a.env["MASTER_SECRET"]
    # The recovery point and the previous settings are kept, never deleted.
    j = rc.load_journal(b.dir)
    assert j["state"] == "done" and j["names"]["before"] in databases(cluster)
    before_env = b.dir / j["env_before"]
    assert old_b_secret in before_env.read_text() and (before_env.stat().st_mode & 0o777) == 0o600
    assert not list((b.dir / "backups").glob(".recovery-settings-*"))
    # The backup is untouched.
    assert rc.unlock(rc.find_backups([("d", world["drive"])])[0], world["key"])


def test_restore_over_existing_records_keeps_them_as_a_recovery_point(world, cluster):
    b = world["b"]
    assert b.app_records("seed", suffix=" B") != []
    mine = sql(cluster, b.db, "SELECT string_agg(student_name, ',' ORDER BY student_name) FROM student_configs")
    _, result, _, _ = restore_through_pages(world, b)
    assert "Your records are back" in result
    b.stop_app()
    assert [n for n, _ in b.app_records("read")] == ["Sample Learner One", "Sample Learner Two"]
    before = rc.load_journal(b.dir)["names"]["before"]
    assert sql(cluster, before, "SELECT string_agg(student_name, ',' ORDER BY student_name) "
                                "FROM student_configs") == mine


# ── Nothing changes until confirmed, and refusals change nothing ────────────

def _nothing_changed(world, cluster, before: str, dbs: set):
    b = world["b"]
    assert fingerprint(cluster, b.db) == before
    assert databases(cluster) == dbs, "a database was added or removed"


def test_a_wrong_key_changes_nothing(world, cluster):
    b = world["b"]
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    w = tool(b, world["drive"])
    try:
        st, _, body = choose_and_unlock(w, recovery_key.generate())
        assert st == 422 and "does not open this backup" in body and "Nothing on this computer has changed" in body
    finally:
        w.close()
    _nothing_changed(world, cluster, before, dbs)
    assert rc.load_journal(b.dir) == {}


def test_a_damaged_backup_is_refused_before_anything_is_replaced(world, cluster):
    b = world["b"]
    part = next(p for p in world["drive"].rglob("bede-backup-*.enc") if ".settings." not in p.name)
    data = bytearray(part.read_bytes())
    data[len(data) // 2] ^= 0xFF
    part.write_bytes(bytes(data))
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    w = tool(b, world["drive"])
    try:
        st, loc, _ = choose_and_unlock(w, world["key"])
        assert loc == "/recover/check"
        st, _, body = w.post("/recover/check")
        assert st == 422 and "This backup is damaged" in body
    finally:
        w.close()
    _nothing_changed(world, cluster, before, dbs)


def test_a_backup_from_a_different_version_is_refused_not_converted(cluster, tmp_path):
    a = Install(cluster, tmp_path, f"v_{secrets.token_hex(3)}")
    a.app_records("seed")          # real records, so every earlier check passes
    sql(cluster, a.db, "ALTER TABLE student_configs ADD COLUMN sample_future_column text")
    drive = tmp_path / "drive"
    drive.mkdir()
    key = recovery_key.generate()
    backup_of(a, drive, key)
    b = Install(cluster, tmp_path, f"w_{secrets.token_hex(3)}")
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    w = tool(b, drive)
    try:
        choose_and_unlock(w, key)
        st, _, body = w.post("/recover/check")
        assert st == 422 and "different version of Bede" in body
    finally:
        w.close()
    assert fingerprint(cluster, b.db) == before and databases(cluster) == dbs


def test_several_backups_are_listed_and_none_is_chosen_for_the_adult(world, cluster):
    a, b = world["a"], world["b"]
    time.sleep(1.1)                                     # backup names are stamped to the second
    a.app_records("seed", suffix=" Later")
    backup_of(a, world["drive"], world["key"])
    w = tool(b, world["drive"])
    try:
        st, _, body = w.get("/recover/choose")
        assert body.count('name="backup"') == 2 and " checked" not in body
        st, _, body = w.post("/recover/choose", {})
        assert st == 422 and "Choose a backup from the list" in body
        older = sorted(rc.find_backups([("d", world["drive"])]), key=lambda c: c.stamp)[0]
    finally:
        w.close()
    host = Host(b)
    w = tool(b, world["drive"], host)
    try:
        choose_and_unlock(w, world["key"], pick=older.id)
        w.post("/recover/check")
        w.post("/recover/confirm")
        host.run_to_end(rc.EXIT_STOP_APP)
    finally:
        w.close()
    b.stop_app()
    assert [n for n, _ in b.app_records("read")] == ["Sample Learner One", "Sample Learner Two"]


def test_a_drive_unplugged_after_choosing_changes_nothing(world, cluster):
    b = world["b"]
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    w = tool(b, world["drive"])
    try:
        st, _, body = w.get("/recover/choose")
        bid = re.search(r'name="backup" value="([0-9a-f]+)"', body).group(1)
        w.post("/recover/choose", {"backup": bid})
        shutil.move(str(world["drive"]), str(world["drive"]) + "-away")     # unplugged
        st, _, body = w.post("/recover/unlock", {"key": world["key"]})
        assert st == 422 and "no longer connected" in body
        st, _, body = w.get("/recover/choose")
        assert "No backups found" in body
    finally:
        w.close()
    _nothing_changed(world, cluster, before, dbs)


def test_not_enough_room_on_this_computer_is_refused_before_staging(world, cluster):
    b = world["b"]
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    os.environ["BEDE_DB_FREE_BYTES"] = "1000"
    w = tool(b, world["drive"])
    try:
        choose_and_unlock(w, world["key"])
        st, _, body = w.post("/recover/check")
        assert st == 422 and "not enough free space on this computer" in body
    finally:
        w.close()
    _nothing_changed(world, cluster, before, dbs)


def test_cancelling_at_the_review_changes_nothing(world, cluster):
    b = world["b"]
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    w = tool(b, world["drive"])
    try:
        choose_and_unlock(w, world["key"])
        assert w.post("/recover/check")[1] == "/recover/review"
        assert len(databases(cluster) - dbs) == 1            # the staged copy, beside the records
        st, loc, _ = w.post("/recover/cancel")
        assert loc == "/recover"
    finally:
        w.close()
    _nothing_changed(world, cluster, before, dbs)
    assert not list((b.dir / "backups").glob(".recovery-settings-*"))


# ── Interruption and failure ────────────────────────────────────────────────

DRIVER = r"""
import os, sys, time
sys.path.insert(0, {here!r}); sys.path.insert(0, {scripts!r})
import backup_core as core, recovery_core as rc
core.PG_BIN = os.environ["BEDE_PG_BIN"]
bede = __import__("pathlib").Path({bede!r})
env = core.read_env(bede / ".env")
server = rc.LiveServer(env)
def pause():
    open({mark!r}, "w").close()
    time.sleep(600)
if {phase!r} == "staging":
    c = rc.find_backups([("d", {drive!r})])[0]
    u = rc.unlock(c, {key!r})
    r = rc.check(c, u, live_schema=server.schema(server.live), workdir=None)
    rc.stage(bede, server, c, u, r, load_hook=pause)
else:
    c = rc.find_backups([("d", {drive!r})])[0]
    u = rc.unlock(c, {key!r})
    r = rc.check(c, u, live_schema=server.schema(server.live), workdir=None)
    rc.stage(bede, server, c, u, r)
    rc.confirm(bede)
    rc.replace(bede, server, between_hook=pause)
"""


def _killed_at(world, phase: str, tmp_path) -> None:
    b = world["b"]
    mark = tmp_path / f"{phase}.reached"
    code = DRIVER.format(here=str(HERE), scripts=str(HERE.parent), bede=str(b.dir), mark=str(mark),
                         phase=phase, drive=str(world["drive"]), key=world["key"])
    proc = subprocess.Popen([sys.executable, "-c", code], env=os.environ.copy(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 300
    while not mark.exists():
        assert proc.poll() is None, proc.stderr.read().decode()[-2000:]
        assert time.monotonic() < deadline
        time.sleep(0.2)
    proc.send_signal(signal.SIGKILL)
    proc.wait()


def test_interrupted_while_staging_the_next_start_removes_only_its_own_copy(world, cluster, tmp_path):
    b = world["b"]
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    _killed_at(world, "staging", tmp_path)
    assert rc.load_journal(b.dir)["state"] == "staging"
    assert rc.on_start(b.dir, b.env, resumed=False) is None
    j = rc.load_journal(b.dir)
    assert j["state"] == "cancelled" and j["outcome"] == "stopped_before_change"
    _nothing_changed(world, cluster, before, dbs)


def test_interrupted_between_the_two_renames_the_old_records_are_put_back(world, cluster, tmp_path):
    b = world["b"]
    assert b.app_records("seed", suffix=" B") != []
    before, env_before = fingerprint(cluster, b.db), (b.dir / ".env").read_text()
    _killed_at(world, "replacing", tmp_path)
    # Killed between the renames: no database has the live name right now.
    assert b.db not in databases(cluster)
    assert rc.load_journal(b.dir)["state"] == "swapping"
    host = Host(b)
    host.run_to_end(rc.on_start(b.dir, b.env, resumed=True))
    j = rc.load_journal(b.dir)
    assert j["state"] == "rolled_back" and j["outcome"] == "interrupted"
    assert fingerprint(cluster, b.db) == before and (b.dir / ".env").read_text() == env_before
    b.stop_app()
    assert [n for n, _ in b.app_records("read")] == ["Sample Learner One B", "Sample Learner Two B"]


def test_a_failed_final_check_puts_the_old_records_back_and_keeps_the_restored_copy(world, cluster, monkeypatch):
    """Bede's app does not come back up on the restored records."""
    b = world["b"]
    assert b.app_records("seed", suffix=" B") != []
    before, env_before = fingerprint(cluster, b.db), (b.dir / ".env").read_text()
    host = Host(b)
    w = tool(b, world["drive"], host)
    try:
        choose_and_unlock(w, world["key"])
        w.post("/recover/check")
        w.post("/recover/confirm")
        host(rc.EXIT_STOP_APP)
        assert rc.on_start(b.dir, b.env, resumed=True) == rc.EXIT_START_APP   # replaced
        assert rc.load_journal(b.dir)["state"] == "replaced"
        # The app fails to start: nothing answers.
        monkeypatch.setenv("BEDE_API_HEALTH_URL", "http://127.0.0.1:1/health")
        monkeypatch.setenv("BEDE_API_WAIT", "2")
        b.migrate()
        assert rc.on_start(b.dir, b.env, resumed=True) == rc.EXIT_STOP_APP    # final check failed
        host.run_to_end(rc.EXIT_STOP_APP)
        _, _, result = w.get("/recover/result")
    finally:
        w.close()
    j = rc.load_journal(b.dir)
    assert j["state"] == "rolled_back" and j["outcome"] == "verify_failed"
    assert "put the records that were on this computer back as they were" in result
    assert "bede@agnusdei.ai" in result                       # a serious problem
    assert fingerprint(cluster, b.db) == before and (b.dir / ".env").read_text() == env_before
    assert j["names"]["failed"] in databases(cluster)          # set aside, not deleted
    b.stop_app()
    assert [n for n, _ in b.app_records("read")] == ["Sample Learner One B", "Sample Learner Two B"]


def test_a_count_mismatch_right_after_the_swap_puts_the_old_records_back(world, cluster):
    b = world["b"]
    before, env_before = fingerprint(cluster, b.db), (b.dir / ".env").read_text()
    server = rc.LiveServer(b.env)
    c = rc.find_backups([("d", world["drive"])])[0]
    u = rc.unlock(c, world["key"])
    r = rc.check(c, u, live_schema=server.schema(server.live), workdir=None)
    rc.stage(b.dir, server, c, u, r)
    rc.confirm(b.dir)
    rc.replace(b.dir, server, after_swap_hook=lambda: sql(
        cluster, b.db, "DELETE FROM student_configs WHERE student_name = 'Sample Learner One'"))
    j = rc.load_journal(b.dir)
    assert j["state"] == "rolled_back" and j["outcome"] == "verify_failed"
    assert fingerprint(cluster, b.db) == before and (b.dir / ".env").read_text() == env_before
    assert j["names"]["failed"] in databases(cluster)


# ── Usable when Bede cannot start; nothing leaks ────────────────────────────

def test_when_the_database_cannot_be_reached_the_backup_can_still_be_checked(world, cluster, monkeypatch):
    b = world["b"]
    before, dbs = fingerprint(cluster, b.db), databases(cluster)
    monkeypatch.setattr(wizard, "RECOVERY_MODE", True)
    monkeypatch.setenv("BEDE_RECOVER_REASON", "no_database")
    monkeypatch.setenv("BEDE_LIVE_PGPORT", "1")                 # nothing listens there
    w = tool(b, world["drive"])
    try:
        st, loc, _ = w.get("/")
        assert loc == "/recover"
        _, _, body = w.get("/recover")
        assert "database is not running" in body and "You can still get your records back" in body
        st, loc, _ = choose_and_unlock(w, world["key"])
        assert loc == "/recover/check"
        st, _, body = w.post("/recover/check")
        assert st == 422 and "The backup itself checked out" in body and "bede@agnusdei.ai" in body
    finally:
        w.close()
    monkeypatch.setenv("BEDE_LIVE_PGPORT", str(cluster["port"]))
    _nothing_changed(world, cluster, before, dbs)


def test_no_key_settings_or_learner_content_in_logs_pages_or_files(world, cluster, monkeypatch):
    b, key = world["b"], world["key"]
    connections = []
    real_connect = socket.socket.connect

    def watch(self, address):
        connections.append(address)
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", watch)
    review, result, _, w = restore_through_pages(world, b)
    secrets_ = {key, key.lower(), key.replace("-", ""), world["a"].env["MASTER_SECRET"],
                world["a"].env["SECRET_KEY"], *recovery_key.groups(key)}
    content = {"Sample Learner", "SAMPLE-UNIT"}
    log = w.log.getvalue()
    journal = (b.dir / "backups" / rc.JOURNAL_NAME).read_text()
    for s in secrets_:
        assert s not in log and s not in review and s not in result and s not in journal
    for s in content:
        assert s not in log and s not in journal and s not in review and s not in result
    # Only this computer: loopback (the database, the app) or a unix socket.
    for address in connections:
        assert isinstance(address, str) or address[0] in ("127.0.0.1", "::1", "localhost"), address
    assert re.search(r"BEDE-B300", result) is None          # no contact box on success


def test_records_are_not_replaced_while_bedes_app_is_still_connected(world, cluster):
    b = world["b"]
    env_before = (b.dir / ".env").read_text()
    w = tool(b, world["drive"])
    try:
        choose_and_unlock(w, world["key"])
        w.post("/recover/check")
        w.post("/recover/confirm")
    finally:
        w.close()
    b.start_app()                                   # launch.sh did not stop it
    assert rc.on_start(b.dir, b.env, resumed=True) == rc.EXIT_STOP_APP
    j = rc.load_journal(b.dir)
    assert j["state"] == "confirmed"
    # Nothing renamed: the live records keep their name, no recovery point was
    # made, and the staged copy is still separate. (The running app itself
    # writes as it starts, so the records' fingerprint is not compared here.)
    assert b.db in databases(cluster) and j["names"]["staged"] in databases(cluster)
    assert j["names"]["before"] not in databases(cluster)
    assert (b.dir / ".env").read_text() == env_before
    with pytest.raises(rc.RecoveryError) as err:
        rc.replace(b.dir, rc.LiveServer(b.env))
    assert err.value.code == "still_running"
    b.stop_app()


def test_only_the_tools_own_staged_copy_can_ever_be_dropped():
    server = rc.LiveServer.__new__(rc.LiveServer)
    server.sql = lambda *a, **k: pytest.fail("nothing may be dropped")
    for name in ("bede", "bede_before_restore_20261207120000", "bede_failed_restore_20261207120000",
                 "bede_restore_", "other"):
        with pytest.raises(rc.RecoveryError):
            server.drop_staged(name)
