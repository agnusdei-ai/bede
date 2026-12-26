#!/bin/sh
# Live check that the Caddy edge negotiates the hybrid post-quantum group.
# Usage: scripts/check_pq_tls.sh [host:port]   (default localhost:443)
# Needs a curl built with OpenSSL 3.5+ (the caddy:2-alpine image has one).
set -eu
target="${1:-localhost:443}"
out="$(curl -skv --curves X25519MLKEM768 "https://${target}" 2>&1 || true)"
if printf '%s\n' "$out" | grep -q "SSL connection using TLSv1.3 / .* / X25519MLKEM768"; then
  echo "PASS hybrid X25519MLKEM768 negotiated with ${target}"
else
  echo "FAIL hybrid group not negotiated with ${target}" >&2
  printf '%s\n' "$out" | grep -E "SSL connection|alert|error" >&2 || true
  exit 1
fi
classical="$(curl -skv --curves X25519 "https://${target}" 2>&1 || true)"
if printf '%s\n' "$classical" | grep -q "SSL connection using TLSv1.3"; then
  echo "PASS classical-only client still connects"
else
  echo "FAIL classical-only client refused" >&2
  exit 1
fi
