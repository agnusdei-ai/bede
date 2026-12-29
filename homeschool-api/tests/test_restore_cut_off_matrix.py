"""A restore cut off at any stage, then tried again: are the records in use the
family's own, and is what Bede says about them true?

Every stage of each way through snapshot.sh's restore, with the settings file
missing, cut short, equal to the backup's or belonging to other records, and the
undo record intact, empty and gone. The stand-in docker (test_snapshot.py)
refuses a wrong password and a missing database. Cases run side by side, so a
failure lists every case that broke rather than the first.
"""
import re
from concurrent.futures import ThreadPoolExecutor

from test_lost_settings_recovery import NEWER, OTHERS, SETTINGS, _lose
from test_snapshot import ORIGINAL, ROLE, _run, make_install, pytestmark, scram  # noqa: F401

ENVS = {"missing": None, "cut short": "COMPOSE_PROFILES=local-db\nPOSTGRES_PASS", "the backup's": SETTINGS,
        "others'": SETTINGS.replace("original", "a third")}
UNDO = ("intact", "empty", "gone")
# Commands the power goes out just before; a number is the nth sync, which is
# when something was just made durable (the undo record, the settings file).
REPLACE = [r" stop ", "pg_dump", " seal ", "rolpassword", 1, 2, "CREATE DATABASE", "single-transaction", " down ",
           "RENAME TO bede_before", "RENAME TO bede$", r"psql.* -f /tmp/role.sql", "run --rm -T migrate", "kit_state import",
           r"up -d --no-build --pull never$", "exec -T api python", 3, 4, 5, 6, "RENAME TO bede_old", 7, 8, "DROP DATABASE IF EXISTS bede_old"]
FITS = ["settings_fit", r"up -d --no-build --pull never$", "exec -T api python", 1, 2]
PASSWORD = ["rolpassword", 1, 2, r"psql.* -f /tmp/role.sql", r"up -d --no-build --pull never$", "exec -T api python", 3, 4, 5, 6, 7]


def _cases():
    for env in ENVS:
        for undo in UNDO:
            yield from (("replace", env, undo, cut) for cut in REPLACE)
            # With the backup's own settings in place there is nothing lost: that
            # is an ordinary restore, below.
            if env != "the backup's":
                yield from (("password", env, undo, cut) for cut in PASSWORD)
                if undo == "intact":  # nothing is changed that would need one
                    yield from (("fits", env, undo, cut) for cut in FITS)


def _check(tmp_path, way, env, undo, cut):
    tmp_path.mkdir(parents=True)
    install = make_install(tmp_path)
    folder, state, _, _ = install
    (folder / "compose.yaml").write_text("x: ${MASTER_SECRET:?needed}\n")
    password = "changed since" if way == "password" else "abc123"
    kit, backup, records = _lose(install, fits=way != "replace", left=ENVS[env], password=password)
    held = state / "databases"
    own = NEWER if way != "replace" else OTHERS

    extra = {"FAKE_CUT_SYNC": str(cut)} if isinstance(cut, int) else {"FAKE_CUT": cut}
    first = _run(install, "restore", [str(backup), kit, "y"], **extra)
    assert first.returncode == -9, "never got to this stage"
    record = folder / "snapshot-undo"
    if undo != "intact":
        if not record.exists():
            return "same as intact"
        record.write_text("") if undo == "empty" else record.unlink()
    names = {d.name for d in held.iterdir()}
    # The backup may stay in use only if Bede had answered on it: then the undo
    # record says so, or the family's own database is no longer set aside.
    answered = record.exists() and "stage=answered\n" in record.read_text()
    may_keep_backup = way == "replace" and (answered or not any(n.startswith("bede_before_") for n in names)
                                            and ORIGINAL in (held / "bede").read_text())

    status = _run(install, "status", []).stdout
    assert "records are" not in status and "No records were lost" not in status
    if any(n.startswith("bede_before_") for n in names) and undo != "gone" and not answered:
        assert "A restore did not finish" in status, status
        assert _run(install, "backup", []).returncode == 1

    second = _run(install, "restore", [])  # canceled when it asks for the backup
    assert second.returncode == 0, second.stdout + second.stderr
    names = {d.name for d in held.iterdir()}
    assert not [n for n in names if re.match("bede_(before|incoming|old)_", n)], names
    now = (held / "bede").read_text()
    if may_keep_backup:
        assert ORIGINAL in now and "put your records back" not in second.stdout
        assert not answered or "has now finished it" in second.stdout
    else:
        assert now == records, second.stdout
        assert not record.exists()
        if undo == "intact":
            finished = way == "password" and (folder / ".env").exists() and (folder / ".env").read_text() == SETTINGS
            assert (state / "role").read_text() == (ROLE if finished else scram(password))
    # Work that somebody could have done on what was swapped in is not dropped.
    if "bede" in names and any(n.startswith("bede_kept_") for n in names):
        assert "that work is kept separately" in second.stdout

    third = _run(install, "restore", [str(backup), kit, "y"])
    assert third.returncode == 0, third.stdout + third.stderr
    now = (held / "bede").read_text()
    if "No records were lost" in third.stdout:
        assert own in now, "said nothing was lost, and it was"
    else:
        assert "Bede has been restored" in third.stdout and ORIGINAL in now, third.stdout
    if way != "replace" and "No records were lost" not in third.stdout:
        assert "Restoring REPLACES" in third.stdout, "replaced without being told"
    assert (folder / ".env").read_text() == SETTINGS and (state / "role").read_text() == ROLE
    assert not record.exists() and not (folder / ".env.new").exists()
    assert not [d.name for d in held.iterdir() if re.match("bede_(before|incoming|old)_", d.name)]
    assert (state / "running").read_text().split() == ["api", "caddy", "db", "ui"]
    assert _run(install, "backup", []).returncode == 0
    return "checked"


