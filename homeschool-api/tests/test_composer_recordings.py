"""Free recording links for the week's Art & Music composer work.

A recording is a LINK to a free recording that the child's device opens in a
new tab (like picture study's images, never bundled, never Bede's voice).
These hold the catalog's recordings, the prompt note, the route and the
installation rule together, and drive the real prompt builder and the real
route (the function and its invocation).
"""
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config import settings
from core.deps import require_auth
from models.schemas import SessionConfig, Subject, grade_to_stage
from routers import tutor as tutor_router
from services import ai_service, catalog_service
from services.ai_service import _get_composer_context, _composer_work_for, composer_recording_for
from services.catalog_service import (
    RECORDING_HOSTS, get_showable_recording, recording_is_showable,
)

DATA = Path(__file__).resolve().parents[1] / "data"
WORKS = json.loads((DATA / "composer_catalog.json").read_text(encoding="utf-8"))["composer_works"]
TODAY = date(2026, 12, 7)
COMMERCIAL = ("spotify", "apple.com", "music.youtube", "youtube", "amazon", "deezer", "tidal",
              "soundcloud", "bandcamp", "naxos", "qobuz", "pandora")
GOOD = {
    "title": "A free recording", "performer": "Sample Players", "year": "2020",
    "url": "https://commons.wikimedia.org/wiki/File:Sample.ogg", "host": "commons.wikimedia.org",
    "licence": "CC BY 4.0", "verified": True, "checked_on": "2026-12-12",
}


def _config(grade: str = "4", **kw) -> SessionConfig:
    return SessionConfig(student_name="Ada", grade=grade, grade_stage=grade_to_stage(grade),
                         subjects=[Subject.art_music], **kw)


def _recordings():
    return [(w["id"], r) for w in WORKS for r in w.get("recordings", [])]


# ── the catalog's own recordings ─────────────────────────────────────────────

@pytest.mark.parametrize("work_id,rec", _recordings() or [pytest.param(None, None, marks=pytest.mark.skip("no recordings"))])
def test_every_recording_is_a_confirmed_free_https_link_on_an_allowed_host(work_id, rec):
    for key in ("title", "url", "host", "licence", "verified", "checked_on"):
        assert key in rec, f"{work_id}: recording is missing {key}"
    parts = urlsplit(rec["url"])
    assert parts.scheme == "https", work_id
    assert parts.hostname == rec["host"], work_id
    assert rec["host"] in RECORDING_HOSTS, f"{work_id}: {rec['host']} is not an allowed host"
    assert not any(c in rec["host"] for c in COMMERCIAL), work_id
    assert isinstance(rec["verified"], bool)
    assert rec["licence"].startswith(("public domain", "CC0", "CC BY")), work_id
    date.fromisoformat(rec["checked_on"])


def test_the_allowed_hosts_are_free_archives_only():
    assert not any(c in h for h in RECORDING_HOSTS for c in COMMERCIAL)
    assert all(h == h.lower() and "/" not in h for h in RECORDING_HOSTS)


def test_every_unverified_recording_is_kept_off_screens():
    for work in WORKS:
        for rec in work.get("recordings", []):
            if rec["verified"] is not True:
                assert not recording_is_showable(rec)


# ── what a screen may be handed ─────────────────────────────────────────────

def test_a_confirmed_recording_is_showable():
    assert recording_is_showable(GOOD)
    assert get_showable_recording({"recordings": [GOOD]})["url"] == GOOD["url"]


@pytest.mark.parametrize("change", [
    {"verified": False},
    {"verified": "yes"},
    {"url": "http://commons.wikimedia.org/wiki/File:Sample.ogg"},
    {"url": "https://open.spotify.com/track/x", "host": "open.spotify.com"},
    {"url": "https://evil.example/x", "host": "commons.wikimedia.org"},
    {"host": "evil.example", "url": "https://evil.example/x"},
    {"licence": "all rights reserved"},
    {"licence": ""},
    {"checked_on": ""},
    {"title": ""},
])
def test_anything_unconfirmed_never_reaches_a_screen(change):
    rec = {**GOOD, **change}
    assert not recording_is_showable(rec)
    assert get_showable_recording({"recordings": [rec]}) is None


def test_the_first_showable_recording_wins_over_an_unverified_one():
    work = {"recordings": [{**GOOD, "verified": False, "title": "unverified"}, GOOD]}
    assert get_showable_recording(work)["title"] == "A free recording"


