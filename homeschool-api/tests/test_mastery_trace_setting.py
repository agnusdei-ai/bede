"""The household choice for the mastery trace, and the accepted plan's other
pieces (docs/DECISIONS.md entry 56, implementation scope of 2026-12-07).

Not chosen is off; the adult's in-app choice wins over the installer's; the
public demo is always off; only a parent session reads or changes it; earlier
records stay readable while nothing new is collected; the shared evidence
contract keeps participation, performance, judgment and adult decisions
apart; Shakespeare retries record once and stay typed; essay drafts carry the
authenticated sign-in, capped, with matched-by-time work labelled; and
observations expire after their retention period. Sample learners only.
"""
import asyncio
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool, StaticPool

from core import session_ref as refs
from core import student_keys, trace_state
from core.config import Settings, settings
from core.database import Base, EssayDraft, RecitationObservation, SkillActivityLog, StudentConfig, get_db
from core.encryption import decrypt_json, encrypt_json, student_aad
from core.security import create_access_token
from models.schemas import SessionConfig, Subject
from routers import essay_studio as essay_routes
from routers import recitation as recitation_routes
from routers.pod import _config_aad
from services import evidence_contract as contract
from services import recitation_observations as obs
from services import session_summary
from services.diagnostic.activity import record_activity

ROOT = Path(__file__).resolve().parents[2]
PARENT = {"sub": "parent", "role": "parent", "iat": 1, "exp": 2}
CHILD = {"sub": "child", "role": "child", "learner": "Ada", "iat": 3, "exp": 4}
DEMO = {"sub": "demo", "role": "demo_code", "code": "ABC123", "iat": 5, "exp": 6}
EDUCATOR = {"sub": "t", "role": "educator", "iat": 7, "exp": 8}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    trace_state.reset_cache_for_tests()
    monkeypatch.setattr(settings, "retain_mastery_profiles", True)
    recitation_routes._recorded.clear()
    recitation_routes._seen_attempts.clear()
    yield
    trace_state.reset_cache_for_tests()


@pytest.fixture
def installer(monkeypatch):
    def set_(value):
        monkeypatch.setattr(settings, "mastery_trace_enabled", value)
    return set_


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        key = await student_keys.get_or_create(session, "Ada")
        config = SessionConfig(student_name="Ada", grade="7", grade_stage="6-8",
                               subjects=["mathematics", "language_arts", "art_music", "science"],
                               recitation_passage="puck_epilogue")
        session.add(StudentConfig(student_name="Ada", config_enc=encrypt_json(
            config.model_dump(), _config_aad("Ada"), key)))
        await session.commit()
        yield session
    await engine.dispose()


async def _ledger(db):
    rows = (await db.execute(select(SkillActivityLog).where(SkillActivityLog.student_name == "Ada"))).scalars().all()
    key = await student_keys.get_existing(db, "Ada")
    return [decrypt_json(r.detail_enc, student_aad(
        "skill_activity_log", "detail_enc", "Ada", r.subject_area, r.skill_id), key) for r in rows]


# ── Not chosen is off; precedence ─────────────────────────────────────────

@pytest.mark.parametrize("raw", ["", "   "])
def test_a_blank_installer_value_is_not_chosen(raw, monkeypatch):
    monkeypatch.setenv("MASTERY_TRACE_ENABLED", raw)
    assert Settings().mastery_trace_enabled is None


def test_a_missing_installer_value_is_not_chosen(monkeypatch):
    monkeypatch.delenv("MASTERY_TRACE_ENABLED", raising=False)
    assert Settings().mastery_trace_enabled is None


def test_not_chosen_is_off_and_asks(installer):
    installer(None)
    assert trace_state.effective() == (False, trace_state.SOURCE_NONE)
    assert trace_state.status()["show_card"] is True
    assert refs.trace_ref(PARENT) is None


