"""Signed local-model releases (services/model_release.py, scripts/model_update.py).

The updater is the only thing that may change the model a family's Bede
runs, so each refusal here is a rule it must keep: nothing unsigned, nothing
that does not match its signed SHA-256, nothing older than what is
installed, nothing with too little context, no file name that escapes the
release folder, and, when downloading, nothing but plain anonymous requests
to the one server. Tests make their own throwaway key (the
tests/test_licensing.py convention); the real public key is the owner's.
The fake Ollama checks the requests the updater really sends; the real
Ollama check is in docs/LOCAL_MODEL_UPDATES.md.
"""
from __future__ import annotations

import base64
import http.server
import importlib.util
import json
import threading
from datetime import date
from pathlib import Path

import pytest

from services import model_release as mr

HERE = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, HERE / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


update = _load("bede_model_update", "scripts/model_update.py")
signer = _load("bede_sign_release", "scripts/model_release/sign_release.py")

KEY = signer.new_key()
PUB = signer.public_pem(KEY)
TODAY = date(2026, 12, 6)


def make_release(folder: Path, version=3, params=None, files=None, days=90) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in (files or {"model.gguf": b"GGUF" + b"\0" * 64, "LICENSE": b"Apache-2.0\n"}).items():
        (folder / name).write_bytes(data)
    raw = signer.build_manifest(folder, "bede-tutor-small", version, f"bede/tutor-small:{version}",
                                "{{ .Prompt }}", params or {"num_ctx": 32768, "temperature": 0.15}, TODAY, days)
    (folder / mr.MANIFEST).write_bytes(raw)
    (folder / mr.SIGNATURE).write_bytes(signer.sign(raw, KEY))
    return folder


def resign(folder: Path, manifest: dict) -> None:
    raw = json.dumps(manifest).encode()
    (folder / mr.MANIFEST).write_bytes(raw)
    (folder / mr.SIGNATURE).write_bytes(signer.sign(raw, KEY))


# ── What is trusted ────────────────────────────────────────────────────────

def test_a_signed_release_loads(tmp_path):
    rel = update.load(make_release(tmp_path / "r"), PUB)
    assert rel.version == 3 and [f.path for f in rel.model_files] == ["model.gguf"]


def test_no_key_set_up_refuses_everything(tmp_path):
    folder = make_release(tmp_path / "r")
    assert mr.RELEASE_PUBLIC_KEY_PEM == ""
    with pytest.raises(mr.ReleaseRefused, match="No release key"):
        update.load(folder)


def test_another_key_is_refused(tmp_path):
    folder = make_release(tmp_path / "r")
    other = signer.public_pem(signer.new_key())
    with pytest.raises(mr.ReleaseRefused, match="not signed"):
        update.load(folder, other)


def test_a_changed_manifest_is_refused(tmp_path):
    folder = make_release(tmp_path / "r")
    raw = (folder / mr.MANIFEST).read_bytes().replace(b'"version": 3', b'"version": 9')
    (folder / mr.MANIFEST).write_bytes(raw)
    with pytest.raises(mr.ReleaseRefused, match="not signed"):
        update.load(folder, PUB)


@pytest.mark.parametrize("forged_half", ["ed25519", "ml-dsa-65"])
def test_breaking_one_algorithm_is_not_enough(tmp_path, forged_half):
    """One genuine signature beside one from another key: refused both ways."""
    folder = make_release(tmp_path / "r")
    other = signer.new_key()
    mixed = (other[0], KEY[1]) if forged_half == "ed25519" else (KEY[0], other[1])
    (folder / mr.SIGNATURE).write_bytes(signer.sign((folder / mr.MANIFEST).read_bytes(), mixed))
    with pytest.raises(mr.ReleaseRefused, match="not signed"):
        update.load(folder, PUB)


@pytest.mark.parametrize("cut", [slice(0, 64), slice(64, None), slice(0, -1), slice(0, 0)])
def test_a_missing_or_short_signature_is_refused(tmp_path, cut):
    folder = make_release(tmp_path / "r")
    sig = base64.b64decode((folder / mr.SIGNATURE).read_bytes())
    assert len(sig) == 64 + 3309
    (folder / mr.SIGNATURE).write_bytes(base64.b64encode(sig[cut]))
    with pytest.raises(mr.ReleaseRefused, match="not signed"):
        update.load(folder, PUB)


def test_a_signature_made_for_something_else_is_refused(tmp_path):
    folder = make_release(tmp_path / "r")
    raw = (folder / mr.MANIFEST).read_bytes()
    (folder / mr.SIGNATURE).write_bytes(base64.b64encode(KEY[0].sign(raw) + KEY[1].sign(raw)))
    with pytest.raises(mr.ReleaseRefused, match="not signed"):
        update.load(folder, PUB)


