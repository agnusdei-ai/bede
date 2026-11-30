"""
Deployment profiles (owner ruling 2026-11-30, docs/DECISIONS.md entry 49).

docs/DEPLOYMENT_PROFILES.md states what each profile may reach. This suite
reads that table and asks the CODE the same question for each row, one test
per profile, so the document and the code cannot drift apart. Every answer is
taken from the real gate that decides it (the boot validators, the voice and
transcription choice, the adapter router, the email and license-heartbeat
switches, the shipped content security policies), never from a second copy of
the rules.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

import core.license_heartbeat as heartbeat
import services.email_service as email_service
import services.voice_synthesis as vs
from core.config import DEPLOYMENT_PROFILES, Settings
from services.adapters.router import configured_adapters

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "DEPLOYMENT_PROFILES.md"
PROFILES = ("product", "public_demo", "school_pilot")


def _doc_table() -> dict[str, dict[str, str]]:
    """{reach id: {profile: "allowed" | "never"}} from the doc's table."""
    text = DOC.read_text()
    section = text.split("## What each profile may reach", 1)[1]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    header = [c.strip() for c in rows[0].strip("|").split("|")]
    cols = {p: header.index(p) for p in PROFILES}
    table = {}
    for line in rows[2:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        m = re.fullmatch(r"`([a-z_]+)`", cells[0])
        assert m, f"each row starts with its id in backticks: {line}"
        table[m.group(1)] = {p: cells[i].split()[0] for p, i in cols.items()}
    return table


def _demo_env() -> dict:
    blueprint = yaml.safe_load((REPO / "render.yaml").read_text())
    service = next(s for s in blueprint["services"] if s["name"] == "bede-demo-api")
    return {e["key"]: e.get("value") for e in service["envVars"] if "key" in e}


def _profile_kwargs(profile: str) -> dict:
    base = {"bede_deployment": "", "bede_force_adapter": "", "bede_offline_installation": False,
            "bede_location_id": "", "educator_pilot_enabled": False, "demo_pin": "",
            "tts_provider": "", "local_tts_url": "", "transcription_provider": "local"}
    if profile == "public_demo":
        env = _demo_env()
        # The demo's own markers, read from render.yaml. DEMO_PIN is a secret
        # there (no value in the file), so any value stands in for it.
        assert "DEMO_PIN" in env
        base.update(bede_deployment=env["BEDE_DEPLOYMENT"], demo_pin="sample-demo-pin",
                    bede_adapter_order=env["BEDE_ADAPTER_ORDER"])
    elif profile == "school_pilot":
        base.update(bede_location_id="campus-sample")
    return base


def _settings(profile: str, **extra) -> Settings:
    return Settings(**{**_profile_kwargs(profile), **extra})


def _boots(profile: str, **extra) -> Settings | None:
    try:
        return _settings(profile, **extra)
    except ValueError:
        return None


def _answer(allowed: bool) -> str:
    return "allowed" if allowed else "never"


def _code_answers(profile: str, monkeypatch) -> dict[str, str]:
    """What the code says this profile may reach, row by row."""
    out = {}
    s = _settings(profile)
    assert s.deployment_profile == profile

    # A cloud text model, once a key is configured.
    keyed = _settings(profile, anthropic_api_key="sk-ant-sample", openai_api_key="sk-sample",
                      mistral_api_key="sample")
    out["cloud_text_model"] = _answer(bool({"anthropic", "openai", "mistral"} & set(configured_adapters(keyed))))

    # A cloud voice: the boot validator, then what auto actually picks.
    asked = _boots(profile, tts_provider="openai", openai_api_key="sk-sample")
    monkeypatch.setattr(vs, "settings", _settings(profile, openai_api_key="sk-sample"))
    auto_cloud = vs.active_provider() == "openai"
    out["cloud_voice"] = _answer(asked is not None and auto_cloud)

    # Cloud transcription: the boot validator decides it.
    out["cloud_transcription"] = _answer(
        _boots(profile, transcription_provider="openai", openai_api_key="sk-sample") is not None)

    # The local voice, named at a private address.
    local = _boots(profile, tts_provider="local", local_tts_url="http://voice:5000")
    if local is not None:
        monkeypatch.setattr(vs, "settings", local)
    out["local_voice"] = _answer(local is not None and vs.active_provider() == "local")

    # Email through Resend, once configured.
    monkeypatch.setattr(email_service, "settings", _settings(
        profile, resend_api_key="re_sample", resend_from_address="Bede <bede@agnusdei.ai>"))
    out["email"] = _answer(email_service.email_configured())

    # The license server, once its URL is set.
    monkeypatch.setattr(heartbeat, "settings", _settings(profile, license_server_url="https://license.example"))
    out["license_server"] = _answer(heartbeat.enabled())

    # Picture study's Wikimedia lookup, from the CSP that profile is served with.
    csp = (REPO / ("site/_headers" if profile == "public_demo" else "homeschool-tutor/nginx.conf")).read_text()
    out["wikimedia_images"] = _answer(all(h in csp for h in (
        "https://en.wikipedia.org", "https://upload.wikimedia.org")))
    return out


def test_the_doc_names_exactly_the_profiles_the_code_has():
    assert set(DEPLOYMENT_PROFILES) == set(PROFILES)
    table = _doc_table()
    assert len(table) >= 7, "the table was not found, so nothing below proves anything"
    for reach, answers in table.items():
        assert set(answers.values()) <= {"allowed", "never"}, (reach, answers)


@pytest.mark.parametrize("profile", PROFILES)
def test_the_code_reaches_exactly_what_the_doc_says(profile, monkeypatch):
    doc = {reach: answers[profile] for reach, answers in _doc_table().items()}
    assert _code_answers(profile, monkeypatch) == doc


# ── The profile itself ────────────────────────────────────────────────────

@pytest.mark.parametrize("kw,profile", [
    ({}, "product"),
    ({"bede_deployment": "product"}, "product"),
    ({"bede_deployment": "public_demo"}, "public_demo"),
    ({"bede_location_id": "campus-sample"}, "school_pilot"),
    ({"educator_pilot_enabled": True}, "school_pilot"),
    ({"bede_deployment": "school_pilot", "bede_location_id": "campus-sample"}, "school_pilot"),
])
def test_the_profile_is_the_marker_or_derived_from_the_pilot_settings(kw, profile):
    assert _settings("product", **kw).deployment_profile == profile


@pytest.mark.parametrize("kw", [
    {"bede_deployment": "school_pilot"},                                      # no pilot settings behind it
    {"bede_deployment": "product", "bede_location_id": "campus-sample"},      # a pilot called a product
    {"bede_deployment": "public_demo", "educator_pilot_enabled": True},       # a demo with pilot settings
    {"bede_deployment": "demo"},                                              # not a profile
])
def test_a_contradictory_or_unknown_profile_stops_boot(kw):
    with pytest.raises(ValueError, match="BEDE_DEPLOYMENT"):
        _settings("product", **kw)


def test_a_school_pilot_keeps_today_s_pilot_behaviour():
    """Deriving the profile changed nothing a pilot does: school-mode
    safeguarding still keys on BEDE_LOCATION_ID, and a pilot is local-only
    for audio exactly as a product install is."""
    from services import safeguarding_alerts

    s = _settings("school_pilot")
    assert s.cloud_audio_permitted is False
    src = Path(safeguarding_alerts.__file__).read_text()
    assert 'return role == "educator" or bool(settings.bede_location_id)' in src


def test_an_edit_to_only_the_doc_still_runs_this_suite():
    workflow = (REPO / ".github/workflows/test.yml").read_text()
    line = next(l for l in workflow.splitlines() if "grep -qE" in l)
    assert "docs/DEPLOYMENT_PROFILES\\.md" in line.split("'")[1].strip("^()").split("|")
