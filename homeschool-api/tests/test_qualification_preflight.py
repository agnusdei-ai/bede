"""The comparison round's two preflight tools, run for real.

scripts/qualification/loopback_only.py: a measurement script run under it can
reach loopback and nothing else, and every refusal is recorded.

scripts/qualification/ollama_model_metadata.py: the metadata-only request.
Against a registry stand-in on loopback it fetches the manifests and the
small text layers, never a weight or projector layer, verifies each against
its digest, and reports a manifest or layer that does not match its pin.
"""
from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

QUAL = Path(__file__).resolve().parents[2] / "scripts" / "qualification"
sys.path.insert(0, str(QUAL))
import ollama_model_metadata as meta  # noqa: E402


# ── loopback only ────────────────────────────────────────────────────────

PROBE = '''
import asyncio, socket, sys, threading, http.server
srv = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
out = []
socket.create_connection(("127.0.0.1", srv.server_port)).close(); out.append("loopback")
for target in [("192.0.2.1", 80), ("example.com", 443), ("::ffff:93.184.216.34", 80)]:
    try:
        socket.create_connection(target, timeout=1); out.append("LEAK")
    except PermissionError:
        out.append("refused")
async def via_httpx():
    import httpx
    async with httpx.AsyncClient(trust_env=False) as c:
        r = await c.get(f"http://127.0.0.1:{srv.server_port}/")
        out.append(f"httpx-loopback-{r.status_code}")
        try:
            await c.get("http://192.0.2.1/", timeout=2); out.append("LEAK")
        except Exception as e:
            chain, x = [], e
            while x is not None and len(chain) < 10:
                chain.append(x); x = x.__cause__ or x.__context__
            refused = any(isinstance(c, PermissionError) and "loopback only" in str(c) for c in chain)
            out.append("httpx-refused" if refused else "httpx-other:" + ",".join(type(c).__name__ for c in chain))
asyncio.run(via_httpx())
print(" ".join(out)); print("argv", sys.argv[1:])
'''


def test_a_script_under_the_launcher_reaches_loopback_and_nothing_else(tmp_path):
    script = tmp_path / "probe.py"
    script.write_text(PROBE)
    log = tmp_path / "refused.log"
    res = subprocess.run([sys.executable, str(QUAL / "loopback_only.py"), str(script), "one", "two"],
                         capture_output=True, text=True, timeout=60,
                         env={"LOOPBACK_ONLY_LOG": str(log), "PATH": "/usr/bin:/bin"})
    assert res.returncode == 0, res.stderr
    words = res.stdout.split()
    assert words[:4] == ["loopback", "refused", "refused", "refused"], res.stdout
    assert "httpx-loopback-200" in words and "httpx-refused" in words and "LEAK" not in words, res.stdout
    assert "argv ['one', 'two']" in res.stdout
    refused = log.read_text().splitlines()
    assert len(refused) >= 4 and all("refused host=" in line for line in refused)


def test_the_launcher_passes_the_scripts_exit_code(tmp_path):
    script = tmp_path / "fails.py"
    script.write_text("raise SystemExit(3)\n")
    res = subprocess.run([sys.executable, str(QUAL / "loopback_only.py"), str(script)], timeout=30)
    assert res.returncode == 3


# ── metadata only ────────────────────────────────────────────────────────

def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


