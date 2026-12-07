"""Decides whether a sample copy of Bede is isolated from a real one, for the
owner's acceptance session (docs/release/BACKUP_RECOVERY_MAC_ACCEPTANCE.md).

check-sample-copy.command gathers the facts with Docker and the shell and
writes them to one JSON file; this reads that file and prints PASS or
BLOCKED, each reason in plain words. It changes nothing: it never stops,
removes or edits a container, volume, setting or record. It reads no secret:
other installations' settings arrive only as SHA-256 digests.

Facts, one file each in the folder the .command fills:
  folder.txt    absolute path of the sample copy, then when its .env was written (seconds)
  compose.json  `docker compose config --format json` in that folder, every profile on
  ps.txt        `docker ps -a --format '{{json .}}'`, one container a line
  volumes.txt   `docker volume ls --format '{{.Name}}'`
  digests.txt   <folder> TAB <sha256 of its MASTER_SECRET line>, this and every other Bede folder found
  drives.txt    <drive name> TAB <backup stamp>, every backup in a mounted drive's "Bede backups"
Run it before the first backup and again before the first restore: a backup
older than this copy's setup cannot have been made by it.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone


def _inside(path: str, folder: str) -> bool:
    path, folder = os.path.normpath(path), os.path.normpath(folder)
    return path == folder or path.startswith(folder + os.sep)


def assess(f: dict) -> tuple[bool, list[str], list[str]]:
    """(passed, blocked reasons, checks that passed), all in plain words."""
    blocked, passed = [], []
    folder, compose = f["folder"], f["compose"]
    project = compose.get("name", "")

    # 1. This copy's own name, and nobody else's.
    others = {c.get("working_dir") for c in f["containers"]
              if c.get("project") == project and c.get("working_dir")
              and os.path.normpath(c["working_dir"]) != os.path.normpath(folder)}
    if not project:
        blocked.append("Docker could not read this copy's settings.")
    elif others:
        blocked.append(f"Another Bede folder uses the same name ({project}). Rename this folder and set it up again.")
    else:
        passed.append(f"This copy has its own name in Docker: {project}.")

    # 2. Its stored data is its own: no shared or outside volumes.
    bad_volumes = [k for k, v in (compose.get("volumes") or {}).items()
                   if v.get("external") or not str(v.get("name", "")).startswith(project + "_")]
    if bad_volumes:
        blocked.append("This copy would use stored data that is not its own (" + ", ".join(bad_volumes) + ").")
    else:
        passed.append("Its stored data (the database, certificates) is its own: "
                      + ", ".join(v["name"] for v in compose.get("volumes", {}).values()) + ".")

    # 3. Nothing outside its folder is mounted, and no fixed container names.
    outside, named, env_files = [], [], []
    for svc, s in compose.get("services", {}).items():
        for m in s.get("volumes", []) or []:
            if m.get("type") == "bind" and not _inside(m.get("source", ""), folder):
                outside.append(f"{svc}: {m.get('source')}")
        if s.get("container_name"):
            named.append(svc)
        for e in s.get("env_file", []) or []:
            path = e.get("path") if isinstance(e, dict) else e
            if path and not _inside(path, folder):
                env_files.append(f"{svc}: {path}")
    if outside:
        blocked.append("This copy would open files outside its folder: " + "; ".join(outside) + ".")
    if named:
        blocked.append("Some parts have fixed names that another Bede could share: " + ", ".join(named) + ".")
    if env_files:
        blocked.append("This copy reads settings from outside its folder: " + "; ".join(env_files) + ".")
    if not (outside or named or env_files):
        passed.append("It opens no files outside its own folder, and reads its settings only from there.")

    # 4. Its settings were made for it, not copied from a real Bede.
    mine = f["env_digests"].get(folder)
    copied = [d for d, h in f["env_digests"].items() if d != folder and h and h == mine]
    if not mine:
        blocked.append("This copy has not been set up yet (run setup-gui in it first).")
    elif copied:
        blocked.append("This copy's settings match another Bede folder's; set this copy up fresh.")
    else:
        passed.append("Its settings were made for it, not copied from another Bede.")

    # 5. No other Bede is running (they would share the web ports), and none
    # is stopped, removed or changed by this check.
    running_elsewhere = sorted({c.get("working_dir") or c.get("project") for c in f["containers"]
                                if c.get("project") and c.get("project") != project
                                and c.get("state") == "running"
                                and any(p in (c.get("ports") or "") for p in (":80->", ":443->"))})
    if running_elsewhere:
        blocked.append("Another Bede is running (" + ", ".join(running_elsewhere) + "). Ask the owner to "
                       "stop it in Docker Desktop (Stop, never Delete) and note its name to start it again afterwards.")
    else:
        passed.append("No other Bede is running.")
    real_volumes = sorted(v for v in f["volumes"] if v.endswith("_pgdata") and not v.startswith(project + "_"))
    if real_volumes:
        passed.append("Other Bede databases exist and are not used by this copy: " + ", ".join(real_volumes) + ".")

    # 6. Drives: only backups this copy made.
    setup = f.get("setup_time") or 0
    foreign = []
    for d in f.get("drives", []):
        for stamp in d.get("backups", []):
            try:
                made = datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                made = 0
            if made < setup:
                foreign.append(d["name"])
                break
    if foreign:
        blocked.append("These drives hold Bede backups that were not made by this copy: "
                       + ", ".join(sorted(set(foreign))) + ". Unplug them; use the empty SAMPLE ONLY drive.")
    else:
        passed.append("No plugged-in drive holds backups from another Bede.")
    return not blocked, blocked, passed


def load(d: str) -> dict:
    def lines(name):
        try:
            with open(os.path.join(d, name)) as fh:
                return [l.rstrip("\n") for l in fh if l.strip()]
        except OSError:
            return []
    head = lines("folder.txt")
    containers = []
    for row in lines("ps.txt"):
        c = json.loads(row)
        labels = dict(kv.split("=", 1) for kv in (c.get("Labels") or "").split(",") if "=" in kv)
        containers.append({"name": c.get("Names"), "state": c.get("State"), "ports": c.get("Ports", ""),
                           "project": labels.get("com.docker.compose.project"),
                           "working_dir": labels.get("com.docker.compose.project.working_dir")})
    drives: dict = {}
    for row in lines("drives.txt"):
        name, _, stamp = row.partition("\t")
        drives.setdefault(name, []).append(stamp)
    try:
        with open(os.path.join(d, "compose.json")) as fh:
            compose = json.load(fh)
    except (OSError, ValueError):
        compose = {}
    return {
        "folder": head[0] if head else "",
        "setup_time": float(head[1]) if len(head) > 1 and head[1].replace(".", "").isdigit() else 0,
        "compose": compose,
        "containers": containers,
        "volumes": lines("volumes.txt"),
        "env_digests": dict(l.split("\t", 1) for l in lines("digests.txt") if "\t" in l),
        "drives": [{"name": n, "backups": b} for n, b in drives.items()],
    }


def main(d: str) -> int:
    ok, blocked, passed = assess(load(d))
    print("PASS" if ok else "BLOCKED")
    for line in blocked:
        print("  BLOCKED: " + line)
    for line in passed:
        print("  ok: " + line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
