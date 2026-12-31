"""Settings read back from the containers they made (scripts/found_settings.py).

The compose file is the real one, as the operator bundle ships it. The
containers are made here the way Compose fills in names, so this does not prove
what a real `docker inspect` or `docker compose config` prints.
"""
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts import found_settings

ROOT = Path(__file__).resolve().parents[2]
LAN = yaml.safe_load((ROOT / "packaging/bundle/compose.lan.yaml").read_text())
SETTINGS = {
    "COMPOSE_PROFILES": "local-db", "POSTGRES_PASSWORD": "sample-owner", "MASTER_SECRET": "sample-master",
    "SECRET_KEY": "sample-key", "BEDE_APP_DB_PASSWORD": "sample-app", "BEDE_BACKUP_DB_PASSWORD": "sample-backup",
    "DATABASE_URL": "postgresql+asyncpg://bede_app:sample-app@db:5432/bede",
    "MIGRATOR_DATABASE_URL": "postgresql+asyncpg://sage:sample-owner@db:5432/bede",
    "LICENSE_KEY": "sample-license", "PARENT_PASSWORD": "$2b$12$sample.hash", "CHILD_PIN": "2468",
    "RESEND_FROM_ADDRESS": "a sample # with $ and spaces", "BACKUP_REMINDER_DAYS": "7", "BACKUPS_RECORDED": "true",
    "WEBAUTHN_RP_ID": "localhost", "WEBAUTHN_ORIGIN": "https://localhost", "API_MEM_LIMIT": "2g",
}


def bundle():
    doc = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    for name, spec in doc["services"].items():
        if spec.pop("build", None):
            spec["image"] = f"example/bede-{name}:sha-1"
    return doc


def fill(text, settings):
    """What Compose makes of ${NAME...}, the innermost first."""
    def one(match):
        name, kind, rest = match.groups()
        value = settings.get(name, "")
        assert value or kind != "?", name
        if kind == "+":
            value = rest if value else ""
        return (value or (rest if kind == "-" else "")).replace("$", "\0")
    while "${" in text:
        text, filled = re.subn(r"\$\{(\w+)(?::?([-?+])([^${}]*))?\}", one, text)
        assert filled, f"a form of ${{NAME}} this stand-in cannot read: {text}"
    return text.replace("\0", "$")


def made(settings, doc=None):
    """`docker inspect` of the containers `up -d` makes, and `config` for the same file."""
    doc = doc or bundle()
    containers, config = [], {}
    for name, spec in doc["services"].items():
        if not set(spec.get("profiles") or ["always"]) & {"always", *settings["COMPOSE_PROFILES"].split(",")}:
            continue
        env = {k: fill(v, settings) for k, v in found_settings.pairs(spec.get("environment")).items()}
        config[name] = {"environment": {k: v.replace("$", "$$") for k, v in env.items()}}
        host = {"Memory": found_settings.size(fill(str(spec["mem_limit"]), settings)) if "mem_limit" in spec else 0}
        if name == "caddy":
            address = settings.get("BEDE_LAN_BIND_IP", "127.0.0.1")
            host["PortBindings"] = {"443/tcp": [{"HostIp": "127.0.0.1"}, {"HostIp": address}]}
        containers.append({"Config": {"Image": spec["image"], "Env": ["PATH=/bin"] + [f"{k}={v}" for k, v in env.items()],
                                      "Labels": {"com.docker.compose.service": name}}, "HostConfig": host})
    return containers, {"services": config}


def read(text):
    lines = [line.split("=", 1) for line in text.splitlines() if not line.startswith("#")]
    return {name: value[1:-1] if value[:1] == "'" else value for name, value in lines}


def needed(settings):
    """Every name the compose file refuses to go without has a sample value."""
    names = re.findall(r"\$\{(\w+):?\?", json.dumps(bundle()))
    return {**{name: f"sample-{name.lower()}" for name in names}, **settings}


def test_every_setting_bede_started_with_comes_back_as_it_was():
    settings = needed(SETTINGS)
    containers, config = made(settings)
    said = found_settings.build(containers, "", [bundle(), LAN])
    assert not said.startswith("# check"), "nothing is missing, so nothing is doubted"
    found = read(said)
    limits = found.pop("API_MEM_LIMIT")
    assert limits == str(2 * 1024 ** 3)
    assert found == {k: v for k, v in settings.items() if k != "API_MEM_LIMIT"}
    assert found_settings.same(containers, config)


def test_a_word_made_from_a_setting_stands_in_no_ones_way():
    """docker-compose.yml's egress service gets ${..._API_KEY:+configured}, never the key."""
    doc = bundle()
    assert ":+" in json.dumps(doc["services"]["egress"])
    settings = needed({**SETTINGS, "ANTHROPIC_API_KEY": "sample-anthropic"})
    containers, config = made(settings, doc)
    env = _service(containers, "egress")["Config"]["Env"]
    assert "EGRESS_ANTHROPIC=configured" in env and "EGRESS_OPENAI=" in env
    said = found_settings.build(containers, "", [doc, LAN])
    assert not said.startswith("# check") and read(said)["ANTHROPIC_API_KEY"] == "sample-anthropic"
    assert found_settings.same(containers, config)


