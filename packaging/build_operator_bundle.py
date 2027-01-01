"""Build the source-free Bede operator bundle from canonical docker-compose.yml.

Release image tags are immutable Git commit identifiers; the bundle does not
contain application source or build contexts. Requires PyYAML in CI only.
"""
from pathlib import Path
import os
import shutil
import yaml

root = Path(__file__).resolve().parents[1]
out = root / "dist" / "bede-operator"
out.mkdir(parents=True, exist_ok=True)
sha = os.environ["RELEASE_SHA"]
if len(sha) != 40 or any(ch not in "0123456789abcdef" for ch in sha):
    raise SystemExit("RELEASE_SHA must be a 40-character commit hash")
arch = os.environ["RELEASE_ARCH"]
if arch not in ("amd64", "arm64"):
    raise SystemExit("RELEASE_ARCH must be amd64 or arm64")
repository = os.environ.get("RELEASE_REPOSITORY", "ghcr.io/agnusdei-ai/bede").lower()
doc = yaml.safe_load((root / "docker-compose.yml").read_text())
# Bede's local voice ships in the bundle like the API: its own release image
# (build-bede-operator.yml builds it with the pinned voice files, publishes it
# and embeds it in images.tar), so the pilot Mac speaks in Bede's voice.
for name, image in {"api": "api", "migrate": "api", "locuto-ipc": "api", "ui": "ui",
                    "trust": "trust", "voice": "voice", "egress": "api"}.items():
    svc = doc["services"][name]
    if "build" not in svc:
        raise SystemExit(f"Missing image build context for {name}")
    del svc["build"]
    svc["image"] = f"{repository}-{image}:sha-{sha}-{arch}"
# docker-compose.yml names Postgres and Caddy by digest. The bundle keeps the
# plain name: start.sh pulls each by the digest in IMAGE_DIGESTS (the same one,
# build-bede-operator.yml) and gives it that name, and images loaded from a file
# on a Mac with no internet have only the name, never a registry digest.
for svc in doc["services"].values():
    svc["image"] = svc["image"].split("@", 1)[0]
# The normal distribution must not publish an open campus-facing listener.
doc["services"]["caddy"]["ports"] = ["127.0.0.1:80:80", "127.0.0.1:443:443"]
# DB remains optional in upstream Compose, explicitly enable in operator package.
(out / "compose.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
shutil.copy2(root / "Caddyfile", out / "Caddyfile")
shutil.copy2(root / "packaging" / "bundle" / "compose.lan.yaml", out / "compose.lan.yaml")
# One-click full snapshot and restore, and the page saying what Bede protects.
for source in ("scripts/snapshot/snapshot.sh", "scripts/snapshot/bede_snapshot.py",
               "packaging/bundle/Back up Bede.command", "packaging/bundle/Restore Bede.command",
               "docs/PROTECTING_YOUR_BEDE.md",
               # Erasing a leased Mac after Bede is removed: shipped with the
               # software, never in the installer app.
               "packaging/bundle/lease-return-erase.sh",
               "packaging/bundle/Erase This Mac for Lease Return.command",
               "docs/LEASED_MAC_ERASURE.md"):
    shutil.copy2(root / source, out / Path(source).name)
# "Help me sign in", in the same layout as a source checkout. The Mac app runs
# scripts/sign_in_help.sh; the .command is for a person without the app.
(out / "scripts").mkdir(exist_ok=True)
shutil.copy2(root / "scripts" / "sign_in_help.sh", out / "scripts" / "sign_in_help.sh")
shutil.copy2(root / "bede-sign-in-help.command", out / "bede-sign-in-help.command")
shutil.copy2(root / "packaging" / "bundle" / "TWO_MAC_TEACHER_PILOT.md", out / "TWO_MAC_TEACHER_PILOT.md")
shutil.copy2(root / "packaging" / "bundle" / "start.sh", out / "start.sh")
# start.sh, Verify-Bede.command and the Linux installer all source it, so
# "ready" means the same thing in each: the API can reach its model.
shutil.copy2(root / "packaging" / "bundle" / "model-readiness.sh", out / "model-readiness.sh")
# start.sh opens Docker Desktop, if it is the selected engine, and waits.
shutil.copy2(root / "packaging" / "bundle" / "docker-ready.sh", out / "docker-ready.sh")
# start.sh brings an existing .env up to the current database users before
# every start, so an update needs no manual step.
shutil.copy2(root / "scripts" / "db_runtime_role_env.sh", out / "db_runtime_role_env.sh")
shutil.copy2(root / "packaging" / "bundle" / "record-local-ai.sh", out / "record-local-ai.sh")
shutil.copy2(root / "packaging" / "bundle" / "Install-Bede.command", out / "Install-Bede.command")
shutil.copy2(root / "packaging" / "bundle" / "Verify-Bede.command", out / "Verify-Bede.command")
shutil.copy2(root / "packaging" / "bundle" / "Install-Bede.ps1", out / "Install-Bede.ps1")
shutil.copy2(root / "packaging" / "bundle" / "README.md", out / "README.md")
shutil.copy2(root / "packaging" / "bundle" / "Valor-Prepilot-Walkthrough.html", out / "Open-Bede-Prepilot.html")
shutil.copy2(root / "packaging" / "bundle" / "Teacher-Operator-Acceptance.html", out / "Open-Bede-Teacher-Operator-Acceptance.html")
shutil.copytree(root / "packaging" / "simulation", out / "simulation", dirs_exist_ok=True)
shutil.copy2(root / "packaging" / "bundle" / ".env.example", out / ".env.example")
(out / "WIZARD_IMAGE").write_text(f"{repository}-wizard:sha-{sha}-{arch}\n")
(out / "RELEASE").write_text(sha + "\n")
(out / "ARCH").write_text(arch + "\n")
print(f"Built operator-only bundle at {out} for {sha}")
