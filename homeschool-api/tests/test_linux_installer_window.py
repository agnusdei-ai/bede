"""The Linux package's window: simple questions, no commands, for a family or
teacher who does not know Linux. Docker, zenity and the browser are stand-ins."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHA = "a" * 40
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def _run(tmp_path, *args, place="At home", engine=True, adult=True, lang="en_US.UTF-8", start_fails=False, start_exit=1, volumes=""):
    package = tmp_path / "package"
    package.mkdir(exist_ok=True)
    (package / "RELEASE").write_text(SHA + "\n")
    (package / "ARCH").write_text("amd64\n")
    (package / "IMAGE_DIGESTS").write_text("x sha256:0\n")
    (package / "Caddyfile").write_text("# web server\n")
    (package / "start.sh").write_text(
        'echo "BEDE_PROGRESS|Starting Bede|working|x"\n' + (f"exit {start_exit}\n" if start_fails or start_exit != 1 else "echo ok > .env\n"))
    script = tmp_path / "bede-installer"
    script.write_text((ROOT / "packaging/linux/bede-installer").read_text()
                      .replace('source_dir="/opt/bede/standard"', f'source_dir="{package}"'))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    shown, opened, elevated = tmp_path / "shown", tmp_path / "opened", tmp_path / "elevated"
    stubs = {
        "uname": 'echo x86_64',
        "docker": (f'[ "$1" = info ] && exit {0 if engine else 1}\n'
                   'case "$*" in *adult_enrol_link*) echo "https://localhost/adult-enroll#ticket=abc";;'
                   f' "volume ls"*) echo "{volumes}";; esac'),
        "zenity": (f'echo "$@" >> "{shown}"\ncase "$1" in\n --list) echo "{place}";;\n --entry) echo north-1;;\n'
                   f' --question) exit {0 if adult else 1};;\n --progress) cat >> "{shown}";;\nesac'),
        "xdg-open": f'echo "$1" >> "{opened}"',
        "pkexec": f'echo "$@" >> "{elevated}"',
        "curl": "exit 0",
    }
    for name, body in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o755)
    env = {"PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin", "HOME": str(tmp_path / "home"),
           "DISPLAY": ":0", "LANG": lang}
    result = subprocess.run(["bash", str(script), *args], env=env, capture_output=True, text=True, timeout=60)
    read = lambda p: p.read_text() if p.exists() else ""
    return result, read(shown), read(opened), read(elevated)


def test_first_open_asks_one_plain_question_then_signs_in(tmp_path):
    result, shown, opened, elevated = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "Where will you use Bede?" in shown and "Starting Bede..." in shown
    assert opened.splitlines() == ["https://localhost/adult-enroll#ticket=abc", "https://localhost"]
    assert elevated == ""
    assert (tmp_path / "home/.local/share/Bede/Homeschool/local/bede-operator/.env").exists()


def test_the_web_server_can_read_its_settings_and_others_cannot_read_bedes_folder(tmp_path):
    """Every file was copied as private, and the web server, which has no power to
    read those, restarted for ever: Bede never opened from the .deb or .rpm."""
    for _ in range(2):  # set up, then opened again, which copies the files again
        result, _, _, _ = _run(tmp_path)
        assert result.returncode == 0, result.stderr
        target = tmp_path / "home/.local/share/Bede/Homeschool/local/bede-operator"
        assert (target / "Caddyfile").stat().st_mode & 0o777 == 0o644
        assert target.stat().st_mode & 0o777 == 0o700
        assert (target / "RELEASE").stat().st_mode & 0o077 == 0


def test_it_does_not_ask_again(tmp_path):
    _run(tmp_path)
    (tmp_path / "shown").unlink()
    result, shown, _, _ = _run(tmp_path)
    assert result.returncode == 0 and "Where will you use Bede?" not in shown


def test_opening_bede_again_does_not_redo_setup(tmp_path):
    _run(tmp_path)
    target = tmp_path / "home/.local/share/Bede/Homeschool/local/bede-operator"
    (target / "bede-root-ca.crt").write_text("ca")
    # Setup would fail now, as it does with no internet; opening must not need it.
    result, _, opened, _ = _run(tmp_path, start_fails=True)
    assert result.returncode == 0, result.stderr
    assert opened.splitlines()[-1] == "https://localhost"


def test_a_school_types_its_code_and_is_remembered(tmp_path):
    result, _, _, _ = _run(tmp_path, place="At a school")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "home/.local/share/Bede/Campus/north-1/bede-operator/.env").exists()


def test_the_questions_are_spanish_for_a_spanish_computer(tmp_path):
    _, shown, _, _ = _run(tmp_path, place="En casa", lang="es_MX.UTF-8")
    assert "¿Dónde va a usar Bede?" in shown


@pytest.mark.parametrize("adult", [True, False])
def test_help_signing_in_asks_whether_you_are_the_grown_up(tmp_path, adult):
    _run(tmp_path)
    (tmp_path / "opened").unlink()
    result, shown, opened, _ = _run(tmp_path, "--help-sign-in", adult=adult)
    assert result.returncode == 0 and "Is that you?" in shown
    assert ("adult-enroll#" in opened) is adult


def test_nothing_is_changed_on_the_computer_without_permission(tmp_path):
    result, shown, _, elevated = _run(tmp_path, engine=False, adult=False)
    assert result.returncode == 0 and "permission" in shown and elevated == ""


def test_a_failure_is_said_in_a_window(tmp_path):
    result, shown, opened, _ = _run(tmp_path, start_fails=True)
    assert result.returncode == 1 and "did not finish" in shown and opened == ""


@pytest.mark.parametrize("lang, words", [("en_US.UTF-8", "records were not changed"),
                                         ("es_MX.UTF-8", "No se cambiaron sus registros")])
def test_records_without_their_settings_are_explained_in_the_familys_language(tmp_path, lang, words):
    result, shown, opened, _ = _run(tmp_path, lang=lang, place="En casa" if lang.startswith("es") else "At home",
                                    start_exit=3)
    assert result.returncode == 1 and words in shown and "bede@agnusdei.ai" in shown and opened == ""


@pytest.mark.parametrize("lang, words", [("en_US.UTF-8", "cannot update the Bede on this computer"),
                                         ("es_MX.UTF-8", "no puede actualizar el Bede de esta computadora")])
def test_another_version_is_refused_in_plain_words_and_changes_nothing(tmp_path, lang, words):
    _run(tmp_path)
    release = tmp_path / "home/.local/share/Bede/Homeschool/local/bede-operator/RELEASE"
    release.write_text("b" * 40)
    result, shown, _, _ = _run(tmp_path, lang=lang)
    assert result.returncode == 1 and words in shown and "https://localhost" in shown
    assert release.read_text() == "b" * 40


@pytest.mark.parametrize("left", [None, ""])
def test_another_versions_unfinished_setup_is_replaced_and_continues(tmp_path, left):
    _run(tmp_path)
    target = tmp_path / "home/.local/share/Bede/Homeschool/local/bede-operator"
    (target / "RELEASE").write_text("b" * 40)
    (target / ".env").unlink()
    if left is not None:
        (target / ".env").write_text(left)
    result, shown, _, _ = _run(tmp_path)
    assert result.returncode == 0 and "different version" not in shown
    assert (target / "RELEASE").read_text().strip() == SHA and (target / ".env").read_text()


def test_another_versions_records_without_settings_are_left_as_they_are(tmp_path):
    _run(tmp_path)
    target = tmp_path / "home/.local/share/Bede/Homeschool/local/bede-operator"
    (target / "RELEASE").write_text("b" * 40)
    (target / ".env").unlink()
    result, shown, _, _ = _run(tmp_path, volumes="bede_homeschool_local_pgdata")
    assert result.returncode == 1 and "settings file is missing" in shown
    assert (target / "RELEASE").read_text() == "b" * 40


def test_the_menu_entries_open_no_terminal():
    build = (ROOT / "packaging/linux/build-native-packages.sh").read_text()
    assert "Terminal=true" not in build and build.count("Terminal=false") == 3
    assert "bede-installer --help-sign-in" in build
