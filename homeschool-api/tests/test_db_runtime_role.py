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

Backups run as a fourth identity, bede_backup, which the migrator also keeps:
it can read every table and sequence and change nothing. Compose's ``backup``
service holds only that credential, ``make db-backup`` and
scripts/campus_backup.py dump through it (scripts/db_dump.sh, which falls
back to the old owner dump, with a note, on an install with no backup user),
and a dump taken that way restores with its data and grants, including onto
an install without that user (scripts/db_restore.sh leaves out grants to
users the database lacks; ``make db-restore`` re-runs the migrator). The
schema owner stays the image's bootstrap superuser, used only by the one-shot
migrator; core/db_migrate.py's docstring says why no separate owner role.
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
    assert migrate["BEDE_BACKUP_DB_PASSWORD"] == "${BEDE_BACKUP_DB_PASSWORD:-}"
    assert migrate["BEDE_BACKUP_DB_USER"] == "${BEDE_BACKUP_DB_USER:-bede_backup}"
    assert api["DB_SCHEMA_MANAGED_BY_MIGRATOR"] == "true"
    leaked = [k for k, v in api.items()
              if "MIGRATOR_DATABASE_URL" in v or "POSTGRES_PASSWORD" in v
              or "BEDE_BACKUP_DB_PASSWORD" in v
              or k in ("MIGRATOR_DATABASE_URL", "POSTGRES_PASSWORD", "BEDE_APP_DB_PASSWORD",
                       "BEDE_BACKUP_DB_PASSWORD")]
    assert leaked == [], f"the API container must not receive owner or backup credentials: {leaked}"


_DB_SECRETS = ("POSTGRES_PASSWORD", "MIGRATOR_DATABASE_URL", "DATABASE_URL",
               "BEDE_APP_DB_PASSWORD", "BEDE_BACKUP_DB_PASSWORD")


def test_the_backup_service_holds_only_the_backup_credential():
    """pg_dump runs in its own container, connected over the network as the
    read-only role, and that one password is the only database secret it
    receives. Never started by `up` (its own profile)."""
    backup = _compose()["services"]["backup"]
    assert backup["image"] == _compose()["services"]["db"]["image"]
    assert backup["profiles"] == ["backup"]
    assert backup["entrypoint"] == ["pg_dump", "--no-password"]
    env = _env_block("backup")
    assert env == {
        "PGHOST": "db", "PGPORT": "5432", "PGDATABASE": "bede",
        "PGUSER": "${BEDE_BACKUP_DB_USER:-bede_backup}",
        "PGPASSWORD": "${BEDE_BACKUP_DB_PASSWORD:-}",
    }
    for name, service in _compose()["services"].items():
        if name in ("backup", "migrate"):
            continue
        values = " ".join(service.get("environment") or [])
        assert "BEDE_BACKUP_DB_PASSWORD" not in values, name
    assert backup["read_only"] is True and backup["cap_drop"] == ["ALL"]
    assert backup["user"] == "postgres" and backup["restart"] == "no"
    assert backup["depends_on"]["db"] == {"condition": "service_healthy", "required": False}


def _workflow_steps(name):
    wf = yaml.safe_load((REPO / ".github" / "workflows" / name).read_text())
    return [step for job in wf["jobs"].values() for step in job.get("steps", [])]


def _step(name, prefix):
    matches = [s for s in _workflow_steps(name) if s.get("name", "").startswith(prefix)]
    assert len(matches) == 1, f"{name}: expected one step named {prefix!r}"
    return matches[0]["run"]


def test_production_regression_proves_the_backup_runs_as_the_read_only_role():
    """The full-stack job: it cannot run from the authoring sandbox, so its
    shape is pinned here. Before the real `make db-backup` it proves the
    backup service's session IS bede_backup (current_user, a refused DELETE,
    and a dump that fails once that role's grant is revoked, which a
    superuser's would not), puts the grant back with the migrator, and after
    `make db-restore` compares the grants as well as the data."""
    run = _step("production-regression.yml", "Confirm local Postgres backup/restore")
    order = [
        "--entrypoint psql backup -At -c 'SELECT current_user')\" = \"bede_backup\"",
        "-c 'DELETE FROM audit_log'; then",
        'psql_sage "REVOKE SELECT ON audit_log FROM bede_backup"',
        "if docker compose run --rm -T backup > /dev/null; then",
        "docker compose run --rm migrate",
        'psql_sage "$acls" > before-acls.txt',
        "make db-backup",
        'DROP SCHEMA public CASCADE',
        'make db-restore FILE="$BACKUP_FILE"',
        "diff before-data.sql after-data.sql",
        'psql_sage "$acls" > after-acls.txt',
        "diff before-acls.txt after-acls.txt",
        "diff before-default-acls.txt after-default-acls.txt",
    ]
    positions = [run.index(marker) for marker in order]
    assert positions == sorted(positions), "the backup/restore proof is out of order"
    assert "grep -q 'bede_backup=r/' before-acls.txt" in run
    # Nothing in that step takes the backup itself as the owner.
    assert "pg_dump -U sage bede >" not in run


def test_production_regression_checks_the_backup_role_and_its_credential():
    run = _step("production-regression.yml", "Confirm the API runs as")
    assert "rolname = 'bede_backup'\")\" = \"truefalsefalsefalsefalsefalse\"" in run
    assert "WHERE r.rolname = 'bede_backup'\")\" = \"0\"" in run
    assert "BEDE_BACKUP_DB_PASSWORD)=" in run  # the api env leak check covers it
    assert '["PGDATABASE", "PGHOST", "PGPASSWORD", "PGPORT", "PGUSER"]' in run
    generated = _step("production-regression.yml", "Verify the generated .env")
    assert "grep -q '^BEDE_BACKUP_DB_PASSWORD=' .env" in generated
    local = _step("production-regression.yml", "Validate local-DB mode")
    assert "BEDE_BACKUP_DB_PASSWORD=backpass" in local
    assert "test -z \"$(docker compose config --services | grep '^backup$')\"" in local


def test_the_campus_backup_job_creates_the_backup_role_before_dumping():
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "campus-backup.yml").read_text())
    job = wf["jobs"]["live-postgres-restore"]
    assert job["env"]["BEDE_BACKUP_DB_PASSWORD"]
    run = _step("campus-backup.yml", "Prove encrypted backup")
    assert run.index("docker compose run --rm migrate") < run.index("campus_backup.py backup")
    paths = (wf.get("on") or wf[True])["pull_request"]["paths"]
    assert "homeschool-api/core/db_migrate.py" in paths and "docker-compose.yml" in paths
    # campus_backup.py runs these three, so a change to one alone runs the job.
    for script in ("scripts/db_dump.sh", "scripts/db_restore.sh", "scripts/db_runtime_role_env.sh"):
        assert script in paths, script


@pytest.mark.parametrize("path", [
    "docker-compose.yml", "Makefile", "setup.sh", "scripts/db_runtime_role_env.sh",
    "packaging/build_operator_bundle.py", "packaging/bundle/start.sh", "scripts/campus_backup.py",
    "docs/PRODUCTION_SETUP.md", "scripts/db_dump.sh", "scripts/db_restore.sh",
])
def test_api_tests_run_when_a_file_this_suite_reads_changes(path):
    """test.yml computes relevant=false for a change outside its filter and
    skips api-tests; each file read here must be a whole alternative of that
    filter (a substring match would pass for a path nested in another)."""
    workflow = (REPO / ".github" / "workflows" / "test.yml").read_text()
    line = next(ln for ln in workflow.splitlines() if "grep -qE '^(homeschool-api/" in ln)
    alternatives = line.split("'^(", 1)[1].split(")'", 1)[0].split("|")
    assert path.replace(".", "\\.") in alternatives, path


