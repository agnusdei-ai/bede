"""A family that installs with the Mac app gets a way to set up sign-in, and
the app opens on, and can start, the Bede the Mac already has.

The helper runs for real against stand-in `docker` and `open` commands; no
Docker, browser or dialog is used.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts" / "sign_in_help.sh"
SWIFT = (ROOT / "packaging" / "macos" / "BedeInstallerApp.swift").read_text()
LINK = "https://localhost/adult-enroll#ticket=secret-one-time"


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    pytest.importorskip("yaml")
    copy = tmp_path_factory.mktemp("checkout")
    for name in ("packaging", "scripts", "docs"):
        shutil.copytree(ROOT / name, copy / name)
    for name in ("docker-compose.yml", "Caddyfile", "bede-sign-in-help.command"):
        shutil.copy2(ROOT / name, copy / name)
    subprocess.run([sys.executable, str(copy / "packaging" / "build_operator_bundle.py")], check=True,
                   capture_output=True, env={**os.environ, "RELEASE_SHA": "a" * 40, "RELEASE_ARCH": "arm64"})
    return copy / "dist" / "bede-operator"


def _install(base: Path, where: str, env: str = "BEDE_PASSWORDLESS_SETUP=true\n") -> Path:
    folder = base / "Application Support" / "Bede" / where / "bede-operator"
    folder.mkdir(parents=True)
    for name in ("compose.yaml", "compose.lan.yaml", "RELEASE"):
        (folder / name).write_text("x\n")
    if env is not None:
        (folder / ".env").write_text(env)
    return folder


def _run(tmp_path, helper, *args, answer="", enrolled=False, down=False, too_old=False, broken=False, code=0,
         language="en_US.UTF-8"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    calls, opened, up = tmp_path / "calls", tmp_path / "opened", tmp_path / "up"
    if not down:
        up.touch()
    stubs = {
        "docker": f"""echo "$PWD|$*" >> "{calls}"
case "$*" in
  info*) echo 29.0.0; exit 0 ;;
  *"adult_enrol_link.py || exit 3"*) [ -f "{up}" ] || exit 1; exit {3 if too_old else 0} ;;
  *" up -d"*) {'exit 1' if broken else f'touch "{up}"; exit 0'} ;;
  {'*adult_enrol_link*' if too_old or broken else 'unused'}) exit 1 ;;
  *--if-needed) [ -f "{up}" ] || exit 1; {'exit 0' if enrolled else f'echo "{LINK}"'} ;;
  *adult_enrol_link) [ -f "{up}" ] || exit 1; echo "{LINK}" ;;
  *) exit 1 ;;
