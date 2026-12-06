"""Installer choices for Practice Coach and Curriculum Intelligence (issue #763).

Practice Coach is on by default and Curriculum Intelligence is off. Both are
asked together by the browser wizard and by setup.sh, and each is written to
.env only when it differs from that default. These tests run the real wizard
code and the real setup.sh, construct Settings from what they write, and
drive the real practice router to show that "off" means its routes refuse.
"""
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import config as config_module
from core.config import Settings, settings
from core.deps import require_auth, require_educator, require_parent, require_practice_coach_enabled
from core.security import create_access_token
from routers import practice as practice_router
from services.curriculum import flag as curriculum_flag
from tests.test_wizard_and_api_agree_on_credentials import _wizard_fields

ROOT = Path(__file__).resolve().parents[2]
_WIZARD = ROOT / "scripts" / "setup_wizard" / "wizard.py"


def _load_wizard():
    spec = importlib.util.spec_from_file_location("bede_setup_wizard_features", _WIZARD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wizard = _load_wizard()

COMBOS = [("yes", "no"), ("yes", "yes"), ("no", "no"), ("no", "yes")]  # (coach, curriculum)


def _parse(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


def _settings_from(env: dict) -> Settings:
    kwargs = {k.lower(): v for k, v in env.items() if k.lower() in Settings.model_fields}
    return Settings(**kwargs)


def _flag_from(env: dict, monkeypatch) -> bool:
    if "CURRICULUM_ENGINE_ENABLED" in env:
        monkeypatch.setenv("CURRICULUM_ENGINE_ENABLED", env["CURRICULUM_ENGINE_ENABLED"])
    else:
        monkeypatch.delenv("CURRICULUM_ENGINE_ENABLED", raising=False)
    return curriculum_flag.curriculum_engine_enabled()


# ── Defaults ─────────────────────────────────────────────────────────────

def test_code_defaults_are_coach_on_curriculum_off():
    assert Settings.model_fields["practice_coach_enabled"].default is True
    assert Settings.model_fields["curriculum_engine_enabled"].default is False


def test_a_default_wizard_install_writes_neither_line_and_means_coach_on_curriculum_off(monkeypatch):
    fields = _wizard_fields()
    assert wizard.validate(fields) == ""
    env = _parse(wizard.build_env_file(fields))
    assert "PRACTICE_COACH_ENABLED" not in env
    assert "CURRICULUM_ENGINE_ENABLED" not in env
    built = _settings_from(env)
    assert built.practice_coach_enabled is True
    assert built.curriculum_engine_enabled is False
    assert _flag_from(env, monkeypatch) is False


def test_the_form_preselects_coach_on_and_curriculum_off():
    page = wizard.render_form()
    assert 'name="practice_coach" value="yes" checked' in page
    assert 'name="curriculum" value="no" checked' in page
    assert 'name="practice_coach" value="no" checked' not in page
    assert 'name="curriculum" value="yes" checked' not in page


# ── All four explicit combinations ───────────────────────────────────────

@pytest.mark.parametrize("coach,curriculum", COMBOS)
def test_every_combination_reaches_settings_and_the_flag(coach, curriculum, monkeypatch):
    fields = _wizard_fields(practice_coach=coach, curriculum=curriculum)
    assert wizard.validate(fields) == ""
    env = _parse(wizard.build_env_file(fields))
    assert ("PRACTICE_COACH_ENABLED" in env) == (coach == "no")
    assert ("CURRICULUM_ENGINE_ENABLED" in env) == (curriculum == "yes")
    built = _settings_from(env)
    assert built.practice_coach_enabled is (coach == "yes")
    assert built.curriculum_engine_enabled is (curriculum == "yes")
    assert _flag_from(env, monkeypatch) is (curriculum == "yes")


# ── Persistence: running setup again keeps explicit choices ──────────────

@pytest.mark.parametrize("coach,curriculum", COMBOS)
def test_rerunning_the_wizard_starts_from_the_existing_choices(coach, curriculum, tmp_path):
    first = wizard.build_env_file(_wizard_fields(practice_coach=coach, curriculum=curriculum))
    env_path = tmp_path / ".env"
    env_path.write_text(first)
    remembered = wizard.existing_choices(str(env_path))
    assert remembered.get("practice_coach", "yes") == coach
    assert remembered.get("curriculum", "no") == curriculum
    page = wizard.render_form(values=remembered)
    assert f'name="practice_coach" value="{coach}" checked' in page
    assert f'name="curriculum" value="{curriculum}" checked' in page
    # Submitting the prefilled form unchanged writes the same choices again.
    again = _parse(wizard.build_env_file(_wizard_fields(**remembered)))
    assert again.get("PRACTICE_COACH_ENABLED") == _parse(first).get("PRACTICE_COACH_ENABLED")
    assert again.get("CURRICULUM_ENGINE_ENABLED") == _parse(first).get("CURRICULUM_ENGINE_ENABLED")


def test_hand_written_values_are_read_back_honestly(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("PRACTICE_COACH_ENABLED=False\nCURRICULUM_ENGINE_ENABLED=ON\nRETAIN_MASTERY_PROFILES=false\n")
    assert wizard.existing_choices(str(env_path)) == {
        "practice_coach": "no", "curriculum": "yes", "keep_mastery": "no",
    }


def test_no_existing_env_means_defaults(tmp_path):
    assert wizard.existing_choices(str(tmp_path / "missing.env")) == {}


# ── Fail closed ──────────────────────────────────────────────────────────

def test_an_unrecognised_existing_value_reads_as_off(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("PRACTICE_COACH_ENABLED=maybe\nCURRICULUM_ENGINE_ENABLED=t\n")
    assert wizard.existing_choices(str(env_path)) == {"practice_coach": "no", "curriculum": "no"}


@pytest.mark.parametrize("field,value", [("practice_coach", "maybe"), ("curriculum", "true")])
def test_the_wizard_refuses_a_choice_it_does_not_offer(field, value):
    assert wizard.validate(_wizard_fields(**{field: value}))


@pytest.mark.parametrize("value", ["maybe", "ture", "t", "y", "enabled"])
def test_a_misspelled_curriculum_value_stops_boot_instead_of_meaning_off(value):
    with pytest.raises(Exception):
        Settings(curriculum_engine_enabled=value)


def test_settings_and_the_curriculum_flag_read_every_accepted_word_the_same(monkeypatch):
    assert config_module.CURRICULUM_FLAG_TRUE_VALUES == curriculum_flag._TRUE_VALUES
    for word in config_module.CURRICULUM_FLAG_TRUE_VALUES | config_module.CURRICULUM_FLAG_FALSE_VALUES:
        for spelled in (word, word.upper()):
            monkeypatch.setenv("CURRICULUM_ENGINE_ENABLED", spelled)
            assert Settings(curriculum_engine_enabled=spelled).curriculum_engine_enabled is \
                curriculum_flag.curriculum_engine_enabled(), spelled


def test_an_unparseable_coach_value_stops_boot():
    with pytest.raises(Exception):
        Settings(practice_coach_enabled="maybe")


# ── No duplicate controls ────────────────────────────────────────────────

def test_each_choice_is_one_radio_pair_on_the_form():
    page = wizard.render_form()
    assert page.count('name="practice_coach"') == 2
    assert page.count('name="curriculum"') == 2
    # The essentials (password, PIN, activation code) come first; optional
    # features wait under "More options", which most families skip.
    more = page.index('id="more-options"')
    assert page.index('name="parent_password"') < more < page.index('name="practice_coach"') < page.index('name="curriculum"')


def test_each_setting_is_passed_and_documented_exactly_once():
    compose = (ROOT / "docker-compose.yml").read_text()
    for name in ("PRACTICE_COACH_ENABLED", "CURRICULUM_ENGINE_ENABLED"):
        assert compose.count(f"- {name}=") == 1, name
        for example in (ROOT / ".env.example", ROOT / "homeschool-api" / ".env.example"):
            assert example.read_text().count(f"# {name}=") == 1, (example, name)


# ── setup.sh, the terminal installer ─────────────────────────────────────

# provider 1, api key, voice (skipped), local db (default), parent password, child pin, licence
_ANSWERS = "1\nsk-ant-test\n\n\nparentpass123\n805274199\nlicense-value\n"


@pytest.fixture
def sandbox(tmp_path):
    shutil.copy(ROOT / "setup.sh", tmp_path / "setup.sh")
    (tmp_path / "homeschool-api" / "data").mkdir(parents=True)
    shutil.copy(ROOT / "homeschool-api" / "data" / "consent_notice.txt",
                tmp_path / "homeschool-api" / "data" / "consent_notice.txt")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ("docker", "curl"):
        (stubs / name).write_text("#!/bin/sh\nexit 0\n")
        (stubs / name).chmod(0o755)
    return tmp_path


def _run_setup(sandbox, stdin):
    env = {**os.environ, "PATH": f"{sandbox / 'stubs'}:{os.environ['PATH']}"}
    result = subprocess.run(
        ["bash", "setup.sh", "--accept-consent-notice"],
        cwd=sandbox, input=stdin, text=True, capture_output=True, env=env, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return _parse((sandbox / ".env").read_text()), result.stdout


def test_setup_sh_defaults_when_the_questions_are_skipped(sandbox):
    env, out = _run_setup(sandbox, _ANSWERS)
    assert "Practice Coach" in out and "Curriculum Intelligence" in out
    assert "PRACTICE_COACH_ENABLED" not in env
    assert "CURRICULUM_ENGINE_ENABLED" not in env


@pytest.mark.parametrize("coach,curriculum", COMBOS)
def test_setup_sh_every_combination(sandbox, coach, curriculum):
    env, _ = _run_setup(sandbox, _ANSWERS + f"{coach[0]}\n{curriculum[0]}\n")
    assert env.get("PRACTICE_COACH_ENABLED") == ("false" if coach == "no" else None)
    assert env.get("CURRICULUM_ENGINE_ENABLED") == ("true" if curriculum == "yes" else None)
    built = _settings_from(env | {"PRODUCTION": "false"})
    assert built.practice_coach_enabled is (coach == "yes")
    assert built.curriculum_engine_enabled is (curriculum == "yes")


def test_setup_sh_rerun_keeps_the_previous_choices_on_enter(sandbox):
    _run_setup(sandbox, _ANSWERS + "n\ny\n")
    # Overwrite the existing .env, pressing Enter at both feature questions.
    env, _ = _run_setup(sandbox, "y\n" + _ANSWERS + "\n\n")
    assert env.get("PRACTICE_COACH_ENABLED") == "false"
    assert env.get("CURRICULUM_ENGINE_ENABLED") == "true"


def test_setup_sh_keeping_the_existing_env_changes_nothing(sandbox):
    _run_setup(sandbox, _ANSWERS + "n\ny\n")
    before = (sandbox / ".env").read_text()
    env_vars = {**os.environ, "PATH": f"{sandbox / 'stubs'}:{os.environ['PATH']}"}
    subprocess.run(["bash", "setup.sh", "--accept-consent-notice"], cwd=sandbox, input="n\n",
                   text=True, capture_output=True, env=env_vars, timeout=60, check=True)
    assert (sandbox / ".env").read_text() == before


# ── The routes honour the switch ─────────────────────────────────────────

AUTH = {"role": "parent", "sub": "parent"}


@pytest.fixture
def http():
    app = FastAPI()
    app.include_router(practice_router.status_router)
    app.include_router(practice_router.router)
    app.dependency_overrides[require_parent] = lambda: AUTH
    app.dependency_overrides[require_educator] = lambda: {"role": "educator", "sub": "t"}
    app.dependency_overrides[require_auth] = lambda: AUTH
    with TestClient(app) as client:
        yield client


def _bearer():
    return {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}


def test_every_practice_route_carries_the_switch():
    for route in practice_router.router.routes:
        calls = [d.call for d in route.dependant.dependencies]
        assert require_practice_coach_enabled in calls, route.path


def test_routes_answer_when_coach_is_on(http, monkeypatch):
    monkeypatch.setattr(settings, "practice_coach_enabled", True)
    assert http.get("/practice/packs", headers=_bearer()).status_code == 200
    assert http.get("/practice/status", headers=_bearer()).json() == {"enabled": True}


@pytest.mark.parametrize("method,path", [
    ("get", "/practice/packs"),
    ("get", "/practice/quiz-options"),
    ("get", "/practice/educator/quiz-options"),
    ("get", "/practice/Alice/delivery"),
    ("post", "/practice/Alice/assessments"),
    ("post", "/practice/educator/teacher-quiz/review"),
    ("get", "/practice/demo/packs"),
])
def test_routes_refuse_when_coach_is_off(http, monkeypatch, method, path):
    monkeypatch.setattr(settings, "practice_coach_enabled", False)
    resp = getattr(http, method)(path, headers=_bearer(), **({"json": {}} if method == "post" else {}))
    assert resp.status_code == 403
    assert resp.json()["detail"] == "practice_coach_disabled"


def test_status_reports_off(http, monkeypatch):
    monkeypatch.setattr(settings, "practice_coach_enabled", False)
    assert http.get("/practice/status", headers=_bearer()).json() == {"enabled": False}


def test_the_switch_is_not_readable_without_signing_in(http, monkeypatch):
    monkeypatch.setattr(settings, "practice_coach_enabled", False)
    bad = http.get("/practice/packs", headers={"Authorization": "Bearer not-a-token"})
    assert bad.status_code == 401
    missing = http.get("/practice/packs")
    assert missing.status_code == 401
    assert "practice_coach_disabled" not in missing.text


# ── Bede's voice in setup.sh: local-only, so no key is asked for ─────────
# Owner ruling 2026-11-30 (docs/DECISIONS.md entry 46): a product install
# never sends what Bede says to a cloud voice, so setup asks for no voice key
# and never suggests adding an OpenAI key for voice. These replaced tests
# that pinned the old OpenAI voice-key step.

def _answers(provider="1", key="sk-ant-test", voice=None, db="", tail="parentpass123\n805274199\nlicense-value\n"):
    """Scripted stdin. setup.sh asks no voice question any more; `voice`
    stays a parameter only so a stray answer line can be fed on purpose."""
    voice_line = "" if voice is None else f"{voice}\n"
    return f"{provider}\n{key}\n{voice_line}{db}\n{tail}"


def _provider_number(sandbox, name):
    import re
    out = subprocess.run(["bash", "setup.sh", "--accept-consent-notice"], cwd=sandbox, input="\n",
                         text=True, capture_output=True,
                         env={**os.environ, "PATH": f"{sandbox / 'stubs'}:{os.environ['PATH']}"}, timeout=60).stdout
    for line in out.splitlines():
        m = re.search(r"(\d)\)\s*.*" + name, line, re.I)
        if m:
            return m.group(1)
    raise AssertionError(f"no provider menu entry for {name}:\n{out}")


def test_setup_asks_for_no_voice_key_and_says_bede_reads_aloud_locally(sandbox):
    # Owner ruling 2026-11-30: the local voice is on by default, so the step
    # says Bede reads aloud in it (it used to say lessons were text-first).
    env, out = _run_setup(sandbox, _answers())
    assert "OPENAI_API_KEY" not in env
    assert env["BEDE_ADAPTER_ORDER"] == "anthropic"
    assert "TTS_PROVIDER" not in env
    assert "OpenAI key for Bede's voice" not in out
    assert "never sends what it says to a" in out and "cloud voice" in out
    assert "reads aloud in its local voice" in out and "text-first" in out
    assert "Bede reads aloud with its local voice, on this computer." in out
    assert "No local voice is set up" not in out
    assert "OPENAI_API_KEY=<key>" not in out
    assert "Bede's voice is connected" not in out


def test_the_openai_tutoring_choice_does_not_connect_a_voice(sandbox):
    number = _provider_number(sandbox, "OpenAI")
    (sandbox / ".env").unlink(missing_ok=True)
    env, out = _run_setup(sandbox, _answers(provider=number, key="sk-openai-once"))
    assert env["OPENAI_API_KEY"] == "sk-openai-once"
    assert env["BEDE_ADAPTER_ORDER"] == "openai"
    assert "TTS_PROVIDER" not in env
    assert "Bede's voice is connected" not in out
    assert "sk-openai-once" not in out


def test_a_rerun_keeps_an_earlier_openai_key_for_the_text_model_only(sandbox):
    _run_setup(sandbox, _answers())
    with open(sandbox / ".env", "a") as handle:
        handle.write("OPENAI_API_KEY=sk-voice-test\n")
    env, out = _run_setup(sandbox, "y\n" + _answers())
    # Kept: it may still serve the text model (a backup chosen in the app).
    assert env["OPENAI_API_KEY"] == "sk-voice-test"
    assert "TTS_PROVIDER" not in env
    assert "OpenAI key for Bede's voice" not in out
    assert "Bede's voice is connected" not in out


def test_a_deliberate_speech_off_survives_a_rerun(sandbox):
    _run_setup(sandbox, _answers())
    with open(sandbox / ".env", "a") as handle:
        handle.write("TTS_PROVIDER=none\n")
    env, out = _run_setup(sandbox, "y\n" + _answers())
    assert env.get("TTS_PROVIDER") == "none"
    assert "OPENAI_API_KEY" not in env
    assert "Speaking is off" in out and "TTS_PROVIDER=none" in out


def _rerun_with_prior(sandbox, extra_lines):
    """Run setup once, append settings to the .env it wrote (as an older
    setup, or a hand edit, would have left them), and run setup again."""
    _run_setup(sandbox, _answers())
    with open(sandbox / ".env", "a") as handle:
        handle.write(extra_lines)
    return _run_setup(sandbox, "y\n" + _answers())


def test_a_rerun_drops_cloud_transcription_and_the_result_boots(sandbox):
    """Owner ruling 2026-11-30: an installed Bede refuses
    TRANSCRIPTION_PROVIDER=openai at boot, so carrying it forward would turn
    a re-run of setup into a Bede that will not start."""
    env, _ = _rerun_with_prior(sandbox, "TRANSCRIPTION_PROVIDER=openai\nOPENAI_API_KEY=sk-test\n")
    assert "TRANSCRIPTION_PROVIDER" not in env
    built = _settings_from(env)  # raises if the re-run produced an unbootable .env
    assert built.transcription_provider == "local"


def test_a_rerun_keeps_local_transcription(sandbox):
    env, _ = _rerun_with_prior(sandbox, "TRANSCRIPTION_PROVIDER=local\n")
    assert env["TRANSCRIPTION_PROVIDER"] == "local"
    _settings_from(env)


def test_a_rerun_drops_a_cloud_voice_and_the_result_boots(sandbox):
    env, _ = _rerun_with_prior(sandbox, "TTS_PROVIDER=openai\nOPENAI_API_KEY=sk-test\n")
    assert "TTS_PROVIDER" not in env
    _settings_from(env)


def test_a_rerun_keeps_a_local_voice(sandbox):
    """The local voice is the only voice an installed Bede can have, so a
    re-run must not lose it while keeping its LOCAL_TTS_URL."""
    env, out = _rerun_with_prior(sandbox, "TTS_PROVIDER=local\nLOCAL_TTS_URL=http://voice:5000\n")
    assert env["TTS_PROVIDER"] == "local"
    assert env["LOCAL_TTS_URL"] == "http://voice:5000"
    assert "local voice is kept" in out
    assert _settings_from(env).tts_provider == "local"


def test_a_rerun_never_carries_a_deployment_marker_into_an_install(sandbox):
    marker = "BEDE_" + "DEPLOYMENT"
    env, _ = _rerun_with_prior(sandbox, f"{marker}=public_demo\nTRANSCRIPTION_PROVIDER=openai\n")
    assert marker not in env and "TRANSCRIPTION_PROVIDER" not in env
    assert _settings_from(env).cloud_audio_permitted is False


def test_a_rerun_keeps_the_encryption_and_database_secrets(sandbox):
    first, _ = _run_setup(sandbox, _answers())
    second, out = _run_setup(sandbox, "y\n" + _answers())
    for name in ("SECRET_KEY", "MASTER_SECRET", "POSTGRES_PASSWORD"):
        assert first[name] and second[name] == first[name], name
    assert "Kept your existing encryption secrets" in out


def test_the_banner_does_not_claim_it_is_running_when_it_is_not(sandbox):
    (sandbox / "stubs" / "curl").write_text("#!/bin/sh\nexit 22\n")
    env_vars = {**os.environ, "PATH": f"{sandbox / 'stubs'}:{os.environ['PATH']}"}
    result = subprocess.run(["bash", "setup.sh", "--accept-consent-notice"], cwd=sandbox,
                            input=_answers(), text=True, capture_output=True, env=env_vars, timeout=120)
    assert "Bede is running!" not in result.stdout
    assert "not answering yet" in result.stdout


def test_a_rerun_keeps_settings_the_installer_does_not_manage(sandbox):
    _run_setup(sandbox, _answers())
    with open(sandbox / ".env", "a") as handle:
        handle.write("RESEND_API_KEY=re_sample_mail_key\nSANDBOX_PIN=482913\nANTHROPIC_API_KEY=old-removed\n")
    env, out = _run_setup(sandbox, "y\n" + _answers(key="sk-ant-new"))
    assert env["RESEND_API_KEY"] == "re_sample_mail_key"
    assert env["SANDBOX_PIN"] == "482913"
    assert env["ANTHROPIC_API_KEY"] == "sk-ant-new"  # the answer given this time wins
    assert "Kept 2 other setting(s)" in out
