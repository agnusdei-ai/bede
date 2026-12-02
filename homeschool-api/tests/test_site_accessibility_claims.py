"""`site/accessibility/index.html` makes claims about the site and the product.

An accessibility statement goes stale silently: a setting changes in the app,
a range moves, a page loses its footer link, and the public page keeps saying
what used to be true. Each claim the statement makes is held here against the
code that decides it, and the page is refused any wording that claims full
conformance, names an outside toolbar vendor, or loads an outside script.

What is enforced is agreement between the page and the code, never whether
the site actually meets WCAG; that takes people and tools, and the page says
what was and was not checked.
"""
import html
import json
import re
import sys
import typing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
sys.path.insert(0, str(ROOT / "homeschool-api"))

from models.schemas import SessionConfig  # noqa: E402

PAGE = (SITE / "accessibility/index.html").read_text(encoding="utf-8")
EARLY = (SITE / "assets/a11y-early.js").read_text(encoding="utf-8")
MENU = (SITE / "assets/a11y-menu.js").read_text(encoding="utf-8")
CSS = (SITE / "assets/a11y-menu.css").read_text(encoding="utf-8")
PRIVACY = (SITE / "privacy/index.html").read_text(encoding="utf-8")
TEXT_SCALE = (ROOT / "homeschool-tutor/src/hooks/useTextScale.ts").read_text(encoding="utf-8")
READING = (ROOT / "homeschool-tutor/src/utils/readingPresentation.ts").read_text(encoding="utf-8")

ALL_PAGES = sorted(p.relative_to(SITE).as_posix() for p in SITE.rglob("index.html"))


def _text(markup: str) -> str:
    markup = re.sub(r"<(script|style)\b.*?</\1>", " ", markup, flags=re.S)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))).strip()


TEXT = _text(PAGE)


def _section(anchor: str) -> str:
    start = PAGE.index(f'id="{anchor}"')
    nxt = PAGE.find("<h2 ", start + 1)
    return _text(PAGE[start: nxt if nxt > 0 else len(PAGE)])


@pytest.mark.parametrize("rel", ALL_PAGES)
def test_every_page_links_the_statement_and_carries_the_menu(rel):
    page = (SITE / rel).read_text(encoding="utf-8")
    footer = page[page.index("<footer"):]
    assert 'href="/accessibility/"' in footer, f"{rel}: no Accessibility link in the footer"
    # The menu's static fallback link sits right after the skip link, so it
    # is the second stop for a keyboard user.
    assert re.search(
        r'<a class="skip-link"[^>]*>Skip to content</a>\s*<div class="a11y-bar"><a class="a11y-trigger" href="/accessibility/">Accessibility</a></div>',
        page,
    ), f"{rel}: the Accessibility button is missing or not right after the skip link"
    head = page[: page.index("</head>")]
    assert '<script src="/assets/a11y-early.js"></script>' in head, f"{rel}: early-apply script missing"
    assert '<script src="/assets/a11y-menu.js" defer></script>' in head, f"{rel}: menu script missing"
    assert '<link rel="stylesheet" href="/assets/a11y-menu.css" />' in head, f"{rel}: menu styles missing"
    # Same-origin scripts only: the site's CSP has script-src 'self'.
    for src in re.findall(r'<script\b[^>]*\bsrc="([^"]+)"', page):
        assert src.startswith("/assets/"), f"{rel}: outside script {src}"


def test_the_statement_page_is_published_and_listed():
    sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    llms = (SITE / "llms.txt").read_text(encoding="utf-8")
    assert "<loc>https://agnusdei.ai/accessibility/</loc>" in sitemap
    assert "(https://agnusdei.ai/accessibility/)" in llms
    assert 'aria-current="page">Accessibility</a>' in PAGE


def test_it_aims_for_wcag_22_aa_and_claims_no_conformance():
    standard = _section("standard")
    assert "WCAG) 2.2 at Level AA" in standard and "aim" in standard
    assert "we do not claim" in standard
    assert "has not yet tested" in standard  # the screen reader test is owed, and said so
    for claim in ["compliant", "fully accessible", "100% accessible", "conforms to",
                  "is conformant", "complies with", "certified", "ADA compliant"]:
        assert claim.lower() not in TEXT.lower(), f"the statement must not claim: {claim}"
    assert "2026-12-02" in TEXT


def _ts_list(source: str, name: str) -> list[float]:
    body = re.search(rf"{name}\s*=\s*\[([^\]]*)\]", source).group(1)
    return [float(x) for x in re.findall(r"[\d.]+", body)]


def test_bedes_text_size_range_is_the_apps():
    steps = _ts_list(TEXT_SCALE, "TEXT_SCALE_STEPS")
    claim = re.search(r"from ([\d.]+)% to (\d+)%", _section("inside-bede"))
    assert claim, "the statement no longer states Bede's text-size range"
    assert (float(claim.group(1)), float(claim.group(2))) == (min(steps), max(steps))


