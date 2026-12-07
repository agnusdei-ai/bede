"""The setup guide, served by the setup and backup wizards on this computer.

docs/user-guide/bede-setup-guide.html is the guide; Bede-Setup-Guide.pdf beside
it is the printable copy (scripts/user_guide/build.sh). Each wizard page shows a
"Help with this page" link to its own section, opened locally at /guide: no page
of the guide is fetched from the internet. Both wizards' images copy this file
and docs/user-guide/ (see their Dockerfiles), and test_user_guide.py checks that
every section named here exists in the guide.
"""
from __future__ import annotations

import html
from pathlib import Path

GUIDE_HTML = "bede-setup-guide.html"
GUIDE_PDF = "Bede-Setup-Guide.pdf"

# Section id -> the words the link's tooltip uses for it.
SECTIONS = {
    "before": "Before you start",
    "setup": "Setting up Bede",
    "review": "Checking your answers",
    "tablets": "Tablets and other computers",
    "paused": "If setup pauses",
    "backups": "Backing up your records",
    "backup-key": "The recovery key",
    "backup-place": "Where to keep the backup",
    "backup-check": "Making and checking the backup",
    "backup-problems": "If a backup has a problem",
    "recover": "Getting your records back",
    "help": "Getting help",
}

# One rule for both wizards. The "?" is ink on gilt-light (8.19:1), the words
# ink on the page, and the link keeps a 44px tap target.
CSS = (
    ".guide-link{margin:-.5rem 0 1rem}"
    ".guide-link a{display:inline-flex;align-items:center;gap:.5rem;min-height:2.75rem;"
    "color:#1c2438;font-weight:600;text-decoration:none}"
    ".guide-link .t{text-decoration:underline;text-underline-offset:.2em}"
    ".guide-link a:focus-visible{outline:3px solid #1c2438;outline-offset:2px;"
    "box-shadow:0 0 0 5px #e0b84a;border-radius:.25rem}"
    ".guide-link .q{display:inline-flex;align-items:center;justify-content:center;"
    "width:1.5rem;height:1.5rem;border-radius:50%;background:#e0b84a;color:#1c2438;"
    "font-weight:700;line-height:1}"
    ".guide-link .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);"
    "white-space:nowrap}"
)


def help_link(section: str) -> str:
    """The link to one section, opened in a new tab so the page being filled in stays put."""
    topic = SECTIONS[section]  # KeyError on a section the guide does not have
    title = html.escape(f"Open the guide at “{topic}”", quote=True)
    return (f'<p class="guide-link"><a href="/guide#{section}" target="_blank" rel="noopener" '
            f'title="{title}"><span class="q" aria-hidden="true">?</span>'
            f'<span class="t">Help with this page</span><span class="sr"> (opens the guide in a new tab)</span></a></p>')


def guide_dirs(here: Path, *extra: Path) -> list[Path]:
    """Where the guide may be: an image's copy first, then the repository's."""
    dirs = [Path("/app/guide")]
    dirs += [p / "docs" / "user-guide" for p in here.parents]
    dirs += [p / "docs" / "user-guide" for p in extra]
    return dirs


def find(name: str, dirs: list[Path]) -> bytes | None:
    for d in dirs:
        p = d / name
        if p.is_file():
            return p.read_bytes()
    return None


# The guide is served with its own policy: it has inline style and nothing else.
GUIDE_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; "
             "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


_MISSING = (b"The guide is not in this copy of Bede. It is also in the Bede folder, "
            b"under docs/user-guide.", "text/plain; charset=utf-8", 404)


def response_for(path: str, dirs: list[Path]) -> tuple[bytes, str, int] | None:
    """(body, content type, status) for the guide or its PDF, None for any other path."""
    if path in ("/guide", "/guide/"):
        body = find(GUIDE_HTML, dirs)
        return (body, "text/html; charset=utf-8", 200) if body is not None else _MISSING
    if path in ("/" + GUIDE_PDF, "/guide.pdf"):
        body = find(GUIDE_PDF, dirs)
        return (body, "application/pdf", 200) if body is not None else _MISSING
    return None
