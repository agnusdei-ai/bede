"""
Both product images copy their whole build context, so each needs a
.dockerignore, and these tests fail if either file goes or stops excluding
the one thing it exists for.

homeschool-api/Dockerfile ends with `COPY . .` and core/config.py reads
env_file=".env" from the working directory. Without homeschool-api/.dockerignore,
a developer's own .env (real keys, a real PARENT_PASSWORD) is baked into an
image layer and also read at runtime. homeschool-tutor/Dockerfile runs
`npm ci` and then `COPY . .`, so without homeschool-tutor/.dockerignore a host
node_modules built for macOS or Windows overwrites the Linux install.

The matcher below follows Docker's rules closely enough for these files:
patterns are read in order, the last match wins, `!` re-includes, `*` stays
inside one path segment, `**` crosses segments, and a pattern that matches a
directory excludes everything under it. Same file-reading approach as
tests/test_deployment_hardening.py: the property is what gets into the image.
"""
from __future__ import annotations

import pathlib
import re

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_API = _ROOT / "homeschool-api"
_UI = _ROOT / "homeschool-tutor"


def _patterns(path: pathlib.Path) -> list[tuple[bool, re.Pattern]]:
    out = []
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        pat = line[1:] if negate else line
        pat = pat.strip("/")
        rx = ""
        i = 0
        while i < len(pat):
            if pat.startswith("**", i):
                rx += ".*"
                i += 2
            elif pat[i] == "*":
                rx += "[^/]*"
                i += 1
            elif pat[i] == "?":
                rx += "[^/]"
                i += 1
            else:
                rx += re.escape(pat[i])
                i += 1
        out.append((negate, re.compile(rf"^{rx}$")))
    return out


def _excluded(ignore: pathlib.Path, rel: str) -> bool:
    parts = rel.split("/")
    candidates = ["/".join(parts[: n + 1]) for n in range(len(parts))]
    excluded = False
    for negate, rx in _patterns(ignore):
        if any(rx.match(c) for c in candidates):
            excluded = not negate
    return excluded


def test_both_image_contexts_have_a_dockerignore():
    for d in (_API, _UI):
        assert (d / ".dockerignore").is_file(), f"{d.name}/.dockerignore is missing"


def test_the_images_still_copy_their_whole_context():
    # The reason the ignore files matter. If either image stops copying its
    # whole context, revisit these files rather than delete them.
    assert re.search(r"^COPY (--chown=\S+ )?\. \.$", (_API / "Dockerfile").read_text(), re.M)
    assert re.search(r"^COPY (--chown=\S+ )?\. \.$", (_UI / "Dockerfile").read_text(), re.M)


@pytest.mark.parametrize("rel", [".env", ".env.local", ".env.production", "models/whisper/model.bin",
                                 "__pycache__/main.cpython-312.pyc", "core/__pycache__/config.pyc",
                                 ".pytest_cache/v/cache", ".venv/bin/python", "tests/test_x.py"])
def test_the_api_image_never_receives(rel):
    assert _excluded(_API / ".dockerignore", rel), f"{rel} would be copied into the API image"


@pytest.mark.parametrize("rel", ["main.py", "core/config.py", ".env.example", "data/consent_notice.txt",
                                 "constitution/bede.constitution.json", "scripts/issue_license.py",
                                 "requirements.in", "models/schemas.py", "webrtcvad.py"])
def test_the_api_image_still_receives(rel):
    assert not _excluded(_API / ".dockerignore", rel), f"{rel} is excluded but the API needs it"


@pytest.mark.parametrize("rel", ["node_modules/react/index.js", "dist/index.html", "coverage/index.html"])
def test_the_ui_image_never_receives(rel):
    assert _excluded(_UI / ".dockerignore", rel), f"{rel} would be copied into the UI image"


@pytest.mark.parametrize("rel", ["package.json", "package-lock.json", "src/main.tsx", "nginx.conf",
                                 "public/manifest.json", "index.html"])
def test_the_ui_image_still_receives(rel):
    assert not _excluded(_UI / ".dockerignore", rel), f"{rel} is excluded but the UI build needs it"


@pytest.mark.parametrize("dockerfile", [_API / "Dockerfile", _ROOT / "deploy" / "demo" / "Dockerfile"])
def test_the_api_files_are_copied_owned_rather_than_chowned_afterwards(dockerfile):
    """A `chown -R` after the copy writes every file a second time into a new
    layer (the baked Whisper weights and data/, about 170 MB). The files are
    copied owned by sage instead, and the read-only weights stay root's."""
    text = dockerfile.read_text()
    assert "chown -R" not in text, f"{dockerfile.relative_to(_ROOT)} chowns recursively after the copy"
    assert "COPY --chown=sage:sage " in text


def test_the_demo_context_keeps_secrets_and_local_weights_out_too():
    ignore = _ROOT / "deploy" / "demo" / "Dockerfile.dockerignore"
    for rel in ("homeschool-api/.env", "homeschool-api/.env.local", "homeschool-api/models/whisper/x.bin"):
        assert _excluded(ignore, rel), rel
    for rel in ("homeschool-api/main.py", "homeschool-api/.env.example", "voice-service/server.py"):
        assert not _excluded(ignore, rel), rel


def test_a_ui_only_ignore_edit_still_runs_this_suite():
    wf = (_ROOT / ".github" / "workflows" / "test.yml").read_text()
    line = next(l for l in wf.splitlines() if "grep -qE" in l)
    alternatives = line.split("'")[1].strip("^()").split("|")
    assert "homeschool-tutor/\\.dockerignore" in alternatives
    assert "homeschool-tutor/Dockerfile" in alternatives