def test_the_site_menus_text_size_range_is_the_scripts():
    early, menu = _ts_list(EARLY, "SCALES"), _ts_list(MENU, "SCALES")
    assert early == menu, "a11y-early.js and a11y-menu.js disagree on the text sizes"
    claim = re.search(r"Text size\s*,\s*from (\d+)% up to (\d+)%", _section("menu"))
    assert claim and (float(claim.group(1)), float(claim.group(2))) == (min(menu), max(menu))


def test_bedes_spacing_settings_are_the_sessionconfig_fields():
    inside = _section("inside-bede")
    for field in ("letter_spacing", "line_spacing"):
        values = typing.get_args(SessionConfig.model_fields[field].annotation)
        named = ", ".join(v.capitalize() for v in values)
        assert f"({named})" in inside, f"{field} options on the page are not {values}"


def _ts_value(block: str, key: str, prop: str) -> str:
    entry = re.search(rf"{key}:\s*\{{[^}}]*{prop}:\s*'([^']+)'", block) if prop else re.search(rf"{key}:\s*'([^']+)'", block)
    return entry.group(1)


def test_the_menus_spacing_is_the_apps_wider_and_relaxed_setting():
    letter = READING[READING.index("const LETTER"):]
    line = READING[READING.index("const LINE"):]
    assert f"letter-spacing: {_ts_value(letter, 'wider', 'letterSpacing')} !important" in CSS
    assert f"word-spacing: {_ts_value(letter, 'wider', 'wordSpacing')} !important" in CSS
    assert f"line-height: {_ts_value(line, 'relaxed', None)} !important" in CSS


def test_the_refusals_the_product_documents_are_stated():
    inside, menu = _section("inside-bede"), _section("menu")
    assert "never names, guesses at, or hints at a diagnosis" in inside
    assert "no special “dyslexia font”" in menu
    assert "no setting named after a condition" in menu


OVERLAY_VENDORS = ["accessibe", "accesswidget", "userway", "audioeye", "equalweb",
                   "cookieyes", "accessiyes", "recite me", "max access", "allyable"]


def test_no_overlay_vendor_is_named_in_text_or_loaded_anywhere():
    for vendor in OVERLAY_VENDORS:
        assert vendor not in TEXT.lower(), f"the statement's text names {vendor}"
    for rel in ALL_PAGES:
        page = (SITE / rel).read_text(encoding="utf-8").lower()
        for src in re.findall(r'<(?:script|link|iframe)\b[^>]*\b(?:src|href)="([^"]+)"', page):
            assert not any(v.replace(" ", "") in src for v in OVERLAY_VENDORS), f"{rel} loads {src}"


def test_the_menu_scripts_call_nowhere():
    for name, src in (("a11y-early.js", EARLY), ("a11y-menu.js", MENU)):
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", src, flags=re.S)
        for forbidden in ["http:", "https:", "fetch(", "XMLHttpRequest", "sendBeacon", "import(",
                          "WebSocket", "document.cookie", "sessionStorage", ".src ="]:
            assert forbidden not in code, f"{name} contains {forbidden}"


def test_the_one_storage_key_is_the_same_everywhere_and_disclosed():
    keys = {re.search(r'var KEY = "([^"]+)"', src).group(1) for src in (EARLY, MENU)}
    assert keys == {"bede-site-a11y"}
    row = re.search(r'<tr id="accessibility-menu-storage">(.*?)</tr>', PRIVACY, flags=re.S)
    assert row, "the privacy page has no row for the accessibility menu's storage"
    assert "<code>bede-site-a11y</code>" in row.group(1) and "localStorage" in row.group(1)
    assert "Never sent" in row.group(1)
    assert "<code>bede-site-a11y</code>" in PAGE


def test_the_contrast_ratio_stated_is_the_one_the_css_produces():
    def lum(hexcolor):
        c = [int(hexcolor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def ratio(a, b):
        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    ink = re.search(r"color: (#[0-9a-f]{6}) !important;\n  border-color", CSS).group(1)
    link = re.search(r"html\.a11y-contrast body a \* \{ color: (#[0-9a-f]{6}) !important; \}", CSS).group(1)
    assert ratio(ink, "#ffffff") >= 7 and ratio(link, "#ffffff") >= 7
    assert round(ratio(ink, "#ffffff")) == 18, "the page says 'about 18 to 1'"
    assert "about 18 to 1" in _section("menu")


def test_the_new_files_are_in_the_change_filter():
    workflow = (ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8")
    line = next(l for l in workflow.splitlines() if "grep -qE" in l and "site/index" in l)
    for needle in ["site/accessibility/", "site/assets/a11y-", "site/faq/", "site/pilot/",
                   "site/inquire/", "site/research/", "site/survey/", "site/educators/",
                   "site/feedback/", "site/trackers/"]:
        assert needle in line, f"change filter is missing {needle}"
