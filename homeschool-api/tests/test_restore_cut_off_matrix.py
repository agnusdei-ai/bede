"""A restore cut off at any stage, then tried again: are the records in use the
family's own, and is what Bede says about them true?

Every stage of each way through snapshot.sh's restore, with the settings file
missing, cut short, equal to the backup's or belonging to other records, and the
undo record intact, empty and gone. After each cut, Bede is also started on a
copy of the case the way a parent would, with Install (the real start.sh) and
with the sign-in help: it may refuse, saying why, but never open on the wrong
records. The stand-in docker (test_snapshot.py) refuses a wrong password and a
missing database. Cases run side by side, so a failure lists every case that
broke rather than the first.

This file replaces the records. The other test_restore_cut_off_*.py use its
checks, and are apart so that they can run at the same time.
"""
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

from test_lost_settings_recovery import SETTINGS, _lose
from test_snapshot import ORIGINAL, ROLE, ROOT, _run, make_install, pytestmark  # noqa: F401

ENVS = {"missing": None, "cut short": "COMPOSE_PROFILES=local-db\nPOSTGRES_PASS", "the backup's": SETTINGS,
        "others'": SETTINGS.replace("original", "a third")}
UNDO = ("intact", "empty", "gone")
# Commands the power goes out just before; a number is the nth sync, which is
# when something was just made durable (the undo record, the settings file).
SWAP = ["single-transaction", " down ", "RENAME TO bede_before", "RENAME TO bede$", r"psql.* -f /var/lib/postgresql/data/bede-role.sql",
        "run --rm -T migrate", "kit_state import", r"up -d --no-build --pull never api$", "exec -T api python"]
REPLACE = [r" stop ", "pg_dump", " seal ", "rolpassword", 1, 2, "CREATE DATABASE", *SWAP, 3, 4, 5, 6, 7,
           "RENAME TO bede_kept", 8, "DROP DATABASE IF EXISTS bede_old", r"up -d --no-build --pull never$", "restart caddy"]
KEEPS = r"^bede_(before|incoming|old)_"


def ready_to_start(install):
    """What the Mac app's folder has besides the settings, for start.sh and the sign-in help."""
    folder, _, _, bin_dir = install
    for name in ("snapshot.sh", "bede_snapshot.py"):
        shutil.copy(ROOT / "scripts/snapshot" / name, folder)
    for name in ("start.sh", "bede-engine.sh"):
        shutil.copy(ROOT / "packaging/bundle" / name, folder)
    for name, text in {"ARCH": "arm64", "WIZARD_IMAGE": "wizard", "IMAGE_DIGESTS": "", "images.tar": "x", "Caddyfile": "",
                       # The engine is already running: getting it is packaging/tests/test_docker_ready.py's subject.
                       "docker-ready.sh": "source ./bede-engine.sh\nbede_ensure_docker() { bede_engine_env \"$PWD\" || true; }\n",
                       "model-readiness.sh": "bede_model_readiness() { return 0; }\nbede_model_message() { echo ready; }\n"}.items():
        (folder / name).write_text(text)
    for name in ("curl", "open"):
        (bin_dir / name).write_text("#!/bin/bash\nexit 0\n")
        (bin_dir / name).chmod(0o755)


def start_normally(install, how):
    """Press Install, or ask for help signing in. Returns what the parent sees."""
    folder, state, _, bin_dir = install
    (state / "failed-once").unlink(missing_ok=True)
    (state / "syncs").unlink(missing_ok=True)
    env = {"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8", "BEDE_NO_DIALOGS": "1",
           "FAKE_STATE": str(state), "FAKE_API": str(ROOT / "homeschool-api"), "BEDE_ENGINE_WAIT": "0"}
    command = ["/bin/bash", "./start.sh"] if how == "Install" else ["/bin/bash", str(ROOT / "scripts/sign_in_help.sh"), str(folder)]
    ran = subprocess.run(command, cwd=folder, env=env, input="y\n", capture_output=True, text=True, timeout=120)
    if how == "Install":  # the Mac app shows only these lines
        shown = [line.split("|", 3)[3] for line in ran.stdout.splitlines() if line.startswith("BEDE_PROGRESS|")]
        return ran.returncode, shown[-1]
    return ran.returncode, ran.stdout.split("[Yes/No] ")[-1].strip()


