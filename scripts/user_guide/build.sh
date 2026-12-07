#!/usr/bin/env bash
# Makes docs/user-guide/Bede-Setup-Guide.pdf from bede-setup-guide.html, the
# guide every Bede installation carries and the setup and backup pages link
# to. Needs Node with Playwright (and its Chromium) and Python with pypdf.
#
# The PDF records the SHA-256 of the HTML it was made from (its Subject), so
# homeschool-api/tests/test_user_guide.py can tell a stale PDF without making
# a new one. Run this after every change to the HTML and commit both.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
HTML=docs/user-guide/bede-setup-guide.html
PDF=docs/user-guide/Bede-Setup-Guide.pdf
node scripts/user_guide/render_pdf.cjs "$HTML" "$PDF.tmp"
"${BEDE_PYTHON:-python3}" - "$HTML" "$PDF.tmp" "$PDF" <<'PY'
import hashlib, sys
from pypdf import PdfReader, PdfWriter
html, raw, out = sys.argv[1:]
digest = hashlib.sha256(open(html, "rb").read()).hexdigest()
writer = PdfWriter(clone_from=PdfReader(raw))
writer.add_metadata({"/Title": "Bede setup and backup guide", "/Author": "Agnus Dei Technologies, LLC",
                     "/Subject": f"source-sha256:{digest}", "/Producer": "Bede user guide build"})
with open(out, "wb") as f:
    writer.write(f)
PY
rm -f "$PDF.tmp"
echo "Wrote $PDF"
