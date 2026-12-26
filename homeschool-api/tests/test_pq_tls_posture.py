"""
Post-quantum TLS posture: the edge must offer the hybrid key exchange.

Recorded traffic can be decrypted later by a quantum attacker, so the
key exchange protecting student data in transit is hybrid
(X25519MLKEM768: classical X25519 plus ML-KEM-768). Caddy already offers it by
default, but a default is not a control: a rebuild on an older Caddy would
drop it and nothing would fail. Naming the groups in the Caddyfile makes
Caddy refuse to start on a build that lacks one.

File-reading test, like test_deployment_hardening.py: the property is what is
deployed. The live handshake is checked by scripts/check_pq_tls.sh.
"""
import pathlib
import re

_CADDYFILE = pathlib.Path(__file__).resolve().parents[2] / "Caddyfile"


def _curves() -> list[str]:
    m = re.search(r"^\s*curves\s+(.+)$", _CADDYFILE.read_text(), re.MULTILINE)
    assert m, "Caddyfile must name its key-exchange groups with a `curves` line"
    return m.group(1).split()


def test_hybrid_group_is_offered_and_preferred():
    assert _curves()[0] == "x25519mlkem768"


def test_classical_fallback_remains_for_older_tablets():
    assert {"secp384r1", "x25519", "secp256r1"} <= set(_curves())


def test_p256_is_the_last_resort():
    assert _curves()[-1] == "secp256r1"
