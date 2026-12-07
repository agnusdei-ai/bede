"""The mastery trace survives backup and restore (docs/DECISIONS.md entry 56).

One focused round trip through the existing backup interface, unchanged:
scripts/campus_backup.py's backup() (which runs scripts/db_dump.sh, the
migrator and pg_dump as the read-only backup user) and restore() (the .env
conversion, the migrator, scripts/db_restore.sh replaying as the owner, the
migrator again). Real pg_dump, real psql, real Postgres; the only stand-in is
`docker`, which runs the same commands against the local server instead of
in containers (the shim in tests/test_db_runtime_role.py, extended with the
two calls a backup makes).

Two backups are restored:

  A. an installation from before the trace: a ledger row with no sign-in
     reference, an observation with neither a reference nor a mode, and no
     household choice. After restore it reads back as it was, the summary
     builds nothing from the plain row, and the trace is still not chosen.
  B. the same installation after the adult chose yes and new observations
     were written. After restore every observation and the choice are back.

Needs a Postgres superuser (BEDE_ROLE_PG_ADMIN_URL); BEDE_REQUIRE_PG=1 makes
an unreachable server a failure. Sample learners only.
"""
import asyncio
import os
import sys

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core import session_ref as refs
from core import student_keys, trace_state
from core.config import settings
from core.database import RecitationObservation
from core.encryption import encrypt_json
from services import recitation_observations as obs
from services import session_summary
from services.diagnostic.activity import record_activity
from tests.test_db_runtime_role import (  # noqa: F401  (pg is a fixture)
    API_DIR, _STANDARD_952, _campus_backup, _client, _libpq, _migrate_all, _run, pg,
)

STUDENT = "Sample Learner"
PARENT = {"sub": "parent", "role": "parent", "iat": 11, "exp": 12}

_SHIM = r"""#!/usr/bin/env bash
# docker, for the calls campus_backup.py's backup and restore make, against a
# real local PostgreSQL.
echo "docker $*" >> "$SHIM_LOG"
case " $* " in
  *" run --rm -T migrate "*|*" run --rm migrate "*)
    cd "$SHIM_API_DIR"
    DATABASE_URL="$SHIM_OWNER_URL" BEDE_APP_DB_USER="$SHIM_APP_USER" \
      BEDE_APP_DB_PASSWORD="$SHIM_APP_PASSWORD" BEDE_BACKUP_DB_USER="$SHIM_BACKUP_USER" \
      BEDE_BACKUP_DB_PASSWORD="${BEDE_BACKUP_DB_PASSWORD:-}" exec "$SHIM_PY" -m core.db_migrate ;;
  *" run --rm -T backup "*)
    shift 5
    PGUSER="$SHIM_BACKUP_USER" PGPASSWORD="$BEDE_BACKUP_DB_PASSWORD" exec pg_dump --no-password "$@" ;;
  *" exec -T db psql "*|*" exec -T db pg_dump "*)
    tool="$5"; shift 5
    out=()
    while (($#)); do case "$1" in -U|-d) shift 2 ;; *) out+=("$1"); shift ;; esac; done
    exec "$tool" "${out[@]}" ;;
  *) echo "unexpected docker call: $*" >&2; exit 99 ;;
esac
"""


@pytest.fixture
def install(pg, tmp_path, monkeypatch):
    """The migrated database, a work directory holding the scripts' .env, and
    the docker shim on PATH."""
    _client("pg_dump"), _client("psql")
    _migrate_all(pg)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "docker").write_text(_SHIM)
    (bindir / "docker").chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    (work / ".env").write_text(_STANDARD_952 + f"BEDE_BACKUP_DB_PASSWORD={pg['backup_password']}\n")
    monkeypatch.chdir(work)
    for key, value in {**_libpq(pg["owner"]), "PATH": f"{bindir}:{os.environ['PATH']}",
                       "SHIM_LOG": str(tmp_path / "docker.log"), "SHIM_API_DIR": str(API_DIR),
                       "SHIM_PY": sys.executable, "SHIM_OWNER_URL": pg["owner"],
                       "SHIM_APP_USER": pg["role"], "SHIM_APP_PASSWORD": pg["password"],
                       "SHIM_BACKUP_USER": pg["backup"],
                       "BEDE_BACKUP_DB_PASSWORD": pg["backup_password"]}.items():
        monkeypatch.setenv(key, value)
    import core.encryption as encryption
    monkeypatch.setattr(encryption, "_DATA_KEY", encryption._DATA_KEY)
    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    monkeypatch.setattr(settings, "mastery_trace_enabled", None)
    trace_state.reset_cache_for_tests()
    yield {"pg": pg, "dir": tmp_path}
    trace_state.reset_cache_for_tests()


