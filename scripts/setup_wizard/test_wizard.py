"""
Regression tests for the browser-based setup wizard's actual server logic
(form rendering, validation, .env generation, resubmission/backup behavior,
and the exit-on-success signal the launcher scripts depend on).

This deliberately does NOT test the Docker packaging itself (building the
image, running the container, the launcher scripts) — that needs a real
Docker daemon and is covered instead by
.github/workflows/production-regression.yml, which runs in CI where a
daemon is actually available.
"""
import json
import base64
import os
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

import wizard

# Generated once per test run rather than written as a literal. The wizard
# now refuses any PIN this repository publishes as an example, which is what
# retired the old hardcoded 602656 here — see
# homeschool-api/tests/test_wizard_and_api_agree_on_credentials.py for why a
# well-shaped PIN can still be an unusable one.
TEST_PIN = wizard.suggest_pin()

def make_sample_entitlement(tier="trial", expiry="2099-12-31", location=None):
    obj = {"id": "unit-fixture", "licensee": "Mock", "tier": tier, "expires": expiry}
    if location:
        obj["location_id"] = location
    value = base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")
    return value + ".unsigned-test-only"

MOCK_ENTITLEMENT = make_sample_entitlement()



@pytest.fixture
def running_wizard(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setattr(wizard, "LAN_IP", "192.168.1.50")
    wizard._shutdown_event.clear()
    wizard._cancel_event.clear()
    wizard._consent.clear()

    server = wizard.ThreadingHTTPServer(("127.0.0.1", 0), wizard.Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    # Every wizard test below is about what happens AFTER the family has
    # accepted the notice; the consent step itself is covered by the
    # fresh_wizard fixture and the consent tests at the end of this file.
    _accept(base)
    yield base
    server.shutdown()
    wizard._consent.clear()


@pytest.fixture
def fresh_wizard(tmp_path, monkeypatch):
    """A wizard nobody has accepted the consent notice on yet."""
    monkeypatch.setattr(wizard, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    wizard._shutdown_event.clear()
    wizard._cancel_event.clear()
    wizard._consent.clear()
    server = wizard.ThreadingHTTPServer(("127.0.0.1", 0), wizard.Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    wizard._consent.clear()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def _raw_post(base_url, path, fields=None):
    """POST without following redirects; returns (status, body)."""
    data = urllib.parse.urlencode(fields or {}).encode()
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        resp = opener.open(urllib.request.Request(f"{base_url}{path}", data=data, method="POST"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    return resp.status, resp.read().decode()


def _accept(base_url):
    status, _ = _raw_post(base_url, "/consent", {"agree": "yes"})
    assert status == 303


def _post(base_url, fields):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(f"{base_url}/submit", data=data, method="POST")
    return urllib.request.urlopen(req)


def test_get_renders_form(running_wizard):
    resp = urllib.request.urlopen(f"{running_wizard}/")
    body = resp.read().decode()
    assert resp.status == 200
    assert "Welcome to Bede" in body
    assert 'name="anthropic_key"' in body


def test_get_renders_all_four_provider_choices(running_wizard):
    """No single vendor should be baked into the form — a family can pick
    any of the four adapters services/adapters/ supports, including the
    open, no-account local self-hosted option."""
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    for value in ("anthropic", "openai", "mistral", "local"):
        assert f'name="provider" value="{value}"' in body
    assert 'name="openai_key"' in body
    assert 'name="mistral_key"' in body
    assert 'name="local_base_url"' in body


def test_weak_pin_rejected_without_writing_env(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "anthropic_key": "sk-ant-test",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": "111111",
        })
    assert exc_info.value.code == 400
    assert "obvious pattern" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH)


def test_short_parent_password_rejected(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "anthropic_key": "sk-ant-test",
            "db_choice": "local",
            "parent_password": "short",
            "child_pin": TEST_PIN,
        })
    assert exc_info.value.code == 400
    assert "12 characters" in exc_info.value.read().decode()


def test_managed_db_without_url_rejected(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "anthropic_key": "sk-ant-test",
            "db_choice": "managed",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
        })
    assert exc_info.value.code == 400
    assert "connection string" in exc_info.value.read().decode()


def test_missing_license_key_rejected_without_writing_env(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "anthropic_key": "sk-ant-test",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
        })
    assert exc_info.value.code == 400
    assert "license key" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH)



def test_cancel_does_not_require_license_or_save_configuration(running_wizard):
    """An operator may exit before acquiring a license, without submitting secrets."""
    req = urllib.request.Request(
        f"{running_wizard}/cancel", data=b"", method="POST"
    )
    with urllib.request.urlopen(req) as response:
        assert response.status == 200
        assert "Setup stopped" in response.read().decode()
    assert wizard._cancel_event.is_set()
    assert not os.path.exists(wizard.ENV_PATH)


def test_form_has_separate_cancel_button_and_license_guidance(running_wizard):
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert '<form action="/cancel" method="post">' in body
    assert "Cancel setup for now" in body
    assert "Enter the license key from your Bede welcome email." in body
    assert "Already received your email? Copy the complete license key and paste it below." in body
    assert "activation code provided for your Bede pilot" not in body
    assert "Prepare Bede for your family." in body


def test_campus_form_keeps_the_pilot_activation_wording(monkeypatch):
    monkeypatch.setattr(wizard, "DEPLOYMENT_CONTEXT", "campus")
    monkeypatch.setattr(wizard, "APPROVED_CAMPUS_ID", "approved-campus")
    body = wizard.render_form()
    assert "Enter the activation code provided for your Bede pilot" in body


def test_the_customer_onboarding_address_is_a_real_https_address():
    """A family without a key is told where to get one. The address is the
    owner-approved one; an empty value or a test host fails here, so a
    placeholder cannot reach a build."""
    from urllib.parse import urlparse
    address = urlparse(wizard.CUSTOMER_ONBOARDING_URL)
    assert address.scheme == "https" and address.hostname, wizard.CUSTOMER_ONBOARDING_URL
    assert not any(word in address.hostname for word in ("example", "localhost", "test", "staging"))
    body = wizard.render_form()
    assert f'Need a license? Visit <a href="{wizard.CUSTOMER_ONBOARDING_URL}"' in body