@pytest.mark.parametrize("value", [True, False])
def test_an_installer_answer_is_used_and_does_not_ask(installer, value):
    installer(value)
    assert trace_state.effective() == (value, trace_state.SOURCE_INSTALLER)
    assert trace_state.status()["show_card"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("installed,chosen", [(True, False), (False, True), (None, True), (None, False)])
async def test_the_adults_choice_wins_over_the_installer(db, installer, installed, chosen):
    installer(installed)
    await trace_state.set_choice(db, chosen)
    assert trace_state.effective() == (chosen, trace_state.SOURCE_ADULT)
    trace_state.reset_cache_for_tests()
    await trace_state.refresh_from_db(db)          # survives a restart
    assert trace_state.effective() == (chosen, trace_state.SOURCE_ADULT)


@pytest.mark.asyncio
async def test_dismissing_the_card_starts_nothing_and_keeps_the_switch(db, installer):
    installer(None)
    await trace_state.dismiss_card(db)
    status = trace_state.status()
    assert status == {"enabled": False, "source": "not_chosen", "show_card": False, "available": True}
    assert refs.trace_ref(PARENT) is None
    trace_state.reset_cache_for_tests()
    await trace_state.refresh_from_db(db)
    assert trace_state.status()["show_card"] is False and not trace_state.enabled()


@pytest.mark.asyncio
async def test_the_public_demo_is_always_off(db, installer, monkeypatch):
    installer(True)
    await trace_state.set_choice(db, True)
    monkeypatch.setattr(settings, "bede_deployment", "public_demo")
    assert trace_state.effective() == (False, trace_state.SOURCE_DEMO)
    assert trace_state.status()["available"] is False
    assert refs.trace_ref(PARENT) is None


@pytest.mark.parametrize("auth", [DEMO, EDUCATOR, {"role": "parent_pending", "sub": "p"}])
def test_only_a_family_sign_in_gets_a_reference(installer, auth):
    installer(True)
    assert refs.trace_ref(auth) is None
    assert refs.trace_ref(PARENT) and refs.trace_ref(CHILD)


def test_nothing_else_reads_the_installer_value_directly():
    """Every read goes through trace_state, so the adult's choice and the
    demo rule apply everywhere."""
    for path in (ROOT / "homeschool-api").rglob("*.py"):
        if "tests" in path.parts or path.name in ("config.py", "trace_state.py"):
            continue
        assert "mastery_trace_enabled" not in path.read_text(), path


# ── The routes: parent only, recorded without content ─────────────────────

@pytest.fixture
def http(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module

    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/trace.sqlite"

    async def _create():
        eng = create_async_engine(url, poolclass=NullPool)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await eng.dispose()

    asyncio.run(_create())
    engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database_module, "AsyncSessionLocal", factory)
    monkeypatch.setattr(database_module, "engine", engine)
    from core.middleware import reset_rate_limiter
    reset_rate_limiter()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        yield c
    main.app.dependency_overrides.pop(get_db, None)


def _h(role="parent", **extra):
    claims = {"sub": role, "role": role, **({"learner": "Ada"} if role == "child" else {})}
    return {"Authorization": f"Bearer {create_access_token(claims, **extra)}"}


def test_a_parent_reads_and_changes_it(http, installer):
    installer(None)
    assert http.get("/household/mastery-trace", headers=_h()).json()["source"] == "not_chosen"
    r = http.put("/household/mastery-trace", json={"enabled": True}, headers=_h())
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["source"] == "adult"
    r = http.post("/household/mastery-trace/dismiss", headers=_h())
    assert r.status_code == 200 and r.json()["enabled"] is True   # dismissing never changes the choice


@pytest.mark.parametrize("method,path,body", [
    ("get", "/household/mastery-trace", None),
    ("put", "/household/mastery-trace", {"enabled": True}),
    ("post", "/household/mastery-trace/dismiss", None),
])
def test_a_child_session_can_neither_read_nor_change_it(http, installer, method, path, body):
    installer(None)
    r = getattr(http, method)(path, headers=_h("child"), **({"json": body} if body else {}))
    assert r.status_code in (401, 403)
    assert trace_state.effective() == (False, trace_state.SOURCE_NONE)


def test_the_routes_require_a_parent_session():
    """The refusal above comes from the parent-only dependency, not from the
    child token happening to be invalid here."""
    from tests.test_app_composition import _assembled_routes, _guard_chain

    found = {(m, r.path): _guard_chain(r) for r in _assembled_routes()
             for m in getattr(r, "methods", ()) if r.path.startswith("/household/mastery-trace")}
    assert found == {("GET", "/household/mastery-trace"): "require_parent",
                     ("PUT", "/household/mastery-trace"): "require_parent",
                     ("POST", "/household/mastery-trace/dismiss"): "require_parent"}


def test_an_expired_session_must_sign_in_again(http, installer):
    installer(None)
    old = _h(expires_delta=timedelta(seconds=-5))
    assert http.put("/household/mastery-trace", json={"enabled": True}, headers=old).status_code == 401
    assert http.get("/household/mastery-trace").status_code in (401, 403)
    assert not trace_state.enabled()


def test_the_change_is_recorded_without_secrets_or_learner_content(http, installer, monkeypatch):
    import routers.consent as consent_router

    installer(None)
    seen = []

    async def capture(event, **kw):
        seen.append((event, kw))

    monkeypatch.setattr(consent_router, "log_event", capture)
    token = _h()
    http.put("/household/mastery-trace", json={"enabled": True}, headers=token)
    http.put("/household/mastery-trace", json={"enabled": False}, headers=token)
    http.post("/household/mastery-trace/dismiss", headers=token)
    assert [e for e, _ in seen] == ["mastery_trace.changed"] * 3
    assert [kw["detail"] for _, kw in seen] == ["on", "off", "card dismissed"]
    bearer = token["Authorization"].split()[1]
    assert not any(bearer in str(kw) or "student_name" in kw for _, kw in seen)


def test_the_demo_cannot_switch_it_on(http, installer, monkeypatch):
    installer(None)
    monkeypatch.setattr(settings, "bede_deployment", "public_demo")
    assert http.put("/household/mastery-trace", json={"enabled": True}, headers=_h()).status_code == 409
    assert not trace_state.enabled()


# ── Earlier records stay readable; the ledger never brings the view back ──

@pytest.mark.asyncio
async def test_off_keeps_earlier_traced_records_and_builds_nothing_new(db, installer):
    from routers import diagnostic as diag

    installer(True)
    ref = refs.session_ref(CHILD)
    await record_activity(db, "Ada", "phonics", "cvc_blending", "Blending", "correct",
                          source="practice_round", session_ref=ref)
    installer(False)
    # Ordinary ledger rows written while off carry no reference ...
    await record_activity(db, "Ada", "mathematics", "oa.add_within_20", "Add", "correct",
                          session_ref=refs.trace_ref(CHILD))
    got = await diag.get_student_sessions("Ada", auth=PARENT, db=db)
    assert got["collecting"] is False
    # ... so only the earlier traced sign-in is shown, and nothing new is built.
    assert [s["session"] for s in got["sessions"]] == [ref]
    skills = [i["skill_id"] for s in got["sessions"] for sec in ("practice", "lesson_checkins")
              for i in s[sec]["skills"]]
    assert skills == ["cvc_blending"]


# ── The shared evidence contract ──────────────────────────────────────────

def test_the_contract_keeps_the_four_kinds_apart():
    at = datetime(2026, 12, 7, tzinfo=timezone.utc)
    cases = {
        ("phonics", "practice_round"): ("performance", "code_check", "automatic"),
        ("map_skills", None): ("performance", "code_check", "automatic"),
        ("mathematics", "marked_quiz"): ("performance", "adult_marked_quiz", "adult"),
        ("mathematics", None): ("judgment", "bede_judgment", "automatic"),
        ("handwriting", "practice_round"): ("participation", "none", "automatic"),
        ("orators_studio", "recitation_rehearsal"): ("participation", "none", "automatic"),
        ("shakespeare_recitation", "recitation"): ("participation", "none", "automatic"),
        ("mathematics", "something_new"): ("participation", "none", "automatic"),
    }
    for (area, source), want in cases.items():
        detail = {"assistance": "unaided", **({"source": source} if source else {})}
        item = contract.from_ledger("Ada", area, "x", detail, at)
        assert (item["kind"], item["method"], item["judged_by"]) == want, (area, source)


@pytest.mark.parametrize("assistance,attempt", [
    ("unaided", "first_try"), ("with_a_hint", "after_hint"), ("with_help", "with_help"),
    (None, None), ("answer_shown", None), (7, None),
])
def test_the_attempt_is_read_never_guessed(assistance, attempt):
    assert contract.attempt_of(assistance) == attempt


def test_an_older_record_keeps_its_gaps():
    item = contract.from_ledger("Ada", "phonics", "x", {"source": "practice_round"},
                                datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert item["session_ref"] is None and item["attempt"] is None and item["mode"] is None
    assert contract.ref_of("not-a-ref") is None


def test_no_contract_value_says_an_answer_was_shown_as_an_attempt():
    """A shown answer is never a learner attempt: no attempt value names it."""
    assert set(contract._ATTEMPT.values()) == {"first_try", "after_hint", "with_help"}


@pytest.mark.asyncio
async def test_first_try_hint_and_help_are_counted_apart(db, installer):
    installer(True)
    ref = refs.session_ref(CHILD)
    for outcome in ("correct", "partial", "hint_dependent"):
        await record_activity(db, "Ada", "mathematics", "oa.add_within_20", "Add", outcome, session_ref=ref)
    [entry] = await session_summary.recent(db, "Ada", lambda area: asyncio.sleep(0, None))
    [item] = entry["lesson_checkins"]["skills"]
    assert (item["first_try"], item["after_hint"], item["with_help"]) == (1, 1, 1)
    assert entry["practice"]["answers_shown_recorded"] is False


@pytest.mark.asyncio
async def test_a_confirmed_quiz_is_under_the_confirming_sign_in_as_adult_marked(db, installer):
    installer(True)
    ref = refs.session_ref(PARENT)
    await record_activity(db, "Ada", "mathematics", "oa.add_within_20", "Add", "correct",
                          source="marked_quiz", session_ref=ref)
    [entry] = await session_summary.recent(db, "Ada", lambda area: asyncio.sleep(0, None))
    assert entry["marked_quizzes"]["decided_by"] == "adult"
    assert [i["skill_id"] for i in entry["marked_quizzes"]["skills"]] == ["oa.add_within_20"]
    assert entry["lesson_checkins"]["skills"] == []


def test_the_quiz_confirmation_passes_the_sign_in_through():
    src = (ROOT / "homeschool-api" / "routers" / "practice.py").read_text()
    assert src.count("_confirmed_view(db, student_name, record_id, status, req.assessment, trace_ref(auth))") == 2
    ev = (ROOT / "homeschool-api" / "services" / "practice" / "evidence.py").read_text()
    assert "session_ref=session_ref," in ev


def test_not_assessed_is_its_own_state():
    entry = {"practice": {"skills": [{"subject_area": "phonics"}]}, "marked_quizzes": {"skills": []},
             "lesson_checkins": {"skills": []}}
    assert session_summary.not_assessed(
        entry, ["morning_time", "mathematics", "language_arts", "science", "art_music"]) == ["mathematics", "science"]


# ── Shakespeare practice: one record per attempt, typed only ──────────────

def _attempt(**kw):
    base = dict(passage_id="puck_epilogue", phase="your_turn", text="If we shadows have offended",
                attempt_id="attempt-0001")
    base.update(kw)
    return recitation_routes.Attempt(**base)


@pytest.mark.asyncio
async def test_a_repeated_attempt_records_once(db, installer):
    installer(True)
    first = await recitation_routes.check_attempt("Ada", _attempt(), auth=PARENT, db=db)
    again = await recitation_routes.check_attempt("Ada", _attempt(), auth=PARENT, db=db)
    assert first["recorded"] is True and again["recorded"] is True and again["recalled"] == first["recalled"]
    assert len([d for d in await _ledger(db) if d.get("source") == "recitation"]) == 1
    assert len((await db.execute(select(RecitationObservation))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_a_failed_write_lets_the_retry_record(db, installer, monkeypatch):
    installer(True)

    real = recitation_routes.record_activity

    async def fails(*a, **k):
        return False
    monkeypatch.setattr(recitation_routes, "record_activity", fails)
    assert (await recitation_routes.check_attempt("Ada", _attempt(), auth=PARENT, db=db))["recorded"] is False
    monkeypatch.setattr(recitation_routes, "record_activity", real)
    assert (await recitation_routes.check_attempt("Ada", _attempt(), auth=PARENT, db=db))["recorded"] is True


def test_shakespeare_practice_has_no_mode_and_no_voice():
    with pytest.raises(ValidationError):
        recitation_routes.Attempt(passage_id="p", phase="your_turn", text="x", mode="spoken")
    assert "mode" not in recitation_routes.Attempt.model_fields


# ── Essay Studio: sign-in links from the token, capped and labelled ───────

async def _start_essay(db, auth=PARENT):
    return await essay_routes.start("Ada", essay_routes.StartRequest(
        subject=Subject.language_arts, exercise="narrative", prompt=""), auth=auth, db=db)


@pytest.mark.asyncio
async def test_linked_drafts_are_read_and_dropped_links_are_said(db, installer):
    """The summary's reading side. Writing the link happens in Essay Studio,
    in its own change (the Essay Studio scope fence keeps it apart from this
    one's diagnostic edit)."""
    installer(True)
    draft = await _start_essay(db)
    key = await student_keys.get_existing(db, "Ada")
    row = await db.get(EssayDraft, draft["id"])
    detail = decrypt_json(row.detail_enc, student_aad("essay_drafts", "detail_enc", "Ada", draft["id"]), key)
    ref = refs.session_ref(PARENT)
    detail.update(sign_ins=[ref], sign_ins_dropped=2)
    row.detail_enc = encrypt_json(detail, student_aad("essay_drafts", "detail_enc", "Ada", draft["id"]), key)
    await db.commit()
    out = await session_summary._essay(db, "Ada", ref, None, None)
    assert out["drafts_linked"] == ["active"] and out["drafts_matched_by_time"] == []
    assert out["links_incomplete"] is True
    other = await session_summary._essay(db, "Ada", "e" * 24, None, None)
    assert other["drafts_linked"] == [] and other["drafts_matched_by_time"] == []


@pytest.mark.asyncio
async def test_unlinked_work_is_matched_by_time_and_labelled(db, installer):
    installer(None)            # an older draft: no links
    await _start_essay(db)
    now = datetime.now(timezone.utc)
    out = await session_summary._essay(db, "Ada", "f" * 24, now - timedelta(hours=1), now + timedelta(minutes=1))
    assert out["drafts_linked"] == [] and out["drafts_matched_by_time"] == ["active"]
    assert out["activity_only"] is True and out["links_incomplete"] is False


def test_essay_decisions_are_adult_decisions_on_bedes_reading():
    base = {"proposal": {"exercise": "narrative"}, "decision": {
        "decided_at": "2026-12-07T10:00:00+00:00", "final": {"ratings": {"organization": "secure"}}}}
    item = contract.from_essay_decision("Ada", {**base, "status": "edited"})
    assert item["method"] == "adult_decision_on_bede_reading" and item["judged_by"] == "adult"
    assert item["kind"] == "adult_decision" and item["result"] == {"organization": "secure"}
    for status in ("pending", "rejected"):
        assert contract.from_essay_decision("Ada", {**base, "status": status}) is None


# ── Retention ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_observations_expire_after_their_retention_period(db):
    now = datetime.now(timezone.utc)
    for row_id, age in (("old", obs.RETENTION_DAYS + 1), ("new", obs.RETENTION_DAYS - 1)):
        db.add(RecitationObservation(id=row_id, student_name="Ada", area="orators_studio", passage_id="p",
                                     observed_at=now - timedelta(days=age), detail_enc=b"x"))
    await db.commit()
    assert await obs.purge_expired(db, now) == 1
    assert [r.id for r in (await db.execute(select(RecitationObservation))).scalars()] == ["new"]


def test_the_purge_is_wired_into_the_periodic_sweep():
    src = (ROOT / "homeschool-api" / "main.py").read_text()
    assert "purge_expired as purge_expired_observations" in src
    assert "await purge_expired_observations(db)" in src


# ── Every installation route has defined behaviour ────────────────────────

def _load_wizard():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bede_wizard_trace", ROOT / "scripts" / "setup_wizard" / "wizard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _env(text):
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))


def test_a_new_install_presents_yes_with_the_explanation(monkeypatch, tmp_path):
    wizard = _load_wizard()
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    page = wizard.render_form()
    assert "Record checked work for grown-ups?" in page
    assert 'name="mastery_trace" value="yes" checked' in page
    assert 'value="no"' in page and 'value="later"' not in page
    for promise in ("Saved in addition", "Progress page", "turn it off any time in Parent Setup",
                    "what was already saved stays readable"):
        assert promise in page, promise


def test_the_wizard_writes_the_answer_and_campus_writes_off(monkeypatch, tmp_path):
    from tests.test_wizard_and_api_agree_on_credentials import _wizard_fields

    wizard = _load_wizard()
    monkeypatch.setattr(wizard, "ENV_PATH", str(tmp_path / ".env"))
    for answer, line in (("yes", "true"), ("no", "false"), ("later", None)):
        fields = {**_wizard_fields(), "mastery_trace": answer}
        assert wizard.validate(fields) == ""
        assert _env(wizard.build_env_file(fields)).get("MASTERY_TRACE_ENABLED") == line
    assert wizard.validate({**_wizard_fields(), "mastery_trace": "maybe"})
    monkeypatch.setattr(wizard, "DEPLOYMENT_CONTEXT", "campus")
    assert _env(wizard.build_env_file({**_wizard_fields(), "mastery_trace": "yes"}))["MASTERY_TRACE_ENABLED"] == "false"


@pytest.mark.parametrize("prior,expected", [("true", "yes"), ("false", "no"), ("", None), ("maybe", None)])
def test_a_rerun_keeps_only_an_earlier_clear_answer(tmp_path, prior, expected):
    wizard = _load_wizard()
    env = tmp_path / ".env"
    env.write_text(f"MASTERY_TRACE_ENABLED={prior}\n")
    assert wizard.existing_choices(str(env)).get("mastery_trace") == expected


def test_a_rerun_that_never_answered_defaults_to_decide_later(monkeypatch, tmp_path):
    wizard = _load_wizard()
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=" + "x" * 40 + "\n")
    monkeypatch.setattr(wizard, "ENV_PATH", str(env))
    page = wizard.render_form(values=wizard.existing_choices(str(env)))
    assert 'name="mastery_trace" value="later" checked' in page


_SETUP_ANSWERS = "1\nsk-ant-test\n\n\nparentpass123\n805274199\nlicense-value\n\n\n\n"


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


def _setup(sandbox, stdin):
    env = {**os.environ, "PATH": f"{sandbox / 'stubs'}:{os.environ['PATH']}"}
    result = subprocess.run(["bash", "setup.sh", "--accept-consent-notice"], cwd=sandbox, input=stdin,
                            text=True, capture_output=True, env=env, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    return _env((sandbox / ".env").read_text()), result.stdout + result.stderr


def test_setup_sh_new_install_defaults_to_yes_with_the_explanation(sandbox):
    env, out = _setup(sandbox, _SETUP_ANSWERS)
    assert env.get("MASTERY_TRACE_ENABLED") == "true"
    assert "Record checked work for grown-ups:" in out and "earlier ones stay readable" in out


def test_setup_sh_an_answer_can_be_changed_and_is_kept_on_rerun(sandbox):
    env, _ = _setup(sandbox, _SETUP_ANSWERS + "n\n")
    assert env.get("MASTERY_TRACE_ENABLED") == "false"
    env, _ = _setup(sandbox, "y\n" + _SETUP_ANSWERS + "\n")
    assert env.get("MASTERY_TRACE_ENABLED") == "false"


def test_setup_sh_rerun_on_an_install_that_never_answered_writes_nothing(sandbox):
    _setup(sandbox, _SETUP_ANSWERS)
    text = (sandbox / ".env").read_text().replace("MASTERY_TRACE_ENABLED=true\n", "")
    (sandbox / ".env").write_text(text)
    env, out = _setup(sandbox, "y\n" + _SETUP_ANSWERS + "\n")
    assert "MASTERY_TRACE_ENABLED" not in env
    assert "MASTERY_TRACE_ENABLED" not in (sandbox / ".env").read_text()


def test_compose_passes_a_blank_and_the_demo_sets_nothing():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert "- MASTERY_TRACE_ENABLED=${MASTERY_TRACE_ENABLED:-}" in compose
    assert "MASTERY_TRACE" not in (ROOT / "render.yaml").read_text()