def test_a_half_pasted_or_reordered_public_key_refuses_everything(tmp_path):
    folder = make_release(tmp_path / "r")
    classical, post_quantum = (b.decode() + "\n" for b in mr.split_pem(PUB))
    for pem in (classical, post_quantum, post_quantum + classical, classical + classical, PUB + classical, "junk"):
        with pytest.raises(mr.ReleaseRefused, match="incomplete or unusable"):
            update.load(folder, pem)


def test_the_signing_tool_end_to_end(tmp_path, capsys):
    """--new-key, then sign with that file, then verify with what it printed."""
    folder, key_file, template = tmp_path / "r", tmp_path / "key.pem", tmp_path / "t.txt"
    folder.mkdir()
    (folder / "model.gguf").write_bytes(b"GGUF")
    template.write_text("{{ .Prompt }}")
    assert signer.main(["--new-key", str(key_file)]) == 0
    printed = capsys.readouterr().out
    assert key_file.stat().st_mode & 0o777 == 0o600
    assert "PRIVATE" not in printed
    with pytest.raises(SystemExit):
        signer.main(["--new-key", str(key_file)])
    assert signer.main(["--key", str(key_file), "--folder", str(folder), "--name", "bede-tutor-small",
                        "--version", "1", "--ollama-model", "bede/tutor-small:1", "--template", str(template)]) == 0
    assert update.load(folder, printed).version == 1


def test_the_signing_tool_refuses_a_key_file_with_only_one_key():
    with pytest.raises(ValueError, match="Ed25519 key then an ML-DSA-65 key"):
        signer.load_key(mr.split_pem(signer.private_pem(KEY))[0].decode())


def test_a_changed_model_file_is_refused(tmp_path):
    folder = make_release(tmp_path / "r")
    rel = update.load(folder, PUB)
    (folder / "model.gguf").write_bytes(b"GGUF" + b"\1" * 64)
    with pytest.raises(mr.ReleaseRefused, match="does not match"):
        mr.check_file(folder / "model.gguf", rel.model_files[0])


@pytest.mark.parametrize("change,why", [
    (lambda m: m["files"][0].update(path="../../.ssh/authorized_keys"), "unsafe name"),
    (lambda m: m["files"][0].update(path="sub/model.gguf"), "unsafe name"),
    (lambda m: m["parameters"].update(num_ctx=4096), "less than 32768"),
    (lambda m: m["parameters"].update(num_gpu=0), "does not allow"),
    (lambda m: m.update(template=""), "chat template"),
    (lambda m: m.update(files=[f for f in m["files"] if f["path"] != "model.gguf"]), "no model file"),
    (lambda m: m.update(format=2), "different version"),
])
def test_a_signed_release_that_breaks_a_rule_is_still_refused(tmp_path, change, why):
    folder = make_release(tmp_path / "r")
    m = json.loads((folder / mr.MANIFEST).read_text())
    change(m)
    resign(folder, m)
    with pytest.raises(mr.ReleaseRefused, match=why):
        update.load(folder, PUB)


def test_the_signer_will_not_sign_what_the_updater_refuses(tmp_path):
    with pytest.raises(mr.ReleaseRefused, match="less than"):
        make_release(tmp_path / "r", params={"num_ctx": 8192})


# ── Older and expired releases ─────────────────────────────────────────────

def test_an_older_or_same_release_is_refused():
    rel = mr.parse(json.dumps({
        "format": 1, "name": "bede-tutor-small", "version": 3, "issued": "2026-12-01", "expires": "2027-03-01",
        "ollama_model": "bede/tutor-small:3", "template": "x", "parameters": {"num_ctx": 32768},
        "files": [{"path": "m.gguf", "sha256": "0" * 64, "size": 1}]}).encode())
    with pytest.raises(mr.ReleaseRefused, match="not newer"):
        mr.check_newer(rel, {"name": "bede-tutor-small", "version": 4})
    with pytest.raises(mr.ReleaseRefused, match="not newer"):
        mr.check_newer(rel, {"name": "bede-tutor-small", "version": 3})
    mr.check_newer(rel, {"name": "bede-tutor-small", "version": 2})
    mr.check_newer(rel, None)
    with pytest.raises(mr.ReleaseRefused, match="expired"):
        mr.check_fresh(rel, date(2027, 3, 2))


# ── Installing into Ollama (a fake one that records what it is sent) ───────

class FakeOllama(http.server.BaseHTTPRequestHandler):
    blobs: dict = {}
    created: list = []
    generate_status = 200

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"{}"):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self._send(200 if self.path.split("/")[-1] in self.blobs else 404)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.startswith("/api/blobs/"):
            import hashlib
            digest = self.path.split("/")[-1]
            if "sha256:" + hashlib.sha256(body).hexdigest() != digest:
                return self._send(400)
            self.blobs[digest] = len(body)
            return self._send(201)
        if self.path == "/api/create":
            self.created.append(json.loads(body))
            return self._send(200, b'{"status":"success"}')
        if self.path == "/api/generate":
            return self._send(self.generate_status, b'{"response":"x"}')
        self._send(404)