async def _app(pg, fn):
    """Run `fn(session)` as the API's own database user, with the API's own
    encryption set up from the database, as on a real start."""
    from core.encryption import initialize_encryption

    engine = create_async_engine(pg["app"], poolclass=NullPool)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await initialize_encryption(settings.master_secret, session)
            await trace_state.refresh_from_db(session)
            return await fn(session)
    finally:
        await engine.dispose()


async def _before_the_trace(db):
    """What an installation that predates the trace holds."""
    await record_activity(db, STUDENT, "mathematics", "oa.add_within_20", "Add within 20", "correct")
    key = await student_keys.get_or_create(db, STUDENT)
    old = {"title": "Older passage", "turn": 0, "lines": [[{"w": "When", "s": "said"}]],
           "counts": {"said": 1, "missed": 0, "swapped": 0, "added": 0, "total": 1},
           "aid": "hidden", "lines_shown": 0, "checked_all": True, "proposed_level": "secure_today"}
    db.add(RecitationObservation(id="older-observation-0000000000000001", student_name=STUDENT,
                                 area="orators_studio", passage_id="scene.witches",
                                 detail_enc=encrypt_json(old, obs._aad(STUDENT, "older-observation-0000000000000001"), key)))
    await db.commit()


async def _the_adult_chooses_yes_and_work_is_traced(db):
    await trace_state.set_choice(db, True)
    ref = refs.trace_ref(PARENT)
    await record_activity(db, STUDENT, "phonics", "cvc_blending", "Blending", "correct",
                          source="practice_round", session_ref=ref)
    for turn in (0, 1):
        assert await obs.store(db, STUDENT, obs.Observation(
            area="orators_studio", passage_id="scene.witches", title="When shall we three meet again",
            turn=turn, marks=[[{"w": "When", "s": "said"}, {"w": "again", "s": "missed"}]], aid="first_letters",
            lines_shown=1, mode="spoken", checked_all=True, session_ref=ref))


async def _snapshot(db):
    rows = await obs.read(db, STUDENT)
    summary = await session_summary.recent(db, STUDENT, lambda area: asyncio.sleep(0, None))
    return {
        "status": trace_state.status(),
        "observations": sorted((o["id"], o.get("session_ref"), o.get("mode"), o["counts"]["said"]) for o in rows),
        "sessions": [(s["session"], [i["skill_id"] for i in s["practice"]["skills"] + s["lesson_checkins"]["skills"]])
                     for s in summary],
    }


def _wipe(pg):
    asyncio.run(_run(pg["owner"], "DELETE FROM recitation_observations", "DELETE FROM mastery_trace_setting",
                     "DELETE FROM skill_activity_log"))
    trace_state.reset_cache_for_tests()


def test_trace_records_and_the_choice_survive_backup_and_restore(install):
    pg, tmp = install["pg"], install["dir"]
    campus_backup = _campus_backup()
    secret = "s" * 24

    # A: before the trace.
    asyncio.run(_app(pg, _before_the_trace))
    old = asyncio.run(_app(pg, _snapshot))
    assert old["status"]["source"] == "not_chosen" and old["status"]["enabled"] is False
    assert old["observations"] == [("older-observation-0000000000000001", None, None, 1)]
    assert old["sessions"] == []   # the plain ledger row builds no traced sign-in
    archive_a = tmp / "before.enc"
    campus_backup.backup(archive_a, secret)

    # B: the adult chooses yes, and new work is traced.
    asyncio.run(_app(pg, _the_adult_chooses_yes_and_work_is_traced))
    new = asyncio.run(_app(pg, _snapshot))
    assert new["status"] == {"enabled": True, "source": "adult", "show_card": False, "available": True}
    assert len(new["observations"]) == 3 and len(new["sessions"]) == 1
    archive_b = tmp / "after.enc"
    campus_backup.backup(archive_b, secret)

    # Lose everything, restore B: every observation and the choice come back.
    _wipe(pg)
    assert asyncio.run(_app(pg, _snapshot))["observations"] == []
    campus_backup.restore(archive_b, secret, acknowledge=True)
    assert asyncio.run(_app(pg, _snapshot)) == new

    # Restore A: the older data reads as before, nothing is invented, and
    # the trace is not switched on by the restore.
    _wipe(pg)
    campus_backup.restore(archive_a, secret, acknowledge=True)
    after_a = asyncio.run(_app(pg, _snapshot))
    assert after_a == old
    assert refs.trace_ref(PARENT) is None

    calls = (tmp / "docker.log").read_text().splitlines()
    assert any(" run --rm -T backup " in f" {c} " for c in calls)        # the read-only user dumped
    assert sum("exec -T db psql" in c for c in calls) >= 4                # roles + replay, twice