def test_the_postgres_role_workflow_runs_on_every_file_these_tests_read():
    """Without these paths a change to the backup wiring alone would skip the
    only job where the PostgreSQL half runs."""
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "db-runtime-role-postgres.yml").read_text())
    paths = set((wf.get("on") or wf[True])["pull_request"]["paths"])
    for path in ("scripts/campus_backup.py", "packaging/bundle/start.sh",
                 "packaging/build_operator_bundle.py", ".github/workflows/production-regression.yml",
                 ".github/workflows/campus-backup.yml", "scripts/setup_wizard/wizard.py",
                 "scripts/db_runtime_role_env.sh", "scripts/db_dump.sh", "scripts/db_restore.sh",
                 "Makefile", "docker-compose.yml"):
        assert path in paths, path
    steps = [s.get("run", "") for s in wf["jobs"]["runtime-role"]["steps"]]
    assert any("pg_dump --version" in r for r in steps)


def test_the_operator_bundle_ships_the_migrator_as_the_api_image():
    source = (REPO / "packaging" / "build_operator_bundle.py").read_text()
    assert '"migrate": "api"' in source


def _make_target(name):
    makefile = (REPO / "Makefile").read_text()
    body = makefile.split(f"\n{name}:", 1)[1]
    return body.split("\n\n", 1)[0]


_CONVERT = "bash scripts/db_runtime_role_env.sh .env"


@pytest.mark.parametrize("target", ["start", "restart", "update"])
def test_every_make_start_brings_the_env_up_to_date_first(target):
    """No separate step and no second run: whatever starts the stack converts
    an older .env before `docker compose up` reads it."""
    recipe = _make_target(target)
    assert _CONVERT in recipe
    assert recipe.index(_CONVERT) < recipe.index("docker compose up")


def test_make_restore_and_update_run_the_role_steps():
    restore = _make_target("db-restore")
    assert "docker compose run --rm migrate" in restore
    # The replay (as sage, through scripts/db_restore.sh, which leaves out
    # grants to users this install lacks), then the conversion, then the
    # migrator that puts this install's grants back.
    assert restore.index("bash scripts/db_restore.sh < $(FILE)") < restore.index(_CONVERT) \
        < restore.index("docker compose run --rm migrate")
    assert "psql -U sage" not in restore
    update = _make_target("update")
    assert _CONVERT in update
    assert update.index("db_runtime_role_env.sh") < update.index("docker compose up")


def test_there_is_no_manual_role_target_left():
    makefile = (REPO / "Makefile").read_text()
    assert "\ndb-runtime-role:" not in makefile and "db-runtime-role" not in makefile


def test_make_db_backup_dumps_as_the_backup_role_and_fails_closed():
    backup = _make_target("db-backup")
    # scripts/db_dump.sh does the conversion, the migrator and the dump (the
    # order and the owner fallback are tested by running it, below).
    assert "bash scripts/db_dump.sh > $$F" in backup
    assert "pg_dump" not in backup and "-U sage" not in backup
    # A failed dump leaves no file that looks like a backup.
    assert "rm -f $$F" in backup and "exit 1" in backup and "umask 077" in backup
    makefile = (REPO / "Makefile").read_text()
    assert "pg_dump -U sage" not in makefile


def test_the_operator_bundle_converts_an_older_env_before_it_starts():
    build = (REPO / "packaging" / "build_operator_bundle.py").read_text()
    assert '"scripts" / "db_runtime_role_env.sh", out / "db_runtime_role_env.sh"' in build
    start = (REPO / "packaging" / "bundle" / "start.sh").read_text()
    call = "bash ./db_runtime_role_env.sh .env"
    assert call in start
    assert start.index(call) < start.index("config --quiet") < start.index("up -d --no-build")


def _campus_backup():
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import campus_backup
    finally:
        sys.path.pop(0)
    return campus_backup


