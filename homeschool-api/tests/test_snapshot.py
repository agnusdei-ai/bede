"""One-click full snapshot and restore (scripts/snapshot/).

The script and the encryption are the real ones. Docker is a stand-in that
keeps the "database" and certificate folder as files, so what a restore puts
back can be read afterwards. It does not prove Postgres accepts the commands.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "snapshot"))
import bede_snapshot  # noqa: E402

# One case starts this over a hundred times, so it starts without the packages
# (-S) and takes in what only some commands need when they need it.
FAKE_DOCKER = r'''#!__PYTHON__ -SE
import os, re, sys
from pathlib import Path
class Later:
    def __init__(self, name):
        self.name = name
    def __getattr__(self, what):
        return getattr(__import__(self.name), what)
shutil, subprocess = Later("shutil"), Later("subprocess")
state = Path(os.environ["FAKE_STATE"])
databases = state / "databases"
args = sys.argv[1:]
line = " ".join(args)
if args[-2:-1] == ["-o"]:  # psql writes its answer to a file in the container
    args = args[:-2]
    sys.stdout = open(state / "records-out", "w")
with open(state / "calls", "a") as log:
    log.write(line + "\n")
if (state / "running").exists() and "caddy" in (state / "running").read_text().split() and list(databases.glob("bede_before_*")):
    # The web entrance is open while the family's own records are set aside.
    with open(state / "open-on-the-wrong-records", "a") as log:
        log.write(line + "\n")
if args == ["info"]:
    sys.exit(0)
if os.environ.get("FAKE_CUT") and re.search(os.environ["FAKE_CUT"], line):
    # The power goes, or the window is closed, just before this command.
    import signal
    how = getattr(signal, os.environ.get("FAKE_SIGNAL", "SIGKILL"))
    os.killpg(os.getpgrp(), how)
    if how != signal.SIGKILL:
        import time
        time.sleep(1)
if os.environ.get("FAKE_FAIL") and re.search(os.environ["FAKE_FAIL"], line):
    once = state / "failed-once"
    if not once.exists() or os.environ.get("FAKE_ALWAYS"):
        once.write_text("")
        if "--env-file" in args:
            # As Compose and Postgres do: the line that was refused, in full.
            print("line 1: unexpected character in " + repr(Path(args[args.index("--env-file") + 1]).read_text()), file=sys.stderr)
            print("CONTEXT:  COPY student_configs, line 1: a child's record", file=sys.stderr)
        sys.exit(1)
if args == ["volume", "ls", "-q"]:
    print((state / "volumes").read_text() if (state / "volumes").exists() else "bede_homeschool_local_pgdata")
    sys.exit(0)
if "info" in args:
    print("arm64")  # start.sh asks for the engine's kind of processor
    sys.exit(0)
if args[0] == "inspect" and "--format" in args and ".Name" in line:
    print("MASTER_SECRET=what the containers still knew" if "Config.Env" in line else "")
    sys.exit(0)

def services(settings):
    """compose.yaml's services as Compose would read them with these settings."""
    sys.path.append(__SITE__)
    import yaml
    found = {}
    def fill(text):  # the innermost first
        def one(m):
            value = settings.get(m[1]) or ""
            value = (m[3] if value else "") if m[2] == "+" else value or (m[3] if m[2] == "-" else "")
            return value.replace("$", "\0")
        while "${" in text:
            text, filled = re.subn(r"\$\{(\w+)(?::?([-?+])([^${}]*))?\}", one, text)
            if not filled:
                sys.exit("the stand-in docker cannot read " + text)
        return text.replace("\0", "$")
    for name, spec in ((yaml.safe_load(Path("compose.yaml").read_text()) or {}).get("services") or {}).items():
        given = spec.get("environment") or []
        lines = [fill(e) for e in ([f"{k}={v}" for k, v in given.items()] if isinstance(given, dict) else given)]
        found[name] = {"environment": dict(l.split("=", 1) for l in lines), "image": spec.get("image", "")}
    return found

def as_compose_reads(text):
    held = {}
    for l in text.splitlines():
        if "=" in l and not l.startswith("#"):
            name, value = l.split("=", 1)
            held[name] = value[1:-1] if value[:1] == "'" == value[-1:] else value
    return held

if args[0] == "inspect":
    import json
    made = as_compose_reads((state / "api_env").read_text()) if (state / "api_env").exists() else {}
    if "--format" in args:
        print("\n".join(f"{k}={v}" for k, v in services(made).get("api", {"environment": {}})["environment"].items()) if made else "")
        sys.exit(0)
    all_made = services(made)
    if (state / "db_env").exists() and "db" in all_made:  # it can be older than the others
        all_made["db"] = services(as_compose_reads((state / "db_env").read_text()))["db"]
    print(json.dumps([{"Config": {"Image": s["image"], "Labels": {"com.docker.compose.service": n},
                                  "Env": ["PATH=/bin"] + [f"{k}={v}" for k, v in s["environment"].items()]}}
                      for n, s in all_made.items() if n in args and made]))
    sys.exit(0)
if "config" in args:
    import json
    print(json.dumps({"services": services(as_compose_reads(Path(args[args.index("--env-file") + 1]).read_text()))}))
    sys.exit(0)
if "scripts.found_settings" in args:
    work = next(a for a in args if a.endswith(":/work")).rsplit(":", 1)[0]
    at = args.index("scripts.found_settings")
    sys.exit(subprocess.call([sys.executable, "-m"] + [a.replace("/work", work, 1) if a.startswith("/work/") else a for a in args[at:]],
                             cwd=os.environ["FAKE_API"]))

def names(which):
    held = state / which
    return held.read_text().split() if held.exists() else []