def test_the_stand_in_refuses_what_it_cannot_read_instead_of_looping():
    with pytest.raises(AssertionError, match="cannot read"):
        fill("${NAME%%suffix}", {"NAME": "x"})


def test_a_private_network_address_comes_back():
    settings = needed({**SETTINGS, "BEDE_LAN_ENABLED": "true", "BEDE_LAN_BIND_IP": "192.168.1.20"})
    found = read(found_settings.build(made(settings)[0], "", [bundle(), LAN]))
    assert found["BEDE_LAN_ENABLED"] == "true" and found["BEDE_LAN_BIND_IP"] == "192.168.1.20"


@pytest.mark.parametrize("left, doubted", [
    ("LICENSE_KEY=sample-license\nMASTER_SEC", False),        # cut short, and nothing else differs
    ("LICENSE_KEY=a-newer-license\nMASTER_SEC", True),        # changed after Bede last started
    ("BACKUP_REMINDER_DAYS=3\n", True),
    ("A_SETTING_NO_CONTAINER_HAS=1\nMASTER_SEC", True),
    ("LICENSE_KEY='sample-license'\n# a note\n\n", False), ("\0" * 40, False), ("", False),
])
def test_what_is_left_of_the_old_file_shows_what_the_containers_do_not_know(left, doubted):
    said = found_settings.build(made(needed(SETTINGS))[0], left, [bundle()])
    assert said.startswith("# check\n") is doubted


def test_a_missing_container_is_a_reason_to_check():
    containers = [c for c in made(needed(SETTINGS))[0] if c["Config"]["Labels"]["com.docker.compose.service"] != "migrate"]
    assert found_settings.build(containers, "", [bundle()]).startswith("# check\n")


def _service(containers, name):
    return next(c for c in containers if c["Config"]["Labels"]["com.docker.compose.service"] == name)


def _set(container, name, value):
    env = container["Config"]["Env"]
    env[:] = [line for line in env if not line.startswith(name + "=")] + ([f"{name}={value}"] if value is not None else [])


@pytest.mark.parametrize("harm", [
    lambda c: _service(c, "api")["Config"].update(Image="example/bede-api:sha-2"),    # another version
    lambda c: _service(c, "caddy")["Config"].update(Image="caddy:1"),
    lambda c: _set(_service(c, "api"), "MASTER_SECRET", "not-known"),                  # made with stand-ins
    lambda c: _set(_service(c, "api"), "BACKUP_REMINDER_DAYS", None),                  # an older version did not have it
    lambda c: _set(_service(c, "db"), "POSTGRES_PASSWORD", "another"),
    lambda c: c.remove(_service(c, "caddy")),                                         # a restore on trial
    lambda c: c.remove(_service(c, "api")), lambda c: c.remove(_service(c, "db")), lambda c: c.clear(),
    lambda c: _set(_service(c, "api"), "LICENSE_KEY", "two\nlines"),
])
def test_containers_that_are_not_one_whole_bede_are_never_used(harm):
    containers = copy.deepcopy(made(needed(SETTINGS))[0])
    if harm.__code__.co_consts and "another" in harm.__code__.co_consts:
        # The owner's password is also in the migrator's own container.
        doc = bundle()
        doc["services"]["ui"]["environment"] = ["X=${POSTGRES_PASSWORD:?}"]
        containers = made(needed(SETTINGS), doc)[0]
        harm(containers)
        with pytest.raises(ValueError):
            found_settings.build(containers, "", [doc])
        return
    harm(containers)
    with pytest.raises((ValueError, KeyError)):
        found_settings.build(containers, "", [bundle()])


def test_a_tool_that_ran_for_a_moment_is_not_the_api():
    containers = made(needed(SETTINGS))[0]
    tool = copy.deepcopy(_service(containers, "api"))
    tool["Config"]["Labels"]["com.docker.compose.oneoff"] = "True"
    _set(tool, "MASTER_SECRET", "not-known")
    assert read(found_settings.build([*containers, tool], "", [bundle()]))["MASTER_SECRET"] == "sample-master"


def test_a_file_compose_would_read_differently_is_refused():
    containers, config = made(needed(SETTINGS))
    config["services"]["api"]["environment"]["CHILD_PIN"] = "0"
    assert not found_settings.same(containers, config)
    del config["services"]["api"]
    assert not found_settings.same(containers, config)


def test_an_error_shows_no_secret(tmp_path):
    (tmp_path / "containers").write_text(json.dumps(made(needed({**SETTINGS, "MASTER_SECRET": "qqzz'quoted"}))[0]))
    (tmp_path / "compose").write_text(yaml.safe_dump(bundle()))
    (tmp_path / "left").write_text("")
    ran = subprocess.run([sys.executable, "-m", "scripts.found_settings", "build", *(str(tmp_path / n) for n in ("containers", "left", "compose"))],
                         cwd=ROOT / "homeschool-api", capture_output=True, text=True, timeout=60)
    assert ran.returncode and ran.stdout == "" and ran.stderr == "found_settings: did not work (ValueError)\n"