def test_campus_backup_dumps_through_the_dump_script_and_restores_the_grants(
        tmp_path, monkeypatch):
    """scripts/campus_backup.py, invoked for real with subprocess replaced: the
    dump command is scripts/db_dump.sh (which converts .env and runs the
    migrator before dumping, tested by running it below), and a restore
    converts .env, runs the migrator, replays through scripts/db_restore.sh,
    and runs the migrator again."""
    campus_backup = _campus_backup()
    scripts = REPO / "scripts"
    assert campus_backup.BACKUP_COMMAND == [
        "bash", str(scripts / "db_dump.sh"), "--clean", "--if-exists"]
    assert campus_backup.CONVERT_COMMAND == [
        "bash", str(scripts / "db_runtime_role_env.sh"), ".env"]
    assert campus_backup.RESTORE_COMMAND[:2] == ["bash", str(scripts / "db_restore.sh")]
    assert {"ON_ERROR_STOP=1", "--single-transaction"} <= set(campus_backup.RESTORE_COMMAND)
    calls = []

    class FakeProc:
        def __init__(self, args, stdout=None, stdin=None):
            calls.append(("popen", list(args)))
            self.stdout = __import__("io").BytesIO(b"-- dump\n") if stdout else None
            self.stdin = __import__("io").BytesIO() if stdin else None
            if self.stdin:
                self.stdin.close = lambda: None

        def wait(self):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(campus_backup.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(campus_backup.subprocess, "run",
                        lambda args, check: calls.append(("run", list(args))))
    archive = tmp_path / "b.enc"
    secret = "x" * 24
    campus_backup.backup(archive, secret)
    assert calls == [("popen", campus_backup.BACKUP_COMMAND)]
    calls.clear()
    campus_backup.restore(archive, secret, acknowledge=True)
    assert calls == [
        ("run", campus_backup.CONVERT_COMMAND),
        ("run", campus_backup.MIGRATE_COMMAND),
        ("popen", campus_backup.RESTORE_COMMAND),
        ("run", campus_backup.MIGRATE_COMMAND),
        ("run", campus_backup.AFTER_RESTORE_COMMAND),
    ]

    def fails(args, check):
        if args == campus_backup.AFTER_RESTORE_COMMAND:
            raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(campus_backup.subprocess, "run", fails)
    with pytest.raises(subprocess.CalledProcessError):  # never reported as restored
        campus_backup.restore(archive, secret, acknowledge=True)


# ── The dump and restore scripts, run for real with docker replaced ───────────

_FAKE_DOCKER = r"""#!/usr/bin/env bash
# Records each call (and whether .env holds a backup password at that moment),
# then behaves like the service it names.
{
  printf 'docker'; printf ' %s' "$@"
  if [[ -f .env ]] && grep -q '^BEDE_BACKUP_DB_PASSWORD=.' .env; then printf ' [env:backup]'; fi
  printf '\n'
} >> "$FAKE_DOCKER_LOG"
case " $* " in
  *" run --rm -T migrate "*|*" run --rm migrate "*)
    echo "migrator log line"   # a container log line can reach stdout
    [[ "$FAKE_FAIL" == migrate ]] && exit 2
    exit 0 ;;
  *" run --rm --no-deps -T --entrypoint python api -m scripts.signin_gate after-restore "*)
    [[ "$FAKE_FAIL" == signin_gate ]] && exit 1
    exit 0 ;;
  *" run --rm -T backup "*)
    [[ "$FAKE_FAIL" == backup ]] && { echo "-- partial"; exit 1; }
    echo "-- dump as the backup user" ;;
  *" exec -T db pg_dump "*)
    echo "-- dump as the owner" ;;
  *" exec -T db psql "*"-c SELECT rolname FROM pg_roles"*)
    printf '%s\n' "$FAKE_ROLES" ;;
  *" exec -T db psql "*)
    cat > "$FAKE_REPLAYED" ;;
  *) echo "unexpected docker call: $*" >&2; exit 99 ;;
esac
"""


@pytest.fixture
def fake_docker(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    docker = bindir / "docker"
    docker.write_text(_FAKE_DOCKER)
    docker.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    log = tmp_path / "docker.log"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    monkeypatch.setenv("FAKE_REPLAYED", str(tmp_path / "replayed.sql"))
    monkeypatch.setenv("FAKE_FAIL", "")
    monkeypatch.delenv("BEDE_BACKUP_DB_PASSWORD", raising=False)

    def calls():
        return [line for line in log.read_text().splitlines() if line]
    return {"work": work, "calls": calls, "replayed": tmp_path / "replayed.sql"}


def _dump(work, *args):
    return subprocess.run(["bash", str(REPO / "scripts" / "db_dump.sh"), *args], cwd=work,
                          capture_output=True, text=True)


_STANDARD_952 = ("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=ownerpw\n"
                 "BEDE_APP_DB_PASSWORD=apppw\n"
                 "MIGRATOR_DATABASE_URL=postgresql+asyncpg://sage:ownerpw@db:5432/bede\n"
                 "DATABASE_URL=postgresql+asyncpg://bede_app:apppw@db:5432/bede\n")


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_the_dump_script_converts_then_migrates_then_dumps_as_the_backup_user(fake_docker):
    """#952's shape (no backup password yet): the conversion writes one, the
    migrator runs with it in .env, then pg_dump runs in the backup service.
    Only the dump reaches stdout."""
    work = fake_docker["work"]
    (work / ".env").write_text(_STANDARD_952)
    result = _dump(work, "--clean", "--if-exists")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-- dump as the backup user\n"
    assert fake_docker["calls"]() == [
        "docker compose run --rm -T migrate [env:backup]",
        "docker compose run --rm -T backup --clean --if-exists [env:backup]",
    ]
    assert "Note:" not in result.stderr and "migrator log line" in result.stderr


@pytest.mark.parametrize("content", [
    # A hand-edited DATABASE_URL: the conversion leaves it alone.
    "COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\n"
    "DATABASE_URL=postgresql+asyncpg://someone:else@db:5432/bede\n",
    # A hand-edited MIGRATOR_DATABASE_URL: likewise.
    "COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=ownerpw\nBEDE_APP_DB_PASSWORD=apppw\n"
    "MIGRATOR_DATABASE_URL=postgresql+asyncpg://someone:else@db:5432/bede\n"
    "DATABASE_URL=postgresql+asyncpg://bede_app:apppw@db:5432/bede\n",
])
def test_an_install_the_conversion_leaves_alone_is_backed_up_as_before(fake_docker, content):
    """No backup password and none written: the dump is the owner's, through
    the db container, exactly as before the backup user existed, with one
    plain note. No migrator run that could fail it."""
    work = fake_docker["work"]
    (work / ".env").write_text(content)
    result = _dump(work, "--clean", "--if-exists")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-- dump as the owner\n"
    assert fake_docker["calls"]() == [
        "docker compose exec -T db pg_dump -U sage -d bede --clean --if-exists"]
    assert (work / ".env").read_text() == content
    notes = [ln for ln in result.stderr.splitlines() if ln.startswith("Note:")]
    assert len(notes) == 1 and "no read-only backup user" in notes[0]


def test_a_migrator_that_cannot_finish_falls_back_to_the_owner_dump(fake_docker):
    work = fake_docker["work"]
    (work / ".env").write_text(_STANDARD_952 + "BEDE_BACKUP_DB_PASSWORD=backpw\n")
    fake_docker_env = {**os.environ, "FAKE_FAIL": "migrate"}
    result = subprocess.run(["bash", str(REPO / "scripts" / "db_dump.sh")], cwd=work,
                            capture_output=True, text=True, env=fake_docker_env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-- dump as the owner\n"
    assert [c.split(" [")[0] for c in fake_docker["calls"]()] == [
        "docker compose run --rm -T migrate", "docker compose exec -T db pg_dump -U sage -d bede"]
    assert sum(ln.startswith("Note:") for ln in result.stderr.splitlines()) == 1


def test_a_failed_dump_as_the_backup_user_fails_and_is_not_retried(fake_docker):
    """Part of it may already be on stdout, so it is not retried as the
    owner; the caller discards the file."""
    work = fake_docker["work"]
    (work / ".env").write_text(_STANDARD_952 + "BEDE_BACKUP_DB_PASSWORD=backpw\n")
    result = subprocess.run(["bash", str(REPO / "scripts" / "db_dump.sh")], cwd=work,
                            capture_output=True, text=True,
                            env={**os.environ, "FAKE_FAIL": "backup"})
    assert result.returncode != 0
    assert not any("pg_dump -U sage" in c for c in fake_docker["calls"]())


def test_a_backup_password_set_in_the_shell_is_used_as_compose_would(fake_docker):
    """campus-backup.yml configures by environment, with no .env at all."""
    work = fake_docker["work"]
    result = subprocess.run(["bash", str(REPO / "scripts" / "db_dump.sh")], cwd=work,
                            capture_output=True, text=True,
                            env={**os.environ, "BEDE_BACKUP_DB_PASSWORD": "fromshell"})
    assert result.returncode == 0, result.stderr
    assert fake_docker["calls"]() == ["docker compose run --rm -T migrate",
                                      "docker compose run --rm -T backup"]


def _copy_make_tree(work):
    shutil.copy(REPO / "Makefile", work / "Makefile")
    (work / "scripts").mkdir()
    for name in ("db_dump.sh", "db_restore.sh", "db_runtime_role_env.sh"):
        shutil.copy(REPO / "scripts" / name, work / "scripts" / name)


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_make_db_backup_on_an_install_the_conversion_leaves_alone(fake_docker):
    """The real recipe: a backup that worked before this change still saves a
    file (the owner dump), with one note, and a failed dump saves nothing."""
    work = fake_docker["work"]
    _copy_make_tree(work)
    (work / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\n"
                               "DATABASE_URL=postgresql+asyncpg://someone:else@db:5432/bede\n")
    result = subprocess.run(["make", "-s", "db-backup"], cwd=work, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    saved = list((work / "backups").glob("bede-*.sql"))
    assert len(saved) == 1 and saved[0].read_text() == "-- dump as the owner\n"
    assert oct(saved[0].stat().st_mode & 0o777) == "0o600"
    assert sum(ln.startswith("Note:") for ln in result.stderr.splitlines()) == 1

    (work / ".env").write_text(_STANDARD_952 + "BEDE_BACKUP_DB_PASSWORD=backpw\n")
    saved[0].unlink()
    failed = subprocess.run(["make", "-s", "db-backup"], cwd=work, capture_output=True,
                            text=True, env={**os.environ, "FAKE_FAIL": "backup"})
    assert failed.returncode != 0 and "nothing was saved" in failed.stdout
    assert list((work / "backups").glob("bede-*.sql")) == []


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_make_db_restore_forgets_the_backups_sign_ins_or_says_it_did_not_finish(fake_docker, tmp_path):
    """The real recipe. A failure there is not reported as restored, and
    running the same command again finishes the job."""
    work = fake_docker["work"]
    _copy_make_tree(work)
    for name in ("hash_env_secrets.sh", "check_disk_encryption.sh"):
        (work / "scripts" / name).write_text("exit 0\n")
    (tmp_path / "bin" / "sleep").write_text("#!/bin/sh\n")
    (tmp_path / "bin" / "sleep").chmod(0o755)
    (work / ".env").write_text(_STANDARD_952 + "BEDE_BACKUP_DB_PASSWORD=backpw\n")
    (work / "b.sql").write_text("SELECT 1;\n")

    def restore(**env):
        return subprocess.run(["make", "-s", "db-restore", "FILE=b.sql"], cwd=work, capture_output=True,
                              text=True, env={**os.environ, "FAKE_ROLES": "sage", **env})
    failed = restore(FAKE_FAIL="signin_gate")
    assert failed.returncode != 0 and "Restored from" not in failed.stdout
    again = restore()
    assert again.returncode == 0 and "Restored from" in again.stdout, again.stderr
    calls = [c.split(" [")[0] for c in fake_docker["calls"]()]
    assert calls[-2:] == ["docker compose run --rm migrate",
                          "docker compose run --rm --no-deps -T --entrypoint python api -m scripts.signin_gate after-restore"]


_GRANTY_DUMP = '''\
CREATE TABLE public.notes (id integer, body text);
ALTER TABLE public.notes OWNER TO sage;
COPY public.notes (body) FROM stdin;
GRANT SELECT ON TABLE public.notes TO nobody_here;
\\.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO bede_app;
GRANT USAGE ON SCHEMA public TO bede_backup;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.notes TO bede_app;
GRANT SELECT ON TABLE public.notes TO bede_backup;
GRANT SELECT ON TABLE public.notes TO "Odd ""Name""" WITH GRANT OPTION;
GRANT SELECT ON TABLE public.notes TO "Here Too";
REVOKE ALL ON TABLE public.notes FROM bede_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE sage IN SCHEMA public GRANT SELECT ON TABLES TO bede_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE sage IN SCHEMA public GRANT SELECT ON TABLES TO bede_app;
ALTER DEFAULT PRIVILEGES FOR ROLE gone_owner IN SCHEMA public GRANT SELECT ON TABLES TO bede_app;
'''


def test_the_restore_script_leaves_out_only_grants_to_users_this_install_lacks(fake_docker):
    """No bede_backup here (nor the quoted role, nor gone_owner): every line
    naming one is left out, every other line is replayed as written, table data included,
    even a row that looks like a grant."""
    work = fake_docker["work"]
    result = subprocess.run(
        ["bash", str(REPO / "scripts" / "db_restore.sh"), "--single-transaction"],
        cwd=work, input=_GRANTY_DUMP, capture_output=True, text=True,
        env={**os.environ, "FAKE_ROLES": "sage\nbede_app\npg_monitor\nHere Too"})
    assert result.returncode == 0, result.stderr
    kept = fake_docker["replayed"].read_text().splitlines()
    expected = [ln for ln in _GRANTY_DUMP.splitlines()
                if not (ln.startswith(("GRANT", "REVOKE", "ALTER DEFAULT"))
                        and ("bede_backup" in ln or "Odd" in ln or "gone_owner" in ln))]
    assert kept == expected
    assert "GRANT SELECT ON TABLE public.notes TO nobody_here;" in kept
    assert "left out 6 grant line(s)" in result.stderr
    calls = fake_docker["calls"]()
    assert calls[-1] == "docker compose exec -T db psql -U sage -d bede --single-transaction"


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
    # A managed database that already has its way out.
    "DATABASE_URL=postgresql+asyncpg://user:pw@neon.example/db?ssl=require\n"
    "BEDE_DATABASE_INTERNAL=false\n",
    # Local, but a hand-edited URL the script does not recognize.
    "COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\n"
    "DATABASE_URL=postgresql+asyncpg://someone:else@db:5432/bede\n",
])
def test_anything_but_the_standard_local_shape_is_left_alone(tmp_path, content):
    env = tmp_path / ".env"
    env.write_text(content)
    _run_switch(env)
    assert env.read_text() == content


@pytest.mark.parametrize("ending", ["\n", ""])
def test_a_hosted_database_gets_its_way_out_once(tmp_path, ending):
    """The database network has no route to the internet unless .env says the
    database is out there; an install from before that rule must keep working
    after an update."""
    content = "DATABASE_URL=postgresql+asyncpg://user:p%40w@ep-x.neon.tech:5432/db?ssl=require" + ending
    env = tmp_path / ".env"
    env.write_text(content)
    _run_switch(env)
    expected = content.rstrip("\n") + "\nBEDE_DATABASE_INTERNAL=false\n"
    assert env.read_text() == expected
    _run_switch(env)
    assert env.read_text() == expected


@pytest.mark.parametrize("database_url", [
    # Before #952, with the backup password from an earlier partial run.
    "postgresql+asyncpg://sage:pw@db:5432/bede",
    # #952's shape with no MIGRATOR_DATABASE_URL, so the script still writes.
    "postgresql+asyncpg://bede_app:apppw@db:5432/bede",
])
def test_an_existing_backup_password_is_kept_when_the_env_is_rewritten(tmp_path, database_url):
    """The database already has this password; a conversion that has other
    work to do must not replace it."""
    env = tmp_path / ".env"
    env.write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\nBEDE_APP_DB_PASSWORD=apppw\n"
                   f"BEDE_BACKUP_DB_PASSWORD=keepme\nDATABASE_URL={database_url}\n")
    _run_switch(env)
    values = _parse(env)
    assert values["BEDE_BACKUP_DB_PASSWORD"] == "keepme"
    assert values["MIGRATOR_DATABASE_URL"] == "postgresql+asyncpg://sage:pw@db:5432/bede"


def test_an_existing_app_password_is_kept(tmp_path):
    env = tmp_path / ".env"
    env.write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\nBEDE_APP_DB_PASSWORD=keepme\n"
                   "DATABASE_URL=postgresql+asyncpg://sage:pw@db:5432/bede\n")
    _run_switch(env)
    assert _parse(env)["DATABASE_URL"] == "postgresql+asyncpg://bede_app:keepme@db:5432/bede"


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_a_pre_runtime_role_install_gets_both_users_in_one_step(tmp_path):
    """The API as sage (before #952): one run adds the API's user and the
    backup user, with three different passwords."""
    env = tmp_path / ".env"
    env.write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=ownerpw\n"
                   "DATABASE_URL=postgresql+asyncpg://sage:ownerpw@db:5432/bede\n")
    _run_switch(env)
    values = _parse(env)
    backup = values["BEDE_BACKUP_DB_PASSWORD"]
    assert len(backup) == 48
    assert len({backup, values["BEDE_APP_DB_PASSWORD"], "ownerpw"}) == 3


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_a_current_main_install_gets_the_backup_user_and_keeps_everything_else(tmp_path):
    """The shape #952 wrote: bede_app already in use. Only the backup
    password is added; the API's URL and password do not move."""
    original = ("SECRET_KEY=s\nCOMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=ownerpw\n"
                "BEDE_APP_DB_PASSWORD=apppw\n"
                "MIGRATOR_DATABASE_URL=postgresql+asyncpg://sage:ownerpw@db:5432/bede\n"
                "DATABASE_URL=postgresql+asyncpg://bede_app:apppw@db:5432/bede\n")
    env = tmp_path / ".env"
    env.write_text(original)
    _run_switch(env)
    values = _parse(env)
    assert values["BEDE_APP_DB_PASSWORD"] == "apppw"
    assert values["DATABASE_URL"] == "postgresql+asyncpg://bede_app:apppw@db:5432/bede"
    assert values["MIGRATOR_DATABASE_URL"] == "postgresql+asyncpg://sage:ownerpw@db:5432/bede"
    assert values["SECRET_KEY"] == "s" and len(values["BEDE_BACKUP_DB_PASSWORD"]) == 48
    kept = env.read_text()
    assert "already using bede_app" in _run_switch(env).stdout
    assert env.read_text() == kept


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_the_conversion_names_the_backup_user_the_env_sets(tmp_path):
    """BEDE_BACKUP_DB_USER is what the migrator and the backup service use, so
    the conversion says that name, not the default."""
    env = tmp_path / ".env"
    env.write_text(_STANDARD_952 + "BEDE_BACKUP_DB_USER=campus_reader\n")
    out = _run_switch(env).stdout
    assert "campus_reader" in out and "bede_backup" not in out
    assert "campus_reader" in env.read_text() and "bede_backup" not in env.read_text()
    assert "already using bede_app and campus_reader" in _run_switch(env).stdout


