"""Read a lost settings file back from the containers it was used to make.

    python -m scripts.found_settings build CONTAINERS COMPOSE... > .env
    python -m scripts.found_settings same CONTAINERS CONFIG

Run by the restore action (scripts/snapshot/snapshot.sh) when .env is missing or
damaged. Docker keeps the environment every container was made with, and
compose.yaml says which setting each value came from, so most families need no
backup at all to get their settings back.

    build  CONTAINERS is `docker inspect` of this Bede's containers. Prints the
           settings file. The caller sends it straight to a private file.
    same   CONFIG is what Compose makes of that file. Succeeds, printing "same",
           only when it would make the same containers again, so a value that was
           read or written wrongly is never used.

Nothing here decides that these are the right settings for the records:
scripts.settings_fit does that next. An error names its type only.
"""
import json
import re
import sys
from pathlib import Path

# ${NAME}, ${NAME:-default}, ${NAME:?message}, or ${NAME:-${OTHER...}}
_WHOLE = re.compile(r"\$\{(\w+)(?::?([-?])(.*))?\}", re.S)
# snapshot.sh starts its tools with this where a setting is not known.
_STAND_IN = "not-known"
# These are read from the file as they stand, by the shell scripts and the
# settings check, so they cannot be written in quotes.
_PLAIN = {"MASTER_SECRET", "POSTGRES_PASSWORD", "DATABASE_URL", "MIGRATOR_DATABASE_URL", "COMPOSE_PROFILES",
          "BEDE_APP_DB_PASSWORD", "BEDE_BACKUP_DB_PASSWORD"}


def pairs(environment) -> dict:
    if isinstance(environment, dict):
        return {name: "" if value is None else str(value) for name, value in environment.items()}
    return dict(line.split("=", 1) for line in environment or [] if "=" in line)


def by_service(containers: list) -> dict:
    """Each service's container, without the ones a tool ran in for a moment."""
    found = {}
    for container in containers:
        labels = container["Config"].get("Labels") or {}
        if labels.get("com.docker.compose.oneoff") != "True" and "com.docker.compose.service" in labels:
            found[labels["com.docker.compose.service"]] = container
    return found


def written(name: str, value: str) -> str:
    if re.fullmatch(r"[^\s\"'$\\#`](?:[^\"'$\\#`\n\r\t]*[^\s\"'$\\#`])?|", value):
        return f"{name}={value}"
    if name in _PLAIN or re.search(r"['\\\n\r]", value):
        raise ValueError("a setting that cannot be written back safely")
    return f"{name}='{value}'"


def build(containers: list, composes: list) -> str:
    made = by_service(containers)
    settings, profiles = {}, set()
    later = []
    for compose in composes:
        for service, spec in (compose.get("services") or {}).items():
            if service not in made:
                continue
            profiles.update(spec.get("profiles") or [])
            held = pairs(made[service]["Config"].get("Env"))
            for key, template in pairs(spec.get("environment")).items():
                match = _WHOLE.fullmatch(template)
                if not match or key not in held:
                    continue
                name, kind, rest = match.groups()
                if held[key] == _STAND_IN:
                    raise ValueError("a container made while the settings were not known")
                if kind == "-" and held[key] == rest:
                    continue  # the default: left out, so a later version can change it
                if kind == "-" and rest.startswith("${"):
                    later.append((name, held[key], _WHOLE.fullmatch(rest)[1]))
                elif settings.setdefault(name, held[key]) != held[key]:
                    raise ValueError("two containers were made with different settings")
    for name, value, other in later:
        if settings.get(other) != value:
            settings[name] = value
    if not settings or "MASTER_SECRET" not in settings:
        raise ValueError("no container that knew the settings")
    settings["COMPOSE_PROFILES"] = ",".join(sorted(profiles))
    ports = ((made.get("caddy") or {}).get("HostConfig") or {}).get("PortBindings") or {}
    addresses = {bound.get("HostIp", "") for binding in ports.values() for bound in binding or []}
    for address in addresses - {"", "0.0.0.0", "127.0.0.1", "::", "::1"}:
        settings |= {"BEDE_LAN_ENABLED": "true", "BEDE_LAN_BIND_IP": address}
    return "".join(written(name, value) + "\n" for name, value in sorted(settings.items()))


def same(containers: list, config: dict) -> bool:
    for service, container in by_service(containers).items():
        spec = config["services"].get(service)
        held = pairs(container["Config"].get("Env"))
        # A name only one side has belongs to the image or to another version.
        if spec is None or any(held[name] != value for name, value in pairs(spec.get("environment")).items() if name in held):
            return False
    return True


def main(command: str, containers: str, *rest: str) -> str:
    held = json.loads(Path(containers).read_text(encoding="utf-8"))
    if command == "build":
        import yaml

        return build(held, [yaml.safe_load(Path(path).read_text(encoding="utf-8")) for path in rest])
    if command == "same" and same(held, json.loads(Path(rest[0]).read_text(encoding="utf-8"))):
        return "same\n"
    raise ValueError("Compose would not make the same containers")


if __name__ == "__main__":
    try:
        said = main(*sys.argv[1:])
    except Exception as exc:
        # The type only: every value handled here can be a secret.
        sys.exit(f"found_settings: did not work ({type(exc).__name__})")
    sys.stdout.write(said)