def never_opens_on_the_wrong_records(install, right, needs_restore=False):
    """`right` says whether a database's text is one Bede may open on."""
    base = install[1].parent
    for how in ("Install", "sign-in help"):
        copy = base.parent / f"{base.name}-{how}".replace(" ", "-")
        shutil.copytree(base, copy)
        its = tuple(copy / part.relative_to(base) for part in install)
        folder, state, _, _ = its
        code, said = start_normally(its, how)
        names = {d.name for d in (state / "databases").iterdir()}
        opened = "caddy" in (state / "running").read_text().split()
        aside = [n for n in names if n.startswith("bede_before_")]
        assert not (state / "open-on-the-wrong-records").exists(), f"{how}: {said}"
        assert not (opened and aside), f"{how}: opened with records set aside: {said}"
        if aside or (folder / "snapshot-undo").exists():
            assert code and re.search(r"restore did not finish|one step from done|settings file is", said), f"{how}: {code} {said}"
            assert "Choose Restore from a backup" in said
        elif opened:
            assert right((state / "databases/bede").read_text()), f"{how}: {said}"
        assert not needs_restore or code
        shutil.rmtree(copy)


def secrets_are_private(install, kit):
    """Whatever the cut left on disk that can hold a secret is only the owner's to read."""
    folder, _, _, _ = install
    work = folder / "snapshot-work"
    if work.exists():
        assert work.stat().st_mode & 0o777 == 0o700
        loose = [p for p in work.glob("*") if p.is_file() and p.suffix in (".env", ".json", ".sql", "") and p.stat().st_mode & 0o077]
        assert not loose, loose
    for held in [*folder.glob(".env.new"), *folder.glob(".env.kept-*"), *folder.glob(".env.replaced-*"), *folder.glob("snapshot-undo")]:
        assert held.stat().st_mode & 0o077 == 0, held
    no_secret_in_the_log(folder, kit)


def no_secret_in_the_log(folder, kit):
    log = (folder / "snapshot.log").read_text() if (folder / "snapshot.log").exists() else ""
    for secret in (kit, "abc123", "original", "SCRAM-SHA-256$", "a third", "changed since", "a child's record"):
        assert secret not in log, secret


def _cases(envs):
    for env in envs:
        # A whole settings file is kept too, which is one step more.
        whole = [9] if env in ("the backup's", "others'") else []
        yield from ((env, cut) for cut in REPLACE + whole)


def cut(value):
    return {"FAKE_CUT_SYNC": str(value)} if isinstance(value, int) else {"FAKE_CUT": value}


def _check(tmp_path, env, at):
    install = make_install(tmp_path / "case")
    folder, state, _, _ = install
    (folder / "compose.yaml").write_text("x: ${MASTER_SECRET:?needed}\n")
    kit, backup, records = _lose(install, fits=False, left=ENVS[env])
    ready_to_start(install)
    held = state / "databases"

    def own_records_are_here(held=held):
        assert records in [d.read_text() for d in held.iterdir()], "the family's own records are gone"

    first = _run(install, "restore", [str(backup), kit, "y"], **cut(at))
    assert first.returncode == -9, "never got to this stage"
    own_records_are_here()
    secrets_are_private(install, kit)

    def after(install, undo):
        folder, state, _, _ = install
        held, record = state / "databases", folder / "snapshot-undo"
        names = {d.name for d in held.iterdir()}
        aside = any(n.startswith("bede_before_") for n in names)
        # The backup may stay in use only if Bede had answered on it: then the undo
        # record says so, or the family's own database is no longer set aside.
        answered = record.exists() and "stage=answered\n" in record.read_text()
        may_keep_backup = answered or not aside and ORIGINAL in (held / "bede").read_text()
        never_opens_on_the_wrong_records(install, lambda text: text == records or not aside and ORIGINAL in text)

        status = _run(install, "status", []).stdout
        assert "records are" not in status and "No records were lost" not in status
        if aside:
            assert re.search("one step from done" if answered else "A restore did not finish|could not ask its records", status), status
            if undo != "gone" and not answered:
                assert _run(install, "backup", []).returncode == 1

        second = _run(install, "restore", [])  # canceled when it asks for the backup
        assert second.returncode == 0, second.stdout + second.stderr
        assert not (folder / "snapshot-work").exists() and not (folder / "snapshot-lock").exists()
        own_records_are_here(held)
        names = {d.name for d in held.iterdir()}
        assert not [n for n in names if re.match(KEEPS, n)], names
        now = (held / "bede").read_text()
        if may_keep_backup:
            assert ORIGINAL in now and "put your records back" not in second.stdout
            assert not answered or "has now finished it" in second.stdout
        else:
            assert now == records, second.stdout
            assert not record.exists()
            if undo == "intact":
                assert (state / "role").read_text() == ROLE
            # Work that somebody could have done on what was swapped in is not dropped.
            if any(n.startswith("bede_kept_") for n in names):
                assert "that work is kept separately" in second.stdout

        # What was swapped in and is kept opens with this backup's settings, so Bede
        # asks about it first.
        asked = ["n"] if any(n.startswith("bede_kept_") and "SECRET original" in (held / n).read_text() for n in names) else []
        third = _run(install, "restore", [str(backup), kit, *asked, "y"])
        assert third.returncode == 0, third.stdout + third.stderr
        now = (held / "bede").read_text()
        assert ORIGINAL in now and "Bede has been restored" in third.stdout, third.stdout
        own_records_are_here(held)
        assert (folder / ".env").read_text() == SETTINGS and (state / "role").read_text() == ROLE
        assert not record.exists() and not (folder / ".env.new").exists()
        assert not [d.name for d in held.iterdir() if re.match(KEEPS, d.name)]
        assert (state / "running").read_text().split() == ["api", "caddy", "db", "ui"]
        code, said = start_normally(install, "Install")
        assert code == 0 and said == "ready", said
        assert _run(install, "backup", []).returncode == 0
        assert not (state / "open-on-the-wrong-records").exists()
        no_secret_in_the_log(folder, kit)
        own_records_are_here(held)  # a later Restore, Install and Backup leave them
    return install, after


