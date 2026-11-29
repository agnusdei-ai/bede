"""Valor pilot G2: one complete teacher journey on real routes and a real DB.

authorized evidence -> source-linked recommendation -> approve/edit/reject
-> durable, hash-chained decision -> authorized instruction for follow-up.

Sample campuses and learners only (#598 fixtures). Every negative case
#588 names for G2 is here: unauthorized learner, cross-campus same-name
learner, revoked grant, replayed decision, stale version, and a grant
revoked between request start and the decision itself.
"""
import os
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from school_auth_helper import authorize_campus
import pytest_asyncio
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import core.database as database
from core.config import settings
from core.database import Base, ClassicalEducator
from core.encryption import initialize_encryption
from core.pilot_journey_models import PilotDecision, PilotEvidence, PilotRecommendation
# Registers the canonical-assessment tables on Base.metadata. Pilot learner
# deletion cascades through them, so without this import a test that runs
# FIRST in its process creates a schema missing those tables and fails with
# 'no such table: pilot_assessment_administrations'. It used to pass only
# because an earlier test happened to import the module.
import core.pilot_assessment_models  # noqa: F401,E402
import routers.pilot_journey as journey
from routers.pilot_campuses import (
    CampusInput, LearnerInput, approve_educator_membership,
    approve_roster_grant, create_campus, create_learner, revoke_roster_grant,
)
from routers.pilot_journey import (
    DecisionInput, authorized_instruction, decide, decision_ledger,
    list_evidence, list_recommendations, record_evidence,
    request_recommendation, verify_chain,
)
from services.assessment_interop import EducatorAssessmentSubmission
from services.educator_access import provision_educator
from services.pilot_recommender import EvidenceRecord, recommend
from valor_sample_fixture import assert_sample_fixture, two_campus_fixture

ADMIN = {"role": "parent", "auth_method": "webauthn_uv"}
ASSESSED = date.today() - timedelta(days=3)


@pytest_asyncio.fixture
async def db(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "educator_pilot_enabled", True)
    monkeypatch.setattr(settings, "demo_pin", "")
    # G2_GAP_DB_URL (a postgresql+asyncpg URL to a scratch database) runs
    # every test on this fixture against Postgres, the same switch
    # test_valor_pilot_g2_gaps.py uses. Default: in-memory SQLite.
    pg_url = os.environ.get("G2_GAP_DB_URL")
    # Use separate connections for the original request and the pinned-grant
    # fresh-session revalidation. In-memory StaticPool shares one connection:
    # the reader's session rollback could undo the writer's pending decision.
    # A file SQLite engine reproduces the distinct transactions used by PG.
    engine = (create_async_engine(pg_url) if pg_url else create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'g2_journey.sqlite'}",
        pool_pre_ping=True,
    ))
    async with engine.begin() as conn:
        if pg_url:
            await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    # A G2 write checks the pinned grant from a fresh DB session at commit.
    monkeypatch.setattr(database, "AsyncSessionLocal", factory)
    async with factory() as session:
        await initialize_encryption(settings.master_secret, session)
        yield session
    await engine.dispose()


async def token(db, account):
    row = await db.get(ClassicalEducator, account["id"])
    return {"role": "educator", "auth_method": "webauthn_uv",
            "sub": account["id"], "ev": row.credential_version}


async def two_campuses(db):
    assert_sample_fixture()
    alpha, beta = two_campus_fixture()
    ta = await provision_educator(db, "valor.g2.teacher.a", "sample-passphrase-a-strong")
    tb = await provision_educator(db, "valor.g2.teacher.b", "sample-passphrase-b-strong")
    a = (await create_campus(CampusInput(title=alpha.label), auth=ADMIN, db=db))["campus_id"]
    b = (await create_campus(CampusInput(title=beta.label), auth=ADMIN, db=db))["campus_id"]
    await authorize_campus(db, a)
    await authorize_campus(db, b)
    # Same display name on both campuses, on purpose.
    la = (await create_learner(a, LearnerInput(display_name=alpha.learners[0].display_name), auth=ADMIN, db=db))["learner_id"]
    lb = (await create_learner(b, LearnerInput(display_name=beta.learners[0].display_name), auth=ADMIN, db=db))["learner_id"]
    await approve_educator_membership(a, ta["id"], auth=ADMIN, db=db)
    await approve_educator_membership(b, tb["id"], auth=ADMIN, db=db)
    await approve_roster_grant(a, ta["id"], la, auth=ADMIN, db=db)
    await approve_roster_grant(b, tb["id"], lb, auth=ADMIN, db=db)
    return ta, tb, a, b, la, lb


def dibels(measure="PSF", band="strategic_some_risk", score=22.0, unit="correct_per_minute"):
    return EducatorAssessmentSubmission(
        framework="dibels8", measure=measure, assessed_on=ASSESSED,
        source_name="Sample DIBELS 8 report", score=score, score_unit=unit,
        reported_band=band, assessed_grade="1", assessment_window="middle_of_year",
    )


async def evidence_and_recommendation(db, teacher, learner):
    tok = await token(db, teacher)
    ev = await record_evidence(learner, dibels(), auth=tok, db=db)
    rec = await request_recommendation(learner, auth=tok, db=db)
    return tok, ev, rec


# ── The journey ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_approve_journey_end_to_end(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, ev, rec = await evidence_and_recommendation(db, ta, la)

    assert rec["abstained"] is False and rec["status"] == "pending"
    assert rec["source_evidence_ids"] == [ev["evidence_id"]]
    assert "phoneme segmentation" in rec["proposal"]
    assert rec["authorized_instruction"] is None
    # Nothing is instruction until a teacher decides.
    assert (await authorized_instruction(la, auth=tok, db=db))["authorized_instruction"] is None

    out = await decide(la, rec["recommendation_id"],
                       DecisionInput(action="approve", expected_version=1), auth=tok, db=db)
    assert out["status"] == "approved" and out["version"] == 2
    assert out["authorized_instruction"] == rec["proposal"]

    follow_up = await authorized_instruction(la, auth=tok, db=db)
    assert follow_up["authorized_instruction"] == rec["proposal"]
    assert follow_up["source_evidence_ids"] == [ev["evidence_id"]]

    ledger = await decision_ledger(la, auth=tok, db=db)
    assert ledger["chain_valid"] is True
    assert [e["action"] for e in ledger["entries"]] == ["approve"]
    assert ledger["entries"][0]["educator_id"] == ta["id"]


