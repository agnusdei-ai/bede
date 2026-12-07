"""The setup and backup guide that comes with every installation.

docs/user-guide/bede-setup-guide.html is the guide and Bede-Setup-Guide.pdf its
printable copy; every setup and backup page links to its own section through
scripts/user_guide/guide_help.py. These are one fact in several files, so each
agreement is checked here: the PDF is made from the current HTML, every section
a page links to exists, every page shows its link, the wizards serve the guide
locally, it is copied into both images and the operator bundle, and it reads
at 7:1 or better.
"""
from __future__ import annotations

import hashlib
import importlib
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUIDE_DIR = ROOT / "docs" / "user-guide"
HTML = GUIDE_DIR / "bede-setup-guide.html"
PDF = GUIDE_DIR / "Bede-Setup-Guide.pdf"

sys.path.insert(0, str(ROOT / "scripts" / "user_guide"))
import guide_help  # noqa: E402


def _guide_ids() -> set[str]:
    return set(re.findall(r'<h2 id="([a-z-]+)"', HTML.read_text()))


def test_the_pdf_is_made_from_the_current_guide():
    pypdf = pytest.importorskip("pypdf")
    subject = pypdf.PdfReader(str(PDF)).metadata.get("/Subject", "")
    digest = hashlib.sha256(HTML.read_bytes()).hexdigest()
    assert subject == f"source-sha256:{digest}", (
        "Bede-Setup-Guide.pdf is older than bede-setup-guide.html: run scripts/user_guide/build.sh")


def test_every_section_the_pages_can_link_to_is_in_the_guide_and_the_reverse():
    assert set(guide_help.SECTIONS) == _guide_ids()


def _setup_wizard():
    sys.path.insert(0, str(ROOT / "scripts" / "setup_wizard"))
    return importlib.import_module("wizard")


def _backup_wizard():
    pytest.importorskip("Crypto")
    here = ROOT / "scripts" / "backup_wizard"
    sys.path.insert(0, str(here))
    spec = importlib.util.spec_from_file_location("backup_wizard_page", here / "wizard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_setup_page_shows_its_own_help_link():
    wiz = _setup_wizard()
    for name, section in wiz.PAGE_HELP.items():
        assert section in guide_help.SECTIONS, name
    assert '/guide#setup"' in wiz.render_form()
    assert '/guide#setup"' in wiz.render_consent()
    assert '/guide#paused"' in wiz.render_supported()
    assert '/guide#tablets"' in wiz.render_connect()
    # The link sits under the heading, once.
    page = wiz.render_form()
    assert page.count('class="guide-link"') == 1
    assert page.index('class="bede-brand"') < page.index('class="guide-link"')


def test_every_backup_step_shows_its_own_help_link():
    wiz = _backup_wizard()
    for step, section in wiz.STEP_HELP.items():
        assert section in guide_help.SECTIONS
        assert f'/guide#{section}"' in wiz.page("t", "", step=step)
    assert '/guide#backup-problems"' in wiz.page("t", "", step=4, help="backup-problems")
    for literal in re.findall(r'help="([a-z-]+)"', (ROOT / "scripts" / "backup_wizard" / "wizard.py").read_text()):
        assert literal in guide_help.SECTIONS, literal


def test_an_unknown_section_is_refused_rather_than_linked():
    with pytest.raises(KeyError):
        guide_help.help_link("no-such-part")


def test_the_link_has_a_visible_name_a_tooltip_and_opens_beside_the_page():
    link = guide_help.help_link("backup-key")
    assert "Help with this page" in link
    assert 'title="Open the guide at “The recovery key”"' in link
    assert 'target="_blank" rel="noopener"' in link
    assert 'aria-hidden="true">?</span>' in link


def test_the_wizards_serve_the_guide_and_its_pdf_from_this_computer():
    dirs = guide_help.guide_dirs(ROOT / "scripts" / "setup_wizard")
    body, ctype, status = guide_help.response_for("/guide", dirs)
    assert status == 200 and ctype.startswith("text/html") and body == HTML.read_bytes()
    body, ctype, status = guide_help.response_for("/Bede-Setup-Guide.pdf", dirs)
    assert status == 200 and ctype == "application/pdf" and body == PDF.read_bytes()
    assert guide_help.response_for("/guide/../.env", dirs) is None
    assert guide_help.response_for("/guide", [Path("/nonexistent")])[2] == 404


def test_the_guide_asks_nobody_to_use_a_terminal():
    """Owner ruling 2026-12-07: the guide is for parents and school
    administrators, so no step in it is a command to type. Technical steps
    belong in docs/PRODUCTION_SETUP.md."""
    text = HTML.read_text()
    assert "<pre" not in text and "<code" not in text.replace("<code>http://</code>", "").replace("<code>/trust</code>", "")
    for word in ("python3", "campus_backup", "make restart", "terminal", "export ", "sudo", "docker compose"):
        assert word not in text, word


def test_the_guide_reaches_nothing_outside_this_computer():
    text = HTML.read_text()
    assert "<script" not in text.lower()
    outside = [u for u in re.findall(r'(?:href|src)="([^"]+)"', text)
               if not (u.startswith("#") or u.startswith("mailto:") or u == guide_help.GUIDE_PDF)]
    assert not outside, outside
    assert "@import" not in text and "url(" not in text


def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("fg, bg, where", [
    ("#1c2438", "#faf6ec", "guide text"),
    ("#4d4a42", "#faf6ec", "guide introduction"),
    ("#1c2438", "#eceef4", "guide tip"),
    ("#5e4708", "#fdf6e3", "guide warning"),
    ("#1c2438", "#f1e7d2", "guide code"),
])
def test_the_guide_reads_at_seven_to_one(fg, bg, where):
    text = HTML.read_text().lower()
    assert fg in text and bg in text, f"{where}: the guide no longer uses {fg} on {bg}"
    assert _ratio(fg, bg) >= 7


def test_the_help_mark_reads_at_seven_to_one():
    rule = re.search(r"\.guide-link \.q\{([^}]*)\}", guide_help.CSS).group(1)
    fg = re.search(r"(?<!-)color:(#[0-9a-f]{6})", rule).group(1)
    bg = re.search(r"background:(#[0-9a-f]{6})", rule).group(1)
    assert _ratio(fg, bg) >= 7


@pytest.mark.parametrize("dockerfile, helper", [
    ("scripts/setup_wizard/Dockerfile", "/app/guide_help.py"),
    ("scripts/backup_wizard/Dockerfile", "/app/scripts/user_guide/guide_help.py"),
])
def test_both_images_carry_the_guide_and_its_helper(dockerfile, helper):
    text = (ROOT / dockerfile).read_text()
    assert f"COPY scripts/user_guide/guide_help.py {helper}" in text
    assert "docs/user-guide/bede-setup-guide.html docs/user-guide/Bede-Setup-Guide.pdf /app/guide/" in text


def test_the_operator_bundle_carries_the_guide_beside_its_pdf():
    text = (ROOT / "packaging" / "build_operator_bundle.py").read_text()
    assert '"bede-setup-guide.html", out / "Open-Bede-Setup-Guide.html"' in text
    # The HTML links to the PDF by this name, so the copy must keep it.
    assert f'"Bede-Setup-Guide.pdf", out / "{guide_help.GUIDE_PDF}"' in text


def test_a_guide_only_change_runs_this_suite():
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text()
    line = next(ln for ln in workflow.splitlines() if "grep -qE" in ln)
    assert "docs/user-guide/" in line and "scripts/user_guide/" in line
