"""The Mac installer window is readable in macOS Dark Mode.

The window paints a fixed light cream background. It used the system's adaptive
text colours (.primary, .secondary), which turn near-white in Dark Mode, so a
customer on a Dark Mode Mac saw almost nothing on the first screen (measured
1.07:1 and 2.35:1 against cream; WCAG AA body text needs 4.5:1). Every colour
is now set explicitly and the window is held to the light appearance. Opening
the window needs a Mac (the compile runs in .github/workflows/macos-installer-ui.yml);
these pin the configuration and the contrast of the palette.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SWIFT = (ROOT / "packaging" / "macos" / "BedeInstallerApp.swift").read_text()
VIEW = SWIFT.split("struct InstallerView: View {", 1)[1].split("@main", 1)[0]


def _channel(c: float) -> float:
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(rgb):
    r, g, b = (_channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _color(name):
    m = re.search(rf"private let {name} = Color\(red: ([\d.]+), green: ([\d.]+), blue: ([\d.]+)\)", VIEW)
    assert m, f"{name} must be a fixed colour"
    return tuple(float(v) for v in m.groups())


def test_no_text_uses_an_adaptive_system_colour():
    assert not re.search(r"\.(?:secondary|primary)\b", VIEW), (
        "adaptive .primary/.secondary turn near-white in Dark Mode on the fixed cream window")


def test_the_window_is_held_to_the_light_appearance():
    assert ".preferredColorScheme(.light)" in VIEW
    assert ".background(cream)" in VIEW


def test_every_text_colour_meets_wcag_aa_on_its_background():
    cream, green, soft, gold = (_color(n) for n in ("cream", "green", "softGreen", "gold"))
    assert _ratio(green, cream) >= 4.5       # body text
    assert _ratio(soft, cream) >= 4.5        # secondary text and captions
    assert _ratio(gold, green) >= 4.5        # the gold title on the dark-green band
    assert _ratio(cream, green) >= 4.5       # the subtitle on the band
