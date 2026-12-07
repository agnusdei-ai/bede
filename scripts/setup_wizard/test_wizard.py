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

# A qualified configuration for tests only. The real list
# (packaging/local-ai/qualified-configurations.json) starts empty, so without
# this every test would meet Setup paused; tests about pausing opt out with
# @pytest.mark.unqualified.
TEST_DIGEST = "ab" * 32
TEST_ENTRY = {
    "id": "test-home-macos-arm64", "profile": "home", "role": "this_computer",
    "platform": "macos", "arch": "arm64", "min_memory_gb": 24,
    "runtime": "ollama", "runtime_versions": ["0.40.21"],
    "model": "ministral-3:3b-instruct-2512-q4_K_M", "model_digest": TEST_DIGEST, "num_ctx": 32768,
    "register_entry": 0, "evidence": ["test only"],
}
TEST_HOST = {"platform": "macos", "arch": "arm64", "memory_gb": 24}
TEST_RUNTIME = {"name": "ollama", "version": "0.40.21", "models": {TEST_ENTRY["model"]: TEST_DIGEST}}


@pytest.fixture(autouse=True)
def qualified_here(monkeypatch, request):
    wizard._SERVER.clear()
    if request.node.get_closest_marker("unqualified"):
        monkeypatch.setattr(wizard, "QUALIFIED", [])
        yield
        wizard._SERVER.clear()
        return
    monkeypatch.setattr(wizard, "QUALIFIED", [TEST_ENTRY, {**TEST_ENTRY, "id": "test-school-macos-arm64", "profile": "school"}])
    monkeypatch.setattr(wizard, "HOST", dict(TEST_HOST))
    monkeypatch.setattr(wizard, "AI_RUNTIME", dict(TEST_RUNTIME))
    yield
    wizard._SERVER.clear()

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


def _review_token(body):
    m = re.search(r'name="review_token" value="([^"]+)"', body)
    return m.group(1) if m else ""


def _post(base_url, fields):
    """Continue, then Confirm on the review page: the two steps a parent takes.
    Nothing is written by the first; a validation error raises on it."""
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(f"{base_url}/submit", data=data, method="POST")
    review = urllib.request.urlopen(req).read().decode()
    assert "Check your answers" in review and 'action="/confirm"' in review, review[:500]
    token = _review_token(review)
    confirm = urllib.parse.urlencode({"review_token": token}).encode()
    return urllib.request.urlopen(urllib.request.Request(f"{base_url}/confirm", data=confirm, method="POST"))


def test_get_renders_form(running_wizard):
    resp = urllib.request.urlopen(f"{running_wizard}/")
    body = resp.read().decode()
    assert resp.status == 200
    assert "Welcome to Bede" in body
    assert "Bede's AI" in body and TEST_ENTRY["model"] in body
    for cloud in ("anthropic_key", "openai_key", "mistral_key", 'value="anthropic"', 'value="openai"'):
        assert cloud not in body


def test_weak_pin_rejected_without_writing_env(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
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
            "db_choice": "local",
            "parent_password": "short",
            "child_pin": TEST_PIN,
        })
    assert exc_info.value.code == 400
    assert "12 characters" in exc_info.value.read().decode()


def test_managed_db_without_url_rejected(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
            "db_choice": "managed",
            "parent_password": "parentpass123",
            "child_pin": TEST_PIN,
        })
    assert exc_info.value.code == 400
    assert "connection string" in exc_info.value.read().decode()