# ── the prompt note, through the real prompt builder ─────────────────────────

def _with_recording(monkeypatch, rec):
    """Give every catalog work this recording list, as the real loader would."""
    patched = {k: {**v, "recordings": [rec] if rec else []} for k, v in catalog_service._COMPOSER_WORKS.items()}
    monkeypatch.setattr(catalog_service, "_COMPOSER_WORKS", patched)


def test_the_prompt_note_appears_only_when_a_confirmed_recording_exists(monkeypatch):
    _with_recording(monkeypatch, GOOD)
    note = _get_composer_context(Subject.art_music, _config(), today=TODAY)
    assert "Listen to a free recording" in note
    assert "never read out or write a web address" in note
    assert "never play it" in note
    assert "commons.wikimedia.org" not in note and "https://" not in note

    _with_recording(monkeypatch, {**GOOD, "verified": False})
    assert "Listen to a free recording" not in _get_composer_context(Subject.art_music, _config(), today=TODAY)

    _with_recording(monkeypatch, None)
    note = _get_composer_context(Subject.art_music, _config(), today=TODAY)
    assert "Listen to a free recording" not in note
    # The existing rule stands whatever the data holds.
    assert "You have no audio output" in note


def test_the_note_is_gone_in_an_installation_that_keeps_everything_on_this_computer(monkeypatch):
    _with_recording(monkeypatch, GOOD)
    monkeypatch.setattr(settings, "bede_offline_installation", True)
    note = _get_composer_context(Subject.art_music, _config(), today=TODAY)
    assert "Listen to a free recording" not in note
    assert composer_recording_for(_config(), TODAY) is None


@pytest.mark.asyncio
async def test_the_real_subject_prompt_carries_the_note(monkeypatch):
    _with_recording(monkeypatch, GOOD)
    prompt = await ai_service._build_subject_prompt(_config("8"), Subject.art_music, local_date=TODAY)
    assert "Listen to a free recording" in prompt
    assert "https://" not in prompt.split("<composer_study>")[1].split("</composer_study>")[0]


def test_the_screen_and_the_prompt_name_the_same_work(monkeypatch):
    _with_recording(monkeypatch, GOOD)
    cfg = _config("5")
    work, _, _ = _composer_work_for(cfg, TODAY)
    rec = composer_recording_for(cfg, TODAY)
    assert rec["work_title"] == work["work_title"]
    assert work["work_title"] in _get_composer_context(Subject.art_music, cfg, today=TODAY)


# ── the route, over real HTTP ────────────────────────────────────────────────

@pytest.fixture
def http():
    app = FastAPI()
    app.include_router(tutor_router.router)
    app.dependency_overrides[require_auth] = lambda: {"role": "child", "sub": "child"}
    with TestClient(app) as client:
        yield client


def test_the_route_returns_the_confirmed_recording_for_this_weeks_work(http, monkeypatch):
    _with_recording(monkeypatch, GOOD)
    body = http.get("/tutor/composer-recording", params={"grade": "4", "local_date": "2026-12-07"}).json()
    assert body["recording"]["url"] == GOOD["url"]
    assert body["recording"]["work_title"]
    # Only link facts: nothing about the child comes back or goes in.
    assert set(body["recording"]) == {"title", "performer", "year", "url", "host", "licence",
                                       "composer", "work_title", "movement"}


def test_the_route_returns_nothing_for_an_unconfirmed_recording(http, monkeypatch):
    _with_recording(monkeypatch, {**GOOD, "verified": False})
    assert http.get("/tutor/composer-recording", params={"grade": "4"}).json() == {"recording": None}


def test_the_route_returns_nothing_in_an_offline_installation(http, monkeypatch):
    _with_recording(monkeypatch, GOOD)
    monkeypatch.setattr(settings, "bede_offline_installation", True)
    assert http.get("/tutor/composer-recording", params={"grade": "4"}).json() == {"recording": None}


def test_the_route_refuses_an_unknown_grade_and_a_bad_date_is_ignored(http, monkeypatch):
    _with_recording(monkeypatch, GOOD)
    assert http.get("/tutor/composer-recording", params={"grade": "99"}).status_code == 422
    assert http.get("/tutor/composer-recording", params={"grade": "4", "local_date": "nonsense"}).status_code == 200