def run_all(tmp_path, cases, check):
    def one(numbered):
        number, case = numbered
        where = tmp_path / str(number)
        where.mkdir()
        (where / "case").mkdir()
        try:
            done = case, check(where, *case), ""
        except Exception as exc:
            return case, "broke", f"{type(exc).__name__}: {str(exc)[:1500]}"
        except AssertionError as exc:
            return case, "broke", str(exc)[:1500]
        shutil.rmtree(where, ignore_errors=True)
        return done
    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(one, enumerate(cases)))
    broken = [f"{case}: {why}" for case, how, why in done if how == "broke"]
    assert not broken, f"{len(broken)} of {len(done)}\n" + "\n".join(broken[:12])
    return [case for case, how, _ in done if how == "checked"]


# The run that was cut off left its number in the lock. With so many cases side by
# side another one's snapshot.sh soon has that number, and would be taken for it.
OWN_PS = """#!/bin/bash
[[ ! -d /proc/self ]] || grep -qzxF "FAKE_STATE=$FAKE_STATE" "/proc/${@: -1}/environ" 2>/dev/null || exit 1
exec /bin/ps "$@"
"""


def every_undo(tmp_path, cases, check, undos=lambda case: UNDO):
    """Each case is cut off once, and then goes on from copies of what that left:
    with the undo record as it is, empty, and gone, where there was one yet.
    `check` makes the case and returns it with what to do after the cut."""
    checked = []

    def one(where, *case):
        install, after = check(where, *case)
        base = where / "case"
        (install[3] / "ps").write_text(OWN_PS)
        (install[3] / "ps").chmod(0o755)
        for undo in undos(case):
            if undo != "intact" and not (install[0] / "snapshot-undo").exists():
                continue  # the same as intact
            copy = where / undo
            shutil.copytree(base, copy)
            its = tuple(copy / part.relative_to(base) for part in install)
            record = its[0] / "snapshot-undo"
            if undo == "empty":
                record.write_text("")
            elif undo == "gone":
                record.unlink()
            try:
                after(its, undo)
            except BaseException as exc:
                raise AssertionError(f"undo record {undo}: {type(exc).__name__}: {exc}") from exc
            shutil.rmtree(copy)
            checked.append((undo, *case))
        return "checked"
    run_all(tmp_path, cases, one)
    return checked


def every_stage(tmp_path, envs):
    checked = every_undo(tmp_path, list(_cases(envs)), _check)
    for undo in UNDO:
        assert {env for u, env, _ in checked if u == undo} == set(envs)


def test_every_stage_with_no_whole_settings_file(tmp_path):
    every_stage(tmp_path, ("missing", "cut short"))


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