def test_an_env_with_every_user_is_not_rewritten(tmp_path):
    current = ("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=ownerpw\n"
               "BEDE_APP_DB_PASSWORD=apppw\nBEDE_BACKUP_DB_PASSWORD=backpw\n"
               "MIGRATOR_DATABASE_URL=postgresql+asyncpg://sage:ownerpw@db:5432/bede\n"
               "DATABASE_URL=postgresql+asyncpg://bede_app:apppw@db:5432/bede\n")
    env = tmp_path / ".env"
    env.write_text(current)
    os.chmod(env, 0o644)
    _run_switch(env)
    assert env.read_text() == current
    assert oct(env.stat().st_mode & 0o777) == "0o644"


def test_a_hand_edited_migrator_url_is_left_alone(tmp_path):
    content = ("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=ownerpw\nBEDE_APP_DB_PASSWORD=apppw\n"
               "MIGRATOR_DATABASE_URL=postgresql+asyncpg://someone:else@db:5432/bede\n"
               "DATABASE_URL=postgresql+asyncpg://bede_app:apppw@db:5432/bede\n")
    env = tmp_path / ".env"
    env.write_text(content)
    _run_switch(env)
    assert env.read_text() == content


from test_installer_feature_choices import _ANSWERS, _run_setup, sandbox  # noqa: E402,F401


