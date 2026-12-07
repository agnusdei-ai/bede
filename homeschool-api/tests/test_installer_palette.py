"""The installer pages wear agnusdei.ai's colours: ink navy for actions and
headings, vellum for the page, gilt for the portrait rim and focus, madder for
errors. One fact in several files (site/assets/site.css and every installer
surface), checked rather than trusted; the green the installers used to wear
must not come back."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = {
    "setup wizard": ROOT / "scripts" / "setup_wizard" / "wizard.py",
    "backup setup": ROOT / "scripts" / "backup_wizard" / "wizard.py",
    "tablet trust page": ROOT / "scripts" / "trust_service" / "trust_service.py",
}
SWIFT = ROOT / "packaging" / "macos" / "BedeInstallerApp.swift"
OLD_GREENS = ("#4b6555", "#24382e", "#2f4a35", "#2f6b3a", "#eef3ee", "#b9cbb9", "#2b4c7e")


def _token(name: str) -> str:
    css = (ROOT / "site" / "assets" / "site.css").read_text()
    return re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}});", css).group(1).lower()


@pytest.mark.parametrize("name, path", PAGES.items())
def test_the_main_buttons_are_the_sites_navy_on_vellum(name, path):
    text = path.read_text().lower()
    ink, vellum = _token("ink"), _token("vellum")
    buttons = re.findall(r"(?:button|\.button|\.btn)[^{]*\{([^}]*)\}", text)
    main = [b for b in buttons if re.search(r"background:\s*" + ink, b)]
    assert main, f"{name}: no button uses the site's ink ({ink})"
    assert any(re.search(r"color:\s*" + vellum, b) for b in main), f"{name}: button text is not vellum"
    assert re.search(r"background:\s*" + vellum, text), f"{name}: the page is not vellum"


# Error text is the site's madder darkened to reach 7:1 (WCAG AAA) on its
# panel; the site's own madder (#8c3b2e) reaches only 6.5:1 there.
DEEP_MADDER = "#6f2b20"


@pytest.mark.parametrize("name, path", PAGES.items())
def test_errors_use_madder_and_the_old_greens_are_gone(name, path):
    text = path.read_text().lower()
    assert DEEP_MADDER in text, f"{name}: errors are not deep madder"
    left = [c for c in OLD_GREENS if c in text]
    assert not left, f"{name} still uses {left}"


def test_the_portrait_rim_is_gilt_and_focus_is_a_navy_ring_with_a_gilt_halo():
    gilt, light, ink = _token("gilt"), _token("gilt-light"), _token("ink")
    for name in ("setup wizard", "backup setup"):
        text = PAGES[name].read_text().lower()
        assert gilt in text, name
        assert re.search(rf"outline:\s*3px solid {ink}", text) and light in text, name


# ── Visibility: every text colour pair reaches 7:1 (WCAG AAA) ───────────────

def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# (where, text colour, ground). Each pair must appear in its page.
TEXT_PAIRS = [
    ("backup setup", "#1c2438", "#faf6ec"),   # body and headings
    ("backup setup", "#faf6ec", "#1c2438"),   # button lettering
    ("backup setup", "#4d4a42", "#fffdf7"),   # quiet notes on a choice
    ("backup setup", "#1c2438", "#e0b84a"),   # the Suggested badge
    ("backup setup", "#1c2438", "#eceef4"),   # suggestion and watching panels
    ("backup setup", "#6f2b20", "#f8ece8"),   # errors
    ("backup setup", "#5e4708", "#fdf6e3"),   # warnings
    ("setup wizard", "#1c2438", "#faf6ec"),
    ("setup wizard", "#faf6ec", "#1c2438"),
    ("setup wizard", "#4d4a42", "#faf6ec"),   # hints
    ("setup wizard", "#6f2b20", "#f8ece8"),
    ("setup wizard", "#5e4708", "#faf6ec"),   # amber check line
    ("tablet trust page", "#1c2438", "#faf6ec"),
    ("tablet trust page", "#faf6ec", "#1c2438"),
    ("tablet trust page", "#6f2b20", "#f8ece8"),
]


@pytest.mark.parametrize("where, fg, bg", TEXT_PAIRS)
def test_text_reaches_seven_to_one(where, fg, bg):
    text = PAGES[where].read_text().lower()
    assert fg in text and bg in text, f"{where} no longer uses {fg} on {bg}; update this list"
    assert _ratio(fg, bg) >= 7, f"{where}: {fg} on {bg} is {_ratio(fg, bg):.2f}:1"


def test_the_quiet_colours_that_fell_short_are_gone():
    for name, path in PAGES.items():
        text = path.read_text().lower()
        for weak in ("#635f54", "#7a5a12", "opacity:.75"):
            assert weak not in text, f"{name} still uses {weak}"
    badge = re.search(r"\.badge\{[^}]*\}", PAGES["backup setup"].read_text().lower()).group(0)
    assert "#e0b84a" in badge and "#b8860b" not in badge


def _swift_rgb(name: str) -> str:
    m = re.search(rf"let {name} = Color\(red: ([\d.]+), green: ([\d.]+), blue: ([\d.]+)\)", SWIFT.read_text())
    return "#" + "".join(f"{round(float(v) * 255):02x}" for v in m.groups())


def test_the_mac_installer_window_uses_the_same_navy_and_vellum():
    assert _swift_rgb("ink") == _token("ink")
    assert _swift_rgb("vellum") == _token("vellum")
    swift = SWIFT.read_text()
    assert "let green" not in swift and ".tint(ink)" in swift


@pytest.mark.parametrize("name, path", PAGES.items())
def test_the_error_box_itself_reaches_seven_to_one(name, path):
    """Read the .error rule itself: a colour used elsewhere on the page must
    not stand in for the error box's own."""
    rule = re.search(r"\.error\s*\{([^}]*)\}", path.read_text().lower()).group(1)
    fg = re.search(r"(?<!-)color:\s*(#[0-9a-f]{6})", rule).group(1)
    bg = re.search(r"background:\s*(#[0-9a-f]{6})", rule).group(1)
    assert _ratio(fg, bg) >= 7, f"{name}: error text {fg} on {bg} is {_ratio(fg, bg):.2f}:1"