def test_missing_license_key_rejected_without_writing_env(running_wizard):
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        _post(running_wizard, {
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
    assert "Enter the activation code provided for your Bede pilot" in body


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
    assert "BEDE_ADAPTER_ORDER=local\nBEDE_FORCE_ADAPTER=local\n" in env
    assert "LOCAL_LLM_BASE_URL=http://host.docker.internal:11434/v1" in env
    assert f"LOCAL_LLM_MODEL={TEST_ENTRY['model']}" in env
    assert "ANTHROPIC_API_KEY" not in env and "OPENAI_API_KEY" not in env and "MISTRAL_API_KEY" not in env
    assert "COMPOSE_PROFILES=local-db" in env
    assert "POSTGRES_PASSWORD=" in env
    assert "@db:5432/bede" in env
    assert "PARENT_PASSWORD=parentpass123" in env
    assert f"CHILD_PIN={TEST_PIN}" in env
    assert f"LICENSE_KEY={MOCK_ENTITLEMENT}" in env
    assert "CORS_ORIGINS=https://localhost,https://192.168.1.50,http://ui:80" in env

    mode = stat.S_IMODE(os.stat(wizard.ENV_PATH).st_mode)
    assert mode == 0o600


def test_local_db_gives_the_api_the_runtime_role_and_the_migrator_the_owner(running_wizard):
    """The API connects as bede_app, which cannot change the schema; only the
    migrate service gets the `sage` owner connection (core/db_migrate.py)."""
    _post(running_wizard, {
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


def test_the_local_model_hint_does_not_promise_a_default():
    """A blank model name never meant "Bede's default" for Ollama (the code
    default was a vLLM name no Ollama serves), and now is refused."""
    source = open(wizard.__file__, encoding="utf-8").read()
    assert "Leave blank to use Bede" not in source
    assert "Model name (optional)" not in source


def _write_local_ai_marker(tmp_path, model="qwen3:8b", base_url="http://host.docker.internal:11434/v1"):
    (tmp_path / wizard.LOCAL_AI_MARKER_NAME).write_text(
        json.dumps({"base_url": base_url, "model": model})
    )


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
    # The qualified model is written, never the marker's own choice.
    assert f"LOCAL_LLM_MODEL={TEST_ENTRY['model']}" in env
    assert "ANTHROPIC_API_KEY" not in env

    # Transient install-time state — not something a family should find
    # lying around afterward.
    assert not (tmp_path / wizard.LOCAL_AI_MARKER_NAME).exists()


def test_valid_managed_db_submission_has_no_local_db_settings(running_wizard):
    _post(running_wizard, {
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
        "db_choice": "local",
        "parent_password": "parentpass123-first",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    _post(running_wizard, {
        "db_choice": "local",
        "parent_password": "parentpass123-second",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert os.path.exists(wizard.ENV_PATH + ".backup")
    assert "parentpass123-first" in open(wizard.ENV_PATH + ".backup").read()
    assert "parentpass123-second" in open(wizard.ENV_PATH).read()


def test_shutdown_signal_fires_after_success(running_wizard):
    _post(running_wizard, {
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
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": wizard.SUGGESTED_CHILD_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    assert resp.status == 200
    assert f"CHILD_PIN={wizard.SUGGESTED_CHILD_PIN}" in open(wizard.ENV_PATH).read()


def test_campus_pilot_location_is_written_only_when_approved(monkeypatch):
    """The site bound license must reach the API in campus mode."""
    monkeypatch.setattr(wizard, "DEPLOYMENT_CONTEXT", "campus")
    monkeypatch.setattr(wizard, "APPROVED_CAMPUS_ID", "bede-mac-pilot-2026")
    fields = {
        "db_choice": "local",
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
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    }
    _post(running_wizard, fields).close()
    _post(running_wizard, {**fields, "parent_password": "parentpass123-new"}).close()
    for path in (tmp_path / ".env", tmp_path / ".env.backup"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert list(tmp_path.glob(".env-tmp-*")) == []


def test_symlinked_env_does_not_overwrite_another_file(running_wizard, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched", encoding="utf-8")
    (tmp_path / ".env").symlink_to(outside)
    with pytest.raises(urllib.error.HTTPError) as exc:
        _post(running_wizard, {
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
    assert "does not transmit a child" in body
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


def _run_helper(bundle_dir, url, ram_gib=16, family=None):
    env = {**os.environ, "BEDE_OLLAMA_URL": url, "BEDE_HOST_RAM_BYTES": str(ram_gib * _GIB)}
    env.pop("BEDE_MODEL_FAMILY", None)
    if family:
        env["BEDE_MODEL_FAMILY"] = family
    # macOS CI sets BEDE_TEST_BASH=/bin/bash so the helper is exercised under
    # the bash 3.2 the Mac app actually runs it with.
    shell = os.environ.get("BEDE_TEST_BASH", "bash")
    subprocess.run([shell, str(_HELPER), str(bundle_dir)], env=env, check=True, timeout=20)
    marker = _Path(bundle_dir) / wizard.LOCAL_AI_MARKER_NAME
    return json.loads(marker.read_text()) if marker.exists() else None


@pytest.mark.parametrize("installed,ram,family,expected", [
    # Default lineup (docs/DECISIONS.md entry 43): same RAM tiers as install.sh.
    (["llama3.2:latest", "ministral-3:3b"], 16, None, "ministral-3:3b"),  # recommended wins
    (["granite3.3:2b", "ministral-3:3b"], 8, None, "granite3.3:2b"),
    (["qwen3:4b", "ministral-3:3b"], 16, None, "ministral-3:3b"),       # default beats Qwen
    (["qwen3:4b", "ministral-3:3b"], 16, "qwen", "qwen3:4b"),           # unless Qwen is asked for
    # A Mac that already runs the Qwen model keeps it.
    (["llama3.2:latest", "qwen3:4b"], 16, None, "qwen3:4b"),
    (["qwen3:1.7b", "qwen3:4b"], 8, None, "qwen3:1.7b"),
    (["qwen3:8b"], 16, None, "qwen3:8b"),                               # the only model there
    (["a:1", "b:2"], 16, None, None),                                   # ambiguous: guess nothing
    ([], 16, None, None),
])
def test_mac_helper_records_the_installed_model(tmp_path, installed, ram, family, expected):
    srv = _fake_ollama(installed)
    try:
        marker = _run_helper(tmp_path, f"http://127.0.0.1:{srv.server_address[1]}", ram, family)
    finally:
        srv.shutdown()
    if expected is None:
        assert marker is None
    else:
        assert marker == {"base_url": "http://host.docker.internal:11434/v1", "model": expected}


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
    _post(running_wizard, {
        "db_choice": "local",
        "parent_password": "parentpass123",
        "child_pin": TEST_PIN,
        "license_key": MOCK_ENTITLEMENT,
    })
    env = open(wizard.ENV_PATH).read()
    # The helper's marker no longer chooses the model: the qualified one does.
    assert f"LOCAL_LLM_MODEL={TEST_ENTRY['model']}" in env and "qwen3:4b" not in env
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


# ── Bede's voice, and a re-run keeping what must be kept ────────────────

def _submit(base, **extra):
    fields = {"db_choice": "local",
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
    assert env["BEDE_ADAPTER_ORDER"] == "local"


def test_a_rerun_keeps_secrets_and_speech_off_but_drops_an_online_ai_key(running_wizard):
    first = _submit(running_wizard)
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("OPENAI_API_KEY=sk-voice-key-123\n")
    second = _submit(running_wizard)
    for name in ("SECRET_KEY", "MASTER_SECRET", "POSTGRES_PASSWORD", "BEDE_APP_DB_PASSWORD"):
        assert second[name] == first[name], name
    # Not carried forward: lessons never go to an online provider now. The
    # previous file stays as .env.backup.
    assert "OPENAI_API_KEY" not in second
    assert "OPENAI_API_KEY=sk-voice-key-123" in open(wizard.ENV_PATH + ".backup").read()
    with open(wizard.ENV_PATH, "a") as handle:
        handle.write("TTS_PROVIDER=none\n")
    third = _submit(running_wizard, voice_key="sk-another-key-456")
    assert third["TTS_PROVIDER"] == "none"
    assert "OPENAI_API_KEY" not in third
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
    env = _submit(running_wizard)
    assert env["RESEND_API_KEY"] == "re_sample_mail_key" and env["SANDBOX_PIN"] == "482913"
    assert "ANTHROPIC_API_KEY" not in env          # an online AI key is not carried forward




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


# ── Check your answers: nothing is written until Confirm ───────────────────

REVIEW_FIELDS = {
    "db_choice": "local",
    "parent_password": "parentpass123-review",
    "child_pin": TEST_PIN,
    "license_key": MOCK_ENTITLEMENT,
}


def _continue(base, fields):
    return _raw_post(base, "/submit", fields)


def test_continue_shows_the_answers_and_writes_nothing(running_wizard, tmp_path):
    status, body = _continue(running_wizard, REVIEW_FIELDS)
    assert status == 200
    assert "Check your answers" in body and "Nothing has been saved yet" in body
    assert TEST_PIN in body                       # the parent writes the PIN down
    assert "parentpass123-review" not in body     # the password is never echoed
    assert "Set (20 characters)" in body
    assert 'action="/confirm"' in body and 'action="/edit"' in body
    assert not (tmp_path / ".env").exists()
    assert not wizard._shutdown_event.is_set()


def test_confirm_writes_exactly_what_was_reviewed(running_wizard, tmp_path):
    _, body = _continue(running_wizard, REVIEW_FIELDS)
    status, done = _raw_post(running_wizard, "/confirm", {"review_token": _review_token(body)})
    assert status == 200
    env = (tmp_path / ".env").read_text()
    assert "PARENT_PASSWORD=parentpass123-review\n" in env
    assert f"CHILD_PIN={TEST_PIN}\n" in env


def test_change_my_answers_brings_back_the_form_filled_in(running_wizard, tmp_path):
    _, body = _continue(running_wizard, REVIEW_FIELDS)
    token = _review_token(body)
    status, form = _raw_post(running_wizard, "/edit", {"review_token": token})
    assert status == 200
    assert "Change anything you need" in form
    assert f'value="{TEST_PIN}"' in form
    assert f'name="review_token" value="{token}"' in form
    assert "parentpass123-review" not in form     # kept on the server, not in the page
    assert "Leave this blank to keep the password you already typed" in form
    assert not (tmp_path / ".env").exists()

    # Change the PIN, leave the password blank: the typed password is kept.
    new_pin = wizard.suggest_pin()
    changed = {**REVIEW_FIELDS, "parent_password": "", "child_pin": new_pin, "review_token": token}
    status, body2 = _continue(running_wizard, changed)
    assert status == 200 and new_pin in body2
    assert not (tmp_path / ".env").exists()
    _raw_post(running_wizard, "/confirm", {"review_token": _review_token(body2)})
    env = (tmp_path / ".env").read_text()
    assert f"CHILD_PIN={new_pin}\n" in env
    assert "PARENT_PASSWORD=parentpass123-review\n" in env


def test_a_wrong_or_used_token_writes_nothing(running_wizard, tmp_path):
    _, body = _continue(running_wizard, REVIEW_FIELDS)
    token = _review_token(body)
    status, _ = _raw_post(running_wizard, "/confirm", {"review_token": "not-the-token"})
    assert status == 409 and not (tmp_path / ".env").exists()
    status, _ = _raw_post(running_wizard, "/edit", {"review_token": "not-the-token"})
    assert status == 409
    status, _ = _raw_post(running_wizard, "/confirm", {"review_token": token})
    assert status == 200
    (tmp_path / ".env").unlink()
    status, _ = _raw_post(running_wizard, "/confirm", {"review_token": token})
    assert status == 409 and not (tmp_path / ".env").exists()


def test_confirm_and_edit_need_consent_first(fresh_wizard, tmp_path):
    for path in ("/confirm", "/edit"):
        status, _ = _raw_post(fresh_wizard, path, {"review_token": "x"})
        assert status == 403
    assert not (tmp_path / ".env").exists()


def test_an_invalid_answer_still_returns_the_form_not_the_review(running_wizard, tmp_path):
    status, body = _continue(running_wizard, {**REVIEW_FIELDS, "child_pin": "123456"})
    assert status == 400
    assert "Check your answers" not in body
    assert not (tmp_path / ".env").exists()


# ── Finding this computer on the network, and checking tablets can too ─────

import socket as _socket  # noqa: E402
import struct as _struct  # noqa: E402


class _StubDNS:
    """A real DNS server on loopback answering from a table, so the wizard's
    own packet building and parsing are exercised, compression included."""

    def __init__(self, records):
        self.records = records          # {(name, qtype): [answers]}
        self.asked = []
        self.sock = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    @staticmethod
    def _name(n):
        return b"".join(bytes([len(p)]) + p.encode() for p in n.strip(".").split(".")) + b"\0"

    def _serve(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(512)
            except OSError:
                return
            pos, labels = 12, []
            while data[pos]:
                labels.append(data[pos + 1:pos + 1 + data[pos]].decode())
                pos += 1 + data[pos]
            qname, qtype = ".".join(labels).lower(), _struct.unpack(">H", data[pos + 1:pos + 3])[0]
            self.asked.append((qname, qtype))
            question = data[12:pos + 5]
            answers = self.records.get((qname, qtype), [])
            rcode = 0 if answers else 3
            out = data[:2] + _struct.pack(">HHHHH", 0x8180 | rcode, 1, len(answers), 0, 0) + question
            for a in answers:
                if qtype == 1:
                    rdata = _socket.inet_aton(a)
                elif qtype == 28:
                    rdata = _socket.inet_pton(_socket.AF_INET6, a)
                else:
                    rdata = self._name(a)
                out += b"\xc0\x0c" + _struct.pack(">HHIH", qtype, 1, 60, len(rdata)) + rdata
            self.sock.sendto(out, addr)

    _real_query = staticmethod(wizard._dns_query)

    def query(self, name, qtype, server, *_, **__):
        # The wizard decides WHICH server; the stub stands in for it.
        return self._real_query(name, qtype, "127.0.0.1", self.port, timeout=1.0)

    def close(self):
        self.sock.close()


HOME = {"ip": "192.168.1.23", "prefix": "24", "gateway": "192.168.1.1", "dhcp": "yes",
        "dns": "192.168.1.1", "search": "lan", "short": "family-mac"}


@pytest.fixture
def router():
    stub = _StubDNS({
        ("23.1.168.192.in-addr.arpa", 12): ["Familys-MacBook.lan."],
        ("familys-macbook.lan", 1): ["192.168.1.23"],
        ("family-mac.lan", 1): ["192.168.1.23"],
        ("printer.lan", 1): ["192.168.1.40"],
        ("bede6.lan", 28): ["fd12::23"],
    })
    yield stub
    stub.close()


def test_the_wire_format_reads_a_aaaa_ptr_and_no_such_name(router):
    assert wizard._dns_query("printer.lan", 1, "127.0.0.1", router.port) == ["192.168.1.40"]
    assert wizard._dns_query("bede6.lan", 28, "127.0.0.1", router.port) == ["fd12::23"]
    assert wizard._dns_query("23.1.168.192.in-addr.arpa", 12, "127.0.0.1", router.port) == ["familys-macbook.lan"]
    assert wizard._dns_query("nobody.lan", 1, "127.0.0.1", router.port) == []


def test_only_a_private_dns_server_is_ever_asked():
    asked = []
    fake = lambda name, qtype, server: asked.append(server) or ["192.168.1.23"]
    net = {**HOME, "dns": "8.8.8.8,1.1.1.1,2001:4860:4860::8888"}
    assert wizard.router_dns_servers(net) == []
    assert wizard.discover_lan_name(net, fake) == ""
    wizard.check_lan_network("192.168.1.23", "family-mac.lan", net, fake)
    assert asked == []
    assert wizard.router_dns_servers({**HOME, "dns": "8.8.8.8,192.168.1.1"}) == ["192.168.1.1"]


def test_discovery_finds_the_name_the_router_already_has(router):
    assert wizard.discover_lan_name(HOME, router.query) == "familys-macbook.lan"
    # The router's name for this address comes first, then short name + domain.
    assert wizard.lan_name_candidates(HOME, router.query) == ["familys-macbook.lan", "family-mac.lan"]


def test_discovery_skips_a_name_that_leads_somewhere_else(router):
    router.records[("23.1.168.192.in-addr.arpa", 12)] = ["printer.lan"]
    assert wizard.discover_lan_name(HOME, router.query) == "family-mac.lan"


def test_discovery_offers_nothing_rather_than_a_guess(router):
    net = {**HOME, "ip": "192.168.1.99", "short": "other"}
    assert wizard.discover_lan_name(net, router.query) == ""


def test_a_name_leading_here_passes_and_dhcp_asks_for_a_reservation(router):
    checks = dict((s, m) for s, m in wizard.check_lan_network("192.168.1.23", "family-mac.lan", HOME, router.query)
                  if s != "ok") 
    statuses = [s for s, _ in wizard.check_lan_network("192.168.1.23", "family-mac.lan", HOME, router.query)]
    assert "fail" not in statuses
    assert "reserve 192.168.1.23" in checks["warn"] and "http://192.168.1.1" in checks["warn"]


def test_a_name_leading_elsewhere_or_unknown_stops_setup(router):
    msg = wizard.lan_network_problem({"lan_mode": "yes", "lan_ip": "192.168.1.23", "lan_host": "printer.lan"},
                                     HOME, router.query)
    assert "192.168.1.40" in msg and "not to this computer" in msg
    msg = wizard.lan_network_problem({"lan_mode": "yes", "lan_ip": "192.168.1.23", "lan_host": "nobody.lan"},
                                     HOME, router.query)
    assert "does not know nobody.lan" in msg and "familys-macbook.lan" in msg


def test_an_address_off_the_routers_network_stops_setup(router):
    msg = wizard.lan_network_problem({"lan_mode": "yes", "lan_ip": "10.0.0.5", "lan_host": "family-mac.lan"},
                                     HOME, router.query)
    assert "not on the same network as your router" in msg


def test_a_router_that_cannot_be_asked_does_not_block_setup():
    def down(name, qtype, server):
        raise OSError("no route")
    fields = {"lan_mode": "yes", "lan_ip": "192.168.1.23", "lan_host": "family-mac.lan"}
    assert wizard.lan_network_problem(fields, HOME, down) == ""
    statuses = [s for s, _ in wizard.check_lan_network("192.168.1.23", "family-mac.lan", HOME, down)]
    assert "unknown" in statuses
    assert wizard.lan_network_problem(fields, {**HOME, "dns": ""}, down) == ""


def test_tablets_off_means_no_network_check():
    assert wizard.lan_network_problem({"lan_ip": "8.8.8.8", "lan_host": "x"}, HOME, lambda *a: []) == ""


def test_the_form_prefills_what_was_found(router, monkeypatch):
    monkeypatch.setattr(wizard, "_DISCOVERED", wizard._discovered_network(HOME, router.query))
    page = wizard.render_form()
    assert 'name="lan_ip" value="192.168.1.23"' in page
    assert 'name="lan_host" value="familys-macbook.lan"' in page
    assert "Found on your network" in page and "192.168.1.1" in page
    assert 'id="lan_settings" style="display:none"' in page   # still off until the parent turns it on


def test_the_review_page_and_the_submit_check_use_the_router(running_wizard, router, monkeypatch, tmp_path):
    monkeypatch.setattr(wizard, "NETWORK", HOME)
    monkeypatch.setattr(wizard, "_dns_query", router.query)
    lan = {**REVIEW_FIELDS, "lan_mode": "yes", "lan_ip": "192.168.1.23"}
    status, body = _continue(running_wizard, {**lan, "lan_host": "nobody.lan"})
    assert status == 400 and "does not know nobody.lan" in body
    status, body = _continue(running_wizard, {**lan, "lan_host": "family-mac.lan"})
    assert status == 200 and "Network check" in body, re.findall(r"class=.error.>([^<]*)", body)
    assert "finds family-mac.lan at 192.168.1.23" in body
    assert not (tmp_path / ".env").exists()


def test_the_success_page_reminds_a_dhcp_home_to_keep_the_address(monkeypatch):
    monkeypatch.setattr(wizard, "NETWORK", HOME)
    page = wizard.render_success({"lan_mode": "yes", "lan_ip": "192.168.1.23", "lan_host": "family-mac.lan"})
    assert "Keep this address" in page and "http://192.168.1.1" in page
    monkeypatch.setattr(wizard, "NETWORK", {**HOME, "dhcp": "no"})
    page = wizard.render_success({"lan_mode": "yes", "lan_ip": "192.168.1.23", "lan_host": "family-mac.lan"})
    assert "Keep this address" not in page


# ── detect-network.sh: what the launcher reads from the host ───────────────

import subprocess as _subprocess  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

_DETECT = _Path(__file__).with_name("detect-network.sh")

_FAKE_LINUX = {
    "uname": "echo Linux",
    "hostname": "echo family-pc",
    "ip": '''case "$*" in
  "-4 route show default") echo "default via 192.168.1.1 dev wlp2s0 proto dhcp src 192.168.1.23 metric 600";;
  "-4 -o addr show dev wlp2s0 scope global") echo "3: wlp2s0 inet 192.168.1.23/24 brd 192.168.1.255 scope global dynamic noprefixroute wlp2s0";;
esac''',
    "resolvectl": '''case "$1" in dns) echo "Link 3 (wlp2s0): 192.168.1.1 fd00::1";; domain) echo "Link 3 (wlp2s0): lan ~.";; esac''',
}
_FAKE_MAC = {
    "uname": "echo Darwin",
    "route": "printf '    gateway: 10.0.0.1\\n  interface: en0\\n'",
    "ipconfig": '''case "$*" in "getifaddr en0") echo 10.0.0.42;; "getoption en0 subnet_mask") echo 255.255.252.0;; "getpacket en0") echo "yiaddr = 10.0.0.42";; esac''',
    "scutil": '''case "$1" in --dns) printf '  search domain[0] : attlocal.net\\n  nameserver[0] : 10.0.0.1\\n  nameserver[1] : 10.0.0.1\\n';; --get) echo Familys-MacBook;; esac''',
}


def _detect(tmp_path, fakes):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in fakes.items():
        f = bindir / name
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o755)
    out = _subprocess.run(["bash", str(_DETECT)], capture_output=True, text=True, check=True,
                          env={"PATH": f"{bindir}:/usr/bin:/bin"}).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


def test_detect_reads_a_linux_host(tmp_path):
    got = _detect(tmp_path, _FAKE_LINUX)
    got.pop("HOST_LINKS")
    assert got == {"HOST_LAN_IP": "192.168.1.23", "HOST_LAN_PREFIX": "24", "HOST_GATEWAY": "192.168.1.1",
                   "HOST_DHCP": "yes", "HOST_DNS": "192.168.1.1,fd00::1", "HOST_SEARCH_DOMAIN": "lan",
                   "HOST_SHORTNAME": "family-pc"}


def test_detect_reads_a_mac_host(tmp_path):
    got = _detect(tmp_path, _FAKE_MAC)
    got.pop("HOST_LINKS")
    assert got == {"HOST_LAN_IP": "10.0.0.42", "HOST_LAN_PREFIX": "22", "HOST_GATEWAY": "10.0.0.1",
                   "HOST_DHCP": "yes", "HOST_DNS": "10.0.0.1", "HOST_SEARCH_DOMAIN": "attlocal.net",
                   "HOST_SHORTNAME": "Familys-MacBook"}


def test_detect_with_nothing_found_still_prints_every_key(tmp_path):
    got = _detect(tmp_path, {"uname": "echo Linux"})
    assert set(got) == {"HOST_LAN_IP", "HOST_LAN_PREFIX", "HOST_GATEWAY", "HOST_DHCP", "HOST_DNS",
                        "HOST_SEARCH_DOMAIN", "HOST_SHORTNAME", "HOST_LINKS"}
    assert got["HOST_DHCP"] == "unknown"


# ── Connections: wired speed, Wi-Fi band and generation, and the choice ────

WIRED_25 = "en5|wired|192.168.1.30|24|2500||||0"
LINKS_RAW = ";".join([
    "en0|wifi|192.168.1.23|24|1200|5|6|-55|1",
    "en7|wired|192.168.1.31|24|1000||||0",
    WIRED_25,
    "en9|wifi|8.8.8.8|24|100|2.4|4|-50|0",          # a public address is never offered
    "garbage",
])


def test_connections_are_read_and_a_public_address_is_dropped():
    links = wizard.parse_links(LINKS_RAW)
    assert [l["iface"] for l in links] == ["en0", "en7", "en5"]
    wifi = links[0]
    assert (wifi["kind"], wifi["band"], wifi["gen"], wifi["signal_dbm"], wifi["default"]) == ("wifi", "5", "6", -55, True)
    assert links[2]["speed_mbps"] == 2500


def test_labels_name_band_generation_speed_and_signal():
    links = wizard.parse_links(LINKS_RAW)
    assert wizard.link_label(links[0]) == "Wi-Fi, 5 GHz, Wi-Fi 6, strong signal: 192.168.1.23 (en0)"
    assert wizard.link_label(links[2]) == "Wired Ethernet, 2.5 Gbit/s: 192.168.1.30 (en5)"
    sixe = wizard.parse_links("w|wifi|10.0.0.2|24|2400|6|6E|-70|1")[0]
    assert wizard.link_label(sixe) == "Wi-Fi, 6 GHz, Wi-Fi 6E, fair signal: 10.0.0.2 (w)"
    ten = wizard.parse_links("e|wired|10.0.0.3|24|10000||||1")[0]
    assert "10 Gbit/s" in wizard.link_label(ten)


def test_the_recommendation_is_wired_fastest_then_the_better_wifi():
    links = wizard.parse_links(LINKS_RAW)
    assert wizard.recommended_link(links)["iface"] == "en5"          # 2.5 Gbit/s wired
    wifi_only = wizard.parse_links("a|wifi|10.0.0.2|24||2.4|4|-40|1;b|wifi|10.0.0.3|24||5|5|-60|0")
    assert wizard.recommended_link(wifi_only)["iface"] == "b"        # 5 GHz over 2.4 GHz
    assert wizard.recommended_link([]) is None


def test_advice_steers_to_a_cable_and_away_from_crowded_or_weak_wifi():
    links = wizard.parse_links(LINKS_RAW)
    text = " ".join(m for _, m in wizard.link_advice(links[0], links))
    assert "also has a wired connection (192.168.1.31)" in text
    weak24 = wizard.parse_links("w|wifi|10.0.0.2|24|72|2.4|4|-80|1")
    adv = wizard.link_advice(weak24[0], weak24)
    statuses = [s for s, _ in adv]
    text = " ".join(m for _, m in adv)
    assert statuses.count("warn") == 3                                   # Wi-Fi, 2.4 GHz, weak
    assert "2.4 GHz" in text and "weak (-80 dBm)" in text and "network cable" in text
    wired = [s for s, _ in wizard.link_advice(links[2], links)]
    assert "warn" not in wired and "fail" not in wired


def test_the_network_need_is_computed_from_bedes_audio_not_guessed():
    assert wizard.TABLET_SPEAKING_MBPS == 0.256 and wizard.BEDE_SPEAKING_MBPS == 0.384
    text = " ".join(m for _, m in wizard.link_advice(wizard.parse_links(WIRED_25)[0], []))
    assert "about 6 Mbit/s even with 10 tablets" in text
    # Both rates are read from the code that sends the audio.
    root = _Path(__file__).resolve().parents[2]
    assert "encodeWav(samples, 16000)" in (root / "homeschool-tutor/src/hooks/useVoiceRecorder.ts").read_text()
    assert "SAMPLE_RATE = 24000" in (root / "voice-service/server.py").read_text()


def test_choosing_another_connection_is_not_judged_by_the_routers_one(router):
    links = wizard.parse_links("en0|wifi|192.168.1.23|24||5|6|-55|1;en7|wired|10.20.0.5|16|1000||||0")
    checks = wizard.check_lan_network("10.20.0.5", "family-mac.lan", HOME, router.query, links)
    assert not any("not on the same network" in m for _, m in checks)
    assert any("own address on en7" in m for _, m in checks)
    assert not any("reserve" in m for _, m in checks)           # DHCP state was read for en0, not en7


def test_the_form_offers_each_connection_and_fills_in_the_recommended_one(router, monkeypatch):
    links = wizard.parse_links(LINKS_RAW)
    monkeypatch.setattr(wizard, "LINKS", links)
    net = {**HOME, "links": links}
    monkeypatch.setattr(wizard, "_DISCOVERED", wizard._discovered_network(net, router.query))
    page = wizard.render_form()
    assert "Which connection should tablets use?" in page
    assert 'value="192.168.1.30" checked' in page and "2.5 Gbit/s: 192.168.1.30 (en5) (recommended)" in page
    assert 'name="lan_ip" value="192.168.1.30"' in page
    assert "Type an address myself" in page and 'onchange="useLink(this.value)"' in page
    # DHCP was read for the Wi-Fi connection, not the recommended wired one.
    assert "The router hands out this address" not in page


def test_the_review_page_names_the_connection_and_its_advice(running_wizard, router, monkeypatch):
    monkeypatch.setattr(wizard, "NETWORK", HOME)
    monkeypatch.setattr(wizard, "LINKS", wizard.parse_links(LINKS_RAW))
    monkeypatch.setattr(wizard, "_dns_query", router.query)
    _, body = _continue(running_wizard, {**REVIEW_FIELDS, "lan_mode": "yes", "lan_ip": "192.168.1.23",
                                         "lan_host": "family-mac.lan"})
    assert "Wi-Fi, 5 GHz, Wi-Fi 6, strong signal" in body
    assert "also has a wired connection" in body


_LINUX_SYS = {
    "wlp2s0": {"wireless": None},
    "enp3s0": {"speed": "2500", "device": None},
    "docker0": {"speed": "10000"},
}
_LINUX_IP = '''case "$*" in
  "-4 route show default") echo "default via 192.168.1.1 dev wlp2s0 proto dhcp";;
  "-4 -o addr show dev wlp2s0 scope global") echo "3: wlp2s0 inet 192.168.1.23/24 scope global dynamic wlp2s0";;
  "-4 -o addr show dev enp3s0 scope global") echo "2: enp3s0 inet 192.168.1.30/24 scope global enp3s0";;
  "-4 -o addr show dev docker0 scope global") echo "4: docker0 inet 172.17.0.1/16 scope global docker0";;
esac'''
_LINUX_IW = '''printf 'Connected to aa:bb\\n\\tfreq: 5180.0\\n\\tsignal: -58 dBm\\n\\ttx bitrate: 1200.9 MBit/s 80MHz HE-MCS 11 HE-NSS 2\\n\''''


def test_detect_lists_every_linux_connection(tmp_path):
    sysnet = tmp_path / "sys"
    for dev, files in _LINUX_SYS.items():
        d = sysnet / dev
        d.mkdir(parents=True)
        for f, v in files.items():
            (d / f).mkdir() if v is None else (d / f).write_text(v + "\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in {"uname": "echo Linux", "hostname": "echo family-pc", "ip": _LINUX_IP, "iw": _LINUX_IW}.items():
        (bindir / name).write_text("#!/bin/sh\n" + body + "\n")
        (bindir / name).chmod(0o755)
    out = _subprocess.run(["bash", str(_DETECT)], capture_output=True, text=True, check=True,
                          env={"PATH": f"{bindir}:/usr/bin:/bin", "BEDE_SYS_NET": str(sysnet)}).stdout
    got = dict(line.split("=", 1) for line in out.splitlines())
    links = {l["iface"]: l for l in wizard.parse_links(got["HOST_LINKS"])}
    assert set(links) == {"wlp2s0", "enp3s0"}                       # docker0 left out
    assert links["enp3s0"]["kind"] == "wired" and links["enp3s0"]["speed_mbps"] == 2500
    w = links["wlp2s0"]
    assert (w["kind"], w["band"], w["gen"], w["signal_dbm"], w["speed_mbps"], w["default"]) == ("wifi", "5", "6", -58, 1200, True)


_MAC_TOOLS = {
    "uname": "echo Darwin",
    "route": "printf '    gateway: 192.168.1.1\\n  interface: en0\\n'",
    "scutil": "case \"$1\" in --get) echo Familys-MacBook;; esac",
    "networksetup": "printf 'Hardware Port: Wi-Fi\\nDevice: en0\\n\\nHardware Port: Ethernet\\nDevice: en7\\n\\nHardware Port: Thunderbolt Bridge\\nDevice: bridge0\\n'",
    "ipconfig": '''case "$*" in
  "getifaddr en0") echo 192.168.1.23;; "getifaddr en7") echo 192.168.1.31;; "getifaddr bridge0") echo 192.168.1.99;;
  "getoption "*" subnet_mask") echo 255.255.255.0;; esac''',
    "ifconfig": "echo '\tmedia: autoselect (10Gbase-T <full-duplex>)'",
    "system_profiler": "printf 'Wi-Fi:\\n  Current Network Information:\\n    PHY Mode: 802.11ax\\n    Channel: 37 (6GHz, 160MHz)\\n    Signal / Noise: -61 dBm / -94 dBm\\n    Transmit Rate: 2401\\n'",
}


def test_detect_lists_every_mac_connection(tmp_path):
    got = _detect(tmp_path, _MAC_TOOLS)
    links = {l["iface"]: l for l in wizard.parse_links(got["HOST_LINKS"])}
    assert set(links) == {"en0", "en7"}                              # the bridge between Macs is left out
    assert links["en7"]["speed_mbps"] == 10000
    w = links["en0"]
    assert (w["band"], w["gen"], w["signal_dbm"], w["speed_mbps"]) == ("6", "6E", -61, 2401)


# ── Setup paused: no qualified private AI, no online fallback ──────────────

OWNER_COPY = (
    "Setup paused",
    "Bede does not yet have a verified private AI configuration for this computer.",
    "To protect learner privacy, setup will not continue by switching to a cloud AI provider.",
    "You can connect to a qualified Bede server on your home or school network, or use a computer with a qualified local AI configuration.",
    "Why setup stopped",
    "This configuration has not yet been qualified. That does not necessarily mean your computer is incapable of running Bede.",
    "Connect to a Bede server", "View supported configurations", "Exit setup",
)
NOTHING_SENT = "No learner content has been sent to an AI provider during this check."


@pytest.mark.unqualified
def test_with_nothing_qualified_setup_pauses_in_the_owners_words(running_wizard, tmp_path):
    status, body = _raw_get(running_wizard, "/")
    assert status == 200
    for line in OWNER_COPY:
        assert line in body, line
    assert NOTHING_SENT in body                     # fresh setup: verifiable
    assert "No home configuration has been qualified yet." in body
    assert 'name="parent_password"' not in body    # no form behind the pause
    for cloud in ("anthropic", "openai", "mistral"):
        assert cloud not in body.lower()
    assert "API key" not in body
    assert not re.search(r"\b\d+\s*GB\b", body)    # no universal memory number


@pytest.mark.unqualified
def test_on_an_existing_install_the_nothing_sent_line_is_left_out(running_wizard, tmp_path):
    (tmp_path / ".env").write_text("PARENT_PASSWORD=x\n")
    _, body = _raw_get(running_wizard, "/")
    assert "Setup paused" in body and NOTHING_SENT not in body


@pytest.mark.unqualified
def test_nothing_can_be_written_while_paused(running_wizard, tmp_path):
    fields = {"db_choice": "local", "parent_password": "parentpass123", "child_pin": TEST_PIN,
              "license_key": MOCK_ENTITLEMENT}
    status, body = _raw_post(running_wizard, "/submit", fields)
    assert status == 409 and "Setup paused" in body
    status, body = _raw_post(running_wizard, "/confirm", {"review_token": "anything"})
    assert status == 409 and "Setup paused" in body
    assert not (tmp_path / ".env").exists()


def test_a_pause_after_review_still_blocks_confirm(running_wizard, tmp_path, monkeypatch):
    _, review = _raw_post(running_wizard, "/submit", {"db_choice": "local", "parent_password": "parentpass123",
                                                      "child_pin": TEST_PIN, "license_key": MOCK_ENTITLEMENT})
    monkeypatch.setattr(wizard, "AI_RUNTIME", {"name": "", "version": "", "models": {}})   # the AI went away
    status, body = _raw_post(running_wizard, "/confirm", {"review_token": _review_token(review)})
    assert status == 409 and "No AI software was found running on this computer." in body
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("extra", [
    {"provider": "anthropic", "anthropic_key": "sk-ant-x"},
    {"provider": "openai", "openai_key": "sk-proj-x"},
    {"provider": "mistral", "mistral_key": "m-x"},
    {"anthropic_key": "sk-ant-x"},
])
def test_an_online_provider_is_refused_even_by_a_direct_post(running_wizard, tmp_path, extra):
    fields = {"db_choice": "local", "parent_password": "parentpass123", "child_pin": TEST_PIN,
              "license_key": MOCK_ENTITLEMENT, **extra}
    status, body = _raw_post(running_wizard, "/submit", fields)
    assert status == 400 and "does not send lessons to an online AI provider" in body
    assert not (tmp_path / ".env").exists()


def test_the_env_forces_the_private_ai_with_no_fallback(running_wizard):
    env = _submit(running_wizard)
    assert env["BEDE_ADAPTER_ORDER"] == "local" and env["BEDE_FORCE_ADAPTER"] == "local"
    assert env["LOCAL_LLM_MODEL"] == TEST_ENTRY["model"]
    assert "# Qualified configuration: test-home-macos-arm64 (this computer)" in open(wizard.ENV_PATH).read()


def test_the_review_page_names_the_qualified_ai(running_wizard):
    _, body = _raw_post(running_wizard, "/submit", {"db_choice": "local", "parent_password": "parentpass123",
                                                    "child_pin": TEST_PIN, "license_key": MOCK_ENTITLEMENT})
    assert f"{TEST_ENTRY['model']} on this computer (qualified configuration test-home-macos-arm64)" in body


def test_a_school_install_uses_the_school_configuration(monkeypatch):
    monkeypatch.setattr(wizard, "DEPLOYMENT_CONTEXT", "campus")
    assert wizard.private_ai()["entry"] == "test-school-macos-arm64"
    monkeypatch.setattr(wizard, "QUALIFIED", [TEST_ENTRY])           # home only
    v = wizard.eligibility()
    assert not v.eligible and v.detail == "No school configuration has been qualified yet."


@pytest.mark.unqualified
def test_the_supported_page_says_none_yet_without_a_memory_number(running_wizard):
    _, body = _raw_get(running_wizard, "/supported")
    assert "None yet." in body and "online AI service" in body
    assert not re.search(r"\b\d+\s*GB\b", body)


def test_the_supported_page_lists_each_qualified_configuration(running_wizard):
    _, body = _raw_get(running_wizard, "/supported")
    assert TEST_ENTRY["model"] in body and "macos, arm64, 24 GB or more" in body and "ollama 0.40.21" in body


SERVER_ENTRY = {**TEST_ENTRY, "id": "test-home-lan-server", "role": "lan_server", "platform": "linux", "arch": "x86_64"}


def _server_runtime(digest=TEST_DIGEST, version="0.40.21"):
    return {"name": "ollama", "version": version, "models": {TEST_ENTRY["model"]: digest}}


@pytest.mark.unqualified
def test_connecting_to_a_qualified_server_lets_setup_continue(running_wizard, monkeypatch, tmp_path):
    monkeypatch.setattr(wizard, "QUALIFIED", [SERVER_ENTRY])
    asked = []
    monkeypatch.setattr(wizard, "_probe_server", lambda ip: asked.append(ip) or _server_runtime())
    status, _ = _raw_post(running_wizard, "/connect-server", {"server": "192.168.1.40"})
    assert status == 303 and asked == ["192.168.1.40"]
    _, body = _raw_get(running_wizard, "/")
    assert "the Bede server at 192.168.1.40" in body
    env = _submit(running_wizard)
    assert env["LOCAL_LLM_BASE_URL"] == "http://192.168.1.40:11434/v1"
    assert env["BEDE_FORCE_ADAPTER"] == "local"


@pytest.mark.unqualified
@pytest.mark.parametrize("runtime,why", [
    (_server_runtime(digest="cd" * 32), "does not match a qualified configuration"),
    (_server_runtime(version="0.39.0"), "does not match a qualified configuration"),
    ({"name": "", "version": "", "models": {}}, "Nothing answered as an AI server"),
])
def test_an_unqualified_server_is_refused(running_wizard, monkeypatch, tmp_path, runtime, why):
    monkeypatch.setattr(wizard, "QUALIFIED", [SERVER_ENTRY])
    monkeypatch.setattr(wizard, "_probe_server", lambda ip: runtime)
    status, body = _raw_post(running_wizard, "/connect-server", {"server": "192.168.1.40"})
    assert status == 409 and why in body
    _, page = _raw_get(running_wizard, "/")
    assert "Setup paused" in page


def test_a_public_address_is_never_asked(monkeypatch):
    asked = []
    v = wizard.connect_server("8.8.8.8", net={**HOME, "dns": ""}, probe=lambda ip: asked.append(ip) or _server_runtime())
    assert not v.eligible and asked == []


def test_a_server_name_is_found_through_the_router(router, monkeypatch):
    router.records[("bede-server.lan", 1)] = ["192.168.1.40"]
    monkeypatch.setattr(wizard, "QUALIFIED", [SERVER_ENTRY])
    asked = []
    v = wizard.connect_server("bede-server.lan", net=HOME, query=router.query,
                              probe=lambda ip: asked.append(ip) or _server_runtime())
    assert v.eligible and asked == ["192.168.1.40"]


def test_the_server_probe_reads_a_real_ollama_answer(monkeypatch):
    import http.server
    tags = {"models": [{"name": TEST_ENTRY["model"], "model": TEST_ENTRY["model"], "size": 1, "digest": TEST_DIGEST}]}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"version": "0.40.21"} if self.path == "/api/version" else tags).encode()
            self.send_response(200); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(wizard, "OLLAMA_PORT", srv.server_address[1])
    try:
        assert wizard._probe_server("127.0.0.1") == _server_runtime()
    finally:
        srv.shutdown()


def test_detect_ai_reads_the_computer_and_its_ollama(tmp_path):
    fakes = {
        "uname": 'case "$1" in -m) echo arm64;; *) echo Darwin;; esac',
        "sysctl": "echo 25769803776",
        "curl": f'''case "$*" in
  *api/version*) echo '{{"version":"0.40.21"}}';;
  *api/tags*) printf '{{"models":[{{"name":"{TEST_ENTRY['model']}","model":"x","modified_at":"t","size":5,"digest":"{TEST_DIGEST}","details":{{"family":"m"}}}},{{"name":"other:1b","digest":"{"cd" * 32}"}}]}}';;
esac''',
    }
    got = _detect_with(tmp_path, fakes, "detect-ai.sh")
    assert got == {"HOST_PLATFORM": "macos", "HOST_ARCH": "arm64", "HOST_MEMORY_GB": "24", "HOST_AI_RUNTIME": "ollama",
                   "HOST_AI_VERSION": "0.40.21", "HOST_AI_MODELS": f"{TEST_ENTRY['model']}@{TEST_DIGEST},other:1b@{'cd' * 32}"}


def test_detect_ai_with_no_ollama_reports_none(tmp_path):
    got = _detect_with(tmp_path, {"uname": 'case "$1" in -m) echo x86_64;; *) echo Linux;; esac', "curl": "exit 7"},
                       "detect-ai.sh")
    assert got["HOST_AI_RUNTIME"] == "" and got["HOST_AI_MODELS"] == "" and got["HOST_PLATFORM"] == "linux"


def _detect_with(tmp_path, fakes, script):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in fakes.items():
        (bindir / name).write_text("#!/bin/sh\n" + body + "\n")
        (bindir / name).chmod(0o755)
    out = _subprocess.run(["bash", str(_Path(__file__).with_name(script))], capture_output=True, text=True,
                          check=True, env={"PATH": f"{bindir}:/usr/bin:/bin"}).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


def _raw_get(base, path):
    try:
        resp = urllib.request.urlopen(f"{base}{path}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    return resp.status, resp.read().decode()


# ── A paused setup: kept, resumed, exited, removed, closed after 24 hours ──

def _pause_record(tmp_path):
    p = tmp_path / wizard.PAUSE_STATE_NAME
    return json.loads(p.read_text()) if p.exists() else None


@pytest.mark.unqualified
def test_a_pause_keeps_a_small_record_and_counts_checks(running_wizard, tmp_path):
    _raw_get(running_wizard, "/")
    first = _pause_record(tmp_path)
    # An earlier run paused on another day: that first time is kept.
    (tmp_path / wizard.PAUSE_STATE_NAME).write_text(json.dumps({**first, "paused_at": "2026-11-30T08:00:00Z"}))
    first = _pause_record(tmp_path)
    assert set(first) == {"schema", "paused_at", "last_checked_at", "checks", "reason", "detail", "code", "summary"}
    assert first["checks"] == 1 and first["reason"] == "not_yet_tested" and first["code"] == "BEDE-S101"
    assert first["summary"].startswith("BEDE-S101 | profile=home | computer=")
    _, body = _raw_get(running_wizard, "/")
    second = _pause_record(tmp_path)
    assert second["checks"] == 2 and second["paused_at"] == first["paused_at"]
    assert f"paused since {first['paused_at'][:10]} and has checked 2 times" in body


@pytest.mark.unqualified
def test_the_paused_page_offers_every_way_on(running_wizard):
    _, body = _raw_get(running_wizard, "/")
    for what in ('action="/check-again"', 'action="/pause-exit"', 'href="/remove"',
                 "closes by itself after 24 hours and keeps your place"):
        assert what in body, what


@pytest.mark.unqualified
def test_check_again_continues_once_the_ai_is_there(running_wizard, monkeypatch):
    monkeypatch.setattr(wizard, "QUALIFIED", [TEST_ENTRY])
    monkeypatch.setattr(wizard, "HOST", dict(TEST_HOST))
    monkeypatch.setattr(wizard, "AI_RUNTIME", {"name": "", "version": "", "models": {}})
    _, body = _raw_get(running_wizard, "/")
    assert "Setup paused" in body
    asked = []
    monkeypatch.setattr(wizard, "_probe_base", lambda base: asked.append(base) or dict(TEST_RUNTIME))
    status, _ = _raw_post(running_wizard, "/check-again", {})
    assert status == 303 and asked[0] == "http://host.docker.internal:11434"
    _, body = _raw_get(running_wizard, "/")
    assert 'name="parent_password"' in body


@pytest.mark.unqualified
def test_exit_keeps_the_place_and_ends_with_its_own_code(running_wizard, tmp_path):
    _raw_get(running_wizard, "/")
    status, body = _raw_post(running_wizard, "/pause-exit", {})
    assert status == 200 and "Your place is kept." in body
    assert wizard._outcome["code"] == wizard.EXIT_PAUSED
    assert _pause_record(tmp_path) is not None and not (tmp_path / ".env").exists()


@pytest.mark.unqualified
def test_remove_says_what_it_removes_and_what_stays(running_wizard, tmp_path):
    _raw_get(running_wizard, "/")
    _, page = _raw_get(running_wizard, "/remove")
    assert "the record that setup is paused" in page and "Docker Desktop" in page and "this Bede folder" in page
    status, body = _raw_post(running_wizard, "/remove", {})
    assert status == 200 and "Bede setup removed" in body
    assert wizard._outcome["code"] == wizard.EXIT_REMOVED
    assert _pause_record(tmp_path) is None and not (tmp_path / ".env").exists()


def test_completing_setup_deletes_the_record(running_wizard, tmp_path):
    (tmp_path / wizard.PAUSE_STATE_NAME).write_text('{"schema": 1, "paused_at": "2026-12-01T00:00:00Z", "checks": 3}')
    _submit(running_wizard)
    assert _pause_record(tmp_path) is None


def test_the_wait_ends_only_after_24_hours_with_no_activity(monkeypatch):
    monkeypatch.setitem(wizard._pause_clock, "paused", True)
    monkeypatch.setitem(wizard._pause_clock, "last_activity", 1000.0)
    assert wizard.PAUSE_WAIT_SECONDS == 24 * 3600
    assert not wizard.pause_wait_expired(1000.0 + 24 * 3600 - 1)
    assert wizard.pause_wait_expired(1000.0 + 24 * 3600)
    monkeypatch.setitem(wizard._pause_clock, "paused", False)
    assert not wizard.pause_wait_expired(1000.0 + 48 * 3600)   # only a paused setup closes itself


@pytest.mark.unqualified
def test_main_closes_a_paused_setup_after_the_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setattr(wizard, "PORT", 0)
    monkeypatch.setattr(wizard, "PAUSE_WAIT_SECONDS", 3)   # each request resets it; room for a busy runner
    monkeypatch.setattr(wizard, "PAUSE_CHECK_INTERVAL", 0.05)
    wizard._shutdown_event.clear()
    real = wizard.ThreadingHTTPServer
    started = []

    def server(addr, handler):
        srv = real(("127.0.0.1", 0), handler)
        started.append(srv)
        return srv
    monkeypatch.setattr(wizard, "ThreadingHTTPServer", server)
    result = {}
    t = threading.Thread(target=lambda: result.update(code=wizard.main()), daemon=True)
    t.start()
    for _ in range(100):
        if started:
            break
        time.sleep(0.02)
    base = f"http://127.0.0.1:{started[0].server_address[1]}"
    _accept(base)
    _, body = _raw_get(base, "/")
    assert "Setup paused" in body
    t.join(timeout=10)
    assert result.get("code") == wizard.EXIT_PAUSE_TIMEOUT
    assert _pause_record(tmp_path) is not None


def test_the_ai_check_never_goes_through_a_web_proxy():
    text = _Path(__file__).with_name("detect-ai.sh").read_text()
    assert text.count('curl -s --noproxy "*"') == 2


def test_both_launchers_end_a_pause_without_calling_it_an_error():
    root = _Path(__file__).resolve().parents[2]
    common = (root / "scripts" / "setup-gui-common.sh").read_text()
    assert "--add-host=host.docker.internal:host-gateway" in common
    for code in ("  4)", "  5)", "  6)"):
        assert code in common
    assert common.index("  6)") < common.index("docker image rm bede-setup-wizard")
    bat = (root / "setup-gui.bat").read_text()
    for code in ('"%WIZARD_ERR%"=="4"', '"%WIZARD_ERR%"=="5"', '"%WIZARD_ERR%"=="6"'):
        assert code in bat
    assert bat.index('"%WIZARD_ERR%"=="6"') < bat.index('if not "%WIZARD_ERR%"=="0"')


@pytest.mark.unqualified
def test_the_paused_page_names_the_cause_with_its_code_and_an_engineer_line(running_wizard, monkeypatch):
    monkeypatch.setattr(wizard, "QUALIFIED", [TEST_ENTRY])
    monkeypatch.setattr(wizard, "HOST", dict(TEST_HOST))
    monkeypatch.setattr(wizard, "AI_RUNTIME", {**TEST_RUNTIME, "models": {}})      # model missing
    _, body = _raw_get(running_wizard, "/")
    assert "The qualified AI model is not installed on this computer." in body
    assert "Error code BEDE-S106" in body
    assert "For a Bede engineer" in body and "Copy this line" in body
    line = re.search(r'<pre id="engineer-line">([^<]+)</pre>', body).group(1)
    assert line.startswith("BEDE-S106 | profile=home | computer=macos/arm64/24GB | ai=ollama 0.40.21 | models=0")


@pytest.mark.unqualified
def test_a_server_refusal_carries_its_code(running_wizard, monkeypatch):
    monkeypatch.setattr(wizard, "QUALIFIED", [SERVER_ENTRY])
    monkeypatch.setattr(wizard, "_probe_server", lambda ip: {"name": "", "version": "", "models": {}})
    _, body = _raw_post(running_wizard, "/connect-server", {"server": "192.168.1.40"})
    assert "Error code BEDE-S202" in body and "No Bede server answered at that address." in body


def test_detect_ai_accepts_any_json_spacing(tmp_path):
    """Found by the Linux journey: a server answering `"version": "x"` (valid
    JSON, with spaces) was read as no AI software at all (BEDE-S103)."""
    fakes = {
        "uname": 'case "$1" in -m) echo x86_64;; *) echo Linux;; esac',
        "curl": f'''case "$*" in
  *api/version*) echo '{{"version": "0.40.21"}}';;
  *api/tags*) printf '{{"models": [{{"name": "{TEST_ENTRY['model']}", "size": 5, "digest": "{TEST_DIGEST}"}}]}}';;
esac''',
    }
    got = _detect_with(tmp_path, fakes, "detect-ai.sh")
    assert got["HOST_AI_RUNTIME"] == "ollama" and got["HOST_AI_VERSION"] == "0.40.21"
    assert got["HOST_AI_MODELS"] == f"{TEST_ENTRY['model']}@{TEST_DIGEST}"