def test_setup_sh_gives_the_api_the_runtime_role_and_keeps_it_on_a_rerun(sandbox):  # noqa: F811
    env, _ = _run_setup(sandbox, _ANSWERS)
    owner, app = env["POSTGRES_PASSWORD"], env["BEDE_APP_DB_PASSWORD"]
    assert len(app) == 48 and app != owner
    assert env["DATABASE_URL"] == f"postgresql+asyncpg://bede_app:{app}@db:5432/bede"
    assert env["MIGRATOR_DATABASE_URL"] == f"postgresql+asyncpg://sage:{owner}@db:5432/bede"
    again, _ = _run_setup(sandbox, "y\n" + _ANSWERS)
    assert again["BEDE_APP_DB_PASSWORD"] == app and again["POSTGRES_PASSWORD"] == owner


def test_setup_sh_writes_a_backup_password_and_keeps_it_on_a_rerun(sandbox):  # noqa: F811
    env, _ = _run_setup(sandbox, _ANSWERS)
    backup = env["BEDE_BACKUP_DB_PASSWORD"]
    assert len(backup) == 48
    assert backup not in (env["POSTGRES_PASSWORD"], env["BEDE_APP_DB_PASSWORD"])
    again, _ = _run_setup(sandbox, "y\n" + _ANSWERS)
    assert again["BEDE_BACKUP_DB_PASSWORD"] == backup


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
    db_name, role, backup = f"bede_role_{tag}", f"bede_app_{tag}", f"bede_backup_{tag}"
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
    backup_password = "backup-" + secrets.token_hex(12)
    backup_url = admin.set(database=db_name, username=backup, password=backup_password)\
        .render_as_string(hide_password=False)
    yield {"owner": owner_url, "app": app_url, "role": role, "password": password,
           "backup": backup, "backup_password": backup_password, "backup_url": backup_url,
           "db": db_name, "admin_exec": admin_exec}
    asyncio.run(admin_exec(
        f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{db_name}'",
        f"DROP DATABASE IF EXISTS {db_name}",
        f"DROP ROLE IF EXISTS {role}",
        f"DROP ROLE IF EXISTS {backup}",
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


def test_a_sign_in_and_a_closing_that_start_together_are_settled_by_the_database(pg):
    """core/signin_gate.py, on PostgreSQL as the runtime role, with only the
    grants the migrator gives it. Whichever takes the gate row first decides:
    a sign-in that is first is counted, one that is second is refused."""
    from datetime import timedelta
    from unittest.mock import patch

    from fastapi import HTTPException
    from sqlalchemy.ext.asyncio import async_sessionmaker

    import core.database as database
    from core import open_sessions, signin_gate

    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))

    async def nothing(_update_id):
        return 0

    async def sign_in(factory):
        async with factory() as db:
            return await open_sessions.issue(
                db, {"role": "parent", "sub": "parent"}, fingerprint=None, expires_delta=timedelta(hours=1))

    async def race():
        eng = create_async_engine(pg["app"], poolclass=NullPool)
        factory = async_sessionmaker(eng, expire_on_commit=False)
        with patch.object(database, "AsyncSessionLocal", factory):
            # The sign-in holds the row and has not committed: close waits.
            async with factory() as db:
                assert await signin_gate.admit(db)
                closing = asyncio.create_task(signin_gate.close(nothing))
                await asyncio.sleep(0.5)
                assert not closing.done()
                await db.execute(text(
                    "INSERT INTO open_sessions (sid, role, device, opened_at, expires_at) "
                    "VALUES ('first', 'child', 'ipad', now(), 4102444800)"))
                await db.commit()
            assert (await closing).result == "in_use"
            async with factory() as db:
                await open_sessions.forget(db)
                await db.commit()

            # Together, many times over: never closed with somebody signed in.
            for _ in range(20):
                done, *signed = await asyncio.gather(
                    signin_gate.close(nothing), *(sign_in(factory) for _ in range(4)), return_exceptions=True)
                assert not isinstance(done, BaseException), done
                for one in signed:
                    assert isinstance(one, str) or (isinstance(one, HTTPException) and one.status_code == 423), one
                async with factory() as db:
                    count = len(await open_sessions.list_open(db))
                    assert count == sum(isinstance(one, str) for one in signed)
                    assert done.result == ("closed" if count == 0 else "in_use")
                    await open_sessions.forget(db)
                    await db.commit()
                if done.update_id:
                    assert await signin_gate.reopen(done.update_id)
        await eng.dispose()

    asyncio.run(race())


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


# ── PostgreSQL: the backup role ───────────────────────────────────────────────

def _migrate_all(pg, **overrides):
    args = {"app_role": pg["role"], "app_password": pg["password"],
            "backup_role": pg["backup"], "backup_password": pg["backup_password"]}
    args.update(overrides)
    return asyncio.run(db_migrate.migrate(pg["owner"], **args))


