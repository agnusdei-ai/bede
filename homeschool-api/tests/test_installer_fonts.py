"""The setup wizard uses agnusdei.ai's and the Bede app's fonts: one fact in
three files, checked rather than trusted."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _norm(stack: str) -> list:
    return [f.strip().strip("'\"") for f in stack.split(",")]


def _site():
    css = (ROOT / "site" / "assets" / "site.css").read_text()
    body = re.search(r"\nbody\s*\{[^}]*?font-family:\s*([^;]+);", css).group(1)
    h1 = re.search(r"\nh1\s*\{[^}]*?font-family:\s*([^;]+);", css).group(1)
    return _norm(body), _norm(h1)


def test_the_site_and_the_app_agree():
    body, heading = _site()
    tw = (ROOT / "homeschool-tutor" / "tailwind.config.js").read_text()
    serif = re.search(r"serif:\s*\[([^\]]+)\]", tw).group(1)
    display = re.search(r"display:\s*\[([^\]]+)\]", tw).group(1)
    assert _norm(serif) == body and _norm(display) == heading


def test_the_installer_uses_the_same_fonts():
    body, heading = _site()
    wiz = (ROOT / "scripts" / "setup_wizard" / "wizard.py").read_text()
    wiz_body = re.search(r"\n\s*body\s*\{\s*font-family:\s*([^;]+);", wiz).group(1)
    wiz_heading = re.search(r"\n\s*h1, h2\s*\{\s*font-family:\s*([^;]+);", wiz).group(1)
    assert _norm(wiz_body) == body and _norm(wiz_heading) == heading
    # System fonts only: the installer downloads no font.
    assert "fonts.googleapis" not in wiz and "@font-face" not in wiz


def test_the_native_installer_windows_use_them_too():
    body, heading = _site()
    swift = (ROOT / "packaging" / "macos" / "BedeInstallerApp.swift").read_text()
    assert f'.custom("{body[0]}", size: 13, relativeTo: .body)' in swift
    assert '.custom("Palatino", size: 29)' in swift and "design: .serif" not in swift
    for iss in ("BedeSetup.iss", "BedeRelease.iss"):
        text = (ROOT / "packaging" / "windows" / iss).read_text()
        assert f"DialogFontName={body[0]}" in text, iss
        assert f"WelcomeFontName={heading[0]}" in text and f"TitleFontName={heading[0]}" in text, iss


def test_the_installer_draws_bede_as_the_site_does():
    css = (ROOT / "site" / "assets" / "site.css").read_text()
    gilt = re.search(r"--gilt:\s*(#[0-9a-fA-F]{6})", css).group(1).lower()
    site_rule = re.search(r"img\.bede-portrait\s*\{([^}]*)\}", css).group(1)
    assert "border-radius: 50%" in site_rule and "112px" in site_rule
    wiz = (ROOT / "scripts" / "setup_wizard" / "wizard.py").read_text()
    rule = re.search(r"\.bede-brand img \{([^}]*)\}", wiz).group(1)
    assert "border-radius: 50%" in rule and f"3px solid {gilt}" in rule
    assert "7rem" in rule and "clamp(" in rule and "aspect-ratio: 1" in rule   # 7rem = 112px, scaling
    swift = (ROOT / "packaging" / "macos" / "BedeInstallerApp.swift").read_text()
    assert ".clipShape(Circle())" in swift and "lineWidth: 3" in swift
