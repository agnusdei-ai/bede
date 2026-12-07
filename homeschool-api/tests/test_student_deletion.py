"""
Tests for services/student_deletion.py — the comprehensive per-student
delete that closes a real COPPA-relevant gap: DELETE /pod/configs/{student}
used to only remove the StudentConfig row, silently leaving narration
history, learner profile, mastery tracking, session transcripts, usage
events, and voice enrollment behind forever with no way for a parent to
actually remove them (and no frontend UI ever called the deletion
endpoints that did exist, before this change).
"""
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core.config import settings
from core.database import (
    ApiUsageEvent,
    AdaptiveInstructionTrace,
    ConsentRecord,
    ChildLearnerBinding,
    ChildPin,
    StudentCollectionState,
    EducatorAssessmentEvidence,
    PracticeAssessment,
    PracticeEvidenceMark,
    EssayDraft,
    EssayProposal,
    EssaySupportSetting,
    FormationRecord,
    RecitationObservation,
    PracticeSetRecord,
    EducatorRosterAssignment,
    Base,
    DiagnosticEvidenceLog,
    LearnerBehaviorCheck,
    LearnerProfile,
    LessonBookmark,
    MasteryProfile,
    NarrationAssessment,
    SessionTranscript,
    SkillActivityLog,
    StudentConfig,
    StudentKey,
    VoiceProfile,
)
from routers.pod import delete_student_config
from services.student_deletion import delete_all_student_data
from services.student_export import export_student


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session

    await engine.dispose()


def _fake_request() -> Request:
    return Request({"type": "http", "client": ("127.0.0.1", 12345), "headers": [(b"user-agent", b"pytest")]})


_next_id = iter(range(1, 100_000))