_FLAGS = ("SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, "
          "rolbypassrls FROM pg_roles WHERE rolname = '{}'")


def test_the_backup_role_has_the_required_flags_owns_nothing_and_belongs_to_nothing(pg):
    report = _migrate_all(pg)
    assert report.backup_role == pg["backup"]
    assert asyncio.run(_run(pg["owner"], _FLAGS.format(pg["backup"]), fetch=True)) == \
        [(True, False, False, False, False, False)]
    assert asyncio.run(_run(pg["owner"], (
        "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
        f"WHERE r.rolname = '{pg['backup']}'"), fetch=True)) == [(0,)]
    assert asyncio.run(_run(pg["owner"], (
        "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member "
        f"WHERE r.rolname = '{pg['backup']}'"), fetch=True)) == [(0,)]


def test_the_backup_role_can_read_every_table_and_sequence(pg):
    _migrate_all(pg)
    names = asyncio.run(_run(pg["owner"], (
        "SELECT c.relname, c.relkind::text FROM pg_class c JOIN pg_namespace n "
        "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r', 'S') "
        "ORDER BY 1"), fetch=True))
    assert len([n for n, k in names if k == "r"]) > 50
    statements = [f'SELECT 1 FROM "{n}" LIMIT 0' if k == "r" else f'SELECT last_value FROM "{n}"'
                  for n, k in names]
    asyncio.run(_run(pg["backup_url"], *statements))


@pytest.mark.parametrize("sql", [
    "INSERT INTO audit_log (event_enc, created_at) VALUES ('\\x00', now())",
    "UPDATE audit_log SET event_enc = '\\x01'",
    "DELETE FROM audit_log",
    "TRUNCATE audit_log",
    "SELECT nextval('audit_log_id_seq')",
    "SELECT setval('audit_log_id_seq', 99)",
    "LOCK TABLE audit_log IN EXCLUSIVE MODE",
    "CREATE TABLE intruder (id int)",
    "CREATE TEMP TABLE intruder (id int)",
    "ALTER TABLE audit_log ADD COLUMN intruder int",
    "DROP TABLE audit_log",
    "CREATE SCHEMA intruder",
    "DROP TRIGGER trg_pilot_assessment_transitions_no_update ON pilot_assessment_transitions",
    # Large objects: none can be made.
    "SELECT lo_create(0)",
    "SELECT lo_creat(-1)",
    "SELECT lo_from_bytea(0, '\\x00')",
    "SELECT lo_import('/etc/hostname')",
])
def test_the_backup_role_cannot_change_anything(pg, sql):
    _migrate_all(pg)
    assert _refused(pg["backup_url"], sql), sql


def test_a_table_the_migrator_adds_later_is_readable_but_not_writable_by_backups(pg):
    _migrate_all(pg)
    asyncio.run(_run(pg["owner"], "CREATE TABLE added_next_release (id bigserial primary key, v text)",
                     "INSERT INTO added_next_release (v) VALUES ('x')"))
    assert asyncio.run(_run(pg["backup_url"], "SELECT v FROM added_next_release",
                            "SELECT last_value FROM added_next_release_id_seq", fetch=True)) == [(1,)]
    assert _refused(pg["backup_url"], "INSERT INTO added_next_release (v) VALUES ('y')")
    assert _refused(pg["backup_url"], "SELECT nextval('added_next_release_id_seq')")


def test_an_existing_backup_role_with_extra_rights_is_brought_back_to_read_only(pg):
    """A role made by hand with more than it should have (attributes, a table
    write grant, a default write grant) is reset, not trusted."""
    _migrate_all(pg)
    owner = make_url(pg["owner"]).username
    asyncio.run(pg["admin_exec"](
        f"ALTER ROLE {pg['backup']} CREATEDB CREATEROLE REPLICATION BYPASSRLS"))
    asyncio.run(_run(pg["owner"], f"GRANT INSERT, UPDATE, DELETE ON audit_log TO {pg['backup']}",
                     f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
                     f"GRANT INSERT ON TABLES TO {pg['backup']}"))
    _migrate_all(pg)
    assert asyncio.run(_run(pg["owner"], _FLAGS.format(pg["backup"]), fetch=True)) == \
        [(True, False, False, False, False, False)]
    assert _refused(pg["backup_url"], "DELETE FROM audit_log")
    asyncio.run(_run(pg["owner"], "CREATE TABLE after_reset (id int)"))
    assert _refused(pg["backup_url"], "INSERT INTO after_reset VALUES (1)")


def test_the_migrator_refuses_to_run_as_the_backup_role(pg):
    _migrate_all(pg)
    with pytest.raises(db_migrate.MigrationRefused, match="backup role itself"):
        asyncio.run(db_migrate.migrate(pg["backup_url"], backup_role=pg["backup"],
                                       backup_password=pg["backup_password"]))


def test_the_migrator_refuses_one_role_for_both_jobs(pg):
    with pytest.raises(db_migrate.MigrationRefused, match="separate, read-only role"):
        _migrate_all(pg, backup_role=pg["role"])


@pytest.mark.parametrize("parent", ["app", "owner"])
def test_the_migrator_refuses_a_backup_role_that_belongs_to_another_role(pg, parent):
    """Membership would hand the backup role that role's rights (inherited,
    or by SET ROLE), so any membership at all is refused."""
    _migrate_all(pg)
    granted = pg["role"] if parent == "app" else make_url(pg["owner"]).username
    asyncio.run(pg["admin_exec"](f"GRANT {granted} TO {pg['backup']}"))
    try:
        with pytest.raises(db_migrate.MigrationRefused, match="member of no role"):
            _migrate_all(pg)
    finally:
        asyncio.run(pg["admin_exec"](f"REVOKE {granted} FROM {pg['backup']}"))


def test_the_migrator_refuses_a_backup_role_that_owns_a_table(pg):
    _migrate_all(pg)
    asyncio.run(_run(pg["owner"], "CREATE TABLE owned_by_backup (id int)",
                     f"ALTER TABLE owned_by_backup OWNER TO {pg['backup']}"))
    with pytest.raises(db_migrate.MigrationRefused, match="owns 1 relation"):
        _migrate_all(pg)


def test_the_migrator_refuses_when_public_could_still_write(pg):
    """A write grant to PUBLIC reaches every role, the backup role included;
    the migrator checks the role's effective rights after granting."""
    _migrate_all(pg)
    asyncio.run(_run(pg["owner"], "GRANT INSERT ON audit_log TO PUBLIC"))
    with pytest.raises(db_migrate.MigrationRefused, match="public.audit_log"):
        _migrate_all(pg)


def test_a_large_object_grant_to_public_is_taken_back_and_the_app_needs_none(pg):
    """Any role may create a large object by default, and owns what it
    creates. The migrator revokes that from PUBLIC (a re-grant is reset, as a
    hand-edited table grant is), and the API's role, which Bede never has
    call those functions, keeps reading and writing rows."""
    _migrate_all(pg)
    asyncio.run(_run(pg["owner"],
                     "GRANT EXECUTE ON FUNCTION lo_create(oid) TO PUBLIC",
                     f"GRANT EXECUTE ON FUNCTION lo_from_bytea(oid, bytea) TO {pg['backup']}"))
    _migrate_all(pg)
    for fn in db_migrate.LARGE_OBJECT_WRITERS:
        rows = asyncio.run(_run(pg["owner"], f"SELECT has_function_privilege("
                                f"'{pg['backup']}', '{fn}', 'EXECUTE')", fetch=True))
        assert rows == [(False,)], fn
    assert _refused(pg["backup_url"], "SELECT lo_create(0)")
    asyncio.run(_run(pg["app"], "INSERT INTO audit_log (event_enc, created_at) "
                                "VALUES ('\\x02', now())"))
    assert asyncio.run(_run(pg["app"], "SELECT count(*) FROM audit_log", fetch=True)) == [(1,)]


