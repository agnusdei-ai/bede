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


@pytest.mark.parametrize("name, path", PAGES.items())
def test_errors_use_madder_and_the_old_greens_are_gone(name, path):
    text = path.read_text().lower()
    assert _token("madder") in text, f"{name}: errors are not madder"
    left = [c for c in OLD_GREENS if c in text]
    assert not left, f"{name} still uses {left}"


def test_the_portrait_rim_and_focus_are_gilt():
    gilt = _token("gilt")
    for name in ("setup wizard", "backup setup"):
        assert gilt in PAGES[name].read_text().lower(), name


def _swift_rgb(name: str) -> str:
    m = re.search(rf"let {name} = Color\(red: ([\d.]+), green: ([\d.]+), blue: ([\d.]+)\)", SWIFT.read_text())
    return "#" + "".join(f"{round(float(v) * 255):02x}" for v in m.groups())


def test_the_mac_installer_window_uses_the_same_navy_and_vellum():
    assert _swift_rgb("ink") == _token("ink")
    assert _swift_rgb("vellum") == _token("vellum")
    swift = SWIFT.read_text()
    assert "let green" not in swift and ".tint(ink)" in swift