esac""",
        "open": f'echo "$1" >> "{opened}"',
        "sleep": "exit 0",
    }
    for name, script in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{script}\n")
        (bin_dir / name).chmod(0o755)
    done = subprocess.run(["bash", str(helper), *map(str, args)], input=answer, text=True,
                          capture_output=True, timeout=30,
                          env={"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "BEDE_NO_DIALOGS": "1", "BEDE_ENGINE_WAIT": "6",
                               "LANG": language})
    assert done.returncode == code, done.stderr
    assert "ticket=" not in done.stdout + done.stderr, "the one-time link must never be printed"
    return (calls.read_text() if calls.exists() else "",
            opened.read_text().split() if opened.exists() else [], done.stdout)


def test_the_bundle_carries_the_helper(bundle):
    assert (bundle / "scripts" / "sign_in_help.sh").read_bytes() == HELPER.read_bytes()
    assert (bundle / "bede-sign-in-help.command").is_file()


def test_the_family_install_gets_its_first_sign_in_page(tmp_path, bundle):
    folder = _install(tmp_path, "Homeschool/local")
    calls, opened, _ = _run(tmp_path, bundle / "scripts" / "sign_in_help.sh", "--first-time", folder)
    assert opened == [LINK]
    line = next(c for c in calls.splitlines() if "adult_enrol_link" in c)
    assert line.split("|")[0].endswith("Bede/Homeschool/local/bede-operator")
    assert "compose --project-name bede_homeschool_local --env-file .env -f compose.yaml exec" in line


def test_an_install_without_the_helper_is_helped_by_the_apps_own_copy(tmp_path, bundle):
    folder = _install(tmp_path, "Homeschool/local")
    assert not (folder / "scripts").exists()
    _, opened, _ = _run(tmp_path, bundle / "scripts" / "sign_in_help.sh", folder, answer="yes\n")
    assert opened == [LINK]


def test_a_no_changes_nothing(tmp_path):
    calls, opened, _ = _run(tmp_path, HELPER, _install(tmp_path, "Homeschool/local"), answer="no\n")
    assert calls == "" and opened == []


def test_the_double_click_file_works_in_the_bundle(tmp_path, bundle):
    folder = _install(tmp_path, "Homeschool/local")
    shutil.copytree(bundle / "scripts", folder / "scripts")
    shutil.copy2(bundle / "bede-sign-in-help.command", folder)
    calls, opened, _ = _run(tmp_path, folder / "bede-sign-in-help.command", answer="yes\n\n")
    assert opened == [LINK] and "bede_homeschool_local" in calls


def test_a_campus_on_the_private_network_uses_its_own_project_and_files(tmp_path):
    folder = _install(tmp_path, "Campus/north-hall", "BEDE_PASSWORDLESS_SETUP=true\nBEDE_LAN_ENABLED=true\n")
    calls, opened, _ = _run(tmp_path, HELPER, "--first-time", folder, down=True)
    assert opened == [LINK]
    used = [c for c in calls.splitlines() if "|compose" in c]
    assert all("--project-name bede_campus_north_hall --env-file .env -f compose.yaml -f compose.lan.yaml" in c
               for c in used)
    # Starting it again never builds or downloads anything.
    assert any(c.endswith("up -d --no-build --pull never") for c in used)


@pytest.mark.parametrize("env,enrolled", [
    ("BEDE_PASSWORDLESS_SETUP=true\n", True),        # sign-in already set up
    ("PARENT_PASSWORD=x\n", False),                  # an older install that signs in with a password
    (None, False),                                   # setup questions never finished
])
def test_first_time_opens_nothing_when_it_should_not(tmp_path, env, enrolled):
    folder = _install(tmp_path, "Homeschool/local", env)
    _, opened, said = _run(tmp_path, HELPER, "--first-time", folder, enrolled=enrolled)
    assert opened == [] and said == ""


@pytest.mark.parametrize("down", [False, True])
@pytest.mark.parametrize("language,words", [
    ("en_US.UTF-8", "this version is too old for this help. Write to bede@agnusdei.ai"),
    ("es_MX.UTF-8", "esta versión es demasiado antigua para esta ayuda. Escriba a bede@agnusdei.ai"),
])
def test_an_older_bede_is_told_to_update_without_a_wait(tmp_path, down, language, words):
    folder = _install(tmp_path, "Homeschool/local")
    calls, opened, said = _run(tmp_path, HELPER, folder, answer="yes\n", down=down, too_old=True, code=1,
                               language=language)
    assert opened == [] and words in said
    assert "Restart" not in said and "Reinicie" not in said
    # One try, or two when Bede first had to be started; never the 3 minutes.
    assert calls.count("-m scripts.adult_enrol_link") == (2 if down else 1)


def test_a_bede_that_never_starts_still_says_to_restart(tmp_path):
    folder = _install(tmp_path, "Homeschool/local")
    _, opened, said = _run(tmp_path, HELPER, folder, answer="yes\n", down=True, broken=True, code=1)
    assert opened == [] and "Restart your computer" in said


def test_the_app_offers_the_first_page_only_once_macos_trusts_bede():
    trust = SWIFT.split("func verifyBrowserTrust()", 1)[1].split("func revealCertificate", 1)[0]
    assert "if trusted { self.offerFirstSignIn() }" in trust
    assert SWIFT.count("self.offerFirstSignIn()") == 1
    offer = SWIFT.split("private func offerFirstSignIn()", 1)[1].split("\n    }\n", 1)[0]
    # A second link would cancel the page the first one opened.
    assert offer.index("guard !firstSignInOffered") < offer.index("helpSignIn(firstTime: true)")


def test_the_app_has_a_help_button_and_discards_the_helpers_output():
    assert 'Button("Help me sign in") { installer.helpSignIn() }' in SWIFT
    body = SWIFT.split("func helpSignIn(", 1)[1].split("private func offerFirstSignIn", 1)[0]
    assert 'appendingPathComponent("scripts/sign_in_help.sh")' in body
    assert "task.standardOutput = FileHandle.nullDevice" in body
    assert "task.standardError = FileHandle.nullDevice" in body


@pytest.mark.parametrize("language", ["en", "es"])
def test_the_recovery_page_names_the_apps_button(language):
    text = (ROOT / "homeschool-tutor" / "src" / "i18n" / "locales" / f"{language}.json").read_text()
    assert "Bede Installer" in json.loads(text)["adult"]["helpStep2"]
    assert "“Help me sign in”" in json.loads(text)["adult"]["helpStep2"]


def test_a_new_mac_opens_on_homeschool_with_campus_beside_it():
    assert "@Published var context: InstallContext = .homeschool" in SWIFT
    assert 'Picker("Install for", selection: $installer.context)' in SWIFT


def test_the_free_space_check_is_only_for_installing():
    assert "(check.diskGiB >= 30 || setUp) && check.memoryGiB >= 16 && validContext" in SWIFT


@pytest.mark.skipif(not shutil.which("swiftc"), reason="needs the Swift compiler")
def test_the_app_opens_on_the_installed_location(tmp_path):
    start = SWIFT.index("    nonisolated static func onlyInstalledCampus")
    function = SWIFT[start:SWIFT.index("\n    }\n", start) + 7]
    source = tmp_path / "main.swift"
    source.write_text("import Foundation\nenum App {\n" + function.replace("nonisolated ", "") + "}\n"
                      "for path in CommandLine.arguments.dropFirst() {\n"
                      '  print(App.onlyInstalledCampus(in: URL(fileURLWithPath: path)) ?? "homeschool")\n}\n')
    subprocess.run(["swiftc", "-o", str(tmp_path / "check"), str(source)], check=True, capture_output=True)
    macs = {
        "new": [],
        "family": [("Homeschool/local", True)],
        "campus": [("Campus/north-hall", True)],
        "both": [("Campus/north-hall", True), ("Homeschool/local", True)],
        "started-campus-by-mistake": [("Campus/north-hall", False)],
    }
    bases = []
    for name, installs in macs.items():
        for where, finished in installs:
            _install(tmp_path / name, where, "x=1\n" if finished else None)
        bases.append(str(tmp_path / name / "Application Support" / "Bede"))
    out = subprocess.run([str(tmp_path / "check"), *bases], check=True, capture_output=True, text=True).stdout
    assert out.split() == ["homeschool", "homeschool", "north-hall", "homeschool", "homeschool"]