def test_the_read_only_check_sees_a_role_that_could_create_a_large_object(pg):
    """The check itself, before the migrator revokes anything: PostgreSQL's
    default lets every role create a large object, and the query reports it.
    (After the migrator's revoke this can only fire if the revoke did not
    take, for example a migrator that is not a superuser.)"""
    asyncio.run(pg["admin_exec"](f"CREATE ROLE {pg['backup']} LOGIN"))

    async def check():
        eng = create_async_engine(pg["owner"], poolclass=NullPool)
        try:
            async with eng.connect() as conn:
                return (await conn.execute(text(db_migrate._BACKUP_WRITE_RIGHTS), {
                    "r": pg["backup"], "writers": list(db_migrate.LARGE_OBJECT_WRITERS)})
                ).scalars().all()
        finally:
            await eng.dispose()
    found = asyncio.run(check())
    for fn in ("pg_catalog.lo_creat(integer)", "pg_catalog.lo_create(oid)",
               "pg_catalog.lo_from_bytea(oid, bytea)"):
        assert f"function {fn}" in found, found


@pytest.mark.parametrize("setup, expected", [
    # A large object the backup role owns.
    ("SELECT lo_from_bytea(424242, '\\x00'); ALTER LARGE OBJECT 424242 OWNER TO {backup}",
     "large object 424242"),
    # One anyone may write.
    ("SELECT lo_from_bytea(424243, '\\x00'); GRANT UPDATE ON LARGE OBJECT 424243 TO PUBLIC",
     "large object 424243"),
    # Large-object privilege checks switched off for this role.
    ("ALTER ROLE {backup} SET lo_compat_privileges = on", "lo_compat_privileges"),
])
def test_the_migrator_refuses_a_backup_role_that_could_write_a_large_object(pg, setup, expected):
    _migrate_all(pg)
    asyncio.run(_run(pg["owner"], *setup.format(backup=pg["backup"]).split("; ")))
    with pytest.raises(db_migrate.MigrationRefused, match=expected):
        _migrate_all(pg)


def test_the_migrator_cli_passes_the_backup_settings_through(pg, monkeypatch):
    """main() is what the compose service runs: the backup role's name and
    password reach migrate(), and a refused state is exit 2."""
    monkeypatch.setenv("DATABASE_URL", pg["owner"])
    monkeypatch.setenv("BEDE_APP_DB_USER", pg["role"])
    monkeypatch.setenv("BEDE_APP_DB_PASSWORD", pg["password"])
    monkeypatch.setenv("BEDE_BACKUP_DB_USER", pg["backup"])
    monkeypatch.setenv("BEDE_BACKUP_DB_PASSWORD", pg["backup_password"])
    assert db_migrate.main() == 0
    assert asyncio.run(_run(pg["backup_url"], "SELECT count(*) FROM audit_log", fetch=True)) == [(0,)]
    monkeypatch.setenv("BEDE_BACKUP_DB_USER", pg["role"])
    assert db_migrate.main() == 2


def test_both_upgrade_paths_reach_the_same_roles_with_the_data_intact(pg):
    """From before #952 (sage-owned tables, data, no roles) and from #952
    (bede_app already there): one migrator run each, nothing lost."""
    asyncio.run(db_migrate.migrate(pg["owner"]))  # tables only, as the old API did
    asyncio.run(_run(pg["owner"], "INSERT INTO encryption_config (key, value, created_at) "
                                  "VALUES ('sample_marker', '\\x01', now())"))
    # #952's shape: the runtime role, no backup role yet.
    asyncio.run(db_migrate.migrate(pg["owner"], pg["role"], pg["password"]))
    marker = "SELECT key FROM encryption_config WHERE key = 'sample_marker'"
    with pytest.raises(Exception):
        asyncio.run(_run(pg["backup_url"], "SELECT 1"))
    _migrate_all(pg)
    for url in (pg["app"], pg["backup_url"]):
        assert asyncio.run(_run(url, marker, fetch=True)) == [("sample_marker",)]
    # A re-run with the same passwords (what every start does) keeps both working.
    _migrate_all(pg)
    for url in (pg["app"], pg["backup_url"]):
        assert asyncio.run(_run(url, marker, fetch=True)) == [("sample_marker",)]


def _client(name):
    found = shutil.which(name)
    if not found:
        if os.environ.get("BEDE_REQUIRE_PG") == "1":
            pytest.fail(f"{name} is required (BEDE_REQUIRE_PG=1) but not installed")
        pytest.skip(f"{name} not installed")
    return found


def _libpq(url):
    u = make_url(url)
    env = {**os.environ, "PGHOST": u.host or "127.0.0.1", "PGPORT": str(u.port or 5432),
           "PGUSER": u.username, "PGPASSWORD": u.password, "PGDATABASE": u.database}
    return env


_ACLS = ("SELECT c.relname, coalesce(array_to_string(ARRAY(SELECT x::text FROM "
         "unnest(c.relacl) x ORDER BY 1), ','), '') FROM pg_class c JOIN pg_namespace n "
         "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r', 'S') "
         "ORDER BY 1")
_DEFAULT_ACLS = ("SELECT defaclobjtype::text, array_to_string(ARRAY(SELECT x::text FROM "
                 "unnest(defaclacl) x ORDER BY 1), ',') FROM pg_default_acl ORDER BY 1, 2")


def test_a_dump_taken_as_the_backup_role_restores_data_and_grants(pg, tmp_path):
    """What `make db-backup` and `make db-restore` do, with the real client
    tools: pg_dump connected as the backup role, the schema wiped, the dump
    replayed by the owner, the migrator run. Every row and every grant comes
    back, and the API's role reads the restored data."""
    pg_dump, psql = _client("pg_dump"), _client("psql")
    _migrate_all(pg)
    asyncio.run(_run(pg["app"],
                     "INSERT INTO encryption_config (key, value, created_at) "
                     "VALUES ('sample_marker', '\\x01', now())",
                     "INSERT INTO audit_log (event_enc, created_at) VALUES ('\\x02', now())"))

    def data_only():
        return subprocess.run([pg_dump, "--data-only", "--no-owner", "--no-privileges"],
                              env=_libpq(pg["owner"]), capture_output=True, text=True,
                              check=True).stdout

    def scrub(dump):
        return "\n".join(line for line in dump.splitlines()
                         if not line.startswith(("\\restrict", "\\unrestrict")))

    before = (scrub(data_only()), asyncio.run(_run(pg["owner"], _ACLS, fetch=True)),
              asyncio.run(_run(pg["owner"], _DEFAULT_ACLS, fetch=True)))
    assert any(pg["backup"] in acl for _, acl in before[1])

    dump = tmp_path / "backup.sql"
    with dump.open("w") as out:
        subprocess.run([pg_dump, "--no-password"], env=_libpq(pg["backup_url"]), stdout=out,
                       check=True)
    assert "sample_marker" in dump.read_text()

    asyncio.run(_run(pg["owner"], "DROP SCHEMA public CASCADE", "CREATE SCHEMA public"))
    subprocess.run([psql, "-X", "-q", "-f", str(dump)], env=_libpq(pg["owner"]),
                   capture_output=True, check=True)
    _migrate_all(pg)

    after = (scrub(data_only()), asyncio.run(_run(pg["owner"], _ACLS, fetch=True)),
             asyncio.run(_run(pg["owner"], _DEFAULT_ACLS, fetch=True)))
    assert after[0] == before[0]
    assert after[1] == before[1]
    assert after[2] == before[2]
    marker = "SELECT key FROM encryption_config WHERE key = 'sample_marker'"
    assert asyncio.run(_run(pg["app"], marker, fetch=True)) == [("sample_marker",)]
    assert _refused(pg["backup_url"], "DELETE FROM audit_log")


