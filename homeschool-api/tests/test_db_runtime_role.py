"""The API runs without schema rights; only the migrator changes the schema.

The release contract (docs/release/NATIVE_INSTALLER_RELEASE_CONTRACT.md,
"Privileged administration and least-privilege identities") asks for a
runtime role, bede_app, with only the data access it needs and no schema
DDL, and a separate migrator that owns the schema. Before this, the API
connected as `sage`, the PostgreSQL image's bootstrap superuser, and ran
``Base.metadata.create_all`` itself at startup.

Three layers, each pinned here:

* The migrator (core/db_migrate.py) creates every table ``main`` registers
  and creates/updates the role with the required flags and grants. Its
  PostgreSQL behavior is tested against a real server: set
  ``BEDE_ROLE_PG_ADMIN_URL`` to a superuser connection (CI does, in
  .github/workflows/db-runtime-role-postgres.yml); ``BEDE_REQUIRE_PG=1``
  turns an unreachable server into a failure instead of a skip.
* The API runs no DDL when ``DB_SCHEMA_MANAGED_BY_MIGRATOR`` is set, and the
  real API boots and serves connected as bede_app.
* The deployment wires it: compose runs the migrator first with the owner's
  credentials, the API never receives them, and an existing install's .env is
  switched over by scripts/db_runtime_role_env.sh without touching data.
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest
import yaml
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from core import db_migrate
from core.config import settings

API_DIR = Path(__file__).resolve().parents[1]
REPO = API_DIR.parent
ADMIN_URL = os.environ.get(
    "BEDE_ROLE_PG_ADMIN_URL",
    "postgresql+asyncpg://postgres:pgadmin@127.0.0.1:5432/postgres",
)


# ── Migrator: what it creates (no server needed) ──────────────────────────────

def _tables_in_a_fresh_interpreter(statement: str) -> set[str]:
    """Each side runs in its own interpreter: in this one, `main` is already
    imported and every table is on the shared Base whatever the migrator
    imports."""
    code = ("import json; from core.database import Base; " + statement +
            "; print(json.dumps(sorted(Base.metadata.tables)))")
    env = {**os.environ, "DATABASE_URL": os.environ.get("DATABASE_URL") or
           f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/t.sqlite"}
    out = subprocess.run([sys.executable, "-c", code], cwd=str(API_DIR), env=env,
                         capture_output=True, text=True, check=True).stdout
    return set(json.loads(out.strip().splitlines()[-1]))


def test_the_migrator_creates_every_table_main_registers():
    """The migrator imports the table modules itself instead of booting the
    app. If a fourth module ever declares tables and only `main` imports it,
    the migrator would skip them and the no-DDL API could never create them:
    so compare against what `main` actually registers."""
    migrator = _tables_in_a_fresh_interpreter(
        "from core import db_migrate; db_migrate.schema_metadata()")
    app = _tables_in_a_fresh_interpreter("import main")
    assert migrator == app
    assert len(app) > 50


def test_the_migrator_creates_the_schema_on_sqlite(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path}/m.sqlite"
    report = asyncio.run(db_migrate.migrate(url, "bede_app", "pw"))
    assert report.dialect == "sqlite"
    assert report.runtime_role is None
    assert any("not PostgreSQL" in n for n in report.notes)

    async def tables():
        eng = create_async_engine(url, poolclass=NullPool)
        async with eng.connect() as conn:
            names = await conn.run_sync(lambda c: set(sa_inspect(c).get_table_names()))
        await eng.dispose()
        return names

    assert set(db_migrate.schema_metadata().tables) <= asyncio.run(tables())


@pytest.mark.parametrize("bad", ["", "Bede_App", "bede-app", "bede_app; drop", "1bede", "x" * 64])
def test_the_role_name_must_be_a_plain_identifier(bad):
    with pytest.raises(db_migrate.MigrationRefused):
        db_migrate.validate_role_name(bad)


def test_the_migrator_cli_never_prints_the_url(monkeypatch, capsys, caplog):
    """A failure reports the exception type only: the URL carries the owner's
    password."""
    secret = "owner-secret-" + secrets.token_hex(8)
    monkeypatch.setenv("DATABASE_URL", f"postgresql+asyncpg://sage:{secret}@127.0.0.1:1/bede")
    monkeypatch.setenv("BEDE_APP_DB_PASSWORD", "")
    assert db_migrate.main() == 1
    assert secret not in capsys.readouterr().err + caplog.text


# ── The API's side: no DDL when the migrator owns the schema ──────────────────

def _sqlite_engine(tmp_path):
    return create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/api.sqlite", poolclass=NullPool)


def _table_names(engine):
    async def run():
        async with engine.connect() as conn:
            return await conn.run_sync(lambda c: set(sa_inspect(c).get_table_names()))
    return asyncio.run(run())


def test_create_tables_runs_no_ddl_when_the_migrator_owns_the_schema(tmp_path, monkeypatch):
    import core.database as database

    engine = _sqlite_engine(tmp_path)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(settings, "db_schema_managed_by_migrator", True)
    assert asyncio.run(database.create_tables()) is False
    assert _table_names(engine) == set()


def test_create_tables_keeps_the_single_user_default(tmp_path, monkeypatch):
    """Development, tests and older deployments: unchanged."""
    import core.database as database

    engine = _sqlite_engine(tmp_path)
    monkeypatch.setattr(database, "engine", engine)
    assert settings.db_schema_managed_by_migrator is False
    assert asyncio.run(database.create_tables()) is True
    assert "audit_log" in _table_names(engine)


def test_the_lifespan_reaches_ddl_only_through_create_tables():
    """The startup path is the one call site; any second DDL call in the
    lifespan would run as bede_app and fail."""
    import inspect
    import main

    source = inspect.getsource(main.lifespan)
    assert "await create_tables()" in source
    assert "create_all" not in source


# ── Deployment wiring ─────────────────────────────────────────────────────────

def _compose():
    return yaml.safe_load((REPO / "docker-compose.yml").read_text())


def _env_block(service):
    return dict(line.split("=", 1) for line in _compose()["services"][service]["environment"])


def test_compose_runs_the_migrator_to_completion_before_the_api():
    services = _compose()["services"]
    migrate = services["migrate"]
    assert migrate["command"] == ["python", "-m", "core.db_migrate"]
    assert migrate["restart"] == "no"
    assert migrate["build"] == services["api"]["build"]
    assert services["api"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert migrate["depends_on"]["db"] == {"condition": "service_healthy", "required": False}
    assert migrate["read_only"] is True and migrate["cap_drop"] == ["ALL"]


def test_the_migrator_gets_the_owner_and_the_api_does_not():
    migrate, api = _env_block("migrate"), _env_block("api")
    assert migrate["DATABASE_URL"].startswith("${MIGRATOR_DATABASE_URL:-${DATABASE_URL")
    assert migrate["BEDE_APP_DB_PASSWORD"] == "${BEDE_APP_DB_PASSWORD:-}"
    assert api["DB_SCHEMA_MANAGED_BY_MIGRATOR"] == "true"
    leaked = [k for k, v in api.items()
              if "MIGRATOR_DATABASE_URL" in v or "POSTGRES_PASSWORD" in v
              or k in ("MIGRATOR_DATABASE_URL", "POSTGRES_PASSWORD", "BEDE_APP_DB_PASSWORD")]
    assert leaked == [], f"the API container must not receive owner credentials: {leaked}"


def test_the_operator_bundle_ships_the_migrator_as_the_api_image():
    source = (REPO / "packaging" / "build_operator_bundle.py").read_text()
    assert '"migrate": "api"' in source


def test_make_restore_and_update_run_the_role_steps():
    makefile = (REPO / "Makefile").read_text()
    restore = makefile.split("db-restore:", 1)[1].split("\nclean:", 1)[0]
    assert "docker compose run --rm migrate" in restore
    update = makefile.split("\nupdate:", 1)[1].split("\ndb-runtime-role:", 1)[0]
    assert "bash scripts/db_runtime_role_env.sh .env" in update
    assert update.index("db_runtime_role_env.sh") < update.index("docker compose up")


# ── The .env switch for an existing install ───────────────────────────────────

_SCRIPT = REPO / "scripts" / "db_runtime_role_env.sh"


def _run_switch(env_file):
    return subprocess.run(["bash", str(_SCRIPT), str(env_file)], capture_output=True, text=True,
                          check=True)


def _parse(env_file):
    out = {}
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v
    return out


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_an_existing_local_install_is_switched_once_and_kept(tmp_path):
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=s\nCOMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=ownerpw\n"
                   "DATABASE_URL=postgresql+asyncpg://sage:ownerpw@db:5432/bede\nOTHER=kept\n")
    _run_switch(env)
    first = _parse(env)
    app = first["BEDE_APP_DB_PASSWORD"]
    assert len(app) == 48
    assert first["DATABASE_URL"] == f"postgresql+asyncpg://bede_app:{app}@db:5432/bede"
    assert first["MIGRATOR_DATABASE_URL"] == "postgresql+asyncpg://sage:ownerpw@db:5432/bede"
    assert first["POSTGRES_PASSWORD"] == "ownerpw" and first["OTHER"] == "kept"
    assert oct(env.stat().st_mode & 0o777) == "0o600"

    before = env.read_text()
    assert "already using bede_app" in _run_switch(env).stdout
    assert env.read_text() == before


@pytest.mark.parametrize("content", [
    # A managed database.
    "DATABASE_URL=postgresql+asyncpg://user:pw@neon.example/db?ssl=require\n",
    # Local, but a hand-edited URL the script does not recognize.
    "COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\n"
    "DATABASE_URL=postgresql+asyncpg://someone:else@db:5432/bede\n",
])
def test_anything_but_the_standard_local_shape_is_left_alone(tmp_path, content):
    env = tmp_path / ".env"
    env.write_text(content)
    _run_switch(env)
    assert env.read_text() == content


def test_an_existing_app_password_is_kept(tmp_path):
    env = tmp_path / ".env"
    env.write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\nBEDE_APP_DB_PASSWORD=keepme\n"
                   "DATABASE_URL=postgresql+asyncpg://sage:pw@db:5432/bede\n")
    _run_switch(env)
    assert _parse(env)["DATABASE_URL"] == "postgresql+asyncpg://bede_app:keepme@db:5432/bede"


from test_installer_feature_choices import _ANSWERS, _run_setup, sandbox  # noqa: E402,F401


def test_setup_sh_gives_the_api_the_runtime_role_and_keeps_it_on_a_rerun(sandbox):  # noqa: F811
    env, _ = _run_setup(sandbox, _ANSWERS)
    owner, app = env["POSTGRES_PASSWORD"], env["BEDE_APP_DB_PASSWORD"]
    assert len(app) == 48 and app != owner
    assert env["DATABASE_URL"] == f"postgresql+asyncpg://bede_app:{app}@db:5432/bede"
    assert env["MIGRATOR_DATABASE_URL"] == f"postgresql+asyncpg://sage:{owner}@db:5432/bede"
    again, _ = _run_setup(sandbox, "y\n" + _ANSWERS)
    assert again["BEDE_APP_DB_PASSWORD"] == app and again["POSTGRES_PASSWORD"] == owner


# ── PostgreSQL: the role itself ───────────────────────────────────────────────

def _pg_admin_available() -> bool:
    async def probe():
        eng = create_async_engine(ADMIN_URL, poolclass=NullPool)
        try:
            async with eng.connect() as conn:
                return bool((await conn.execute(text(
                    "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"))).scalar())
        except Exception:
            return False
        finally:
            await eng.dispose()
    return asyncio.run(probe())


@pytest.fixture
def pg():
    """A fresh database owned by the superuser (as `sage` is in compose), a
    unique runtime role name, and cleanup of both."""
    if not _pg_admin_available():
        if os.environ.get("BEDE_REQUIRE_PG") == "1":
            pytest.fail("Postgres superuser required (BEDE_REQUIRE_PG=1) but unreachable")
        pytest.skip("no Postgres superuser at BEDE_ROLE_PG_ADMIN_URL")
    tag = secrets.token_hex(4)
    db_name, role = f"bede_role_{tag}", f"bede_app_{tag}"
    admin = make_url(ADMIN_URL)

    async def admin_exec(*sql):
        eng = create_async_engine(ADMIN_URL, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        async with eng.connect() as conn:
            for s in sql:
                await conn.execute(text(s))
        await eng.dispose()

    asyncio.run(admin_exec(f"CREATE DATABASE {db_name}"))
    owner_url = admin.set(database=db_name).render_as_string(hide_password=False)
    password = "app-" + secrets.token_hex(12)
    app_url = admin.set(database=db_name, username=role, password=password)\
        .render_as_string(hide_password=False)
    yield {"owner": owner_url, "app": app_url, "role": role, "password": password,
           "db": db_name, "admin_exec": admin_exec}
    asyncio.run(admin_exec(
        f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{db_name}'",
        f"DROP DATABASE IF EXISTS {db_name}",
        f"DROP ROLE IF EXISTS {role}",
    ))


async def _run(url, *sql, fetch=False):
    eng = create_async_engine(url, poolclass=NullPool)
    try:
        async with eng.begin() as conn:
            result = None
            for s in sql:
                result = await conn.execute(text(s))
            return result.all() if fetch else None
    finally:
        await eng.dispose()


def _refused(url, sql):
    try:
        asyncio.run(_run(url, sql))
    except Exception as exc:  # noqa: BLE001
        return "permission denied" in str(exc) or "must be owner" in str(exc)
    return False


def test_the_runtime_role_has_the_required_flags_and_owns_nothing(pg):
    report = asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    assert report.runtime_role == pg["role"]
    flags = asyncio.run(_run(pg["owner"], (
        "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
        f"FROM pg_roles WHERE rolname = '{pg['role']}'"), fetch=True))
    assert flags == [(True, False, False, False, False, False)]
    owned = asyncio.run(_run(pg["owner"], (
        "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
        f"WHERE r.rolname = '{pg['role']}'"), fetch=True))
    assert owned == [(0,)]


def test_an_existing_role_with_extra_rights_is_brought_back_to_the_contract(pg):
    """A role made by hand (or by an older tool) with more than it should
    have is reset, not trusted."""
    asyncio.run(pg["admin_exec"](
        f"CREATE ROLE {pg['role']} LOGIN CREATEDB CREATEROLE REPLICATION BYPASSRLS PASSWORD 'old'"))
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    flags = asyncio.run(_run(pg["owner"], (
        "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
        f"FROM pg_roles WHERE rolname = '{pg['role']}'"), fetch=True))
    assert flags == [(True, False, False, False, False, False)]


@pytest.mark.parametrize("ddl", [
    "CREATE TABLE intruder (id int)",
    "CREATE TEMP TABLE intruder (id int)",
    "ALTER TABLE audit_log ADD COLUMN intruder int",
    "DROP TABLE audit_log",
    "TRUNCATE audit_log",
    "CREATE INDEX intruder ON audit_log (created_at)",
    "CREATE FUNCTION intruder() RETURNS int AS 'SELECT 1' LANGUAGE sql",
    "DROP TRIGGER trg_pilot_assessment_transitions_no_update ON pilot_assessment_transitions",
    "CREATE SCHEMA intruder",
])
def test_the_runtime_role_cannot_change_the_schema(pg, ddl):
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    assert _refused(pg["app"], ddl), ddl


def test_the_runtime_role_can_read_and_write_rows(pg):
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    rows = asyncio.run(_run(
        pg["app"],
        # audit_log's id comes from a sequence, so this also proves USAGE on it.
        "INSERT INTO audit_log (event_enc, created_at) VALUES ('\\x00', now())",
        "UPDATE audit_log SET event_enc = '\\x01'",
        "SELECT event_enc FROM audit_log",
        fetch=True))
    assert rows == [(b"\x01",)]
    asyncio.run(_run(pg["app"], "DELETE FROM audit_log"))
    assert asyncio.run(_run(pg["app"], "SELECT count(*) FROM audit_log", fetch=True)) == [(0,)]


def test_a_table_the_migrator_adds_later_is_covered_by_default_privileges(pg):
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    asyncio.run(_run(pg["owner"], "CREATE TABLE added_next_release (id bigserial primary key, v text)"))
    rows = asyncio.run(_run(pg["app"], "INSERT INTO added_next_release (v) VALUES ('x')",
                            "SELECT v FROM added_next_release", fetch=True))
    assert rows == [("x",)]


def test_an_install_with_sage_owned_tables_upgrades_in_place(pg):
    """The upgrade: tables created the old way (by the owner, at API
    startup), with data and no runtime role. One migrator run later the data
    is intact and readable as the runtime role; a second run changes nothing
    and a changed password takes effect."""
    from core.database import Base

    async def old_startup():
        eng = create_async_engine(pg["owner"], poolclass=NullPool)
        async with eng.begin() as conn:
            await conn.run_sync(db_migrate.schema_metadata().create_all)
            await conn.execute(text(
                "INSERT INTO encryption_config (key, value, created_at) "
                "VALUES ('sample_marker', '\\x01', now())"))
        await eng.dispose()

    asyncio.run(old_startup())
    assert len(Base.metadata.tables) > 50
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    marker = "SELECT key FROM encryption_config WHERE key = 'sample_marker'"
    assert asyncio.run(_run(pg["app"], marker, fetch=True)) == [("sample_marker",)]

    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    assert asyncio.run(_run(pg["app"], marker, fetch=True)) == [("sample_marker",)]

    rotated = "rotated-" + secrets.token_hex(8)
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], rotated))
    new_url = make_url(pg["app"]).set(password=rotated).render_as_string(hide_password=False)
    assert asyncio.run(_run(new_url, marker, fetch=True)) == [("sample_marker",)]
    with pytest.raises(Exception):
        asyncio.run(_run(pg["app"], "SELECT 1"))


def test_a_restore_into_a_recreated_schema_gets_its_grants_back(pg):
    """`make db-restore` after a wipe: the recreated schema carries no grant
    for the runtime role until the migrator runs again."""
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    asyncio.run(_run(pg["owner"], "DROP SCHEMA public CASCADE", "CREATE SCHEMA public"))
    asyncio.run(_run(pg["owner"], "CREATE TABLE restored_table (id int)"))
    # With no USAGE on the schema, PostgreSQL drops it from the search path,
    # so the table reads as missing rather than forbidden.
    with pytest.raises(Exception, match="does not exist|permission denied"):
        asyncio.run(_run(pg["app"], "SELECT * FROM restored_table"))
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    assert asyncio.run(_run(pg["app"], "SELECT count(*) FROM restored_table", fetch=True)) == [(0,)]


def test_the_migrator_refuses_to_run_as_the_runtime_role(pg):
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    with pytest.raises(db_migrate.MigrationRefused):
        asyncio.run(db_migrate.migrate(pg["app"], pg["role"], pg["password"]))


def test_the_migrator_refuses_a_role_that_inherits_the_owner(pg):
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    owner = make_url(pg["owner"]).username
    asyncio.run(pg["admin_exec"](f"GRANT {owner} TO {pg['role']}"))
    try:
        with pytest.raises(db_migrate.MigrationRefused, match="member of the schema owner"):
            asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    finally:
        asyncio.run(pg["admin_exec"](f"REVOKE {owner} FROM {pg['role']}"))


def test_the_migrator_refuses_a_role_that_owns_a_table(pg):
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    asyncio.run(pg["admin_exec"](f"ALTER ROLE {pg['role']} CREATEDB"))
    asyncio.run(_run(pg["owner"], "CREATE TABLE owned_by_app (id int)",
                     f"ALTER TABLE owned_by_app OWNER TO {pg['role']}"))
    with pytest.raises(db_migrate.MigrationRefused, match="owns 1 relation"):
        asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))


# ── PostgreSQL: the real API, connected as the runtime role ───────────────────

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _boot_api(database_url, managed: bool):
    port = _free_port()
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": database_url,
        "DB_SCHEMA_MANAGED_BY_MIGRATOR": "true" if managed else "false",
        "ANTHROPIC_API_KEY": "sk-ant-test-key",
        "SECRET_KEY": "test-secret-key-" + "x" * 32,
        "MASTER_SECRET": "test-master-secret-" + "y" * 32,
        "PARENT_PASSWORD": "role-test-parent-password",
        "CHILD_PIN": "0000",
        "PRODUCTION": "false",
    })
    out = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(API_DIR), env=env, stdout=out, stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            if httpx.get(f"{base}/health", timeout=1.0).status_code == 200:
                return proc, base, out
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    return proc, None, out


def _stop(proc, out):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    out.seek(0)
    text_ = out.read()
    out.close()
    return text_


def test_the_api_boots_and_serves_as_the_runtime_role(pg):
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    proc, base, out = _boot_api(pg["app"], managed=True)
    try:
        assert base, "API did not become healthy as the runtime role:\n" + _stop(proc, out)[-8000:]
        # A request that writes: a failed login records its audit event and
        # the lockout counter, as bede_app.
        r = httpx.post(f"{base}/auth/login", json={"role": "parent", "credential": "wrong"},
                       timeout=10)
        assert r.status_code == 401
        users = asyncio.run(_run(pg["owner"], (
            f"SELECT DISTINCT usename FROM pg_stat_activity WHERE datname = '{pg['db']}' "
            "AND pid <> pg_backend_pid()"), fetch=True))
        assert (pg["role"],) in users
    finally:
        log = _stop(proc, out)
    assert "no DDL at startup" in log
    # Startup itself wrote as bede_app (the encryption key material).
    assert asyncio.run(_run(pg["owner"], "SELECT count(*) FROM encryption_config",
                            fetch=True))[0][0] >= 2
    time.sleep(0.5)
    events = asyncio.run(_run(pg["owner"], "SELECT count(*) FROM audit_log", fetch=True))[0][0]
    assert events >= 1


def test_without_the_setting_a_missing_table_stops_the_runtime_role_at_boot(pg):
    """The control for the test above: the setting is what keeps the API
    from attempting DDL. Without it, a table the release added and the
    migrator has not created makes startup try CREATE TABLE as bede_app,
    which is refused, and the API does not come up."""
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    asyncio.run(_run(pg["owner"], "DROP TABLE student_collection_state"))
    proc, base, out = _boot_api(pg["app"], managed=False)
    log = _stop(proc, out)
    assert base is None
    assert "FATAL" in log and "permission denied" in log