async def _seed_all_tables(db, student_name: str):
    from core import student_keys
    from core.encryption import encrypt_json

    # Give the student a data key too, so the shred is actually exercised
    # rather than counted as a no-op: this is the row whose destruction is
    # what makes the deletion reach backups and dead tuples.
    await student_keys.get_or_create(db, student_name)

    now = datetime.now(timezone.utc)
    db.add(StudentConfig(student_name=student_name, config_enc=encrypt_json({"a": 1})))
    # Sample binding is intentionally populated so the deletion and isolation
    # assertions exercise the new table, not an empty-row false positive.
    db.add(ChildLearnerBinding(
        device_id=f"test-device-{student_name}",
        student_name=student_name,
        nonce=f"test-nonce-{student_name}",
    ))
    db.add(ChildPin(
        student_name=student_name, pin_hash=b"sample-hash", pin_salt=b"sample-salt",
        nonce=f"pin-nonce-{student_name}", failure_count=0,
    ))
    db.add(VoiceProfile(student_name=student_name, profile_enc=encrypt_json({"a": 1})))
    # NarrationAssessment/SessionTranscript use a plain (non-SQLite-variant)
    # BigInteger PK, so SQLite won't autoincrement it for us the way the
    # other bigint-PK tables here do — supply an explicit id.
    db.add(NarrationAssessment(
        id=next(_next_id), student_name=student_name, subject="mathematics", session_date=now,
        assessment_enc=encrypt_json({"a": 1}),
    ))
    db.add(LearnerProfile(student_name=student_name, session_count=3, profile_enc=encrypt_json({"a": 1})))
    db.add(LearnerBehaviorCheck(student_name=student_name, count_enc=encrypt_json({"count": 2})))
    db.add(LessonBookmark(student_name=student_name, subject="history", bookmark_enc=encrypt_json({"note": "left off at Rome"})))
    db.add(MasteryProfile(
        student_name=student_name, subject_area="mathematics",
        evidence_count=1, profile_enc=encrypt_json({"a": 1}),
    ))
    db.add(DiagnosticEvidenceLog(
        student_name=student_name, subject_area="mathematics",
        observed_at=now, delta_enc=encrypt_json({"a": 1}),
    ))
    db.add(SessionTranscript(
        id=next(_next_id), student_name=student_name, session_date=now, subjects="mathematics",
        duration_minutes=20, transcript_enc=encrypt_json({"a": 1}),
    ))
    db.add(SkillActivityLog(
        student_name=student_name, subject_area="mathematics", skill_id="oa.division_facts",
        completed_at=now, detail_enc=encrypt_json({"skill_id": "oa.division_facts"}),
    ))
    db.add(AdaptiveInstructionTrace(
        student_name=student_name, fingerprint=f"test-{student_name}",
        detail_enc=encrypt_json({"status": "recommended_in_prompt"}),
    ))
    db.add(EducatorAssessmentEvidence(
        student_name=student_name, framework="classical",
        detail_enc=encrypt_json({"framework": "classical"}),
    ))
    db.add(EducatorRosterAssignment(
        educator_id="test-instructor", student_name=student_name,
    ))
    db.add(PracticeAssessment(
        student_name=student_name, subject="latin", status="confirmed",
        detail_enc=encrypt_json({"subject": "latin"}),
    ))
    db.add(PracticeSetRecord(
        student_name=student_name, assessment_id=1, status="draft",
        detail_enc=encrypt_json({"practice_set": {}}),
    ))
    db.add(PracticeEvidenceMark(assessment_id=next(_next_id), student_name=student_name))
    db.add(EssayDraft(id=f"essay-{next(_next_id)}", student_name=student_name, status="active", version=1,
                      detail_enc=b"x"))
    db.add(EssayProposal(id=f"proposal-{next(_next_id)}", student_name=student_name, draft_id="x",
                         status="pending", proposal_enc=encrypt_json({"ratings": {}})))
    db.add(EssaySupportSetting(student_name=student_name, setting_enc=encrypt_json({"support": "guided"})))
    db.add(FormationRecord(student_name=student_name, local_date="2026-11-10", subject="morning_time",
                           items_enc=encrypt_json({"items": []})))
    db.add(RecitationObservation(id=f"observation-{next(_next_id)}", student_name=student_name,
                                 area="orators_studio", passage_id="scene.witches",
                                 detail_enc=encrypt_json({"lines": []})))
    db.add(ApiUsageEvent(student_name=student_name, model="claude-sonnet-4-6", input_tokens=10, output_tokens=5))
    # Parental consent ledger and per-child pause (core/consent.py, COPPA 312.5/312.6).
    db.add(ConsentRecord(
        student_name=student_name, parent_label_enc=encrypt_json({"label": "Mum"}),
        method="parent_attested_checkbox", notice_hash="0" * 64, scope="tutoring_and_records",
        granted_at=now,
    ))
    db.add(StudentCollectionState(student_name=student_name, paused_at=now))
    await db.commit()


async def _row_counts_for(db, student_name: str) -> dict:
    counts = {}
    for label, model in (
        ("student_config", StudentConfig),
        ("voice_profile", VoiceProfile),
        ("narration_assessments", NarrationAssessment),
        ("learner_profile", LearnerProfile),
        ("learner_behavior_check", LearnerBehaviorCheck),
        ("lesson_bookmarks", LessonBookmark),
        ("skill_activity_log", SkillActivityLog),
        ("adaptive_instruction_traces", AdaptiveInstructionTrace),
        ("educator_assessment_evidence", EducatorAssessmentEvidence),
        ("practice_assessments", PracticeAssessment),
        ("practice_sets", PracticeSetRecord),
        ("practice_evidence_marks", PracticeEvidenceMark),
        ("essay_drafts", EssayDraft),
        ("essay_proposals", EssayProposal),
        ("essay_support_settings", EssaySupportSetting),
        ("formation_records", FormationRecord),
        ("recitation_observations", RecitationObservation),
        ("educator_roster_assignments", EducatorRosterAssignment),
        ("child_learner_bindings", ChildLearnerBinding),
        ("child_pins", ChildPin),
        ("mastery_profiles", MasteryProfile),
        ("diagnostic_evidence_log", DiagnosticEvidenceLog),
        ("session_transcripts", SessionTranscript),
        ("api_usage_events", ApiUsageEvent),
        ("consent_records", ConsentRecord),
        ("student_collection_state", StudentCollectionState),
        ("data_key_shredded", StudentKey),
    ):
        result = await db.execute(select(model).where(model.student_name == student_name))
        counts[label] = len(result.scalars().all())
    return counts