def test_a_dump_fails_rather_than_skipping_a_table_the_backup_role_cannot_read(pg, tmp_path):
    """The control for the round trip above: pg_dump really is limited to the
    backup role's grants (a superuser would not be stopped)."""
    pg_dump = _client("pg_dump")
    _migrate_all(pg)
    asyncio.run(_run(pg["owner"], f"REVOKE SELECT ON audit_log FROM {pg['backup']}"))
    result = subprocess.run([pg_dump, "--no-password"], env=_libpq(pg["backup_url"]),
                            capture_output=True, text=True)
    assert result.returncode != 0 and "permission denied" in result.stderr


_PG_DOCKER = r"""#!/usr/bin/env bash
# docker, for the calls campus_backup.py's restore makes, against a real local
# PostgreSQL: the migrator (with the users .env would give it), psql in the db
# container (as the owner), and the step after a restore (as the API's user).
echo "docker $*" >> "$SHIM_LOG"
case " $* " in
  *" run --rm migrate "*)
    cd "$SHIM_API_DIR"
    DATABASE_URL="$SHIM_OWNER_URL" BEDE_APP_DB_USER="$SHIM_APP_USER" \
      BEDE_APP_DB_PASSWORD="$SHIM_APP_PASSWORD" BEDE_BACKUP_DB_USER="$SHIM_BACKUP_USER" \
      BEDE_BACKUP_DB_PASSWORD="${BEDE_BACKUP_DB_PASSWORD:-}" exec "$SHIM_PY" -m core.db_migrate ;;
  *" -m scripts.signin_gate after-restore "*)
    cd "$SHIM_API_DIR"
    DATABASE_URL="$SHIM_APP_URL" exec "$SHIM_PY" -m scripts.signin_gate after-restore ;;
  *" exec -T db psql "*)
    shift 5
    out=()
    while (($#)); do case "$1" in -U|-d) shift 2 ;; *) out+=("$1"); shift ;; esac; done
    exec psql "${out[@]}" ;;
  *) echo "unexpected docker call: $*" >&2; exit 99 ;;
esac
"""


def test_a_new_format_dump_restores_onto_an_install_without_the_backup_user(
        pg, tmp_path, monkeypatch):
    """A dump taken as the backup user carries `GRANT ... TO <backup user>`.
    Restored by campus_backup.py (ON_ERROR_STOP, one transaction) onto an
    install whose .env has no backup password, so no such user exists: those
    lines would abort the whole restore (the control, first), and with
    scripts/db_restore.sh they are left out and everything else comes back.
    Real pg_dump, real psql, the real scripts and the real migrator."""
    pg_dump, psql = _client("pg_dump"), _client("psql")
    _migrate_all(pg)
    marker = "SELECT key FROM encryption_config WHERE key = 'sample_marker'"
    asyncio.run(_run(pg["app"], "INSERT INTO encryption_config (key, value, created_at) "
                                "VALUES ('sample_marker', '\\x01', now())",
                     # The backup was made with somebody signed in and sign-in paused.
                     "INSERT INTO open_sessions (sid, role, device, opened_at, expires_at) "
                     "VALUES ('that-day', 'parent', 'ipad', now(), 4102444800)",
                     "DELETE FROM signin_gate",
                     "INSERT INTO signin_gate (id, state, update_id) VALUES (1, 'closed', 'that-update')"))
    dump = tmp_path / "backup.sql"
    with dump.open("w") as out:
        subprocess.run([pg_dump, "--no-password", "--clean", "--if-exists"],
                       env=_libpq(pg["backup_url"]), stdout=out, check=True)
    assert f"TO {pg['backup']};" in dump.read_text()
    assert "that-day" in dump.read_text() and "that-update" in dump.read_text()

    # The other install: the data is gone and there is no backup user.
    asyncio.run(_run(pg["owner"], "DELETE FROM encryption_config",
                     f"DROP OWNED BY {pg['backup']}"))
    asyncio.run(pg["admin_exec"](f"DROP ROLE {pg['backup']}"))

    control = subprocess.run([psql, "-X", "--set", "ON_ERROR_STOP=1", "--single-transaction",
                              "-f", str(dump)], env=_libpq(pg["owner"]),
                             capture_output=True, text=True)
    assert control.returncode != 0 and "does not exist" in control.stderr
    assert asyncio.run(_run(pg["owner"], marker, fetch=True)) == []

    campus_backup = _campus_backup()
    archive = tmp_path / "backup.enc"
    secret = "s" * 24
    with dump.open("rb") as src, archive.open("wb") as dest:
        campus_backup.encrypt_stream(src, dest, secret)

    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "docker").write_text(_PG_DOCKER)
    (bindir / "docker").chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    # A hand-edited DATABASE_URL: the conversion leaves this .env alone.
    env_text = ("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=pw\n"
                "DATABASE_URL=postgresql+asyncpg://someone:else@db:5432/bede\n")
    (work / ".env").write_text(env_text)
    log = tmp_path / "docker.log"
    monkeypatch.chdir(work)
    monkeypatch.delenv("BEDE_BACKUP_DB_PASSWORD", raising=False)
    for key, value in {**_libpq(pg["owner"]), "PATH": f"{bindir}:{os.environ['PATH']}",
                       "SHIM_LOG": str(log), "SHIM_API_DIR": str(API_DIR),
                       "SHIM_PY": sys.executable, "SHIM_OWNER_URL": pg["owner"],
                       "SHIM_APP_URL": pg["app"],
                       "SHIM_APP_USER": pg["role"], "SHIM_APP_PASSWORD": pg["password"],
                       "SHIM_BACKUP_USER": pg["backup"]}.items():
        monkeypatch.setenv(key, value)

    campus_backup.restore(archive, secret, acknowledge=True)

    assert (work / ".env").read_text() == env_text
    assert asyncio.run(_run(pg["app"], marker, fetch=True)) == [("sample_marker",)]
    exists = f"SELECT count(*) FROM pg_roles WHERE rolname = '{pg['backup']}'"
    assert asyncio.run(_run(pg["owner"], exists, fetch=True)) == [(0,)]
    calls = log.read_text().splitlines()
    assert len(calls) == 5 and calls[0] == calls[3] == "docker compose run --rm migrate"
    assert calls[4].endswith("-m scripts.signin_gate after-restore")
    # Neither is true today, and either would keep the family out or hold an update.
    assert asyncio.run(_run(pg["app"], "SELECT count(*) FROM open_sessions", fetch=True)) == [(0,)]
    assert asyncio.run(_run(pg["app"], "SELECT state, update_id FROM signin_gate", fetch=True)) == [("open", None)]
    assert "SELECT rolname FROM pg_roles" in calls[1]
    assert calls[2].endswith("-X --set ON_ERROR_STOP=1 --single-transaction")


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
