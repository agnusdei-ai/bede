"""The native installer windows fit the screen they open on.

The Mac installer window used to be a fixed 620 x 700 frame: on a 1280 x 720
display, or a Mac set to larger text, its bottom (with the Install button) fell
below the screen, and its one row of up to five buttons shrank their labels.
The Windows installer is Inno Setup's own wizard, which scales with Windows
display scaling when it is the modern style. Compiling the Swift and opening the
windows needs a Mac and Windows (the compile runs in
.github/workflows/macos-installer-ui.yml); these pin the configuration.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SWIFT = (ROOT / "packaging" / "macos" / "BedeInstallerApp.swift").read_text()


def test_the_mac_window_has_no_fixed_size():
    assert not re.search(r"\.frame\(width:\s*\d+,\s*height:\s*\d+\)\s*\n\s*\.onAppear", SWIFT)
    frame = re.search(r"\.frame\(minWidth: (\d+), idealWidth: (\d+), maxWidth: \.infinity,\s*"
                      r"minHeight: (\d+), idealHeight: (\d+), maxHeight: \.infinity\)", SWIFT)
    assert frame, "the installer view must size between a minimum and the screen"
    min_w, ideal_w, min_h, ideal_h = map(int, frame.groups())
    # 1280 x 720 leaves about 640 points of height under the menu bar and title.
    assert min_h <= 480 and min_w <= 560
    assert (ideal_w, ideal_h) == (620, 700)


def test_the_mac_window_is_resizable_down_to_its_minimum():
    assert ".windowResizability(.contentMinSize)" in SWIFT
    assert ".defaultSize(width: 620, height: 700)" in SWIFT


def test_the_mac_steps_scroll_and_the_buttons_stay_in_view():
    body = SWIFT.split("var body: some View {", 1)[1]
    scroll = body.index("ScrollView {")
    assert scroll < body.index("statusSection") < body.index("actionsSection")


def test_the_mac_buttons_take_two_rows_when_one_does_not_fit():
    actions = SWIFT.split("private var actionsSection: some View {", 1)[1].split("\n    }\n", 1)[0]
    assert "ViewThatFits(in: .horizontal)" in actions
    assert actions.count("toolButtons") == 2 and actions.count("mainButtons") == 2


def test_the_windows_wizards_scale_with_display_settings():
    for name in ("BedeSetup.iss", "BedeRelease.iss"):
        iss = (ROOT / "packaging" / "windows" / name).read_text()
        assert re.search(r"^WizardStyle=modern", iss, re.M), name
        # Resizable, so a person on a small screen or at 200% scaling can
        # make it fit; Inno Setup is DPI aware and scales its own controls.
        assert re.search(r"^WizardResizable=yes", iss, re.M), name
        assert not re.search(r"^WizardSizePercent=", iss, re.M), name