def scram(password):
    return "SCRAM-SHA-256$4096:" + password.encode().hex() + "$c3RvcmVk:c2VydmVy"

def env_file():
    return Path(args[args.index("--env-file") + 1]).read_text() if "--env-file" in args else ""

def setting(text, name):
    return "".join(re.findall(rf"^{name}=(.*)$", text, re.M)[-1:])

def secret_of(database):
    """The MASTER_SECRET these records were made with, or None when there are none."""
    return (re.findall(r"^-- SECRET (.*)$", (databases / database).read_text(), re.M) or [None])[-1]

def accepts(text):
    return scram(setting(text, "POSTGRES_PASSWORD")) == (state / "role").read_text()

if ("exec" in args or "run" in args) and args[-1] != "import":
    sys.stdin.read()  # the real one takes whatever it is given, a person's next answer too
if args[0] == "ps":
    if "service=api" in line:
        print("api" if "api" in names("containers") else "")
    else:
        print("the-db" if "db" in names("running") else "")
    sys.exit(0)
if args[0] == "exec" and "db" not in names("running"):
    sys.exit(1)
if "ps" in args:
    print("\n".join(names("containers" if "-aq" in args else "running")))
    sys.exit(0)
verb = next((v for v in ("up", "down", "stop", "start") if v in args), "")
if verb:
    given = [a for a in args[args.index(verb) + 1:] if not a.startswith("-") and a != "never"]
    every = ["api", "caddy", "db", "ui"]
    now, made = set(names("running")), set(names("containers"))
    if verb == "up":
        now |= set(given or every)
        made |= now
        if given == ["api"]:
            now.add("db")  # what it depends on
            made |= now
        if (not given or "db" in given) and "--no-recreate" not in args:
            (state / "db_env").write_text(env_file())
        if not given or "api" in given:
            (state / "api_env").write_text(env_file())
    elif verb == "down":
        now, made = set(), set()
    elif verb == "stop":
        now -= set(given or every)
    else:
        if not set(given) <= made:
            sys.exit(1)
        now |= set(given)
    (state / "running").write_text(" ".join(sorted(now)))
    (state / "containers").write_text(" ".join(sorted(made)))
    sys.exit(0)
if line.endswith("run --rm -T migrate"):
    if not accepts(env_file()):
        sys.exit(1)
    (state / "app").write_text(setting(env_file(), "POSTGRES_PASSWORD"))  # the API's own database user
if "exec -T caddy cat" in line:
    print("a certificate")
    sys.exit(0 if "caddy" in names("running") else 1)
if "exec -T api python" in line:
    # /health answers only with its database, its password and its key.
    used = (state / "api_env").read_text()
    good = "api" in names("running") and (databases / "bede").exists() and accepts(used)
    sys.exit(0 if good and secret_of("bede") in (None, setting(used, "MASTER_SECRET")) else 1)
if "scripts.settings_fit" in args and (state / "real_fit.py").exists():
    # The real check, in the environment Compose gives the API (test_recovery_review.py).
    work = next(a for a in args if a.endswith(":/work")).rsplit(":", 1)[0]
    sys.exit(subprocess.call([sys.executable, str(state / "real_fit.py"), args[args.index("--env-file") + 1],
                              *(a.replace("/work", work, 1) for a in args[-2:])], cwd=os.environ["FAKE_API"]))
if "scripts.settings_fit" in args:
    work = next(a for a in args if a.endswith(":/work")).rsplit(":", 1)[0]
    given, records = (Path(a.replace("/work", work, 1)).read_text() for a in args[-2:])
    made_with = records.strip()
    if made_with == "none":
        print("empty")
    elif made_with != setting(given, "MASTER_SECRET"):
        print("other")
    else:
        print("fits" if accepts(given) else "password")
    sys.exit(0)
if "scripts.kit_state" in args and "--env-file" in args:
    # As the real one: it needs settings Bede accepts, its database and its password.
    short = (state / "real_fit.py").exists() and min(len(setting(env_file(), n)) for n in ("MASTER_SECRET", "SECRET_KEY")) < 32
    used = state / "app"
    if used.exists() and used.read_text() != setting(env_file(), "POSTGRES_PASSWORD"):
        sys.exit(1)
    if short or not (databases / "bede").exists() or not accepts(env_file()):
        sys.exit(1)
if "scripts.kit_state" in args and "backed_up" in args:
    (state / "backed_up").write_text(" ".join(args[args.index("backed_up") + 1:]))
    sys.exit(0)
if "scripts.kit_state" in args:
    import json
    held = databases / "bede"
    lines = held.read_text().splitlines(True) if held.exists() else []
    record = next((l[7:].strip() for l in lines if l.startswith("-- KIT ")), "")
    if args[-1] == "export" and record:
        print(record)
    elif args[-1] == "public" and record:
        made = json.loads(record)
        print(made["public"] + " " + made["public"][:6].upper() if "public" in made else "old")
    elif args[-1] == "mark_set_up":
        if not any(l.startswith("-- SETUP") for l in lines):
            held.write_text("-- SETUP" + chr(10) + "".join(lines))
    elif args[-1] == "set_up":
        if any(l.startswith("-- SETUP") for l in lines):
            print("yes")
    elif args[-1] == "import":
        given = sys.stdin.read().strip()
        rest = [l for l in lines if not l.startswith("-- KIT ")]
        held.write_text("-- KIT " + given + chr(10) + "".join(rest))
    sys.exit(0)
if "scripts.signin_gate" in args:
    held = databases / "bede"
    held.write_text(re.sub(r"(COPY public\.open_sessions [^\n]*\n).*?(\\\.\n)", r"\1\2", held.read_text(), flags=re.S))
    sys.exit(0)
