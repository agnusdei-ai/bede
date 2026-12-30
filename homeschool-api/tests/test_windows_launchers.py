"""Windows has no batch files: a family gets one window, never a command.

The PowerShell logic is run for real when `pwsh` is present (CI sets
BEDE_REQUIRE_PWSH); the window itself is built on a Windows runner by
build-windows-installer.yml's `-SelfTest`.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONTROL = ROOT / "packaging" / "windows" / "BedeControl.ps1"
LAUNCHERS = [CONTROL, ROOT / "packaging" / "windows" / "Setup-Bede.ps1",
             ROOT / "packaging" / "bundle" / "Install-Bede.ps1"]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def test_no_batch_files():
    found = [p for p in ROOT.rglob("*")
             if p.suffix.lower() in {".bat", ".cmd"} and "node_modules" not in p.parts]
    assert not found, found


@pytest.mark.parametrize("path", LAUNCHERS, ids=lambda p: p.name)
def test_windows_powershell_can_read_the_accents(path):
    """PowerShell 5.1 reads a script without a byte order mark as ANSI."""
    raw = path.read_bytes()
    assert raw.isascii() or raw.startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("path", LAUNCHERS, ids=lambda p: p.name)
def test_nothing_is_asked_at_a_console(path):
    assert not re.search(r"\bRead-Host\b|\bcmd(\.exe)? /c\b", _text(path))


def test_every_wording_exists_in_both_languages():
    block = _text(CONTROL).split("$BedeText = @{", 1)[1].split("function Get-BedeLanguage", 1)[0]
    english, spanish = block.split("    es = @{", 1)
    keys = lambda part: set(re.findall(r"^ {8}(\w+)\s*=", part, re.M))
    assert keys(english) and keys(english) == keys(spanish)
    assert set(re.findall(r"\$T\.(\w+)", _text(CONTROL))) <= keys(english)


@pytest.mark.parametrize("name", ["BedeSetup.iss", "BedeRelease.iss"])
def test_installers_open_the_window_with_no_console(name):
    iss = (ROOT / "packaging" / "windows" / name).read_text()
    assert 'Source: "BedeControl.ps1"' in iss
    shortcuts = [line for line in iss.splitlines() if 'Filename: "powershell.exe"' in line]
    assert any("-Action SignInHelp" in line for line in shortcuts)
    for line in shortcuts:
        assert "-WindowStyle Hidden" in line and "BedeControl.ps1" in line, line
    run = iss.split("[Run]", 1)[1]
    assert "IconFilename" not in run  # Inno rejects it there


def test_the_sign_in_link_is_never_logged():
    body = _text(CONTROL).split("function Invoke-Hidden", 1)[1].split("function Invoke-BedeCompose", 1)[0]
    logged = [line for line in body.splitlines() if "Write-BedeLog" in line]
    assert logged and not any("$out" in line for line in logged)


@pytest.fixture
def pwsh():
    found = shutil.which("pwsh")
    if not found:
        if os.environ.get("BEDE_REQUIRE_PWSH"):
            pytest.fail("pwsh is required here")
        pytest.skip("pwsh is not installed")
    return found


def test_the_window_logic_under_powershell(pwsh, tmp_path):
    region = _text(CONTROL).split("#region bede-logic", 1)[1].split("#endregion bede-logic", 1)[0]
    source = tmp_path / "Bede" / "app"
    campus = tmp_path / "Bede" / "Campus" / "north-1" / "bede-operator"
    for folder in (source, campus):
        folder.mkdir(parents=True)
    (source / "docker-compose.yml").write_text("services: {}\n")
    (campus / "compose.yaml").write_text("services: {}\n")
    (campus / ".env").write_text("BEDE_LAN_ENABLED=true\n")
    script = tmp_path / "run.ps1"
    script.write_text(region + f"""
$found = Find-BedeInstall -LocalAppData '{tmp_path}'
@{{
  kind = $found.Kind; project = $found.Project; compose = ($found.Compose -join ' ')
  named = (Find-BedeInstall -Folder '{source}').Kind
  none = ($null -eq (Find-BedeInstall -Folder '{tmp_path}'))
  link = (Get-EnrolLink -Output @('noise', 'https://localhost/adult-enroll#ticket=abc'))
  spaced = (ConvertTo-BedeArgument 'C:\\Users\\A B:/repo')
  es = (Get-BedeLanguage 'es-MX'); en = (Get-BedeLanguage 'fr-FR')
}} | ConvertTo-Json
""", encoding="utf-8-sig")
    out = subprocess.run([pwsh, "-NoProfile", "-File", str(script)], capture_output=True, text=True, check=True)
    result = json.loads(out.stdout)
    # A set-up installation wins over one that only has its files.
    assert (result["kind"], result["project"]) == ("release", "bede_campus_north_1")
    assert result["compose"] == "compose --env-file .env -f compose.yaml -f compose.lan.yaml"
    assert result["named"] == "source" and result["none"] is True
    assert result["link"] == "https://localhost/adult-enroll#ticket=abc"
    assert result["spaced"] == '"C:\\Users\\A B:/repo"'
    assert (result["es"], result["en"]) == ("es", "en")


def test_a_downloaded_installer_is_checked_before_it_runs():
    script = _text(ROOT / "packaging" / "windows" / "Setup-Bede.ps1")
    downloads = [m.start() for m in re.finditer(r"Invoke-WebRequest -Uri \$\w+InstallerUrl", script)]
    assert len(downloads) == 1  # Ollama; the engine comes inside the installer
    for start in downloads:
        block = script[start:script.index("Start-Process -FilePath $installerPath", start)]
        assert "Assert-SignedBy $installerPath" in block


def test_a_downloaded_mac_app_is_checked_before_it_is_installed():
    script = _text(ROOT / "packaging" / "unix" / "install.sh")
    copies = [line for line in script.splitlines() if line.strip().startswith("cp -R") and "/Applications/" in line]
    assert len(copies) == 1  # Ollama; Docker Desktop is no longer installed
    for copy in copies:
        app = copy.split('"')[1]
        assert f'require_signed_app "{app}"' in script[:script.index(copy)]