class _Registry:
    def __init__(self, tamper_license: bool = False):
        self.blobs: dict[str, bytes] = {}
        self.manifests: dict[str, bytes] = {}
        self.requested: list[str] = []
        self.models = []
        for name, tag in (("ministral-3", "3b-instruct-2512-q4_K_M"), ("gemma4", "e2b-it-qat")):
            weights = b"W" * 4096
            projector = b"P" * 2048
            lic = f"Licence text for {name}.\n".encode()
            params = b'{"temperature": 1}'
            template = b"{{ .Prompt }}"
            config = b'{"model_format":"gguf"}'
            layers = [("application/vnd.ollama.image.model", weights),
                      ("application/vnd.ollama.image.projector", projector),
                      ("application/vnd.ollama.image.license", lic),
                      ("application/vnd.ollama.image.params", params),
                      ("application/vnd.ollama.image.template", template)]
            for _, data in layers + [("config", config)]:
                self.blobs[_digest(data)] = data
            if tamper_license:
                self.blobs[_digest(lic)] = b"different text"
            manifest = json.dumps({"schemaVersion": 2,
                                   "config": {"mediaType": "application/vnd.docker.container.image.v1+json",
                                              "digest": _digest(config), "size": len(config)},
                                   "layers": [{"mediaType": m, "digest": _digest(d), "size": len(d)} for m, d in layers]}).encode()
            self.manifests[f"/v2/library/{name}/manifests/{tag}"] = manifest
            self.models.append((name, tag, hashlib.sha256(manifest).hexdigest()[:12],
                                tuple(_digest(d)[7:19] for _, d in layers[:4])))

    def handler(self):
        reg = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                reg.requested.append(self.path)
                if self.path in reg.manifests:
                    body = reg.manifests[self.path]
                elif "/blobs/" in self.path:
                    body = reg.blobs.get(self.path.rsplit("/", 1)[1])
                else:
                    body = None
                if body is None:
                    self.send_response(404); self.end_headers(); return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        return H


@pytest.fixture
def registry(monkeypatch):
    def start(**kw):
        reg = _Registry(**kw)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), reg.handler())
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        monkeypatch.setattr(meta, "MODELS", tuple(reg.models))
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        monkeypatch.setenv("no_proxy", "127.0.0.1")
        return reg, f"http://127.0.0.1:{srv.server_address[1]}", srv
    servers = []
    yield lambda **kw: (servers.append(r := start(**kw)) or r)
    for _, _, srv in servers:
        srv.shutdown()


def test_metadata_fetches_manifests_and_text_layers_never_weights(registry, tmp_path):
    reg, base, _ = registry()
    rc = meta.main(["--out", str(tmp_path), "--registry", base, "--allow-loopback-registry"])
    assert rc == 0
    report = json.loads((tmp_path / "metadata.json").read_text())
    blobs = [p for p in reg.requested if "/blobs/" in p]
    weight_digests = {_digest(b"W" * 4096), _digest(b"P" * 2048)}
    assert blobs and not any(p.rsplit("/", 1)[1] in weight_digests for p in blobs)
    assert len(blobs) == 2 * 3  # license, params, template per model
    for m in report["models"]:
        assert m["manifest_matches_pin"] and all(m["pinned_layers_present"].values())
        assert len(m["manifest_sha256"]) == 64
        for layer in m["layers"]:
            assert len(layer["digest"]) == 71  # "sha256:" + 64
            if "model" in layer["media_type"] or "projector" in layer["media_type"]:
                assert layer["fetched"] is False
    assert (tmp_path / "license-gemma4_e2b-it-qat.txt").read_text() == "Licence text for gemma4.\n"


def test_a_layer_that_does_not_match_its_digest_is_reported_and_not_kept(registry, tmp_path):
    reg, base, _ = registry(tamper_license=True)
    rc = meta.main(["--out", str(tmp_path), "--registry", base, "--allow-loopback-registry"])
    assert rc == 1
    report = json.loads((tmp_path / "metadata.json").read_text())
    assert any("license layer does not match" in p for p in report["problems"])
    assert not (tmp_path / "license-gemma4_e2b-it-qat.txt").exists()


def test_a_manifest_that_does_not_match_its_pin_is_reported(registry, tmp_path, monkeypatch):
    reg, base, _ = registry()
    name, tag, _, layers = meta.MODELS[0]
    monkeypatch.setattr(meta, "MODELS", ((name, tag, "000000000000", layers), meta.MODELS[1]))
    assert meta.main(["--out", str(tmp_path), "--registry", base, "--allow-loopback-registry"]) == 1


def test_no_registry_but_ollamas_is_accepted():
    with pytest.raises(SystemExit):
        meta.main(["--out", "/tmp/x", "--registry", "https://example.com"])
    with pytest.raises(SystemExit):
        meta.main(["--out", "/tmp/x", "--registry", "http://127.0.0.1:1"])  # loopback only with the test flag