if line.endswith("--entrypoint chown caddy -R 0:0 /data"):
    (state / "unreadable").unlink(missing_ok=True)
    sys.exit(0)
if "--entrypoint" in args:
    work = next(a for a in args if a.endswith(":/work")).rsplit(":", 1)[0]
    tail = [a.replace("/work", work, 1) if a.startswith("/work") else a for a in args[args.index("api") + 1:]]
    sys.exit(subprocess.call([sys.executable] + tail))
if "pg_dump" in args:
    source = databases / args[args.index("-d") + 1]
    if not source.exists():
        sys.exit(1)
    shutil.copy(source, state / "dumped")
elif "cp" in args:
    source, target = args[-2], args[-1]
    if source == "db:/var/lib/postgresql/data/bede-snapshot.sql":
        shutil.copy(state / "dumped", target)
    elif source == "db:/var/lib/postgresql/data/bede-records.json":
        shutil.copy(state / "records-out", target)
    elif target == "db:/var/lib/postgresql/data/bede-snapshot.sql":
        shutil.copy(source, state / "incoming")
    elif target == "db:/var/lib/postgresql/data/bede-role.sql":
        shutil.copy(source, state / "role.sql")
    elif source == "caddy:/data/.":
        shutil.copytree(state / "caddy", target, dirs_exist_ok=True)
    elif target == "caddy:/data":
        shutil.rmtree(state / "caddy")
        shutil.copytree(source, state / "caddy")
        (state / "unreadable").touch()  # a copy keeps the person as the owner
elif line.endswith("restart caddy") and (state / "unreadable").exists():
    (state / "web_server_cannot_start").touch()
elif "psql" in args and not (args[args.index("-d") + 1] == "postgres" or (databases / args[args.index("-d") + 1]).exists()):
    sys.exit(2)
elif "psql" in args and "-c" in args or "-tAc" in args:
    sql, target = args[-1], args[args.index("-d") + 1]
    if "json_build_object" in sql and "COPY public." not in (databases / target).read_text():
        sys.exit(1)  # no such table
    elif "json_build_object" in sql and (state / "real_records.json").exists():
        import json
        print(json.dumps(json.loads((state / "real_records.json").read_text())[secret_of(target)]))
    elif "json_build_object" in sql:
        print(secret_of(target) or "none")
    elif "pg_tables" in sql:
        print((databases / target).read_text().count("COPY public."))
    elif "pg_database_size" in sql:
        print("9 MB")
    elif m := re.match(r"CREATE DATABASE (\w+)", sql):
        (databases / m[1]).write_text("")
    elif m := re.match(r"ALTER DATABASE (\w+) RENAME TO (\w+)", sql):
        if (databases / m[2]).exists() or not (databases / m[1]).exists():
            sys.exit(1)
        (databases / m[1]).rename(databases / m[2])
    elif m := re.match(r"DROP DATABASE IF EXISTS (\w+)", sql):
        (databases / m[1]).unlink(missing_ok=True)
    elif sql == "SELECT datname FROM pg_database":
        print("\n".join(["postgres", *(d.name for d in databases.iterdir())]))
    elif "rolpassword" in sql:
        print((state / "role").read_text())
    elif "adult_recovery_kit" in sql or "adult_pin" in sql:
        for l in (databases / "bede").read_text().splitlines():
            if l.startswith("-- KIT ") and "adult_recovery_kit" in sql:
                print(l[7:])
            if l.startswith("-- SETUP") and "adult_pin" in sql:
                print("yes")
    elif m := re.search(r"datname='(\w+)'", sql):
        if (databases / m[1]).exists():
            print(1)
elif args[-2:] == ["-f", "/var/lib/postgresql/data/bede-role.sql"] and "rm" in args:
    (state / "role.sql").unlink(missing_ok=True)
elif "/var/lib/postgresql/data/bede-role.sql" in args and "psql" in args:
    given = (state / "role.sql").read_text().split("'")[1]
    (state / "role").write_text(given if given.startswith("SCRAM") else scram(given))
elif "/var/lib/postgresql/data/bede-snapshot.sql" in args and "psql" in args:
    shutil.copy(state / "incoming", databases / args[args.index("-d") + 1])
