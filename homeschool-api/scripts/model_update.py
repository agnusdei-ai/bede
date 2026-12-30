#!/usr/bin/env python3
"""Install a signed local-model release into this computer's Ollama.

Two ways in, both checked the same way (services/model_release.py):

  --from-dir PATH     a release folder on a USB stick or disk. No network at
                      all: the most private path.
  --server URL        the owner's one release server, read anonymously:
                      plain HTTPS GETs with a fixed User-Agent and nothing
                      else, no account, licence key, ID, cookie or query
                      string, and no redirect followed to any other host.

Then every file is checked against the signed SHA-256, handed to the local
Ollama (POST /api/blobs, which checks the digest again), and the model is
created from those files with the release's own template and its 32K
context (POST /api/create). Ollama itself fetches nothing, so it can run
with no internet access at all. A one-token answer proves the model loads
before this computer's record of the installed release changes.

Run it as the `egress` service: the api image, which has the signature
library, on the one network that can reach Ollama or a release server:

  docker compose run --rm --no-deps -v /Volumes/BEDE:/release:ro egress \\
      python scripts/model_update.py --from-dir /release

See docs/LOCAL_MODEL_UPDATES.md.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Dict, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services import model_release as mr  # noqa: E402

USER_AGENT = "bede-model-update/1"
TIMEOUT = 60
DEFAULT_OLLAMA = os.environ.get("OLLAMA_URL", "http://host.docker.internal:11434")
DEFAULT_STATE = Path(os.environ.get("BEDE_MODEL_STATE", "/app/data/local-model-release.json"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise mr.ReleaseRefused("The release server tried to send this computer somewhere else; nothing was downloaded from there.")


def _opener() -> urllib.request.OpenerDirector:
    # No cookie handler, no redirects. The system proxy is still honoured,
    # since some homes need one to reach the internet at all.
    op = urllib.request.build_opener(_NoRedirect())
    op.addheaders = [("User-Agent", USER_AGENT)]
    return op


def _server_url(base: str, name: str) -> str:
    u = urllib.parse.urlsplit(base)
    loopback = u.hostname in ("127.0.0.1", "localhost", "::1")
    if u.scheme != "https" and not (u.scheme == "http" and loopback):
        raise mr.ReleaseRefused("The release server must be reached over HTTPS.")
    if u.query or u.fragment or u.username or u.password:
        raise mr.ReleaseRefused("The release server address must be a plain address with nothing added to it.")
    return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path.rstrip("/") + "/" + name, "", ""))


def _download(op, url: str, dest: Path, limit: int) -> None:
    with op.open(url, timeout=TIMEOUT) as resp, open(dest, "wb") as out:
        got = 0
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            got += len(chunk)
            if got > limit:
                raise mr.ReleaseRefused(f"{dest.name} is larger than the release says.")
            out.write(chunk)


def fetch(server: str, staging: Path, public_key_pem: Optional[str] = None) -> Path:
    """Download one release into `staging`, checking as it goes."""
    op = _opener()
    _download(op, _server_url(server, mr.MANIFEST), staging / mr.MANIFEST, 1 << 20)
    _download(op, _server_url(server, mr.SIGNATURE), staging / mr.SIGNATURE, mr.MAX_SIGNATURE_FILE_BYTES)
    rel = load(staging, public_key_pem)  # signature first: nothing unsigned decides what to download
    for f in rel.files:
        _download(op, _server_url(server, f.path), staging / f.path, f.size)
    return staging


def load(folder: Path, public_key_pem: Optional[str] = None) -> mr.Release:
    manifest = (folder / mr.MANIFEST).read_bytes()
    mr.verify_signature(manifest, (folder / mr.SIGNATURE).read_bytes(), public_key_pem)
    return mr.parse(manifest)


def _ollama(op, base: str, method: str, path: str, body=None, ctype: str = "application/json", length=None):
    req = urllib.request.Request(base.rstrip("/") + path, data=body, method=method)
    if body is not None:
        req.add_header("Content-Type", ctype)
    if length is not None:  # a model file is streamed, never read into memory whole
        req.add_header("Content-Length", str(length))
    try:
        with op.open(req, timeout=600) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def install(folder: Path, rel: mr.Release, ollama: str) -> None:
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # Ollama is on this computer
    for f in rel.files:
        mr.check_file(folder / f.path, f)
    for f in rel.model_files:
        digest = f"/api/blobs/sha256:{f.sha256}"
        if _ollama(op, ollama, "HEAD", digest)[0] == 200:
            continue
        with open(folder / f.path, "rb") as fh:
            status, body = _ollama(op, ollama, "POST", digest, fh, "application/octet-stream", f.size)
        if status not in (200, 201):
            raise mr.ReleaseRefused(f"Ollama would not accept {f.path} ({status}: {body[:200]!r}).")
    status, body = _ollama(op, ollama, "POST", "/api/create", json.dumps(mr.create_request(rel)).encode())
    if status != 200:
        raise mr.ReleaseRefused(f"Ollama could not create the model ({status}: {body[:200]!r}).")
    probe = {"model": rel.ollama_model, "prompt": "Hello", "stream": False, "options": {"num_predict": 1}}
    status, body = _ollama(op, ollama, "POST", "/api/generate", json.dumps(probe).encode())
    if status != 200:
        raise mr.ReleaseRefused(f"The new model did not answer ({status}); the previous model is still in use.")


def read_state(path: Path) -> Optional[Dict[str, object]]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_state(path: Path, rel: mr.Release, previous: Optional[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({
        "name": rel.name, "version": rel.version, "ollama_model": rel.ollama_model,
        "installed": date.today().isoformat(),
        "previous": {k: previous[k] for k in ("name", "version", "ollama_model") if k in previous} if previous else None,
    }, indent=2))
    os.replace(tmp, path)


def main(argv=None, public_key_pem: Optional[str] = None, today: Optional[date] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--from-dir", type=Path)
    src.add_argument("--server")
    ap.add_argument("--ollama", default=DEFAULT_OLLAMA)
    ap.add_argument("--state", type=Path, default=DEFAULT_STATE)
    ap.add_argument("--rollback", action="store_true", help="allow an older release from --from-dir (chosen on this computer)")
    ap.add_argument("--check-only", action="store_true", help="check the release and stop before Ollama")
    a = ap.parse_args(argv)
    if a.rollback and a.server:
        ap.error("--rollback is only for a release folder on this computer")
    staging = None
    try:
        if a.server:
            staging = Path(tempfile.mkdtemp(prefix="bede-release-"))
            folder = fetch(a.server, staging, public_key_pem)
        else:
            folder = a.from_dir
        rel = load(folder, public_key_pem)
        if a.server:
            mr.check_fresh(rel, today or date.today())
        previous = read_state(a.state)
        if not a.rollback:
            mr.check_newer(rel, previous)
        for f in rel.files:
            mr.check_file(folder / f.path, f)
        print(f"Release {rel.name} version {rel.version} is signed and every file matches.")
        if a.check_only:
            return 0
        install(folder, rel, a.ollama)
        write_state(a.state, rel, previous)
        print(f"Installed. Set LOCAL_LLM_MODEL={rel.ollama_model} in .env and restart Bede (make restart).")
        return 0
    except mr.ReleaseRefused as exc:
        print(f"Not installed: {exc}", file=sys.stderr)
        return 2
    except (OSError, urllib.error.URLError) as exc:
        print(f"Not installed: could not read the release ({exc.__class__.__name__}).", file=sys.stderr)
        return 3
    finally:
        if staging:
            shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