def test_main_entrypoint_returns_clean_browser_cancel(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setattr(wizard, "PORT", 0)
    wizard._shutdown_event.clear()
    wizard._cancel_event.clear()
    server_holder = {}
    original_server_cls = wizard.ThreadingHTTPServer

    class _CapturingServer(original_server_cls):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            server_holder["server"] = self

    monkeypatch.setattr(wizard, "ThreadingHTTPServer", _CapturingServer)
    result = {}
    thread = threading.Thread(
        target=lambda: result.setdefault("status", wizard.main()), daemon=True
    )
    thread.start()
    for _ in range(50):
        if "server" in server_holder:
            break
        time.sleep(0.05)
    assert "server" in server_holder
    port = server_holder["server"].server_address[1]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/cancel", data=b"", method="POST"
    )
    with urllib.request.urlopen(request) as response:
        assert response.status == 200
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert result["status"] == 130
    assert not (tmp_path / ".env").exists()


def test_main_entrypoint_suppresses_keyboard_interrupt_traceback(monkeypatch, capsys):
    """Simulate Ctrl+C on the main thread without sending an OS signal."""
    class FakeEvent:
        def wait(self):
            raise KeyboardInterrupt

        def clear(self):
            pass

    class FakeServer:
        def serve_forever(self):
            pass

        def shutdown(self):
            self.stopped = True

        def server_close(self):
            self.closed = True

    server = FakeServer()
    monkeypatch.setattr(wizard, "_shutdown_event", FakeEvent())
    monkeypatch.setattr(wizard, "ThreadingHTTPServer", lambda *args: server)
    assert wizard.main() == 130
    assert server.stopped and server.closed
    output = capsys.readouterr()
    assert "setup canceled" in output.out.lower()
    assert "Traceback" not in output.err