# ── services.student_deletion.delete_all_student_data ────────────────────────

@pytest.mark.asyncio
async def test_deletes_every_row_across_every_per_student_table(db_session):
    await _seed_all_tables(db_session, "Emma")
    before = await _row_counts_for(db_session, "Emma")
    assert all(n > 0 for n in before.values()), f"seeding didn't actually populate every table: {before}"

    counts = await delete_all_student_data(db_session, "Emma")

    after = await _row_counts_for(db_session, "Emma")
    assert all(n == 0 for n in after.values()), f"some rows survived deletion: {after}"
    assert counts == before


@pytest.mark.asyncio
async def test_does_not_touch_a_different_students_data(db_session):
    await _seed_all_tables(db_session, "Emma")
    await _seed_all_tables(db_session, "Liam")

    await delete_all_student_data(db_session, "Emma")

    after_liam = await _row_counts_for(db_session, "Liam")
    assert all(n > 0 for n in after_liam.values())



@pytest.mark.asyncio
async def test_student_export_includes_only_the_requested_child_binding(db_session):
    await _seed_all_tables(db_session, "Emma")
    await _seed_all_tables(db_session, "Liam")
    emma = await export_student(db_session, "Emma")
    liam = await export_student(db_session, "Liam")
    assert emma["counts"]["child_learner_bindings"] == 1
    assert liam["counts"]["child_learner_bindings"] == 1
    assert emma["tables"]["child_learner_bindings"] == [{
        "device_id": "test-device-Emma",
        "student_name": "Emma",
        "nonce": "test-nonce-Emma",
    }]
    assert liam["tables"]["child_learner_bindings"][0]["student_name"] == "Liam"


@pytest.mark.asyncio
async def test_student_export_lists_a_child_pin_but_never_its_credential(db_session):
    """The export shows that a PIN exists; its hash, salt and session nonce
    are a sign-in credential and stay out of a file that travels."""
    await _seed_all_tables(db_session, "Emma")
    rows = (await export_student(db_session, "Emma"))["tables"]["child_pins"]
    assert len(rows) == 1
    row = rows[0]
    assert row["student_name"] == "Emma"
    for column in ("pin_hash", "pin_salt", "nonce"):
        assert row[column] == "withheld: sign-in credential, not exported"
    assert "sample-hash" not in repr(row) and "pin-nonce-Emma" not in repr(row)


@pytest.mark.asyncio
async def test_never_touches_sandbox_api_usage_rows_with_no_student(db_session):
    """ApiUsageEvent.student_name is nullable for parent-sandbox turns —
    deleting a real student must never sweep those up."""
    db_session.add(ApiUsageEvent(student_name=None, model="claude-haiku-4-5-20251001", input_tokens=5, output_tokens=5))
    await db_session.commit()

    await _seed_all_tables(db_session, "Emma")
    await delete_all_student_data(db_session, "Emma")

    result = await db_session.execute(select(ApiUsageEvent).where(ApiUsageEvent.student_name.is_(None)))
    assert len(result.scalars().all()) == 1


@pytest.mark.asyncio
async def test_is_a_safe_no_op_for_a_student_with_no_data(db_session):
    counts = await delete_all_student_data(db_session, "Nobody")
    assert all(n == 0 for n in counts.values())


# ── DELETE /pod/configs/{student_name} route ──────────────────────────────────

@pytest.mark.asyncio
async def test_route_deletes_all_data_and_is_idempotent(db_session):
    await _seed_all_tables(db_session, "Emma")

    await delete_student_config("Emma", _fake_request(), _={"role": "parent"}, db=db_session)
    after = await _row_counts_for(db_session, "Emma")
    assert all(n == 0 for n in after.values())

    # Calling again for an already-deleted (or never-existed) student must
    # not raise — the end state (no data) is identical either way.
    await delete_student_config("Emma", _fake_request(), _={"role": "parent"}, db=db_session)