@pytest.mark.asyncio
async def test_edit_authorizes_the_teachers_text_not_the_draft(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    mine = "Ten minutes of oral segmentation with picture cards, three times this week."
    out = await decide(la, rec["recommendation_id"],
                       DecisionInput(action="edit", expected_version=1, edited_text=mine,
                                     note="Matches our phonics scope this term"),
                       auth=tok, db=db)
    assert out["status"] == "edited" and out["authorized_instruction"] == mine
    assert out["proposal"] == rec["proposal"]  # the original draft is kept for audit
    ledger = await decision_ledger(la, auth=tok, db=db)
    entry = ledger["entries"][0]
    assert entry["action"] == "edit" and entry["note"] == "Matches our phonics scope this term"
    assert entry["content_sha256"] == journey._sha(mine)


@pytest.mark.asyncio
async def test_reject_never_becomes_instruction(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    out = await decide(la, rec["recommendation_id"],
                       DecisionInput(action="reject", expected_version=1), auth=tok, db=db)
    assert out["status"] == "rejected" and out["authorized_instruction"] is None
    assert (await authorized_instruction(la, auth=tok, db=db))["authorized_instruction"] is None
    ledger = await decision_ledger(la, auth=tok, db=db)
    assert ledger["entries"][0]["content_sha256"] == "" and ledger["chain_valid"]


@pytest.mark.asyncio
async def test_follow_up_loop_new_evidence_new_recommendation_chain_grows(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, first = await evidence_and_recommendation(db, ta, la)
    await decide(la, first["recommendation_id"],
                 DecisionInput(action="approve", expected_version=1), auth=tok, db=db)
    await record_evidence(la, dibels(band="core_minimal_risk", score=48.0), auth=tok, db=db)
    second = await request_recommendation(la, auth=tok, db=db)
    assert "continue current instruction" in second["proposal"]
    await decide(la, second["recommendation_id"],
                 DecisionInput(action="reject", expected_version=1), auth=tok, db=db)
    ledger = await decision_ledger(la, auth=tok, db=db)
    assert [e["seq"] for e in ledger["entries"]] == [1, 2]
    assert ledger["entries"][1]["prev_hash"] == ledger["entries"][0]["entry_hash"]
    assert ledger["chain_valid"] is True
    # The latest AUTHORIZED instruction is still the approved one.
    assert (await authorized_instruction(la, auth=tok, db=db))["recommendation_id"] == first["recommendation_id"]


# ── Server-enforced approval: replay, stale, concurrency ────────────────────

@pytest.mark.asyncio
async def test_replayed_decision_is_refused_and_ledger_unchanged(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    body = DecisionInput(action="approve", expected_version=1)
    await decide(la, rec["recommendation_id"], body, auth=tok, db=db)
    for replay in (body, DecisionInput(action="reject", expected_version=2)):
        with pytest.raises(HTTPException) as exc:
            await decide(la, rec["recommendation_id"], replay, auth=tok, db=db)
        assert exc.value.status_code == 409
    assert len((await decision_ledger(la, auth=tok, db=db))["entries"]) == 1


@pytest.mark.asyncio
async def test_stale_version_is_refused(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    with pytest.raises(HTTPException) as exc:
        await decide(la, rec["recommendation_id"],
                     DecisionInput(action="approve", expected_version=7), auth=tok, db=db)
    assert exc.value.status_code == 409
    assert (await list_recommendations(la, auth=tok, db=db))[0]["status"] == "pending"


@pytest.mark.asyncio
async def test_compare_and_swap_loses_a_race_without_a_ledger_entry(db, monkeypatch):
    """Simulate a concurrent decision landing between the route's read and
    its write: the CAS must refuse, and no ledger row may be written."""
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    real = journey.review_recommendation

    async def racing(*args, **kwargs):
        await db.execute(update(PilotRecommendation)
                         .where(PilotRecommendation.id == rec["recommendation_id"])
                         .values(status="rejected", version=2))
        return await real(*args, **kwargs)

    monkeypatch.setattr(journey, "review_recommendation", racing)
    with pytest.raises(HTTPException) as exc:
        await decide(la, rec["recommendation_id"],
                     DecisionInput(action="approve", expected_version=1), auth=tok, db=db)
    assert exc.value.status_code == 409
    assert (await db.execute(select(PilotDecision))).scalars().all() == []


@pytest.mark.asyncio
async def test_one_pending_recommendation_at_a_time(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, _ = await evidence_and_recommendation(db, ta, la)
    with pytest.raises(HTTPException) as exc:
        await request_recommendation(la, auth=tok, db=db)
    assert exc.value.status_code == 409


def test_decision_input_contract():
    with pytest.raises(ValidationError):
        DecisionInput(action="edit", expected_version=1)
    with pytest.raises(ValidationError):
        DecisionInput(action="edit", expected_version=1, edited_text="   ")
    with pytest.raises(ValidationError):
        DecisionInput(action="approve", expected_version=1, edited_text="sneaky")
    with pytest.raises(ValidationError):
        DecisionInput(action="approve", expected_version=0)
    with pytest.raises(ValidationError):
        DecisionInput(action="publish", expected_version=1)
    with pytest.raises(ValidationError):
        DecisionInput(action="approve", expected_version=1, campus_id="forged")


# ── Authorization: cross-campus, same-name, revoked, mid-flight ─────────────

@pytest.mark.asyncio
async def test_cross_campus_same_name_teacher_is_denied_everywhere(db):
    ta, tb, _, _, la, lb = await two_campuses(db)
    tok_a, ev, rec = await evidence_and_recommendation(db, ta, la)
    tok_b = await token(db, tb)
    rid = rec["recommendation_id"]
    attempts = [
        lambda: list_evidence(la, auth=tok_b, db=db),
        lambda: record_evidence(la, dibels(), auth=tok_b, db=db),
        lambda: request_recommendation(la, auth=tok_b, db=db),
        lambda: list_recommendations(la, auth=tok_b, db=db),
        lambda: decide(la, rid, DecisionInput(action="approve", expected_version=1), auth=tok_b, db=db),
        lambda: decision_ledger(la, auth=tok_b, db=db),
        lambda: authorized_instruction(la, auth=tok_b, db=db),
        # Teacher B using HER OWN learner's path with campus A's recommendation id.
        lambda: decide(lb, rid, DecisionInput(action="approve", expected_version=1), auth=tok_b, db=db),
    ]
    for attempt in attempts:
        with pytest.raises(HTTPException) as exc:
            await attempt()
        assert exc.value.status_code == 404
    # Nothing leaked into B's learner, and A's recommendation is untouched.
    assert await list_evidence(lb, auth=tok_b, db=db) == []
    assert (await list_recommendations(la, auth=tok_a, db=db))[0]["status"] == "pending"


@pytest.mark.asyncio
async def test_revoked_grant_ends_access_and_decision(db):
    ta, _, a, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    await revoke_roster_grant(a, ta["id"], la, auth=ADMIN, db=db)
    # The old bearer token is dead (credential version bumped)...
    with pytest.raises(HTTPException) as exc:
        await decide(la, rec["recommendation_id"],
                     DecisionInput(action="approve", expected_version=1), auth=tok, db=db)
    assert exc.value.status_code == 401
    # ...and a fresh session still has no grant.
    fresh = await token(db, ta)
    for call in (
        lambda: decide(la, rec["recommendation_id"],
                       DecisionInput(action="approve", expected_version=1), auth=fresh, db=db),
        lambda: authorized_instruction(la, auth=fresh, db=db),
    ):
        with pytest.raises(HTTPException) as exc:
            await call()
        assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_grant_revoked_mid_decision_blocks_without_writing(db, monkeypatch):
    """The governed orchestrator re-checks authorization at decision time.
    If the grant disappears after the route's first check, nothing is
    persisted and no ledger entry is written."""
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    real = journey._assigned
    calls = {"n": 0}

    async def first_ok_then_revoked(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return await real(*args, **kwargs)
        raise HTTPException(status_code=404, detail="Record not found")

    monkeypatch.setattr(journey, "_assigned", first_ok_then_revoked)
    with pytest.raises(HTTPException) as exc:
        await decide(la, rec["recommendation_id"],
                     DecisionInput(action="approve", expected_version=1), auth=tok, db=db)
    assert exc.value.status_code == 404
    assert calls["n"] == 2  # the in-orchestrator re-check actually ran
    monkeypatch.setattr(journey, "_assigned", real)
    assert (await list_recommendations(la, auth=tok, db=db))[0]["status"] == "pending"
    assert (await db.execute(select(PilotDecision))).scalars().all() == []


@pytest.mark.asyncio
async def test_pilot_disabled_closes_every_route(db, monkeypatch):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok = await token(db, ta)
    monkeypatch.setattr(settings, "educator_pilot_enabled", False)
    with pytest.raises(HTTPException) as exc:
        await list_evidence(la, auth=tok, db=db)
    assert exc.value.status_code in (401, 403)


# ── Abstention ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_abstains_without_evidence_and_persists_nothing(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok = await token(db, ta)
    out = await request_recommendation(la, auth=tok, db=db)
    assert out["abstained"] is True and "No evidence" in out["reason"]
    assert await list_recommendations(la, auth=tok, db=db) == []


@pytest.mark.asyncio
async def test_abstains_on_uninterpretable_external_scores(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok = await token(db, ta)
    await record_evidence(la, EducatorAssessmentSubmission(
        framework="external_other", measure="District screener", assessed_on=ASSESSED,
        source_name="Sample screener", score=71.0, score_unit="points",
    ), auth=tok, db=db)
    out = await request_recommendation(la, auth=tok, db=db)
    assert out["abstained"] is True


# ── Ledger integrity ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_tampered_ledger_is_detected(db):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    await decide(la, rec["recommendation_id"],
                 DecisionInput(action="reject", expected_version=1), auth=tok, db=db)
    rows = (await db.execute(select(PilotDecision))).scalars().all()
    assert verify_chain(rows)
    rows[0].action = "approve"  # rewrite history in memory
    assert not verify_chain(rows)
    await db.rollback()


def test_no_route_updates_or_deletes_the_decision_ledger():
    src = Path(journey.__file__).read_text()
    assert "update(PilotDecision" not in src
    assert "delete(PilotDecision" not in src
    assert "db.delete(" not in src


# ── Invocation: the routes are mounted and use the governed review path ─────

def test_g2_routes_are_mounted_on_the_real_app():
    """Reads main.app itself. FastAPI includes routers lazily, so the router
    object must appear as an _IncludedRouter's original_router; a module
    that defines routes nobody mounts would otherwise pass every test above."""
    import main
    mounted = [getattr(r, "original_router", None) for r in main.app.routes]
    assert journey.router in mounted
    paths = {r.path for r in journey.router.routes}
    for suffix in ("evidence", "recommendations",
                   "recommendations/{recommendation_id}/decision",
                   "decisions", "instruction"):
        assert f"/pilot/me/learners/{{learner_id}}/{suffix}" in paths


@pytest.mark.asyncio
async def test_decision_goes_through_the_governed_orchestrator(db, monkeypatch):
    ta, _, _, _, la, _ = await two_campuses(db)
    tok, _, rec = await evidence_and_recommendation(db, ta, la)
    real = journey.review_recommendation
    seen = []

    async def spy(scope, proposal, decision, **kw):
        seen.append((scope, proposal.proposal_id, decision))
        return await real(scope, proposal, decision, **kw)

    monkeypatch.setattr(journey, "review_recommendation", spy)
    await decide(la, rec["recommendation_id"],
                 DecisionInput(action="approve", expected_version=1), auth=tok, db=db)
    assert len(seen) == 1
    scope, pid, decision = seen[0]
    assert pid == rec["recommendation_id"] and decision.value == "approve"
    assert scope.learner_id == la and scope.educator_id == ta["id"]


# ── Recommender policy (pure) ───────────────────────────────────────────────

def _rec(i, measure, band=None, framework="dibels8", assistance=None, days_ago=1):
    return EvidenceRecord(f"e{i}", framework, measure,
                          date.today() - timedelta(days=days_ago), band, assistance)


def test_intensive_need_outranks_strategic_and_caps_at_two():
    p = recommend([_rec(1, "ORF_WC", "strategic_some_risk"),
                   _rec(2, "PSF", "intensive_at_risk"),
                   _rec(3, "LNF", "strategic_some_risk")])
    assert not p.abstained and p.source_evidence_ids[0] == "e2"
    assert len(p.source_evidence_ids) == 2


def test_latest_record_per_measure_wins():
    p = recommend([_rec(1, "PSF", "intensive_at_risk", days_ago=40),
                   _rec(2, "PSF", "core_minimal_risk", days_ago=2)])
    assert "continue current instruction" in p.text and p.source_evidence_ids == ("e2",)


def test_same_day_results_use_the_later_entry_not_a_random_id():
    """Two results for one measure on one date: the later ENTRY is current.
    Ids are random UUIDs, so ordering on them flipped this case at random
    (caught by CI on Python 3.12 after passing locally)."""
    day = date.today() - timedelta(days=1)
    first = EvidenceRecord("ffff", "dibels8", "PSF", day, "intensive_at_risk",
                           recorded_at=datetime(2026, 10, 1, 9, 0))
    later = EvidenceRecord("0000", "dibels8", "PSF", day, "core_minimal_risk",
                           recorded_at=datetime(2026, 10, 1, 15, 0))
    for order in ([first, later], [later, first]):
        p = recommend(order)
        assert "continue current instruction" in p.text and p.source_evidence_ids == ("0000",)



def test_focuses_follow_reading_skill_sequence_not_measure_code_order():
    """With four measures at the same support level, the two focuses kept are
    the earliest skills (sounds in words, then letters), not the first two
    codes alphabetically (which were LNF and MAZE and dropped PSF)."""
    p = recommend([_rec(1, "MAZE", "intensive_at_risk"), _rec(2, "LNF", "intensive_at_risk"),
                   _rec(3, "NWF_CLS", "intensive_at_risk"), _rec(4, "PSF", "intensive_at_risk")])
    assert p.text.index("phoneme segmentation") < p.text.index("letter-name")
    assert "comprehension" not in p.text and "decoding" not in p.text
    # A more supported need still comes before an earlier skill.
    q = recommend([_rec(1, "PSF", "strategic_some_risk"), _rec(2, "ORF_WC", "intensive_at_risk")])
    assert q.text.index("oral reading") < q.text.index("phoneme segmentation")


def test_no_internal_code_reaches_the_teacher_in_any_suggestion():
    """Every measure and category, alone: the suggestion and its rationale
    name them in words. No stored code (intensive_at_risk, NWF_CLS) appears."""
    from services import assessment_interop, pilot_recommender
    dibels = next(c for c in assessment_interop.frameworks_catalog() if c["id"] == "dibels8")
    for measure in dibels["supported_measures"]:
        for band in dibels["reported_bands"]:
            p = recommend([_rec(1, measure, band)])
            shown = " ".join([p.text, p.reason, *p.rationale])
            assert "_" not in shown, (measure, band, shown)
            assert band not in shown
            if not p.abstained:
                assert p.rationale and "source report" in p.rationale[0]
    assert pilot_recommender.POLICY_VERSION == "pilot-recommender/2"


def test_no_focus_tells_the_teacher_to_practise_the_test_itself():
    """LNF is reported as a risk indicator and Maze is a test format; the
    focus names the underlying skill. NWF never suggests nonsense words."""
    from services.pilot_recommender import _DIBELS_FOCUS
    assert "letter-sound" in _DIBELS_FOCUS["LNF"]
    assert "connected text" in _DIBELS_FOCUS["MAZE"] and "choosing words" not in _DIBELS_FOCUS["MAZE"]
    assert all("nonsense" not in focus for focus in _DIBELS_FOCUS.values())
    # Every measure a teacher can record (bar the composite) has a focus and a place in the sequence.
    from services import assessment_interop, pilot_recommender
    dibels = next(c for c in assessment_interop.frameworks_catalog() if c["id"] == "dibels8")
    measures = set(dibels["supported_measures"]) - {"COMPOSITE"}
    assert measures == set(_DIBELS_FOCUS) == set(pilot_recommender._SKILL_SEQUENCE)
    assert set(dibels["supported_measures"]) <= set(pilot_recommender._MEASURE_NAMES)

def test_composite_and_unreported_bands_alone_abstain():
    assert recommend([_rec(1, "COMPOSITE", "intensive_at_risk")]).abstained
    assert recommend([_rec(1, "PSF", "not_reported")]).abstained
    assert recommend([_rec(1, "PSF", None)]).abstained


def test_classical_observation_suggests_a_next_step():
    p = recommend([_rec(1, "oral_narration", framework="classical", assistance="with_help")])
    assert not p.abstained and "oral narration" in p.text and p.source_evidence_ids == ("e1",)


def test_recommendations_describe_instruction_never_the_child():
    judgments = ("struggl", "behind", "weak", "poor", "slow", "disabilit",
                 "dyslex", "deficit", "low ability", "at risk child", "lazy")
    cases = [
        [_rec(1, m, "intensive_at_risk")] for m in
        ("LNF", "PSF", "NWF_CLS", "NWF_WRC", "WRF", "ORF_WC", "ORF_ACCURACY", "MAZE")
    ] + [[_rec(1, "composition", framework="classical", assistance=a)]
         for a in ("with_help", "with_a_hint", "unaided")]
    for records in cases:
        p = recommend(records)
        assert not p.abstained
        prose = (p.text + " " + " ".join(p.rationale)).lower()
        for word in judgments:
            assert word not in prose, (word, prose)


# ── Pinned G1 authorization must survive through the G2 commit ─────────────

@pytest.mark.asyncio
async def test_revoked_before_evidence_commit_writes_nothing(db, monkeypatch):
    ta, _, _, _, learner, _ = await two_campuses(db)
    auth = await token(db, ta)

    async def revoked(_ctx):
        return False

    monkeypatch.setattr(journey.pilot_authz, "revalidate", revoked)
    with pytest.raises(HTTPException) as exc:
        await record_evidence(learner, dibels(), auth=auth, db=db)
    assert exc.value.status_code == 404
    await db.rollback()
    assert (await db.execute(select(PilotEvidence))).scalars().all() == []


@pytest.mark.asyncio
async def test_revoked_before_recommendation_commit_writes_nothing(db, monkeypatch):
    ta, _, _, _, learner, _ = await two_campuses(db)
    auth = await token(db, ta)
    await record_evidence(learner, dibels(), auth=auth, db=db)

    async def revoked(_ctx):
        return False

    monkeypatch.setattr(journey.pilot_authz, "revalidate", revoked)
    with pytest.raises(HTTPException) as exc:
        await request_recommendation(learner, auth=auth, db=db)
    assert exc.value.status_code == 404
    await db.rollback()
    assert (await db.execute(select(PilotRecommendation))).scalars().all() == []


@pytest.mark.asyncio
async def test_revoked_before_decision_commit_rolls_back_ledger(db, monkeypatch):
    ta, _, _, _, learner, _ = await two_campuses(db)
    auth, _, proposal = await evidence_and_recommendation(db, ta, learner)

    async def revoked(_ctx):
        return False

    monkeypatch.setattr(journey.pilot_authz, "revalidate", revoked)
    with pytest.raises(HTTPException) as exc:
        await decide(
            learner, proposal["recommendation_id"],
            DecisionInput(action="approve", expected_version=1),
            auth=auth, db=db,
        )
    assert exc.value.status_code == 404
    await db.rollback()
    remaining = await db.get(PilotRecommendation, proposal["recommendation_id"])
    assert remaining is not None and remaining.status == "pending" and remaining.version == 1
    assert (await db.execute(select(PilotDecision))).scalars().all() == []


@pytest.mark.asyncio
async def test_grade2_math_classical_observation_approval_and_later_recheck(db):
    """Grade 2 regrouping: real G1/G2 authorization and a later educator recheck.

    The teacher records a sample 27 + 15 applied-work observation without
    storing a child's raw answer. A hint-dependent attempt may only produce
    a DRAFT recommendation until explicitly approved. A later independent
    observation supersedes the earlier evidence for the next proposal, but
    cannot silently replace the previously approved instruction.

    This exercises the actual pilot routes and durable decision ledger; it
    does NOT claim that the diagnostic mastery vector, tutoring delivery, or
    elapsed-time retention are connected to these classical observations.
    """
    ta, tb, _, _, learner, _ = await two_campuses(db)
    educator = await token(db, ta)
    other_campus_educator = await token(db, tb)

    first_evidence = await record_evidence(
        learner,
        EducatorAssessmentSubmission(
            framework="classical",
            measure="applied_work",
            assessed_on=ASSESSED,
            source_name="Sample Grade 2 regrouping observation (27 + 15)",
            assistance="with_a_hint",
        ),
        auth=educator, db=db,
    )
    first = await request_recommendation(learner, auth=educator, db=db)
    assert first["abstained"] is False
    assert first["status"] == "pending"
    assert first["source_evidence_ids"] == [first_evidence["evidence_id"]]
    assert "guided practice in applied work" in first["proposal"]
    assert (await authorized_instruction(learner, auth=educator, db=db))["authorized_instruction"] is None

    # A teacher from another campus cannot view or approve this learner's work.
    with pytest.raises(HTTPException) as denied:
        await authorized_instruction(learner, auth=other_campus_educator, db=db)
    assert denied.value.status_code == 404

    approved = await decide(
        learner, first["recommendation_id"],
        DecisionInput(action="approve", expected_version=1),
        auth=educator, db=db,
    )
    assert approved["status"] == "approved"
    assert (await authorized_instruction(learner, auth=educator, db=db))["recommendation_id"] == first["recommendation_id"]

    # A later, independently observed attempt is new evidence, not an
    # automatic promotion of the learner's diagnostic mastery probability.
    later_evidence = await record_evidence(
        learner,
        EducatorAssessmentSubmission(
            framework="classical",
            measure="applied_work",
            assessed_on=ASSESSED + timedelta(days=1),
            source_name="Sample Grade 2 independent regrouping recheck",
            assistance="unaided",
        ),
        auth=educator, db=db,
    )
    later = await request_recommendation(learner, auth=educator, db=db)
    assert later["source_evidence_ids"] == [later_evidence["evidence_id"]]
    assert "more demanding applied work task" in later["proposal"]
    assert later["status"] == "pending"
    # Pending or rejected follow-ups never become learner-facing instruction.
    assert (await authorized_instruction(learner, auth=educator, db=db))["recommendation_id"] == first["recommendation_id"]
    await decide(
        learner, later["recommendation_id"],
        DecisionInput(action="reject", expected_version=1),
        auth=educator, db=db,
    )
    assert (await authorized_instruction(learner, auth=educator, db=db))["recommendation_id"] == first["recommendation_id"]
    ledger = await decision_ledger(learner, auth=educator, db=db)
    assert ledger["chain_valid"] is True
    assert [entry["action"] for entry in ledger["entries"]] == ["approve", "reject"]


# ── Grade K-8 mathematics lifecycle: one representative skill per grade ────
#
# ONE implementation, nine rows of scenario data. Every row runs the same
# lifecycle on the same real routes, so the Grade 2 security and
# adverse-evidence assertions (missing approval, cross-campus denial, AAD
# non-portability, scoped deletion, denied resumption) hold for every grade
# because they ARE the same code, not a copy of it.
#
# What a grade actually changes is narrow, and is checked rather than
# assumed: models/schemas.py's grade_to_stage() maps it to one of three
# bands, and services/diagnostic/mastery.py's new_vector() seeds a new
# learner's unprobed skills by band distance (0.5 own band, 0.70 any band
# below, 0.5 - 0.2 per band above). The pilot tutor, recommender and
# deletion paths carry no learner grade at all. So each row also asserts the
# persisted seeds of two unprobed sentinel skills, one K-2 and one 6-8,
# which is the only persisted state a grade can move.
#
# Each skill is the one this grade's own year plan teaches
# (tests/diagnostic/test_prep_school_scope.py pins the plan phrase), each has
# a 1:1 probe in qmatrix, and the prerequisite is a real edge in skill_map.
# The tutor's text is a deterministic local-model STUB: these are
# model-stub integration results, not real-provider results. Dates are
# controlled (assessed_on values), so "later" means a later-dated record,
# never elapsed wall-clock retention.
MATH_LIFECYCLE_GRADES = [
    # grade, prerequisite gap, target skill, observation, stub tutor line
    ("K", "cc.rote_count_20", "cc.count_objects_20",
     "Sample Kindergarten counting 9 blocks", "Can you touch each block once as you count?"),
    ("1", "cc.count_objects_20", "cc.number_bonds",
     "Sample Grade 1 number bonds for 7", "Seven can be five and what?"),
    ("2", "nbt.place_value_tens", "nbt.add_within_100",
     "Sample Grade 2 regrouping 27 + 15",
     "When you add 7 ones and 5 ones, what do you notice?"),
    ("3", "oa.multiplication_facts", "oa.order_of_operations",
     "Sample Grade 3 order of operations 2 + 3 x 4",
     "Which part of 2 + 3 x 4 would you work first, and why?"),
    ("4", "fr.add_subtract_fractions", "fr.mixed_numbers",
     "Sample Grade 4 mixed number 2 1/3 as thirds",
     "How many thirds are hiding in the whole number 2?"),
    ("5", "fr.multiply_fractions", "fr.divide_fractions",
     "Sample Grade 5 dividing 3 by 1/4",
     "How many quarters fit inside one whole?"),
    ("6", "ns.integers", "ns.absolute_value",
     "Sample Grade 6 absolute value of -7",
     "How far is -7 from zero on the number line?"),
    ("7", "ee.multi_step_equations", "ee.variables_both_sides",
     "Sample Grade 7 solving 3x + 4 = x + 10",
     "What could you do to both sides so x appears only once?"),
    ("8", "fn.linear_functions", "ee.systems_of_equations",
     "Sample Grade 8 system x + y = 5 and x - y = 1",
     "What happens if you add the two equations together?"),
]
K2_SENTINEL = "geo.compose_shapes"
SIX8_SENTINEL = "sp.two_way_tables"
# A sentinel only reads a band seed while nothing probes it. When the skill
# under test IS a sentinel, the row reads this alternate leaf instead.
SENTINEL_ALTERNATES = {K2_SENTINEL: "md.tell_time", SIX8_SENTINEL: "geo.volume"}
EXPECTED_SEEDS = {  # band -> (K-2 sentinel, 6-8 sentinel), from new_vector
    "K-2": (0.5, 0.1), "3-5": (0.70, 0.3), "6-8": (0.70, 0.5), "9-12": (0.70, 0.70),
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "grade,prerequisite,target,observation_label,tutor_line",
    MATH_LIFECYCLE_GRADES,
    ids=[f"grade-{row[0]}" for row in MATH_LIFECYCLE_GRADES],
)
async def test_math_lifecycle_per_grade(
    db, monkeypatch, grade, prerequisite, target, observation_label, tutor_line,
):
    """One representative skill per grade, K-8, pinned to that grade's year plan."""
    await _run_math_lifecycle(
        db, monkeypatch, grade, prerequisite, target, observation_label, tutor_line,
    )


# ── Every mathematics skill, K-12 ───────────────────────────────────────────
#
# The rows above are hand-chosen, one per grade. These are GENERATED from
# services/diagnostic/skill_map.py, so a skill added to the map is covered
# the moment it lands rather than when someone remembers to add a row. Each
# skill runs the SAME lifecycle at a grade inside its own band (rotating
# through the band's grades, so every grade K-8 is exercised), with its
# first direct prerequisite as the gap. The two root skills, which have no
# prerequisite, use themselves as the gap: an incorrect first attempt, then
# a hinted one. Tutor text is still a deterministic local-model stub.
_GRADES_IN_BAND = {
    "K-2": ("K", "1", "2"), "3-5": ("3", "4", "5"), "6-8": ("6", "7", "8"),
    "9-12": ("9", "10", "11", "12"),
}


def _every_math_skill_row():
    from services.diagnostic.skill_map import all_skill_ids, get_skill, prerequisites_of

    seen = {band: 0 for band in _GRADES_IN_BAND}
    rows = []
    for skill_id in all_skill_ids():
        skill = get_skill(skill_id)
        band = skill.band.value
        grades = _GRADES_IN_BAND[band]
        grade = grades[seen[band] % len(grades)]
        seen[band] += 1
        prerequisites = prerequisites_of(skill_id)
        rows.append((
            grade,
            prerequisites[0] if prerequisites else None,
            skill_id,
            f"Sample Grade {grade} applied work: {skill.label}",
            f"What do you notice first about {skill.label.lower()}?",
        ))
    return rows


EVERY_MATH_SKILL = _every_math_skill_row()


def test_every_math_skill_row_covers_the_whole_map_and_every_grade():
    """The generated rows are the whole skill map, and reach every grade K-12
    (the 9-12 band was added 2026-11-29)."""
    from models.schemas import grade_to_stage
    from services.diagnostic.skill_map import all_skill_ids, band_for_grade, get_skill

    assert [row[2] for row in EVERY_MATH_SKILL] == all_skill_ids()
    assert {row[0] for row in EVERY_MATH_SKILL} == {
        "K", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12",
    }
    for grade, _prerequisite, skill_id, _label, _line in EVERY_MATH_SKILL:
        assert band_for_grade(grade, grade_to_stage(grade).value) == get_skill(skill_id).band.value
    # Kindergarten has its own representative row too, not only generated ones.
    assert "K" in {row[0] for row in MATH_LIFECYCLE_GRADES}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "grade,prerequisite,target,observation_label,tutor_line",
    EVERY_MATH_SKILL,
    ids=[f"{row[2]}@grade-{row[0]}" for row in EVERY_MATH_SKILL],
)
async def test_math_lifecycle_every_skill(
    db, monkeypatch, grade, prerequisite, target, observation_label, tutor_line,
):
    """Every skill in the mathematics skill map, through the same lifecycle."""
    await _run_math_lifecycle(
        db, monkeypatch, grade, prerequisite, target, observation_label, tutor_line,
    )


async def _run_math_lifecycle(
    db, monkeypatch, grade, prerequisite, target, observation_label, tutor_line,
):
    """Real G1/G2 approval -> pilot tutor SSE -> encrypted institutional record.

    Only the local model's text stream is deterministic sample test data.
    This does not prove a physical model, diagnostic integration, or elapsed
    delayed retention. No external model or real learner data is used.
    """
    import json
    from types import SimpleNamespace

    from core.database import MasteryProfile, SessionTranscript
    from core.encryption import decrypt_json, student_aad
    from core.learner_scope import LearnerScope
    from core import student_keys
    from models.schemas import grade_to_stage
    import routers.pilot_tutor as tutor

    from services.diagnostic.skill_map import band_for_grade

    band = band_for_grade(grade, grade_to_stage(grade).value)
    ta, tb, campus, other_campus, learner, other_learner = await two_campuses(db)
    educator = await token(db, ta)
    other_educator = await token(db, tb)
    request = tutor.PilotTutorInput(child_message="[START]", subject="mathematics")

    # Probe the real prerequisite graph and persist the baseline BEFORE
    # proposing a teacher-governed lesson. These are sample
    # observations, not a model-inferred learning diagnosis.
    from services.diagnostic import get_mastery_summary, process_evidence
    from services.diagnostic.qmatrix import Q_MATRIX
    from services.diagnostic.skill_map import get_skill, prerequisites_of
    from services.pilot_learner_deletion import delete_pilot_learner

    # The scenario row must name an implemented skill, a real edge, and a
    # 1:1 probe; a typo here would otherwise test nothing.
    assert get_skill(target) is not None
    assert Q_MATRIX[f"probe.{target}"].skills == (target,)
    if prerequisite is None:
        # A root skill: nothing comes before it, so it is its own gap.
        assert prerequisites_of(target) == []
        gap = target
    else:
        assert get_skill(prerequisite) is not None
        assert prerequisite in prerequisites_of(target)
        assert Q_MATRIX[f"probe.{prerequisite}"].skills == (prerequisite,)
        gap = prerequisite

    scope = LearnerScope.institutional(campus, learner)
    other_scope = LearnerScope.institutional(other_campus, other_learner)
    assert await get_mastery_summary(db, scope.storage_subject) is None
    missed = await process_evidence(
        db, scope.storage_subject, f"probe.{gap}",
        "incorrect", 1.0, band,
    )
    if prerequisite is None:
        # The root skill's own wrong answer must lower its own estimate below
        # the own-band cold start; a gap on any other skill would not.
        assert missed[target] < 0.5
    hinted = await process_evidence(
        db, scope.storage_subject, f"probe.{target}",
        "hint_dependent", 1.0, band,
    )
    baseline = await get_mastery_summary(db, scope.storage_subject)
    assert baseline is not None and baseline["evidence_count"] == 2
    assert gap in {item["skill_id"] for item in baseline["gaps"]}
    # A hinted attempt is not mastery.
    assert hinted[target] < 0.8
    assert await get_mastery_summary(db, other_scope.storage_subject) is None

    # A teacher's draft cannot authorize even a local-model tutoring call.
    with pytest.raises(HTTPException) as missing_approval:
        await tutor.pilot_tutor_turn(learner, request, auth=educator, db=db)
    assert missing_approval.value.status_code == 409

    observation = await record_evidence(
        learner,
        EducatorAssessmentSubmission(
            framework="classical", measure="applied_work",
            assessed_on=ASSESSED,
            source_name=observation_label,
            assistance="with_a_hint",
        ),
        auth=educator, db=db,
    )
    proposal = await request_recommendation(learner, auth=educator, db=db)
    assert proposal["source_evidence_ids"] == [observation["evidence_id"]]
    approved = await decide(
        learner, proposal["recommendation_id"],
        DecisionInput(action="approve", expected_version=1),
        auth=educator, db=db,
    )
    assert approved["status"] == "approved"
    instruction = approved["authorized_instruction"]
    assert instruction

    with pytest.raises(HTTPException) as cross_campus:
        await tutor.pilot_tutor_turn(learner, request, auth=other_educator, db=db)
    assert cross_campus.value.status_code == 404

    captured_prompts = []

    class SampleLocalStream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def __aiter__(self):
            async def one_chunk():
                yield SimpleNamespace(
                    type="content_block_delta",
                    delta=SimpleNamespace(
                        type="text_delta",
                        text=tutor_line,
                    ),
                )
            return one_chunk()

    class SampleMessages:
        def stream(self, **kwargs):
            captured_prompts.append(kwargs["system"])
            assert kwargs["model"] == settings.local_llm_model
            return SampleLocalStream()

    monkeypatch.setattr(
        tutor, "_local_model",
        lambda: SimpleNamespace(messages=SampleMessages()),
    )
    response = await tutor.pilot_tutor_turn(learner, request, auth=educator, db=db)
    events = [json.loads(item) async for item in response.body_iterator]
    assert [event["type"] for event in events] == ["start", "text", "done"]
    assert events[1]["content"] == tutor_line
    assert len(captured_prompts) == 1
    assert instruction in captured_prompts[0]

    transcripts = (await db.execute(
        select(SessionTranscript).where(
            SessionTranscript.student_name == scope.storage_subject,
        )
    )).scalars().all()
    assert len(transcripts) == 1
    assert transcripts[0].subjects == "mathematics"
    assert transcripts[0].transcript_enc
    key = await student_keys.get_existing(db, scope)
    assert key is not None
    # Verify the actual stored student-key ciphertext, not just a nonempty blob.
    stored = decrypt_json(
        transcripts[0].transcript_enc,
        student_aad("session_transcripts", "transcript_enc", scope.storage_subject),
        key,
    )
    assert [message["role"] for message in stored["messages"]] == ["learner", "bede"]
    assert stored["messages"][0]["content"] == "Begin the approved practice with one Socratic question."
    assert stored["messages"][1]["content"] == events[1]["content"]
    # A valid ciphertext must not be portable to a second learner's AAD.
    with pytest.raises(ValueError):
        decrypt_json(
            transcripts[0].transcript_enc,
            student_aad("session_transcripts", "transcript_enc", other_scope.storage_subject),
            key,
        )
    other_transcripts = (await db.execute(
        select(SessionTranscript).where(
            SessionTranscript.student_name == other_scope.storage_subject,
        )
    )).scalars().all()
    assert other_transcripts == []


    # A later-dated, independent sample attempt enters the REAL educator
    # evidence and decision path. This simulates a recheck; it does NOT
    # establish elapsed-time retention or model-graded learner responses.
    recheck = await record_evidence(
        learner,
        EducatorAssessmentSubmission(
            framework="classical", measure="applied_work",
            assessed_on=ASSESSED + timedelta(days=1),
            source_name=f"{observation_label}: independent recheck",
            assistance="unaided",
        ),
        auth=educator, db=db,
    )
    followup = await request_recommendation(learner, auth=educator, db=db)
    assert followup["source_evidence_ids"] == [recheck["evidence_id"]]
    assert followup["status"] == "pending"
    assert (await authorized_instruction(learner, auth=educator, db=db))[
        "recommendation_id"
    ] == proposal["recommendation_id"]
    await decide(
        learner, followup["recommendation_id"],
        DecisionInput(action="reject", expected_version=1),
        auth=educator, db=db,
    )
    ledger = await decision_ledger(learner, auth=educator, db=db)
    assert ledger["chain_valid"] is True
    assert [entry["action"] for entry in ledger["entries"]] == [
        "approve", "reject"
    ]
    assert (await authorized_instruction(learner, auth=educator, db=db))[
        "recommendation_id"
    ] == proposal["recommendation_id"]

    # Independently reported diagnostic observations update the same
    # encrypted institutional mastery profile, never a cross-campus one.
    await process_evidence(
        db, scope.storage_subject, f"probe.{gap}",
        "correct", 1.0, band,
    )
    independent = await process_evidence(
        db, scope.storage_subject, f"probe.{target}",
        "correct", 1.0, band,
    )
    rechecked = await get_mastery_summary(db, scope.storage_subject)
    assert rechecked is not None and rechecked["evidence_count"] == 4
    # The independent response moves the estimate up from the hinted one.
    assert independent[target] > hinted[target]
    assert await get_mastery_summary(db, other_scope.storage_subject) is None

    # The persisted outcome, read back from the encrypted row itself: the
    # target matches what the engine returned, and the two unprobed
    # sentinels carry this grade's band seeds, which is the only persisted
    # state a grade can change.
    profile = (await db.execute(select(MasteryProfile).where(
        MasteryProfile.student_name == scope.storage_subject,
        MasteryProfile.subject_area == "mathematics",
    ))).scalar_one()
    stored_vector = decrypt_json(
        profile.profile_enc,
        student_aad("mastery_profiles", "profile_enc", scope.storage_subject, "mathematics"),
        await student_keys.get_existing(db, scope),
    )
    assert stored_vector[target] == pytest.approx(independent[target])
    probed = {target, gap}
    k2, six8 = (
        SENTINEL_ALTERNATES[name] if name in probed else name
        for name in (K2_SENTINEL, SIX8_SENTINEL)
    )
    assert not probed & {k2, six8}
    assert (stored_vector[k2], stored_vector[six8]) == pytest.approx(
        EXPECTED_SEEDS[band]
    )

    # Preserve an independently authorized learner on the other campus.
    other_evidence = await record_evidence(
        other_learner,
        EducatorAssessmentSubmission(
            framework="classical", measure="applied_work",
            assessed_on=ASSESSED,
            source_name="Sample other-campus applied-work observation",
            assistance="unaided",
        ),
        auth=other_educator, db=db,
    )
    deleted = await delete_pilot_learner(db, campus, learner)
    assert deleted.deleted["session_transcripts"] == 1
    assert deleted.deleted["mastery_profiles"] == 1
    assert deleted.deleted["pilot_evidence"] == 2
    assert deleted.deleted["pilot_decisions"] == 2
    assert deleted.deleted["pilot_recommendations"] == 2
    assert await get_mastery_summary(db, scope.storage_subject) is None
    assert (await db.execute(select(SessionTranscript).where(
        SessionTranscript.student_name == scope.storage_subject,
    ))).scalars().all() == []
    remaining_other = await list_evidence(other_learner, auth=other_educator, db=db)
    assert [item["evidence_id"] for item in remaining_other] == [
        other_evidence["evidence_id"]
    ]
    with pytest.raises(HTTPException) as deleted_learner:
        await tutor.pilot_tutor_turn(learner, request, auth=educator, db=db)
    assert deleted_learner.value.status_code == 401

    # Deletion revokes the old educator token; a freshly issued token still
    # cannot access the learner that no longer exists.
    current_educator = await token(db, ta)
    with pytest.raises(HTTPException) as missing_learner:
        await tutor.pilot_tutor_turn(learner, request, auth=current_educator, db=db)
    assert missing_learner.value.status_code == 404