def test_valid_local_db_submission_writes_correct_env(running_wizard):
    resp = _post(running_wizard, {
        "anthropic_key": "sk-ant-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert resp.status == 200
    success_body = resp.read().decode()
    assert "Starting Bede" in success_body
    assert "https://localhost" in success_body

    assert os.path.exists(wizard.ENV_PATH)
    env = open(wizard.ENV_PATH).read()
    assert "ANTHROPIC_API_KEY=sk-ant-real-key" in env
    assert "COMPOSE_PROFILES=local-db" in env
    assert "POSTGRES_PASSWORD=" in env
    assert "@db:5432/bede" in env
    stored = dict(line.split("=", 1) for line in env.splitlines() if "=" in line)
    assert "parentpass123" not in env and TEST_PIN not in env
    assert wizard.matches_env_secret("parentpass123", stored["PARENT_PASSWORD"])
    assert wizard.matches_env_secret(TEST_PIN, stored["CHILD_PIN"])
    assert f"LICENSE_KEY={MOCK_ENTITLEMENT}" in env
    assert "CORS_ORIGINS=https://localhost,https://192.168.1.50,http://ui:80" in env

    mode = stat.S_IMODE(os.stat(wizard.ENV_PATH).st_mode)
    assert mode == 0o600


def test_local_db_gives_the_api_the_runtime_role_and_the_migrator_the_owner(running_wizard):
    """The API connects as bede_app, which cannot change the schema; only the
    migrate service gets the `sage` owner connection (core/db_migrate.py)."""
    _post(running_wizard, {
        "anthropic_key": "sk-ant-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    values = dict(line.split("=", 1) for line in open(wizard.ENV_PATH).read().splitlines()
                  if "=" in line and not line.startswith("#"))
    owner, app = values["POSTGRES_PASSWORD"], values["BEDE_APP_DB_PASSWORD"]
    assert len(app) == 48 and app != owner
    assert values["DATABASE_URL"] == f"postgresql+asyncpg://bede_app:{app}@db:5432/bede"
    assert values["MIGRATOR_DATABASE_URL"] == f"postgresql+asyncpg://sage:{owner}@db:5432/bede"


def test_local_db_gets_a_backup_password_and_a_rerun_keeps_every_database_password(running_wizard):
    """Backups connect as bede_backup, which can only read. The wizard makes
    its password with the others, never asks for it, and keeps all three on a
    re-run: the database already has them."""
    first = _submit(running_wizard)
    backup = first["BEDE_BACKUP_DB_PASSWORD"]
    assert len(backup) == 48
    assert len({backup, first["BEDE_APP_DB_PASSWORD"], first["POSTGRES_PASSWORD"]}) == 3
    second = _submit(running_wizard)
    for name in ("POSTGRES_PASSWORD", "BEDE_APP_DB_PASSWORD", "BEDE_BACKUP_DB_PASSWORD"):
        assert second[name] == first[name], name


def test_a_rerun_over_an_env_without_a_backup_password_adds_one(running_wizard):
    """An install set up before the backup user existed: the next run of the
    wizard (what the native installers do) adds it and changes nothing else."""
    first = _submit(running_wizard)
    lines = [line for line in open(wizard.ENV_PATH).read().splitlines()
             if not line.startswith("BEDE_BACKUP_DB_PASSWORD=")]
    with open(wizard.ENV_PATH, "w") as handle:
        handle.write("\n".join(lines) + "\n")
    second = _submit(running_wizard)
    assert len(second["BEDE_BACKUP_DB_PASSWORD"]) == 48
    for name in ("POSTGRES_PASSWORD", "BEDE_APP_DB_PASSWORD", "DATABASE_URL"):
        assert second[name] == first[name], name


def test_valid_openai_submission_writes_correct_env(running_wizard):
    resp = _post(running_wizard, {
        "provider": "openai",
        "openai_key": "sk-proj-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert resp.status == 200
    env = open(wizard.ENV_PATH).read()
    assert "BEDE_ADAPTER_ORDER=openai" in env
    assert "OPENAI_API_KEY=sk-proj-real-key" in env
    assert "ANTHROPIC_API_KEY" not in env


def test_valid_mistral_submission_writes_correct_env(running_wizard):
    _post(running_wizard, {
        "provider": "mistral",
        "mistral_key": "real-mistral-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    assert "BEDE_ADAPTER_ORDER=mistral" in env
    assert "MISTRAL_API_KEY=real-mistral-key" in env
    assert "ANTHROPIC_API_KEY" not in env


def test_valid_local_submission_writes_correct_env(running_wizard):
    """The actual open, no-account path — no vendor credential at all."""
    _post(running_wizard, {
        "provider": "local",
        "local_base_url": "http://gpu-box.lan:8000/v1",
        "local_model": "mistralai/Mistral-Small-3.2-24B-Instruct-2506",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    assert "BEDE_ADAPTER_ORDER=local" in env
    assert "LOCAL_LLM_BASE_URL=http://gpu-box.lan:8000/v1" in env
    # Always written for a local choice (docs/DECISIONS.md entry 43).
    assert "LOCAL_LLM_MODEL=mistralai/Mistral-Small-3.2-24B-Instruct-2506" in env
    assert "ANTHROPIC_API_KEY" not in env
    assert "OPENAI_API_KEY" not in env
    assert "MISTRAL_API_KEY" not in env


def test_missing_credential_for_chosen_provider_rejected(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "provider": "openai",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc_info.value.code == 400
    assert "OpenAI API key" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH)


def test_local_choice_without_a_model_name_is_rejected(running_wizard):
    """The wizard always writes LOCAL_LLM_MODEL for a local choice, so it
    cannot accept one without a model name (docs/DECISIONS.md entry 43)."""
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "provider": "local",
            "local_base_url": "http://gpu-box.lan:8000/v1",
            "local_model": "   ",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc_info.value.code == 400
    assert "Please enter the model name your model server serves" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH)


def test_the_local_model_hint_does_not_promise_a_default():
    """A blank model name never meant "Bede's default" for Ollama (the code
    default was a vLLM name no Ollama serves), and now is refused."""
    source = open(wizard.__file__, encoding="utf-8").read()
    assert "Leave blank to use Bede" not in source
    assert "Model name (optional)" not in source


def test_missing_local_server_url_rejected(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "provider": "local",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc_info.value.code == 400
    assert "model server" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH)


def _write_local_ai_marker(tmp_path, model="qwen3:8b", base_url="http://host.docker.internal:11434/v1"):
    (tmp_path / wizard.LOCAL_AI_MARKER_NAME).write_text(
        json.dumps({"base_url": base_url, "model": model})
    )


def test_local_auto_choice_hidden_without_marker(running_wizard):
    """The Windows-installer-only path is invisible everywhere else — no
    marker file means no "run on this computer" option at all, and the
    long-standing anthropic default is unchanged."""
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'value="local_auto"' not in body
    assert 'checked' in body  # something is still checked by default...
    assert 'value="anthropic" onclick="showProvider(\'anthropic\')" checked' in body


def test_local_auto_choice_shown_and_preselected_with_marker(running_wizard, tmp_path):
    """Setup-Bede.ps1 already installed Ollama and pulled a model before
    this container even started — the wizard should offer it as the
    recommended, pre-selected choice rather than making the family retype
    anything Setup-Bede.ps1 already figured out."""
    _write_local_ai_marker(tmp_path, model="qwen3:8b")
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'name="provider" value="local_auto"' in body
    assert 'value="local_auto" onclick="showProvider(\'local_auto\')" checked' in body
    assert "Using qwen3:8b" in body
    # No credential field, no URL to type — it's already configured.
    assert 'name="local_auto_' not in body


def test_valid_local_auto_submission_writes_correct_env_and_cleans_up_marker(running_wizard, tmp_path):
    _write_local_ai_marker(tmp_path, model="qwen3:8b", base_url="http://host.docker.internal:11434/v1")
    resp = _post(running_wizard, {
        "provider": "local_auto",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert resp.status == 200
    env = open(wizard.ENV_PATH).read()
    assert "BEDE_ADAPTER_ORDER=local" in env
    assert "LOCAL_LLM_BASE_URL=http://host.docker.internal:11434/v1" in env
    assert "LOCAL_LLM_MODEL=qwen3:8b" in env
    assert "ANTHROPIC_API_KEY" not in env

    # Transient install-time state — not something a family should find
    # lying around afterward.
    assert not (tmp_path / wizard.LOCAL_AI_MARKER_NAME).exists()


def test_local_auto_without_marker_rejected(running_wizard):
    """Defense-in-depth: even if provider=local_auto is submitted directly
    (stale form, direct POST) with no marker file backing it, this must be
    rejected rather than writing a broken LOCAL_LLM_BASE_URL=None."""
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "provider": "local_auto",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc_info.value.code == 400
    assert "Local AI setup" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH)


def test_choosing_a_cloud_provider_still_cleans_up_a_leftover_marker(running_wizard, tmp_path):
    """A family can still change their mind to a cloud provider even after
    Setup-Bede.ps1 set up local AI — the unused marker shouldn't linger."""
    _write_local_ai_marker(tmp_path)
    _post(running_wizard, {
        "provider": "anthropic",
        "anthropic_key": "sk-ant-test",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    assert "BEDE_ADAPTER_ORDER=anthropic" in env
    assert not (tmp_path / wizard.LOCAL_AI_MARKER_NAME).exists()


def test_omitted_provider_field_defaults_to_anthropic(running_wizard):
    """Backward-compat: a submission with no `provider` field at all (an
    old cached form, a direct API caller) still resolves to the
    long-standing default rather than erroring confusingly."""
    _post(running_wizard, {
        "anthropic_key": "sk-ant-default-path",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    assert "BEDE_ADAPTER_ORDER=anthropic" in env
    assert "ANTHROPIC_API_KEY=sk-ant-default-path" in env


def test_valid_managed_db_submission_has_no_local_db_settings(running_wizard):
    _post(running_wizard, {
        "anthropic_key": "sk-ant-test",
        "db_choice": "managed",
        "database_url": "postgresql://user:pass@neon.example/db",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    assert "COMPOSE_PROFILES" not in env
    assert "DATABASE_URL=postgresql://user:pass@neon.example/db" in env


def test_resubmission_backs_up_previous_env(running_wizard):
    _post(running_wizard, {
        "anthropic_key": "sk-ant-first",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    _post(running_wizard, {
        "anthropic_key": "sk-ant-second",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert os.path.exists(wizard.ENV_PATH + ".backup")
    assert "sk-ant-first" in open(wizard.ENV_PATH + ".backup").read()
    assert "sk-ant-second" in open(wizard.ENV_PATH).read()


def test_shutdown_signal_fires_after_success(running_wizard):
    _post(running_wizard, {
        "anthropic_key": "sk-ant-test",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert wizard._shutdown_event.wait(timeout=2) is True


def test_audio_serves_existing_file(running_wizard, tmp_path, monkeypatch):
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    (audio_dir / "welcome.wav").write_bytes(b"RIFF....fake-wav-bytes")
    monkeypatch.setattr(wizard, "AUDIO_DIR", audio_dir)

    resp = urllib.request.urlopen(f"{running_wizard}/audio/welcome.wav")
    assert resp.status == 200
    assert resp.headers["Content-Type"] == "audio/wav"
    assert resp.read() == b"RIFF....fake-wav-bytes"


def test_audio_missing_file_404s_without_crashing(running_wizard, tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "AUDIO_DIR", tmp_path / "audio")  # doesn't exist
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"{running_wizard}/audio/welcome.wav")
    assert exc_info.value.code == 404


def test_audio_rejects_unknown_filenames(running_wizard):
    """Only the fixed, known clip names are servable — closes off path
    traversal or probing for arbitrary files even though this is a
    short-lived, localhost-only container."""
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"{running_wizard}/audio/../../../etc/passwd")
    assert exc_info.value.code == 404


def test_form_page_includes_narration_and_mic_controls(running_wizard):
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert "playNarration('welcome')" in body
    assert "toggleVoiceCommands" in body
    assert "always type your password, PIN, and provider credentials" in body
    # Voice commands must never target secret input fields by name.
    assert 'name=parent_password' not in body
    assert 'name=child_pin' not in body
    assert 'name=anthropic_key' not in body
    assert 'name=openai_key' not in body
    assert 'name=mistral_key' not in body
    assert 'name=local_base_url' not in body
    assert 'name=license_key' not in body


def test_success_page_includes_narration_but_no_mic(running_wizard):
    resp = _post(running_wizard, {
        "anthropic_key": "sk-ant-test",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    body = resp.read().decode()
    assert "playNarration('success')" in body
    assert "toggleVoiceCommands" not in body


def test_main_entrypoint_exits_after_successful_submission(tmp_path, monkeypatch):
    """The actual real entrypoint (not just the Handler class in isolation)
    — this is the exact exit signal the launcher scripts depend on to know
    the wizard finished and it's safe to proceed with `docker compose up`."""
    monkeypatch.setattr(wizard, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setattr(wizard, "PORT", 0)
    # The preceding success-page test schedules a 0.5s shutdown signal.
    # Allow that timer to finish before resetting the shared event; otherwise
    # it can stop this new server while the POST is still in flight.
    time.sleep(0.6)
    wizard._shutdown_event.clear()

    server_holder = {}
    original_server_cls = wizard.ThreadingHTTPServer

    class _CapturingServer(original_server_cls):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            server_holder["server"] = self

    monkeypatch.setattr(wizard, "ThreadingHTTPServer", _CapturingServer)

    main_thread = threading.Thread(target=wizard.main, daemon=True)
    main_thread.start()
    for _ in range(50):
        if "server" in server_holder:
            break
        time.sleep(0.05)
    port = server_holder["server"].server_address[1]

    _accept(f"http://127.0.0.1:{port}")
    _post(f"http://127.0.0.1:{port}", {
        "anthropic_key": "sk-ant-test",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    main_thread.join(timeout=5)
    assert main_thread.is_alive() is False


# ── Mastery retention (RETAIN_MASTERY_PROFILES) ──────────────────────────
#
# The setting exists so a family can run the full diagnostic without Bede
# keeping a lasting estimate of their child. It was reachable only by
# hand-editing .env, which the whole point of this wizard is to avoid — so
# for the people it was built for it may as well not have existed. These
# pin the choice reaching the file it has to reach.

def test_choosing_not_to_keep_mastery_writes_the_setting(running_wizard):
    resp = _post(running_wizard, {
        "anthropic_key": "sk-ant-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
        "keep_mastery": "no",
    })
    assert resp.status == 200
    env = open(wizard.ENV_PATH).read()
    assert "RETAIN_MASTERY_PROFILES=false" in env


def test_the_default_install_writes_nothing_about_retention(running_wizard):
    """Silence and "yes" have to agree: the code default is True, so an
    ordinary install's .env should stay free of a setting nobody picked
    rather than restating the default back at itself."""
    resp = _post(running_wizard, {
        "anthropic_key": "sk-ant-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
        "keep_mastery": "yes",
    })
    assert resp.status == 200
    env = open(wizard.ENV_PATH).read()
    assert "RETAIN_MASTERY_PROFILES" not in env


def test_an_older_form_with_no_answer_keeps_todays_behaviour(running_wizard):
    """A submission from before this question existed must not silently
    switch a family onto the stricter posture."""
    resp = _post(running_wizard, {
        "anthropic_key": "sk-ant-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert resp.status == 200
    env = open(wizard.ENV_PATH).read()
    assert "RETAIN_MASTERY_PROFILES" not in env


def test_the_question_is_actually_shown(running_wizard):
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert "mastered between sessions" in body
    assert 'name="keep_mastery" value="yes"' in body
    assert 'name="keep_mastery" value="no"' in body


# ── Published example credentials (the bug that turned main red) ─────────
#
# The wizard used to print "e.g. 602656 is a good one" as its own hint and
# use it as the input's placeholder, then accept it. The API refuses to boot
# on it, because a PIN published in this repository is not a secret. So the
# installer recommended a value that made the parent's stack fail to start,
# and reported the failure as their own insecure default. These pin the
# wizard half; the agreement between the two halves is asserted in
# homeschool-api/tests/test_wizard_and_api_agree_on_credentials.py.

def test_the_published_example_pin_is_refused(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "anthropic_key": "sk-ant-real-key",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": "602656",
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc_info.value.code == 400
    assert "published example" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH), (
        "the wizard wrote an .env the API would refuse to boot on"
    )


def test_the_form_recommends_a_generated_pin_not_a_published_one(running_wizard):
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert "602656" not in body
    assert wizard.SUGGESTED_CHILD_PIN in body


def test_the_suggested_pin_is_actually_accepted(running_wizard):
    """A suggestion the form then rejects would be the same defect wearing a
    different value."""
    resp = _post(running_wizard, {
        "anthropic_key": "sk-ant-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": wizard.SUGGESTED_CHILD_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert resp.status == 200
    stored = dict(line.split("=", 1) for line in open(wizard.ENV_PATH).read().splitlines() if "=" in line)
    assert wizard.matches_env_secret(wizard.SUGGESTED_CHILD_PIN, stored["CHILD_PIN"])


def test_campus_pilot_location_is_written_only_when_approved(monkeypatch):
    """The site bound license must reach the API in campus mode."""
    monkeypatch.setattr(wizard, "DEPLOYMENT_CONTEXT", "campus")
    monkeypatch.setattr(wizard, "APPROVED_CAMPUS_ID", "bede-mac-pilot-2026")
    fields = {
        "db_choice": "local",
        "provider": "openai",
        "openai_key": "local-test-value",
        "parent_password": "pilot-test-password-unique",
        "child_pin": "648219",
        "license_key": MOCK_ENTITLEMENT,
        "location_id": "bede-mac-pilot-2026",
    }
    rendered = wizard.render_form()
    assert 'name="location_id"' in rendered
    assert 'name="child_pin"' in rendered
    assert 'type="hidden" name="child_pin"' in rendered
    assert 'Student PIN</label>' not in rendered
    fields["license_key"] = make_sample_entitlement(tier="campus_location", location="bede-mac-pilot-2026")
    assert wizard.validate(fields) == ""
    generated = wizard.build_env_file(fields)
    assert "BEDE_LOCATION_ID=bede-mac-pilot-2026\n" in generated
    assert "EDUCATOR_PILOT_ENABLED=true\n" in generated
    assert ("LICENSE_KEY=" + fields["license_key"] + "\n") in generated
    from pathlib import Path
    compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text()
    assert "- BEDE_LOCATION_ID=${BEDE_LOCATION_ID:-}" in compose
    assert "- EDUCATOR_PILOT_ENABLED=${EDUCATOR_PILOT_ENABLED:-false}" in compose

    fields["location_id"] = ""
    assert "campus ID" in wizard.validate(fields)
    fields["location_id"] = "other-campus"
    assert "campus ID" in wizard.validate(fields)

    monkeypatch.setattr(wizard, "DEPLOYMENT_CONTEXT", "homeschool")
    fields["location_id"] = ""
    assert wizard.validate(fields) == ""
    assert "BEDE_LOCATION_ID" not in wizard.build_env_file(fields)
    assert "EDUCATOR_PILOT_ENABLED=true" not in wizard.build_env_file(fields)


def test_weak_administrator_password_rejected_without_configuration(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "anthropic_key": "sk-ant-test",
            "db_choice": "local",
            "parent_password": "Password",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc_info.value.code == 400
    assert "12 characters" in exc_info.value.read().decode()
    assert not os.path.exists(wizard.ENV_PATH)


def test_wizard_waits_for_native_certificate_approval(running_wizard):
    html = wizard.render_success()
    assert 'href="https://localhost"' not in html
    assert "native installer verifies certificate trust" in html

def test_expired_pilot_entitlement_has_actionable_error():
    error = wizard.license_preflight_error(
        make_sample_entitlement(expiry="2025-01-01"), "homeschool", ""
    )
    assert "expired on 2025-01-01" in error

def test_wrong_campus_entitlement_is_rejected():
    error = wizard.license_preflight_error(
        make_sample_entitlement(tier="campus_location", location="elsewhere"),
        "campus", "approved-campus"
    )
    assert "different campus" in error

def test_invalid_entitlement_is_rejected():
    assert "format is invalid" in wizard.license_preflight_error(
        "not-an-entitlement", "homeschool", ""
    )


def test_config_backup_keeps_secrets_private_and_no_temporary_file(running_wizard, tmp_path):
    fields = {
        "anthropic_key": "sk-ant-sample-private",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    }
    _post(running_wizard, fields).close()
    _post(running_wizard, {**fields, "anthropic_key": "sk-ant-sample-new"}).close()
    for path in (tmp_path / ".env", tmp_path / ".env.backup"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert list(tmp_path.glob(".env-tmp-*")) == []


def test_symlinked_env_does_not_overwrite_another_file(running_wizard, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched", encoding="utf-8")
    (tmp_path / ".env").symlink_to(outside)
    with pytest.raises(urllib.error.HTTPError) as exc:
        _post(running_wizard, {
            "anthropic_key": "sk-ant-sample",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc.value.code == 500
    assert outside.read_text(encoding="utf-8") == "untouched"
    assert list(tmp_path.glob(".env-tmp-*")) == []


def test_audio_symlink_outside_asset_directory_is_rejected(running_wizard, tmp_path, monkeypatch):
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"sample-private-data")
    (audio_dir / "welcome.wav").symlink_to(outside)
    monkeypatch.setattr(wizard, "AUDIO_DIR", audio_dir)
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{running_wizard}/audio/welcome.wav")
    assert exc.value.code == 404


@pytest.mark.parametrize("model,base_url", [
    ("qwen3:8b\nSECRET_KEY=sample-injection", "http://host.docker.internal:11434/v1"),
    ("../qwen3:8b", "http://host.docker.internal:11434/v1"),
    ("qwen3:8b", "https://untrusted.example/v1"),
])
def test_local_auto_marker_rejects_env_injection_and_remote_endpoint(
    running_wizard, tmp_path, model, base_url
):
    _write_local_ai_marker(tmp_path, model=model, base_url=base_url)
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'value="local_auto"' not in body
    with pytest.raises(urllib.error.HTTPError) as exc:
        _post(running_wizard, {
            "provider": "local_auto",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc.value.code == 400
    assert not os.path.exists(wizard.ENV_PATH)


# ── Parental-consent step (install time) ──────────────────────────────────
#
# A self-hosting family gives consent at install, with the notice in front of
# them. Declining must leave NOTHING behind: no .env, no start. The hash the
# installer records must be the hash of the real notice file's bytes, because
# the API accepts the acknowledgement only on an exact match.

import hashlib
import re
from pathlib import Path

NOTICE_FILE = Path(__file__).resolve().parents[2] / "homeschool-api" / "data" / "consent_notice.txt"
VALID_FIELDS = {
    "anthropic_key": "sk-ant-test",
    "db_choice": "local",
    "parent_password": "parentpass123",
    "child_pin": TEST_PIN,
    "license_key": MOCK_ENTITLEMENT,
}


def test_first_page_is_the_notice_not_the_setup_form(fresh_wizard):
    body = urllib.request.urlopen(f"{fresh_wizard}/").read().decode()
    assert "Notice version:" in body
    assert "Parental Notice and Consent" in body
    assert "I Consent and Continue" in body
    assert "In a genuinely local configuration" in body
    assert "Review the actual configuration and enabled connections described in Section 5." in body
    assert "does not transmit a child" not in body
    assert 'name="anthropic_key"' not in body


def test_accepting_writes_both_ack_lines_with_the_real_hash(fresh_wizard, tmp_path):
    _accept(fresh_wizard)
    _post(fresh_wizard, VALID_FIELDS)
    env = (tmp_path / ".env").read_text()
    expected = hashlib.sha256(NOTICE_FILE.read_bytes()).hexdigest()
    assert f"CONSENT_INSTALL_ACK_HASH={expected}\n" in env
    m = re.search(r"^CONSENT_INSTALL_ACK_AT=(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)$", env, re.M)
    assert m, env


def test_submit_without_consent_is_refused_and_writes_nothing(fresh_wizard, tmp_path):
    status, _ = _raw_post(fresh_wizard, "/submit", VALID_FIELDS)
    assert status == 403
    assert not (tmp_path / ".env").exists()


def test_unticked_checkbox_cannot_proceed(fresh_wizard, tmp_path):
    status, body = _raw_post(fresh_wizard, "/consent", {})
    assert status == 400 and "tick the consent box" in body
    status, _ = _raw_post(fresh_wizard, "/submit", VALID_FIELDS)
    assert status == 403
    assert not (tmp_path / ".env").exists()


def test_declining_shows_not_completed_and_writes_nothing(fresh_wizard, tmp_path):
    status, body = _raw_post(fresh_wizard, "/decline")
    assert status == 200 and "Installation not completed" in body
    assert wizard._cancel_event.is_set()
    status, _ = _raw_post(fresh_wizard, "/submit", VALID_FIELDS)
    assert status == 403
    assert not (tmp_path / ".env").exists()


def test_main_exits_nonzero_when_the_notice_is_declined(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setattr(wizard, "PORT", 0)
    wizard._shutdown_event.clear()
    holder = {}
    base_cls = wizard.ThreadingHTTPServer

    class _Capture(base_cls):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            holder["server"] = self

    monkeypatch.setattr(wizard, "ThreadingHTTPServer", _Capture)
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("rc", wizard.main()), daemon=True)
    t.start()
    for _ in range(50):
        if "server" in holder:
            break
        time.sleep(0.05)
    _raw_post(f"http://127.0.0.1:{holder['server'].server_address[1]}", "/decline")
    t.join(timeout=5)
    assert not t.is_alive()
    assert result["rc"] != 0
    assert not (tmp_path / ".env").exists()


def test_wizard_image_ships_the_notice_file():
    dockerfile = (Path(__file__).parent / "Dockerfile").read_text()
    assert "COPY homeschool-api/data/consent_notice.txt /app/consent_notice.txt" in dockerfile
    assert wizard._CONSENT_NOTICE_CANDIDATES[0] == Path("/app/consent_notice.txt")



# ── Optional features (issue #763) ───────────────────────────────────────

def test_rerunning_the_wizard_shows_the_choices_already_in_env(running_wizard):
    with open(wizard.ENV_PATH, "w") as f:
        f.write("PRACTICE_COACH_ENABLED=false\nCURRICULUM_ENGINE_ENABLED=true\n")
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'name="practice_coach" value="no" checked' in body
    assert 'name="curriculum" value="yes" checked' in body


def test_a_fresh_wizard_shows_coach_on_and_curriculum_off(running_wizard):
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'name="practice_coach" value="yes" checked' in body
    assert 'name="curriculum" value="no" checked' in body


def test_submitted_feature_choices_reach_env(running_wizard):
    resp = _post(running_wizard, {
        "anthropic_key": "sk-ant-real-key",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
        "practice_coach": "no",
        "curriculum": "yes",
    })
    assert resp.status == 200
    env = open(wizard.ENV_PATH).read()
    assert "PRACTICE_COACH_ENABLED=false\n" in env
    assert "CURRICULUM_ENGINE_ENABLED=true\n" in env


# ── Mac DMG path: the Ollama model on the Mac must reach .env ───────────────
# The Mac app runs packaging/bundle/start.sh, which previously wrote no
# local-ai.json, so LOCAL_LLM_MODEL fell back to docker-compose.yml's vLLM
# default that no Ollama serves. These drive the REAL helper against a fake
# Ollama /api/tags, then the REAL wizard over HTTP, so the whole chain
# (detect -> marker -> wizard -> .env) is one assertion.
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _Srv
from pathlib import Path as _Path

_REPO_ROOT = _Path(__file__).resolve().parents[2]
_HELPER = _REPO_ROOT / "packaging" / "bundle" / "record-local-ai.sh"
_GIB = 1073741824


def _fake_ollama(models):
    payload = json.dumps({"models": [{"name": m, "model": m} for m in models]}).encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/api/tags":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *a):
            pass

    srv = _Srv(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _run_helper(bundle_dir, url, ram_gib=16, apple=False):
    env = {**os.environ, "BEDE_OLLAMA_URL": url, "BEDE_HOST_RAM_BYTES": str(ram_gib * _GIB),
           "BEDE_HOST_APPLE_SILICON": "1" if apple else "0"}
    # macOS CI sets BEDE_TEST_BASH=/bin/bash so the helper is exercised under
    # the bash 3.2 the Mac app actually runs it with.
    shell = os.environ.get("BEDE_TEST_BASH", "bash")
    subprocess.run([shell, str(_HELPER), str(bundle_dir)], env=env, check=True, timeout=20)
    marker = _Path(bundle_dir) / wizard.LOCAL_AI_MARKER_NAME
    return json.loads(marker.read_text()) if marker.exists() else None


@pytest.mark.parametrize("installed,ram,expected", [
    # The lineup (docs/DECISIONS.md entry 63): same choices as install.sh.
    (["llama3.2:latest", "ministral-3:3b"], 16, "ministral-3:3b"),  # recommended wins
    (["granite3.3:2b", "ministral-3:3b"], 8, "granite3.3:2b"),
    (["qwen3:4b", "ministral-3:3b"], 16, "ministral-3:3b"),
    (["qwen3:8b"], 16, "qwen3:8b"),                               # the only model there
    (["llama3.2:latest", "qwen3:4b"], 16, None),                  # neither is recommended
    (["a:1", "b:2"], 16, None),                                   # ambiguous: guess nothing
    ([], 16, None),
])
def test_mac_helper_records_the_installed_model(tmp_path, installed, ram, expected):
    srv = _fake_ollama(installed)
    try:
        marker = _run_helper(tmp_path, f"http://127.0.0.1:{srv.server_address[1]}", ram)
    finally:
        srv.shutdown()
    if expected is None:
        assert marker is None
    else:
        assert marker == {"base_url": "http://host.docker.internal:11434/v1",
                          "model": expected, "picture_model": ""}


@pytest.mark.parametrize("ram,apple,picture", [
    (48, True, "gemma4:12b"),
    (32, True, ""),       # no room beside the main model
    (48, False, None),    # an Intel Mac is not offered gpt-oss
])
def test_mac_helper_records_the_picture_model_only_where_it_fits(tmp_path, ram, apple, picture):
    srv = _fake_ollama(["gpt-oss:20b", "gemma4:12b"])
    try:
        marker = _run_helper(tmp_path, f"http://127.0.0.1:{srv.server_address[1]}", ram, apple)
    finally:
        srv.shutdown()
    if picture is None:
        assert marker is None
    else:
        assert (marker["model"], marker["picture_model"]) == ("gpt-oss:20b", picture)


def test_mac_helper_writes_nothing_and_clears_stale_marker_without_ollama(tmp_path):
    _write_local_ai_marker(tmp_path, model="gone:1b")
    assert _run_helper(tmp_path, "http://127.0.0.1:9") is None


def test_mac_helper_never_records_an_env_injecting_model_name(tmp_path):
    srv = _fake_ollama(["bad\nLICENSE_KEY=x"])
    try:
        assert _run_helper(tmp_path, f"http://127.0.0.1:{srv.server_address[1]}") is None
    finally:
        srv.shutdown()


def test_mac_detected_model_reaches_env_through_the_real_wizard(running_wizard, tmp_path):
    srv = _fake_ollama(["qwen3:4b"])
    try:
        _run_helper(tmp_path, f"http://127.0.0.1:{srv.server_address[1]}")
    finally:
        srv.shutdown()
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'value="local_auto" onclick="showProvider(\'local_auto\')" checked' in body
    _post(running_wizard, {
        "provider": "local_auto",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    assert "LOCAL_LLM_MODEL=qwen3:4b" in env
    assert "LOCAL_LLM_BASE_URL=http://host.docker.internal:11434/v1" in env
    assert "Qwen/Qwen3-Coder" not in env


def test_start_sh_records_the_model_on_mac_only_before_env_exists():
    """Invocation guard: the helper is useless unless start.sh calls it, on
    macOS, inside the no-.env branch (so an upgrade never overrides a saved
    choice), BEFORE the wizard container starts, and the bundle ships it."""
    script = (_REPO_ROOT / "packaging" / "bundle" / "start.sh").read_text()
    branch = script.index('if [[ ! -s .env ]]; then')
    call = script.index("bash ./record-local-ai.sh")
    wizard_run = script.index("docker run --rm --network bridge")
    assert branch < call < wizard_run
    assert 'uname -s)" = Darwin' in script[branch:call]
    builder = (_REPO_ROOT / "packaging" / "build_operator_bundle.py").read_text()
    assert '"record-local-ai.sh", out / "record-local-ai.sh"' in builder


def test_hand_entered_local_model_reaches_env(running_wizard):
    _post(running_wizard, {
        "provider": "local",
        "local_base_url": "http://host.docker.internal:11434/v1",
        "local_model": "qwen3:4b",
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert "LOCAL_LLM_MODEL=qwen3:4b" in open(wizard.ENV_PATH).read()


def test_hand_entered_local_model_cannot_inject_env_lines(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "provider": "local",
            "local_base_url": "http://gpu-box.lan:8000/v1",
            "local_model": "qwen3:4b\nLICENSE_KEY=forged",
            "db_choice": "local",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
            "license_key": MOCK_ENTITLEMENT,
        })
    assert exc_info.value.code == 400
    assert not os.path.exists(wizard.ENV_PATH)


# ── Bede's voice, and a re-run keeping what must be kept ────────────────

def _submit(base, **extra):
    fields = {"anthropic_key": "sk-ant-real-key", "db_choice": "local",
              "parent_password": "parentpass123", "child_pin": TEST_PIN,
              "license_key": MOCK_ENTITLEMENT, **extra}
    resp = _post(base, fields)
    assert resp.status == 200
    return dict(l.split("=", 1) for l in open(wizard.ENV_PATH).read().splitlines()
                if "=" in l and not l.startswith("#"))


# Owner ruling 2026-11-30 (docs/DECISIONS.md entry 46): an installed Bede is
# local-only for voice, so the wizard asks for no voice key and never
# suggests adding an OpenAI key for voice. These replaced tests that pinned
# the old OpenAI voice-key field.

def test_the_form_asks_for_no_voice_key(running_wizard):
    page = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'name="voice_key"' not in page and 'id="voice_key_field"' not in page
    assert "OpenAI key for the voice" not in page
    assert "never sends what it says to a cloud voice" in page
    # The local voice is on by default (owner ruling 2026-11-30).
    assert "reads aloud in its local voice" in page and "text-first" in page
    assert "No local voice is set up" not in page


def test_a_submitted_voice_key_is_ignored(running_wizard):
    env = _submit(running_wizard, voice_key="sk-voice-key-123")
    assert "OPENAI_API_KEY" not in env and "TTS_PROVIDER" not in env
    assert env["BEDE_ADAPTER_ORDER"] == "anthropic"


def test_the_openai_tutoring_key_is_written_and_connects_no_voice(running_wizard):
    env = _submit(running_wizard, provider="openai", openai_key="sk-proj-tutor-key",
                  voice_key="sk-other-voice-key")
    assert env["OPENAI_API_KEY"] == "sk-proj-tutor-key"
    assert env["BEDE_ADAPTER_ORDER"] == "openai"
    assert "TTS_PROVIDER" not in env


def test_a_rerun_keeps_secrets_an_earlier_openai_key_and_a_deliberate_speech_off(running_wizard):
    first = _submit(running_wizard)
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("OPENAI_API_KEY=sk-voice-key-123\n")
    second = _submit(running_wizard)
    for name in ("SECRET_KEY", "MASTER_SECRET", "POSTGRES_PASSWORD", "BEDE_APP_DB_PASSWORD"):
        assert second[name] == first[name], name
    # Kept for the text model (a backup the parent may have picked in the app).
    assert second["OPENAI_API_KEY"] == "sk-voice-key-123"
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("TTS_PROVIDER=none\n")
    third = _submit(running_wizard, voice_key="sk-another-key-456")
    assert third["TTS_PROVIDER"] == "none"
    assert third["OPENAI_API_KEY"] == "sk-voice-key-123"
    assert third["SECRET_KEY"] == first["SECRET_KEY"]


def test_a_rerun_keeps_a_local_voice_and_says_so(running_wizard):
    """The local voice is the only voice an installed Bede can have, so a
    re-run keeps TTS_PROVIDER=local beside the LOCAL_TTS_URL it already kept."""
    _submit(running_wizard)
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("TTS_PROVIDER=local\nLOCAL_TTS_URL=http://voice:5000\n")
    page = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert "local voice is kept" in page
    env = _submit(running_wizard)
    assert env["TTS_PROVIDER"] == "local"
    assert env["LOCAL_TTS_URL"] == "http://voice:5000"


def test_a_rerun_drops_settings_an_installed_bede_refuses_at_boot(running_wizard):
    """TTS_PROVIDER=openai and TRANSCRIPTION_PROVIDER=openai stop an installed
    Bede from starting (owner ruling 2026-11-30), so a re-run never carries
    them forward; local transcription is kept."""
    _submit(running_wizard)
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("TTS_PROVIDER=openai\nTRANSCRIPTION_PROVIDER=openai\n")
    env = _submit(running_wizard)
    assert "TTS_PROVIDER" not in env and "TRANSCRIPTION_PROVIDER" not in env
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("TRANSCRIPTION_PROVIDER=local\n")
    env = _submit(running_wizard)
    assert env["TRANSCRIPTION_PROVIDER"] == "local"


def test_the_form_never_prints_a_stored_key(running_wizard):
    _submit(running_wizard)
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("OPENAI_API_KEY=sk-voice-key-123\n")
    page = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert "sk-voice-key-123" not in page and "voice is connected" not in page


def test_a_rerun_keeps_settings_the_wizard_does_not_manage(running_wizard):
    _submit(running_wizard)
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("RESEND_API_KEY=re_sample_mail_key\nSANDBOX_PIN=482913\nANTHROPIC_API_KEY=old-removed\n")
    env = _submit(running_wizard, anthropic_key="sk-ant-new")
    assert env["RESEND_API_KEY"] == "re_sample_mail_key" and env["SANDBOX_PIN"] == "482913"
    assert env["ANTHROPIC_API_KEY"] == "sk-ant-new"




# ── Adaptive layout ──────────────────────────────────────────────────────────
# Every installer opens these pages, on whatever screen the family has: a phone
# held either way, a tablet, a laptop or a desktop. jsdom-style checks cannot
# see layout, so the rendering itself is measured by hand in real Chromium
# (scripts/adaptive_layout_check.cjs); these pin the CSS that makes it work.
import re as _re

_ALL_PAGES = {
    "consent": lambda: wizard.render_consent(),
    "form": lambda: wizard.render_form(),
    "success": lambda: wizard.render_success({}),
    "declined": lambda: wizard.render_declined(),
}


def _style(page: str) -> str:
    return page.split("<style>", 1)[1].split("</style>", 1)[0]


@pytest.mark.parametrize("name", sorted(_ALL_PAGES))
def test_every_page_sizes_to_the_device(name):
    page = _ALL_PAGES[name]()
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page


def test_the_page_uses_rem_so_a_persons_own_text_size_applies():
    css = _style(wizard.render_form())
    # No pixel font sizes or pixel column width: those ignore the browser's
    # and the system's text size setting.
    assert not _re.search(r"font-size:\s*\d+px", css)
    assert _re.search(r"body \{[^}]*max-width:\s*[\d.]+rem", css)


def test_a_tapped_field_does_not_zoom_a_phone():
    # A phone zooms the page when a field under 16px is focused, and leaves it
    # zoomed sideways.
    css = _style(wizard.render_form())
    rule = _re.search(r"input\[type=text\], input\[type=password\] \{([^}]*)\}", css).group(1)
    assert "font-size: 1rem" in rule


def test_controls_are_large_enough_to_tap():
    css = _style(wizard.render_form())
    for selector in (r"\n  button \{", r"\.narration-btn, \.mic-btn \{", r"input\[type=text\], input\[type=password\] \{"):
        rule = _re.search(selector + r"([^}]*)\}", css).group(1)
        assert "min-height: 2.75rem" in rule, selector


def test_narrow_and_short_screens_tighten_the_page():
    css = _style(wizard.render_form())
    assert "@media (max-width: 30rem)" in css
    assert "@media (max-height: 30rem)" in css
    # Long addresses and keys wrap instead of pushing the page sideways.
    assert "overflow-wrap: anywhere" in css


def test_the_consent_notice_box_fits_a_short_screen():
    page = wizard.render_consent()
    assert "max-height:340px" not in page
    assert _re.search(r"#consent-notice \{ max-height: min\([\d.]+rem, \d+vh\); \}", _style(page))


def test_no_parent_password_is_asked_and_password_sign_in_is_closed(running_wizard):
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'name="parent_password"' not in body
    _post(running_wizard, {
        "anthropic_key": "sk-ant-test",
        "db_choice": "local",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    assert "BEDE_PASSWORDLESS_SETUP=true\n" in env
    assert "PARENT_PASSWORD=pbkdf2:" in env


def _family_fields(**extra):
    return {"provider": "anthropic", "anthropic_key": "sk-ant-test", "db_choice": "local",
            "child_pin": TEST_PIN, "license_key": MOCK_ENTITLEMENT, **extra}


def _env_lines():
    with open(wizard.ENV_PATH, encoding="utf-8") as f:
        return f.read().splitlines()


def test_a_family_is_asked_once_about_languages_and_english_is_the_default(running_wizard):
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'name="languages" value="en" checked' in body
    assert 'name="languages" value="es" >' in body
    _post(running_wizard, _family_fields(languages="en"))
    # LOCALE is what makes Parent Setup require each child's sex, so an
    # English-only family never gets the line.
    assert not [line for line in _env_lines() if line.startswith("LOCALE")]


def test_choosing_spanish_is_saved_and_shown_on_the_next_run(running_wizard):
    _post(running_wizard, _family_fields(languages="es"))
    assert _env_lines().count("LOCALE=es") == 1
    body = urllib.request.urlopen(f"{running_wizard}/").read().decode()
    assert 'name="languages" value="es" checked' in body
    _post(running_wizard, _family_fields(languages="en"))
    assert "LOCALE=es" not in _env_lines()


def test_a_form_without_the_language_question_keeps_the_existing_setting(running_wizard, monkeypatch):
    with open(wizard.ENV_PATH, "w", encoding="utf-8") as f:
        f.write("LOCALE=es\n")
    _post(running_wizard, _family_fields())
    assert _env_lines().count("LOCALE=es") == 1
    monkeypatch.setattr(wizard, "DEPLOYMENT_CONTEXT", "campus")
    assert 'name="languages"' not in wizard.render_form()


def test_an_unknown_language_answer_is_refused(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as refused:
        _post(running_wizard, _family_fields(languages="fr\nX=1"))
    assert refused.value.code == 400
    assert not os.path.exists(wizard.ENV_PATH)