sys.exit(0)
'''


def dump(children, narrations, note, secret="original"):
    text = f"-- {note}\n-- SECRET {secret}\n"
    for table, count in (("student_configs", children), ("narration_assessments", narrations), ("audit_log", 9)):
        text += f"COPY public.{table} (id) FROM stdin;\n" + "".join(f"{i}\n" for i in range(count)) + "\\.\n"
    return text + "--\n-- PostgreSQL database dump complete\n--\n\n"


ORIGINAL = dump(2, 5, "original")


def scram(password):
    """How Postgres keeps a password, as far as the stand-in needs it."""
    return "SCRAM-SHA-256$4096:" + password.encode().hex() + "$c3RvcmVk:c2VydmVy"


ROLE = scram("abc123")


SYNC = """#!/bin/bash
# The nth time the script makes something durable, the power can go.
echo x >> "$FAKE_STATE/syncs"
[[ "$(wc -l < "$FAKE_STATE/syncs" | tr -d ' ')" != "${FAKE_CUT_SYNC:-}" ]] || kill -9 0
"""


@pytest.fixture
def install(tmp_path):
    return make_install(tmp_path)


def make_install(tmp_path):
    folder = tmp_path / "Bede" / "Homeschool" / "local" / "bede-operator"
    folder.mkdir(parents=True)
    (folder / "compose.yaml").write_text("services: {}\n")
    (folder / "RELEASE").write_text("a" * 40)
    (folder / ".bede-engine").touch()  # on a Mac, Bede's own engine (test_bede_engine.py)
    (folder / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=abc123\nMASTER_SECRET=original\n")
    state = tmp_path / "state"
    (state / "caddy" / "pki").mkdir(parents=True)
    (state / "caddy" / "pki" / "root.crt").write_text("original authority")
    (state / "databases").mkdir()
    (state / "databases" / "bede").write_text(ORIGINAL)
    (state / "role").write_text(ROLE)
    for name in ("running", "containers"):
        (state / name).write_text("api caddy db ui")
    drive = tmp_path / "USB drive"
    drive.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE_DOCKER.replace("__PYTHON__", sys.executable).replace(
        "__SITE__", repr(str(Path(yaml.__file__).parents[1]))))
    (bin_dir / "docker").chmod(0o755)
    (bin_dir / "sync").write_text(SYNC)
    (bin_dir / "sync").chmod(0o755)
    return folder, state, drive, bin_dir


def pretend_to_be(bin_dir, system):
    """A family's Mac puts an unfinished restore right by itself; the tests run anywhere."""
    (bin_dir / "uname").write_text(f'#!/bin/bash\n[[ "$*" != -s ]] || {{ echo {system}; exit 0; }}\nexec /usr/bin/uname "$@"\n')
    (bin_dir / "uname").chmod(0o755)


def _run(install, action, answers, **extra):
    folder, state, _, bin_dir = install
    env = {"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8",
           "BEDE_NO_DIALOGS": "1", "FAKE_STATE": str(state), "FAKE_API": str(ROOT / "homeschool-api"), "BEDE_SNAPSHOT_API_TRIES": "1", **extra}
    for leftover in ("failed-once", "syncs"):
        (state / leftover).unlink(missing_ok=True)
    return subprocess.run(["bash", str(ROOT / "scripts/snapshot/snapshot.sh"), action, str(folder)],
                          env=env, input="".join(a + "\n" for a in answers), capture_output=True,
                          text=True, timeout=120, start_new_session=True)


def _database(state):
    return (state / "databases" / "bede").read_text()


def _confirmed_key(folder):
    code = bede_snapshot.new_code()
    (folder / "snapshot-key.pub").write_text(bede_snapshot.public_hex(code) + "\n")
    (folder / "snapshot-status").write_text(f"code_confirmed={int(time.time())} 2026-01-01\n")
    return code


def _set_kit(state, kit=None):
    """Give this computer a Recovery Kit, as sign-in set-up does."""
    kit = kit or bede_snapshot.new_code()
    held = state / "databases" / "bede"
    rest = [l for l in held.read_text().splitlines(True) if not l.startswith("-- KIT ")]
    record = json.dumps({"hash": "h", "salt": "s", "public": bede_snapshot.public_hex(kit)})
    held.write_text("-- KIT " + record + "\n" + "".join(rest))
    return kit


def _records(state):
    """The database without the Kit record."""
    return "".join(l for l in _database(state).splitlines(True) if not l.startswith("-- KIT "))


def _first_backup(install):
    folder, state, drive, _ = install
    kit = _set_kit(state)
    result = _run(install, "backup", [kit, str(drive)])
    assert result.returncode == 0, result.stdout + result.stderr
    return kit, next(drive.glob("*.bedesnapshot"))


def _legacy_backup(install, tmp_path):
    """A backup as an older install made it: sealed to a written restore code."""
    folder, state, drive, _ = install
    gathered = tmp_path / "legacy"
    (gathered / "caddy").mkdir(parents=True)
    shutil.copytree(state / "caddy", gathered / "caddy", dirs_exist_ok=True)
    (gathered / "db.sql").write_text(_records(state))
    shutil.copy(folder / ".env", gathered / "env")
    (gathered / "made").write_text("2026-11-01 10:00")
    code = bede_snapshot.new_code()
    made = drive / "bede-older.bedesnapshot"
    subprocess.run([sys.executable, str(ROOT / "scripts/snapshot/bede_snapshot.py"), "seal",
                    str(gathered), str(made), bede_snapshot.public_hex(code)], check=True, capture_output=True)
    return code, made


def _damage(install):
    folder, state, _, _ = install
    (state / "databases" / "bede").write_text(dump(1, 0, "ransomed", "lost"))
    (state / "role").write_text(scram("zzz"))
    (state / "caddy" / "pki" / "root.crt").write_text("changed")
    (folder / ".env").write_text("COMPOSE_PROFILES=local-db\nPOSTGRES_PASSWORD=zzz\nMASTER_SECRET=lost\n")


pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def test_a_backup_is_encrypted_and_leaves_no_plain_copy(install):
    folder, _, _, _ = install
    _, snapshot = _first_backup(install)
    content = snapshot.read_bytes()
    assert content.startswith(b"BEDESNAP1\n")
    for secret in (b"original", b"MASTER_SECRET", b"authority"):
        assert secret not in content
    assert not (folder / "snapshot-work").exists() and not (folder / "snapshot-lock").exists()


def test_the_next_backup_asks_nothing(install):
    _first_backup(install)
    assert _run(install, "backup", []).returncode == 0


def test_status_says_what_happened_without_claiming_a_restore_test(install):
    folder = install[0]
    assert "no record of a backup" in _run(install, "status", []).stdout
    _, snapshot = _first_backup(install)
    said = _run(install, "status", []).stdout
    assert "Last successful backup" in said and "restore not tested" in said and "Recovery Kit confirmed" in said
    snapshot.unlink()
    assert "not connected" in _run(install, "status", []).stdout
    assert "did not work" not in said


def test_a_failed_backup_is_shown_and_leaves_no_half_file(install):
    folder, _, drive, _ = install
    _first_backup(install)
    result = _run(install, "backup", [], FAKE_FAIL="pg_dump")
    assert result.returncode == 1 and "did not work" in result.stdout
    assert len(list(drive.glob("*.bedesnapshot"))) == 1
    assert "last try did not work" in _run(install, "status", []).stdout


CP = """#!/bin/bash
# The real cp, except for the one file this case is about.
for last; do :; done
from="${@: -2:1}"
if [[ "$from" == %s ]]; then %s; fi
exec /bin/cp "$@"
"""


def _backup_must_fail(install, **extra):
    """A failed backup is said, and the last good one and its status stay."""
    folder, _, drive, _ = install
    good = {p.name: p.read_bytes() for p in drive.iterdir()}
    noted = [l for l in (folder / "snapshot-status").read_text().splitlines() if l.startswith("last_")]
    result = _run(install, "backup", [], **extra)
    assert result.returncode == 1 and "did not work" in result.stdout, result.stdout
    assert {p.name: p.read_bytes() for p in drive.iterdir()} == good
    after = (folder / "snapshot-status").read_text().splitlines()
    assert set(noted) <= set(after) and any(l.startswith("last_failed=") for l in after)


@pytest.mark.parametrize("copy", ["exit 1", 'head -c 9 .env > "$last"; exit 0', ': > "$last"; exit 0', "exit 0"])
def test_a_backup_without_the_whole_settings_file_fails(install, copy):
    _first_backup(install)
    cp = install[3] / "cp"
    cp.write_text(CP % (".env", copy))
    cp.chmod(0o755)
    _backup_must_fail(install)


@pytest.mark.parametrize("cut", ["", "-- original\nCOPY public.student_configs (id) FROM stdin;\n0\n"])
def test_a_backup_with_an_empty_or_cut_short_database_copy_fails(install, cut):
    _, state, _, _ = install
    _first_backup(install)
    held = state / "databases" / "bede"
    kit = held.read_text().splitlines(True)[0]
    held.write_text(kit + cut)
    if not cut:  # the Kit is read from the database, the dump comes out empty
        docker = install[3] / "docker"
        docker.write_text(docker.read_text().replace(
            'shutil.copy(databases / "bede", state / "dumped")', '(state / "dumped").write_text("")'))
    _backup_must_fail(install)


@pytest.mark.parametrize("copy", ["exit 1", 'head -c 40 "$from" > "$last"; exit 0', 'head -c 40 "$from" > "$last"; exit 1'])
def test_a_drive_that_does_not_keep_the_whole_file_fails(install, copy):
    _first_backup(install)
    cp = install[3] / "cp"
    cp.write_text(CP % ("*/out.bedesnapshot", copy))
    cp.chmod(0o755)
    _backup_must_fail(install)


def test_a_backup_that_cannot_be_sealed_fails(install):
    _first_backup(install)
    _backup_must_fail(install, FAKE_FAIL=" seal ")


def test_a_backup_without_the_certificate_is_kept_and_says_so(install):
    folder, state, drive, _ = install
    _first_backup(install)
    result = _run(install, "backup", [], FAKE_FAIL="cp caddy:/data/")
    assert result.returncode == 0 and "certificate" in result.stdout
    assert "certificate" not in _run(install, "backup", []).stdout


def test_two_runs_at_once_are_refused(install):
    folder = install[0]
    (folder / "snapshot-lock").mkdir()
    script = install[1] / "snapshot.sh"
    script.write_text("read -r _\n")
    other = subprocess.Popen(["bash", str(script)], stdin=subprocess.PIPE)
    (folder / "snapshot-lock" / "pid").write_text(str(other.pid))
    try:
        result = _run(install, "backup", [])
    finally:
        other.communicate(b"\n")
    assert result.returncode == 1 and "is running" in result.stdout
    assert (folder / "snapshot-lock").exists()


def test_a_leftover_lock_whose_number_another_program_has_now_does_not_block(install):
    _first_backup(install)
    (install[0] / "snapshot-lock").mkdir()
    (install[0] / "snapshot-lock" / "pid").write_text(str(os.getpid()))
    assert _run(install, "backup", []).returncode == 0


def test_a_leftover_lock_whose_number_is_now_its_own_does_not_block(install):
    """Numbers start again after a power cut, so the next try can be given the old one."""
    _first_backup(install)
    folder, state, _, bin_dir = install
    (folder / "snapshot-lock").mkdir()
    done = subprocess.run(["bash", "-c", 'echo $$ > "$2/snapshot-lock/pid"; exec bash "$1" backup "$2"', "x",
                           str(ROOT / "scripts/snapshot/snapshot.sh"), str(folder)], capture_output=True, text=True, timeout=60,
                          env={"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(state), "LANG": "en_US.UTF-8", "BEDE_NO_DIALOGS": "1",
                               "FAKE_STATE": str(state), "FAKE_API": str(ROOT / "homeschool-api"), "BEDE_SNAPSHOT_API_TRIES": "1"}, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("left", [None, ""])
def test_status_never_opens_a_dialog_when_the_settings_file_is_gone(install, left):
    """The Mac app asks for it by itself each time its window comes forward."""
    folder, state, _, bin_dir = install
    (folder / ".env").unlink()
    if left is not None:
        (folder / ".env").write_text(left)
    for name in ("osascript", "zenity"):
        (bin_dir / name).write_text(f'#!/bin/bash\necho {name} >> "$FAKE_STATE/dialogs"\n')
        (bin_dir / name).chmod(0o755)
    result = _run(install, "status", [], BEDE_NO_DIALOGS="", DISPLAY=":0")
    assert result.returncode == 1 and result.stdout == ""
    assert not (state / "dialogs").exists()
    _run(install, "backup", [], BEDE_NO_DIALOGS="", DISPLAY=":0")  # a person who asks is told
    assert (state / "dialogs").exists()


def test_restore_shows_a_summary_and_brings_everything_back(install):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    _damage(install)
    result = _run(install, "restore", [str(snapshot), code.lower(), "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "In the backup: 2 children, 7 records" in result.stdout
    assert "On this computer now: 1 children, 1 records" in result.stdout
    assert "Counted again after restoring: 2 children, 7 records" in result.stdout
    assert _records(state) == ORIGINAL
    assert (state / "caddy" / "pki" / "root.crt").read_text() == "original authority"
    assert not (state / "web_server_cannot_start").exists()  # it may read only its own files
    assert "MASTER_SECRET=original" in (folder / ".env").read_text()
    assert [p.name for p in (state / "databases").iterdir()] == ["bede"]
    assert code not in (state / "calls").read_text()
    assert not (folder / "snapshot-interrupted").exists()


def test_a_restore_on_a_new_computer_checks_the_page_with_the_certificate_it_brought(install):
    """With the new computer's own copy, opening Bede waited a minute and doubted a good connection."""
    folder, state, _, _ = install
    held = state / "caddy/caddy/pki/authorities/local/root.crt"
    held.parent.mkdir(parents=True)
    held.write_text("the older computer's")
    code, snapshot = _first_backup(install)
    _damage(install)
    for copy in (held, folder / "bede-root-ca.crt"):
        copy.write_text("this computer's")
    assert _run(install, "restore", [str(snapshot), code, "y"]).returncode == 0
    assert held.read_text() == (folder / "bede-root-ca.crt").read_text() == "the older computer's"


def test_the_safety_backup_brings_back_what_was_replaced(install):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    _damage(install)
    assert _run(install, "restore", [str(snapshot), code, "y"]).returncode == 0
    safety = next(folder.glob("before-restore-*.bedesnapshot"))
    assert _run(install, "restore", [str(safety), code, "y"]).returncode == 0
    assert "ransomed" in _database(state) and "MASTER_SECRET=lost" in (folder / ".env").read_text()


def _key(folder):
    return (folder / "snapshot-key.pub").read_text()


def test_an_older_restore_code_backup_still_restores_and_makes_no_new_code(install, tmp_path):
    folder, state, _, _ = install
    code, snapshot = _legacy_backup(install, tmp_path)
    _damage(install)
    result = _run(install, "restore", [str(snapshot), code, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert _records(state) == ORIGINAL
    assert "no Recovery Kit yet" in result.stdout and "Keep this restore code" in result.stdout
    assert not (folder / "snapshot-key.pub").exists()


def test_a_failed_restore_does_not_change_which_key_backups_use(install):
    folder, state, _, _ = install
    old_kit, old_backup = _first_backup(install)
    _set_kit(state)
    before = _key(folder), _database(state)
    result = _run(install, "restore", [str(old_backup), old_kit, "y"], FAKE_FAIL="single-transaction")
    assert result.returncode == 1
    assert (_key(folder), _database(state)) == before


@pytest.mark.parametrize("problem", ["wrong code", "changed file", "said no"])
def test_nothing_changes_unless_the_backup_opens_and_is_confirmed(install, problem):
    folder, state, _, _ = install
    code, snapshot = _first_backup(install)
    (state / "databases" / "bede").write_text(dump(1, 1, "current"))
    before = (folder / ".env").read_text()
    if problem == "wrong code":
        code = bede_snapshot.new_code()
    if problem == "changed file":
        data = bytearray(snapshot.read_bytes())
        data[len(data) // 2] ^= 1
        snapshot.write_bytes(bytes(data))
    _run(install, "restore", [str(snapshot), code, "n" if problem == "said no" else "y"])
    assert "current" in _database(state) and (folder / ".env").read_text() == before
    calls = (state / "calls").read_text()
    assert "CREATE DATABASE" not in calls and " down " not in calls


@pytest.mark.parametrize("step, message", [
    ("single-transaction", "Nothing was changed"),
    ("RENAME TO bede_before", "put back"),
    (r"RENAME TO bede$", "put back"),
    ("run --rm -T migrate.*", "Bede has been restored"),  # the first, best-effort one
    (r"exec -T api python", "put back"),
    ("scripts.signin_gate after-restore", "put back"),
    ("restart caddy", "put back"),
])
@pytest.mark.parametrize("system", ["Darwin", "Linux"])
def test_a_restore_that_fails_leaves_the_current_data_in_place(install, step, message, system):
    folder, state, _, bin_dir = install
    pretend_to_be(bin_dir, system)
    if system == "Darwin" and step == "restart caddy":
        message = "Bede has been restored"  # there it comes last, when the records are already proven
    code, snapshot = _first_backup(install)
    _damage(install)
    before = (folder / ".env").read_text()
    result = _run(install, "restore", [str(snapshot), code, "y"], FAKE_FAIL=step)
    assert message in result.stdout, result.stdout
    if message != "Bede has been restored":
        assert result.returncode == 1
        assert "ransomed" in _database(state) and (folder / ".env").read_text() == before
        assert (state / "caddy" / "pki" / "root.crt").read_text() == "changed"
        assert not (folder / "snapshot-interrupted").exists()


def test_a_restore_forgets_the_backups_sign_ins_before_bede_starts(install):
    state = install[1]
    code, snapshot = _first_backup(install)
    _damage(install)
    (state / "calls").write_text("")
    assert _run(install, "restore", [str(snapshot), code, "y"]).returncode == 0
    calls = (state / "calls").read_text().splitlines()
    [cleared] = [i for i, c in enumerate(calls) if c.endswith("-m scripts.signin_gate after-restore")]
    restored = max(i for i, c in enumerate(calls) if c.endswith("RENAME TO bede"))
    migrated = [i for i, c in enumerate(calls) if c.endswith("run --rm -T migrate")]
    started = [i for i, c in enumerate(calls) if re.search(r" up( |$)", c)]
    assert restored < cleared and any(restored < i < cleared for i in migrated)
    assert started and max(started) > cleared and not any(restored < i < cleared for i in started)


def test_an_unfinished_restore_blocks_backup_and_is_shown(install):
    folder = install[0]
    _first_backup(install)
    (folder / "snapshot-interrupted").write_text("/somewhere/before-restore.bedesnapshot\n")
    assert _run(install, "backup", []).returncode == 1
    assert "did not finish" in _run(install, "status", []).stdout


def test_an_online_database_is_left_to_its_provider(install):
    folder = install[0]
    (folder / ".env").write_text("DATABASE_URL=postgresql://example/db\n")
    result = _run(install, "backup", [])
    assert result.returncode == 1 and "online provider" in result.stdout


# -- One Recovery Kit --------------------------------------------------------

def test_a_backup_opens_with_the_recovery_kit_and_no_other_secret_is_made(install):
    folder, state, drive, _ = install
    kit = _set_kit(state)
    result = _run(install, "backup", [kit, str(drive)])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "restore code" not in result.stdout.lower()
    assert _key(folder).strip() == bede_snapshot.public_hex(kit)
    made = next(drive.glob("*.bedesnapshot"))
    assert "-kit-" + bede_snapshot.public_hex(kit)[:6].upper() in made.name
    assert "Recovery Kit confirmed" in _run(install, "status", []).stdout
    assert _run(install, "backup", []).returncode == 0, "nothing is asked the next time"
    assert "newkey" not in (state / "calls").read_text()


@pytest.mark.parametrize("passwordless", [False, True])
def test_without_a_kit_no_backup_and_no_restore_code_is_made(install, passwordless):
    folder, state, drive, _ = install
    if passwordless:
        with (folder / ".env").open("a") as env:
            env.write("BEDE_PASSWORDLESS_SETUP=true\n")
    result = _run(install, "backup", [str(drive)])
    assert result.returncode == 1 and "does not have one yet" in result.stdout
    assert ("replaces your parent password" in result.stdout) is not passwordless
    assert not (folder / "snapshot-key.pub").exists() and not list(drive.iterdir())
    assert "newkey" not in (state / "calls").read_text()


def test_an_older_short_kit_needs_a_new_kit_before_backing_up(install):
    _, state, drive, _ = install
    held = state / "databases" / "bede"
    held.write_text('-- KIT {"hash": "h", "salt": "s"}\n' + held.read_text())
    result = _run(install, "backup", [str(drive)])
    assert result.returncode == 1 and "does not have one yet" in result.stdout
    assert not list(drive.iterdir())


def test_moving_from_a_restore_code_to_the_kit_is_said_at_the_next_backup(install):
    folder, state, drive, _ = install
    _confirmed_key(folder)
    result = _run(install, "backup", [str(drive)])
    assert result.returncode == 1 and "Keep your restore code" in result.stdout
    kit = _set_kit(state)
    result = _run(install, "backup", [kit, str(drive)])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Your Recovery Kit replaces your restore code." in result.stdout
    assert "replaces your restore code" not in _run(install, "backup", []).stdout


def test_moving_from_a_restore_code_to_a_backups_kit_is_said_at_restore(install):
    folder, state, drive, _ = install
    records = _database(state)
    kit, backup = _first_backup(install)
    for leftover in ("snapshot-key.pub", "snapshot-status"):
        (folder / leftover).unlink()
    (state / "databases" / "bede").write_text(records.replace(records.split("\n")[0] + "\n", "", 1)
                                              if records.startswith("-- KIT ") else records)
    _confirmed_key(folder)
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Your Recovery Kit replaces your restore code." in result.stdout


def test_a_fresh_computer_restores_with_the_file_and_the_kit_alone(install):
    folder, state, _, _ = install
    kit, made = _first_backup(install)
    for leftover in ("snapshot-key.pub", "snapshot-status", "snapshot-folder"):
        (folder / leftover).unlink()
    (state / "databases" / "bede").write_text(dump(0, 0, "new computer"))
    result = _run(install, "restore", [str(made), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "open with the Recovery Kit you just typed" in result.stdout
    assert _key(folder).strip() == bede_snapshot.public_hex(kit)


def test_restoring_an_older_backup_does_not_bring_back_the_older_kit(install):
    folder, state, _, _ = install
    old_kit, old_backup = _first_backup(install)
    new_kit = _set_kit(state)
    result = _run(install, "restore", [str(old_backup), old_kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "keeps its own Recovery Kit" in result.stdout
    public = bede_snapshot.public_hex(new_kit)
    assert public in _database(state) and _key(folder).strip() == public
    safety = next(folder.glob("before-restore-*.bedesnapshot"))
    assert "does not open" not in _run(install, "restore", [str(safety), old_kit, "n"]).stdout


@pytest.mark.parametrize("fails, message", [("kit_state export", "could not read"), ("kit_state import", "put back")])
def test_a_restore_that_cannot_read_or_keep_the_kit_changes_nothing(install, fails, message):
    folder, state, _, _ = install
    old_kit, old_backup = _first_backup(install)
    new_kit = _set_kit(state)
    before = _database(state), (folder / ".env").read_text()
    result = _run(install, "restore", [str(old_backup), old_kit, "y"], FAKE_FAIL=fails)
    assert result.returncode == 1 and message in result.stdout, result.stdout
    assert (_database(state), (folder / ".env").read_text()) == before
    assert bede_snapshot.public_hex(new_kit) in before[0]


def test_records_that_lost_the_kit_accept_only_a_backup_made_with_it(install):
    folder, state, drive, _ = install
    old_kit, old_backup = _first_backup(install)
    old_backup = old_backup.rename(drive / "older.bedesnapshot")
    new_kit = _set_kit(state)
    assert _run(install, "backup", [new_kit]).returncode == 0
    new_backup = next(p for p in drive.glob("bede-*.bedesnapshot"))
    _damage(install)
    before = _database(state)
    result = _run(install, "restore", [str(old_backup), old_kit, "y"])
    assert result.returncode == 1 and "no longer hold its Recovery Kit" in result.stdout
    assert _database(state) == before
    result = _run(install, "restore", [str(new_backup), new_kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert bede_snapshot.public_hex(new_kit) in _database(state)


# ── Windows window: a refused backup must exit non-zero, like snapshot.sh ──
# Static check of the script text. It does NOT execute Windows PowerShell
# (none is available here), so it is supporting evidence only.

def _windows_backup_block(start_marker: str) -> str:
    text = (Path(__file__).resolve().parents[2] / "packaging" / "windows" / "BedeControl.ps1").read_text(encoding="utf-8-sig")
    i = text.index(start_marker)
    j = text.index("return", i)
    return text[i:j]


def test_windows_backup_without_a_kit_is_marked_failed_before_returning():
    block = _windows_backup_block("if (-not $kit) {")
    assert "$script:Failed = $true" in block


def test_windows_backup_to_an_unreachable_place_the_adult_declines_is_marked_failed():
    block = _windows_backup_block("if (-not (Ask-YesNo (($T.connect -f (Get-PlaceName $target))")
    assert "$script:Failed = $true" in block


# ── An install that was set up must never be taken for a fresh one ──────────

def _mark_set_up(state):
    held = state / "databases" / "bede"
    held.write_text("-- SETUP\n" + held.read_text())


def _forget_local_notes(folder):
    for name in ("snapshot-status", "snapshot-key.pub"):
        (folder / name).unlink(missing_ok=True)


def test_a_set_up_computer_whose_kit_record_and_notes_are_gone_is_not_treated_as_fresh(install):
    folder, state, drive, _ = install
    old_kit, backup = _first_backup(install)
    _damage(install)                 # the Kit record is gone
    _mark_set_up(state)              # but sign-in was set up on this computer
    _forget_local_notes(folder)      # and so are this folder's own notes of having had one
    before = _database(state)
    result = _run(install, "restore", [str(backup), old_kit, "y"])
    assert result.returncode == 1 and "no longer hold its Recovery Kit" in result.stdout
    assert _database(state) == before


def test_a_computer_that_never_set_up_sign_in_restores_as_before(install):
    folder, state, drive, _ = install
    old_kit, backup = _first_backup(install)
    _damage(install)
    _forget_local_notes(folder)
    result = _run(install, "restore", [str(backup), old_kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr


def test_restoring_a_backup_made_before_sign_in_was_set_up_keeps_the_password_closed(install):
    folder, state, drive, _ = install
    kit, backup = _first_backup(install)      # made before this computer set up sign-in
    _damage(install)
    _set_kit(state, kit)
    _mark_set_up(state)                        # sign-in was set up here afterwards
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "-- SETUP" in _database(state)      # the restored database is still marked set up


def test_restoring_on_a_computer_that_never_set_up_sign_in_does_not_mark_it_set_up(install):
    folder, state, drive, _ = install
    kit, backup = _first_backup(install)
    _damage(install)
    _set_kit(state, kit)
    result = _run(install, "restore", [str(backup), kit, "y"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "-- SETUP" not in _database(state)


def test_windows_backup_stopped_by_an_interrupted_earlier_run_is_marked_failed():
    # Static check of the script text only; Windows PowerShell is not run here.
    assert "$script:Failed = $true" in _windows_backup_block("function Backup-Snapshot")


def test_files_are_only_copied_where_docker_can_copy():
    """`docker cp` cannot reach a tmpfs, nor write into a read-only container except
    onto a volume. #1188 made the database's /tmp both, and every backup and restore
    failed on all three systems while the stand-in docker here let them pass."""
    root = Path(__file__).resolve().parents[2]
    services = yaml.safe_load((root / "docker-compose.yml").read_text())["services"]
    seen = set()
    for script in ("scripts/snapshot/snapshot.sh", "packaging/windows/BedeControl.ps1"):
        text = (root / script).read_text(encoding="utf-8-sig")
        copied = re.findall(r"\bcp\b.*?\b(api|caddy|db|trust|ui|voice):(/[^\s\"',)]+)", text)
        assert len(copied) >= 5, script
        for name, path in copied:
            service = services[name]
            volumes = [v.split(":")[1] for v in service.get("volumes", [])]
            memory = [m.split(":")[0] for m in service.get("tmpfs", [])]
            under = lambda place: path == place or path.startswith(place.rstrip("/") + "/")
            assert not any(map(under, memory)), (script, name, path)
            assert not service.get("read_only") or any(map(under, volumes)), (script, name, path)
            seen.add((name, path))
    assert {name for name, _ in seen} == {"db", "caddy"}


def test_the_windows_restore_gives_the_web_server_its_certificates_too():
    script = (ROOT / "packaging/windows/BedeControl.ps1").read_text(encoding="utf-8-sig")
    step = script[script.index("function Start-Restored"):]
    copied, owned, restarted = (step.index(x) for x in (
        "'caddy:/data')", "'--entrypoint', 'chown', 'caddy', '-R', '0:0', '/data')", "@('restart', 'caddy')"))
    assert copied < owned < restarted