@pytest.fixture
def ollama():
    FakeOllama.blobs, FakeOllama.created, FakeOllama.generate_status = {}, [], 200
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_installing_from_a_folder_creates_the_model_from_the_checked_files(tmp_path, ollama):
    folder = make_release(tmp_path / "r")
    state = tmp_path / "state.json"
    code = update.main(["--from-dir", str(folder), "--ollama", ollama, "--state", str(state)], public_key_pem=PUB)
    assert code == 0
    sha = mr.sha256_of(folder / "model.gguf")
    assert FakeOllama.blobs == {f"sha256:{sha}": 68}          # the licence file is not loaded into Ollama
    [create] = FakeOllama.created
    assert create["files"] == {"model.gguf": f"sha256:{sha}"}
    assert create["parameters"]["num_ctx"] == 32768 and create["template"] == "{{ .Prompt }}"
    assert "from" not in create                              # nothing for Ollama to fetch
    assert json.loads(state.read_text())["version"] == 3


def test_a_model_that_does_not_answer_leaves_the_record_unchanged(tmp_path, ollama):
    FakeOllama.generate_status = 500
    state = tmp_path / "state.json"
    code = update.main(["--from-dir", str(make_release(tmp_path / "r")), "--ollama", ollama, "--state", str(state)],
                       public_key_pem=PUB)
    assert code == 2 and not state.exists()


def test_rollback_needs_the_family_to_ask_for_it(tmp_path, ollama):
    state = tmp_path / "state.json"
    args = ["--ollama", ollama, "--state", str(state)]
    assert update.main(["--from-dir", str(make_release(tmp_path / "v4", version=4))] + args, public_key_pem=PUB) == 0
    old = str(make_release(tmp_path / "v3", version=3))
    assert update.main(["--from-dir", old] + args, public_key_pem=PUB) == 2
    assert update.main(["--from-dir", old, "--rollback"] + args, public_key_pem=PUB) == 0
    assert json.loads(state.read_text())["previous"]["version"] == 4


# ── Downloading: one server, anonymous, no redirects ───────────────────────

def _serve(folder: Path, seen: list, redirect_to=None):
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(folder), **k)

        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            if redirect_to:
                self.send_response(302)
                self.send_header("Location", redirect_to)
                self.end_headers()
                return
            super().do_GET()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/releases/current"


def test_downloading_sends_nothing_that_identifies_this_computer(tmp_path, ollama, monkeypatch):
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(k, raising=False)
    root = tmp_path / "srv"
    make_release(root / "releases" / "current")
    seen: list = []
    srv, url = _serve(root, seen)
    try:
        code = update.main(["--server", url, "--ollama", ollama, "--state", str(tmp_path / "s.json")],
                           public_key_pem=PUB, today=TODAY)
    finally:
        srv.shutdown()
    assert code == 0
    paths = [p for p, _ in seen]
    assert paths == ["/releases/current/manifest.json", "/releases/current/manifest.sig",
                     "/releases/current/LICENSE", "/releases/current/model.gguf"]
    for _, headers in seen:
        assert set(headers) <= {"host", "user-agent", "accept-encoding", "connection"}, headers
        assert headers["user-agent"] == update.USER_AGENT


def test_an_expired_release_is_not_downloaded_into_ollama(tmp_path, ollama, monkeypatch):
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(k, raising=False)
    root = tmp_path / "srv"
    make_release(root / "releases" / "current", days=10)
    srv, url = _serve(root, [])
    try:
        code = update.main(["--server", url, "--ollama", ollama, "--state", str(tmp_path / "s.json")],
                           public_key_pem=PUB, today=date(2027, 1, 1))
    finally:
        srv.shutdown()
    assert code == 2 and FakeOllama.created == []


def test_a_redirect_to_another_host_is_refused(tmp_path, ollama, monkeypatch):
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(k, raising=False)
    seen: list = []
    srv, url = _serve(tmp_path, seen, redirect_to="http://example.invalid/manifest.json")
    try:
        code = update.main(["--server", url, "--ollama", ollama, "--state", str(tmp_path / "s.json")],
                           public_key_pem=PUB, today=TODAY)
    finally:
        srv.shutdown()
    assert code == 2 and len(seen) == 1


@pytest.mark.parametrize("url", ["http://releases.example.com/current", "https://releases.example.com/current?id=1",
                                 "https://user:pw@releases.example.com/current"])
def test_only_a_plain_https_address_is_used(url):
    with pytest.raises(mr.ReleaseRefused):
        update._server_url(url, mr.MANIFEST)
