"""The migrator: the one process that changes Bede's database schema.

Run as ``python -m core.db_migrate`` (docker-compose.yml's ``migrate``
service), to completion, before the API starts. It connects with the
schema OWNER's credentials (``DATABASE_URL`` inside its own container, fed
from ``MIGRATOR_DATABASE_URL`` in ``.env``) and does two things:

1. Creates every table that does not exist yet. This is exactly what the
   API's startup used to do (``core/database.py``'s ``create_tables()``, a
   ``CREATE TABLE IF NOT EXISTS`` per table, plus the canonical-assessment
   immutability triggers ``core/pilot_assessment_models.py`` attaches to
   table creation), and, when ``CURRICULUM_ENGINE_ENABLED`` is set, the
   opt-in curriculum tables (``services/curriculum/persistence.py``).
2. When ``BEDE_APP_DB_PASSWORD`` is set and the database is PostgreSQL,
   creates or updates the runtime role (``BEDE_APP_DB_USER``, default
   ``bede_app``) the API connects as: ``LOGIN`` with ``NOSUPERUSER
   NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS``, owning nothing,
   with only ``SELECT/INSERT/UPDATE/DELETE`` on tables and
   ``USAGE/SELECT`` on sequences, and default privileges so a table the
   migrator creates later is covered the same way. ``CREATE`` on the
   schema and ``TEMPORARY`` on the database are revoked, so the role can
   run no DDL at all.
3. When ``BEDE_BACKUP_DB_PASSWORD`` is set and the database is PostgreSQL,
   creates or updates the backup role (``BEDE_BACKUP_DB_USER``, default
   ``bede_backup``) that ``pg_dump`` connects as (docker-compose.yml's
   ``backup`` service, which ``make db-backup`` runs): the same role
   attributes, owning nothing, a member of no role, and ``SELECT`` only on
   every table and sequence and, by default privileges, on every table the
   migrator creates later. It can read everything a backup needs. EXECUTE on
   the functions that create a large object is revoked from ``PUBLIC`` (Bede
   stores none). After granting, the migrator checks the role's effective
   rights against exactly what ``_BACKUP_WRITE_RIGHTS`` lists (tables, views,
   sequences, schemas, the database, and large objects; a write grant to
   ``PUBLIC`` counts) and refuses to finish if any of them allows a write.

The owner is the PostgreSQL image's bootstrap superuser (``sage``), used by
this one-shot process and by no long-running one. A separate, non-login
owner role was considered and not built: the migrator has to hold the
superuser credential on every start anyway (it is what creates and resets
the two roles, and what converts an older install in place), so moving the
tables to another owner would add a role, a password and an ownership
transfer without taking the superuser credential out of any process.

It is idempotent: an existing install whose tables belong to the owner and
which has no runtime role yet gets the role and its grants on its next run,
with no data touched (the upgrade path), and every later run reasserts the
same flags, password and grants (so a restore, a password change in
``.env``, or a hand-edited grant is put back the way this file says).

Without ``BEDE_APP_DB_PASSWORD`` it only creates tables. That keeps a
managed-Postgres deployment whose provider gives one user working exactly
as before, with the API on the same single user.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

log = logging.getLogger("bede.migrate")

DEFAULT_APP_ROLE = "bede_app"
DEFAULT_BACKUP_ROLE = "bede_backup"

# Plain lower-case identifiers only, so the role name never needs quoting
# rules a reader has to check. 63 is PostgreSQL's identifier limit.
_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

TABLE_PRIVILEGES = "SELECT, INSERT, UPDATE, DELETE"
SEQUENCE_PRIVILEGES = "USAGE, SELECT"
# What pg_dump needs and nothing that changes a row. No USAGE on sequences:
# nextval() advances one.
BACKUP_TABLE_PRIVILEGES = "SELECT"
BACKUP_SEQUENCE_PRIVILEGES = "SELECT"

# The role attributes the release contract requires of the runtime identity.
ROLE_ATTRIBUTES = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS INHERIT"


class MigrationRefused(RuntimeError):
    """The migrator found a state it will not paper over."""


@dataclass
class MigrationReport:
    dialect: str
    tables: int = 0
    curriculum_tables: bool = False
    runtime_role: str | None = None
    backup_role: str | None = None
    notes: list[str] = field(default_factory=list)


def schema_metadata():
    """Every table the API uses, from the three modules that declare them.

    Imported here, not at module load, so ``python -m core.db_migrate`` and
    a test get the same metadata ``main`` builds. ``test_db_runtime_role``
    pins that this set equals the one ``main`` registers.
    """
    from core.database import Base
    import core.pilot_assessment_models  # noqa: F401  (registers tables + triggers)
    import core.pilot_journey_models  # noqa: F401
    return Base.metadata


def validate_role_name(name: str, setting: str = "BEDE_APP_DB_USER") -> str:
    if not _ROLE_NAME.match(name or ""):
        raise MigrationRefused(
            f"{setting}={name!r} is not a plain lower-case PostgreSQL role name"
        )
    return name


async def _create_schema(conn: AsyncConnection) -> int:
    metadata = schema_metadata()
    await conn.run_sync(metadata.create_all)
    return len(metadata.tables)


async def _create_or_update_role(conn: AsyncConnection, role: str, password: str) -> str:
    """CREATE or ALTER the login role with exactly ROLE_ATTRIBUTES, so a role
    made by hand with more is reset rather than trusted."""
    exists = (await conn.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
    )).scalar_one_or_none()
    verb = "ALTER" if exists else "CREATE"
    # format() quotes the identifier and the password server-side, so neither
    # is ever spliced into SQL by Python string formatting.
    statement = (await conn.execute(
        text(f"SELECT format('{verb} ROLE %I WITH {ROLE_ATTRIBUTES} PASSWORD %L', "
             "CAST(:r AS text), CAST(:p AS text))"),
        {"r": role, "p": password},
    )).scalar_one()
    await conn.execute(text(statement))
    return f"{'updated' if exists else 'created'} role {role}"


async def _owned_relations(conn: AsyncConnection, role: str) -> int:
    return (await conn.execute(text(
        "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
        "WHERE r.rolname = :r"
    ), {"r": role})).scalar_one()


async def ensure_runtime_role(conn: AsyncConnection, role: str, password: str) -> list[str]:
    """Create or update the no-DDL runtime role and its grants.

    Runs as the schema owner, inside the caller's transaction. Refuses,
    rather than repairs, three states that would make the role more than a
    data-access identity: the role is the owner itself, the role is a
    member of the owner (it would inherit the owner's DDL rights), or the
    role owns objects in this database.
    """
    role = validate_role_name(role)
    if not password:
        raise MigrationRefused("BEDE_APP_DB_PASSWORD is empty")
    notes: list[str] = []
    owner = (await conn.execute(text("SELECT current_user"))).scalar_one()
    if owner == role:
        raise MigrationRefused(
            f"the migrator is connected as {role!r}, the runtime role itself; "
            "MIGRATOR_DATABASE_URL must name the schema owner"
        )

    notes.append(await _create_or_update_role(conn, role, password))

    member = (await conn.execute(
        text("SELECT pg_has_role(:r, current_user, 'MEMBER')"), {"r": role}
    )).scalar_one()
    if member:
        raise MigrationRefused(
            f"role {role!r} is a member of the schema owner {owner!r} and would "
            "inherit its DDL rights; revoke that membership first"
        )

    owned = await _owned_relations(conn, role)
    if owned:
        raise MigrationRefused(
            f"role {role!r} owns {owned} relation(s) in this database; the runtime "
            "role must own nothing. Reassign them to the schema owner first."
        )

    q = (await conn.execute(text("SELECT quote_ident(:r)"), {"r": role})).scalar_one()
    db = (await conn.execute(text("SELECT quote_ident(current_database())"))).scalar_one()
    me = (await conn.execute(text("SELECT quote_ident(current_user)"))).scalar_one()
    for sql in (
        # No DDL: nothing may create objects in the schema or temp tables.
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
        f"REVOKE TEMPORARY ON DATABASE {db} FROM PUBLIC",
        f"REVOKE ALL ON DATABASE {db} FROM {q}",
        f"GRANT CONNECT ON DATABASE {db} TO {q}",
        f"REVOKE ALL ON SCHEMA public FROM {q}",
        f"GRANT USAGE ON SCHEMA public TO {q}",
        # Data access only, on what exists now.
        f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {q}",
        f"GRANT {TABLE_PRIVILEGES} ON ALL TABLES IN SCHEMA public TO {q}",
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {q}",
        f"GRANT {SEQUENCE_PRIVILEGES} ON ALL SEQUENCES IN SCHEMA public TO {q}",
        # And on what the owner creates later.
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {me} IN SCHEMA public "
        f"GRANT {TABLE_PRIVILEGES} ON TABLES TO {q}",
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {me} IN SCHEMA public "
        f"GRANT {SEQUENCE_PRIVILEGES} ON SEQUENCES TO {q}",
    ):
        await conn.execute(text(sql))
    notes.append(f"granted {role} data access only")
    return notes


# The large-object functions that create a new large object (or, for the
# server-side lo_import, read a server file into one). Any role may call the
# first three by default, and the creator owns, and so can write, what it
# creates. Bede stores nothing in large objects (its binary columns are
# bytea), so EXECUTE on these is revoked from PUBLIC in this database; the
# API's role never calls them, and pg_dump reads large objects without them.
LARGE_OBJECT_WRITERS = (
    "pg_catalog.lo_creat(integer)",
    "pg_catalog.lo_create(oid)",
    "pg_catalog.lo_from_bytea(oid, bytea)",
    "pg_catalog.lo_import(text)",
    "pg_catalog.lo_import(text, oid)",
)

# What the check below covers, and so exactly what "read-only" means for the
# backup role: no write privilege on any table, view or foreign table (column
# grants included), no USAGE or UPDATE on a sequence (nextval/setval), no
# CREATE on a schema, no CREATE or TEMPORARY on the database, no way to make a
# large object, and no existing large object it may change (one it owns or is
# granted UPDATE on, or any at all with lo_compat_privileges on). Checked
# against the role's EFFECTIVE rights, so a grant to PUBLIC counts too. It does
# not cover things that store no data, such as NOTIFY or advisory locks.
_BACKUP_WRITE_RIGHTS = """
SELECT n.nspname || '.' || c.relname
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname !~ '^pg_'
  AND (
    (c.relkind IN ('r', 'p', 'v', 'm', 'f') AND (
       has_any_column_privilege(CAST(:r AS name), c.oid, 'INSERT, UPDATE, REFERENCES')
       OR has_table_privilege(CAST(:r AS name), c.oid, 'DELETE, TRUNCATE, TRIGGER')))
    OR (c.relkind = 'S' AND has_sequence_privilege(CAST(:r AS name), c.oid, 'USAGE, UPDATE'))
  )
UNION ALL
SELECT 'schema ' || nspname FROM pg_namespace
WHERE nspname NOT IN ('pg_catalog', 'information_schema') AND nspname !~ '^pg_'
  AND has_schema_privilege(CAST(:r AS name), oid, 'CREATE')
UNION ALL
SELECT 'database ' || current_database()
WHERE has_database_privilege(CAST(:r AS name), current_database(), 'CREATE, TEMPORARY')
UNION ALL
SELECT 'function ' || f
FROM unnest(CAST(:writers AS text[])) AS f
WHERE has_function_privilege(CAST(:r AS name), CAST(f AS regprocedure), 'EXECUTE')
UNION ALL
SELECT 'setting lo_compat_privileges'
WHERE current_setting('lo_compat_privileges') <> 'off'
   OR EXISTS (
     SELECT 1 FROM pg_db_role_setting s, unnest(s.setconfig) AS cfg
     WHERE s.setdatabase IN (0, (SELECT oid FROM pg_database
                                 WHERE datname = current_database()))
       AND s.setrole IN (0, (SELECT oid FROM pg_roles WHERE rolname = CAST(:r AS name)))
       AND split_part(lower(cfg), '=', 1) = 'lo_compat_privileges'
       AND split_part(lower(cfg), '=', 2) NOT IN ('off', 'false', 'no', '0'))
UNION ALL
SELECT 'large object ' || m.oid
FROM pg_largeobject_metadata m
WHERE m.lomowner = (SELECT oid FROM pg_roles WHERE rolname = CAST(:r AS name))
   OR EXISTS (
     SELECT 1 FROM aclexplode(m.lomacl) a
     WHERE a.privilege_type = 'UPDATE'
       AND a.grantee IN (0, (SELECT oid FROM pg_roles WHERE rolname = CAST(:r AS name))))
ORDER BY 1
"""


async def ensure_backup_role(conn: AsyncConnection, role: str, password: str,
                             app_role: str | None = None) -> list[str]:
    """Create or update the read-only role backups run as.

    Runs as the schema owner, inside the caller's transaction. Refuses a
    role that is the owner or the runtime role, that is a member of any role
    (it would inherit, or could SET ROLE to, that role's rights), that owns
    anything, or that can still write somewhere once its own grants are in
    place.
    """
    role = validate_role_name(role, "BEDE_BACKUP_DB_USER")
    if not password:
        raise MigrationRefused("BEDE_BACKUP_DB_PASSWORD is empty")
    owner = (await conn.execute(text("SELECT current_user"))).scalar_one()
    if owner == role:
        raise MigrationRefused(
            f"the migrator is connected as {role!r}, the backup role itself; "
            "MIGRATOR_DATABASE_URL must name the schema owner"
        )
    if app_role and app_role == role:
        raise MigrationRefused(
            f"BEDE_BACKUP_DB_USER and BEDE_APP_DB_USER are both {role!r}; the backup "
            "role must be a separate, read-only role"
        )
    notes = [await _create_or_update_role(conn, role, password)]

    memberships = (await conn.execute(text(
        "SELECT g.rolname FROM pg_auth_members m "
        "JOIN pg_roles g ON g.oid = m.roleid JOIN pg_roles u ON u.oid = m.member "
        "WHERE u.rolname = :r ORDER BY 1"
    ), {"r": role})).scalars().all()
    if memberships:
        raise MigrationRefused(
            f"backup role {role!r} is a member of {', '.join(memberships)} and could use "
            "that role's rights; the backup role must be a member of no role"
        )
    owned = await _owned_relations(conn, role)
    if owned:
        raise MigrationRefused(
            f"backup role {role!r} owns {owned} relation(s) in this database; it must "
            "own nothing. Reassign them to the schema owner first."
        )

    q = (await conn.execute(text("SELECT quote_ident(:r)"), {"r": role})).scalar_one()
    db = (await conn.execute(text("SELECT quote_ident(current_database())"))).scalar_one()
    me = (await conn.execute(text("SELECT quote_ident(current_user)"))).scalar_one()
    defaults = f"ALTER DEFAULT PRIVILEGES FOR ROLE {me} IN SCHEMA public"
    for sql in (
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
        f"REVOKE TEMPORARY ON DATABASE {db} FROM PUBLIC",
        f"REVOKE ALL ON DATABASE {db} FROM {q}",
        f"GRANT CONNECT ON DATABASE {db} TO {q}",
        f"REVOKE ALL ON SCHEMA public FROM {q}",
        f"GRANT USAGE ON SCHEMA public TO {q}",
        f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {q}",
        f"GRANT {BACKUP_TABLE_PRIVILEGES} ON ALL TABLES IN SCHEMA public TO {q}",
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {q}",
        f"GRANT {BACKUP_SEQUENCE_PRIVILEGES} ON ALL SEQUENCES IN SCHEMA public TO {q}",
        # Later tables: clear any default grant, then SELECT only.
        f"{defaults} REVOKE ALL ON TABLES FROM {q}",
        f"{defaults} GRANT {BACKUP_TABLE_PRIVILEGES} ON TABLES TO {q}",
        f"{defaults} REVOKE ALL ON SEQUENCES FROM {q}",
        f"{defaults} GRANT {BACKUP_SEQUENCE_PRIVILEGES} ON SEQUENCES TO {q}",
        # No new large objects (LARGE_OBJECT_WRITERS says why this is safe).
        *(f"REVOKE EXECUTE ON FUNCTION {fn} FROM PUBLIC, {q}" for fn in LARGE_OBJECT_WRITERS),
    ):
        await conn.execute(text(sql))

    writable = (await conn.execute(
        text(_BACKUP_WRITE_RIGHTS), {"r": role, "writers": list(LARGE_OBJECT_WRITERS)}
    )).scalars().all()
    if writable:
        shown = ", ".join(writable[:5]) + (" and more" if len(writable) > 5 else "")
        raise MigrationRefused(
            f"backup role {role!r} can still change data ({shown}), for example through "
            "a grant to PUBLIC; remove that grant or setting first"
        )
    notes.append(f"granted {role} read-only access")
    return notes


async def migrate(owner_url: str, app_role: str | None = None,
                  app_password: str | None = None, backup_role: str | None = None,
                  backup_password: str | None = None) -> MigrationReport:
    """Create the schema and, when asked, the runtime and backup roles.
    Idempotent."""
    from core.database import normalize_database_url

    url = normalize_database_url(owner_url)
    dialect = make_url(url).get_backend_name()
    report = MigrationReport(dialect=dialect)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            report.tables = await _create_schema(conn)
        from services.curriculum.persistence import create_curriculum_tables
        report.curriculum_tables = await create_curriculum_tables(engine)
        if app_password:
            if dialect != "postgresql":
                report.notes.append("runtime role skipped: not PostgreSQL")
            else:
                role = app_role or DEFAULT_APP_ROLE
                async with engine.begin() as conn:
                    report.notes += await ensure_runtime_role(conn, role, app_password)
                report.runtime_role = role
        else:
            report.notes.append(
                "BEDE_APP_DB_PASSWORD not set: tables only, the API uses the same "
                "database user as the migrator"
            )
        if backup_password:
            if dialect != "postgresql":
                report.notes.append("backup role skipped: not PostgreSQL")
            else:
                role = backup_role or DEFAULT_BACKUP_ROLE
                async with engine.begin() as conn:
                    report.notes += await ensure_backup_role(
                        conn, role, backup_password, app_role or DEFAULT_APP_ROLE)
                report.backup_role = role
    finally:
        await engine.dispose()
    return report


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    owner_url = os.environ.get("DATABASE_URL", "")
    if not owner_url:
        log.critical("FATAL: DATABASE_URL (the schema owner's connection) is not set")
        return 1
    try:
        report = asyncio.run(migrate(
            owner_url,
            os.environ.get("BEDE_APP_DB_USER") or DEFAULT_APP_ROLE,
            os.environ.get("BEDE_APP_DB_PASSWORD", ""),
            os.environ.get("BEDE_BACKUP_DB_USER") or DEFAULT_BACKUP_ROLE,
            os.environ.get("BEDE_BACKUP_DB_PASSWORD", ""),
        ))
    except MigrationRefused as exc:
        log.critical("FATAL: migration refused: %s", exc)
        return 2
    except Exception as exc:  # noqa: BLE001 — one greppable line, never the URL
        log.critical("FATAL: migration failed: %s", type(exc).__name__)
        return 1
    log.info("schema ready: %d tables (%s)%s", report.tables, report.dialect,
             ", curriculum tables" if report.curriculum_tables else "")
    for note in report.notes:
        log.info("%s", note)
    if report.dialect == "postgresql" and report.runtime_role is None:
        log.warning("the API shares the migrator's database user, which can change the "
                    "schema; a local-Postgres install is switched to %s the next time it "
                    "is started (scripts/db_runtime_role_env.sh)", DEFAULT_APP_ROLE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