def _all(tmp_path, cases, check):
    def one(numbered):
        number, case = numbered
        try:
            return case, check(tmp_path / str(number), *case), ""
        except Exception as exc:
            return case, "broke", f"{type(exc).__name__}: {str(exc)[:1500]}"
        except AssertionError as exc:
            return case, "broke", str(exc)[:1500]
    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(one, enumerate(cases)))
    broken = [f"{case}: {why}" for case, how, why in done if how == "broke"]
    assert not broken, f"{len(broken)} of {len(done)}\n" + "\n".join(broken[:12])
    return [case for case, how, _ in done if how == "checked"]


def test_every_stage_with_every_settings_file_and_undo_record(tmp_path):
    checked = _all(tmp_path, list(_cases()), _check)
    for undo in UNDO:
        assert {env for way, env, u, _ in checked if u == undo and way == "replace"} == set(ENVS)


ORDINARY = [r"single-transaction", 1, 2, "RENAME TO bede_before", "RENAME TO bede$", r"psql.* -f /tmp/role.sql",
            "kit_state import", "restart caddy", "exec -T api python", "RENAME TO bede_old"]


def _ordinary(tmp_path, cut, again):
    """A restore with good settings, of a backup from another computer."""
    tmp_path.mkdir(parents=True)
    install = make_install(tmp_path)
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False, left=SETTINGS.replace("original", "another"))
    held = state / "databases"
    extra = {"FAKE_CUT_SYNC": str(cut)} if isinstance(cut, int) else {"FAKE_CUT": cut}
    assert _run(install, "restore", [str(backup), kit, "y"], **extra).returncode == -9
    swapped = {d.name for d in held.iterdir()} != {"bede"}
    safety = next(folder.glob("before-restore-*"), None)
    if not safety:
        assert not swapped and (held / "bede").read_text() == records
        return "same"
    chosen = {"the same backup": backup, "the copy kept before": safety}[again]
    result = _run(install, "restore", [str(chosen), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    now = (held / "bede").read_text()
    if again == "the copy kept before":
        assert OTHERS in now and "another" in (folder / ".env").read_text(), result.stdout
    else:
        assert ORIGINAL in now and "REPLACES" in result.stdout, result.stdout
        assert "No records were lost" not in result.stdout
    assert not [d.name for d in held.iterdir() if re.match("bede_(before|incoming|old)_", d.name)]
    assert _run(install, "backup", []).returncode == 0
    return "checked" if swapped else "same"


def test_an_ordinary_restore_cut_off_at_any_stage_has_a_way_forward(tmp_path):
    _all(tmp_path, [(cut, again) for cut in ORDINARY for again in ("the same backup", "the copy kept before")], _ordinary)


def test_two_records_set_aside_put_the_oldest_back_even_when_cut_off_again(tmp_path):
    install = make_install(tmp_path)
    folder, state, _, _ = install
    kit, backup, records = _lose(install, fits=False)
    held = state / "databases"
    (held / "bede").rename(held / "bede_before_20260101000000")
    (held / "bede_before_20260202000000").write_text("-- a later one\n")
    (held / "bede").write_text("-- the latest\n")
    assert _run(install, "restore", [], FAKE_CUT="RENAME TO bede$").returncode == -9
    assert "put your records back" in _run(install, "restore", []).stdout
    assert (held / "bede").read_text() == records
    assert {d.name for d in held.iterdir()} == {"bede", "bede_kept_20260101000000", "bede_kept_20260202000000"}


def test_a_line_break_in_a_question_is_a_line_break(tmp_path):
    install = make_install(tmp_path)
    kit, backup, _ = _lose(install)
    result = _run(install, "restore", [str(backup), kit])
    assert "\\n" not in result.stdout + result.stderr
