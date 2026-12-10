"""
History and geography for grades 3-12 (owner direction 2026-12-08).

History: services/diagnostic/history.py, recorded by the silent
`record_history_evidence` check-in in History lessons, grades 3-12, against
the K-8 domains (grades 3-8) or the high-school domains each grade's
reviewed, hash-pinned history course teaches (grades 9-12, cited week by
week in data/curriculum/upper-observational-scope.json).

Geography: services/diagnostic/geography.py, recorded ONLY by Map Practice
at grades 3-12 (services/map_practice.py levels 3, 6 and 9), where code
draws every map and checks every answer, under the K-2 practice rounds'
weights and round rules.

The refusals are the point and are enforced here: no domain, tool field or
summary may measure a child's opinions, sympathies, patriotism or faith
(history), or where they live or how they feel (geography). The map rounds
run over real HTTP at grades 3, 6 and 10, and history evidence through a
real stream_tutor_response turn.
"""
import asyncio
import inspect
import json as _json
import tempfile
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from anthropic.types import RawContentBlockDeltaEvent, RawContentBlockStartEvent, RawContentBlockStopEvent
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool, StaticPool

from core import consent, student_keys
from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog, get_db
from core.encryption import decrypt_json, student_aad
from core.security import create_access_token
from models.schemas import DEMO_UPPER_GRADES, ChatMessage, GradeStage, SessionConfig, Subject
from routers import k2_practice as k2_routes
from routers import map_practice as map_routes
from services import ai_service, catalog_service, map_practice as maps, tool_registry
from services.diagnostic import geography, history
from tests.diagnostic.test_upper_school_science_nature import _lesson, _teaching_text

UPPER = ("9", "10", "11", "12")
SCOPE = _json.loads(catalog_service.UPPER_SCHOOL_SCOPE_FILE.read_text())


@pytest.fixture(autouse=True)
def _history_engine_on(request, monkeypatch):
    """History ships ON (NEW_EVIDENCE_ENGINES_ENABLED, owner ruling
    2026-12-10; a parent or operator can turn it off). Every test here runs
    with it on unless marked `history_off`, which is how the off state is tested."""
    monkeypatch.setattr(settings, "new_evidence_engines_enabled",
                        not request.node.get_closest_marker("history_off"))


def _config(grade="5", stage=None, **kw) -> SessionConfig:
    if stage is None:
        stage = (GradeStage.foundations if grade in ("K", "1", "2")
                 else GradeStage.core_mastery if grade in ("3", "4", "5") else GradeStage.independent)
    base = dict(student_name="Wren", grade=grade, grade_stage=stage)
    base.update(kw)
    return SessionConfig(**base)


# ── History: what each grade records ─────────────────────────────────────────

def test_the_scope_uses_exactly_the_engines_high_school_domains():
    section = SCOPE["history"]
    assert list(section["domains"]) == list(history.UPPER_DOMAINS)
    assert section["courses"] and section["not_recorded_here"]
    for domain in history.UPPER_DOMAINS:
        assert any(section["domains"][domain]["weeks"].values()), f"{domain} is taught nowhere"


def test_every_cited_history_week_exists_and_teaches_its_domain():
    """Each cited week is a week of that grade's pinned history course whose
    own teaching text names the domain (upper_curriculum_service verifies
    every course file against its SHA-256)."""
    checked = 0
    for domain, spec in SCOPE["history"]["domains"].items():
        assert spec["evidence_terms"], domain
        for grade, strands in spec["weeks"].items():
            assert grade in UPPER and set(strands) == {"history"}
            for week in strands["history"]:
                lesson = _lesson(grade, "history", week)
                assert lesson["grade"] == int(grade) and lesson["week"] == week
                assert any(t in _teaching_text(lesson) for t in spec["evidence_terms"]), (
                    f"{domain}: grade {grade} week {week} ({lesson['title']}) does not teach it")
                checked += 1
    assert checked > 100


@pytest.mark.parametrize("grade", UPPER)
def test_each_upper_grade_records_exactly_what_its_course_teaches(grade):
    cited = {d for d, spec in SCOPE["history"]["domains"].items() if spec["weeks"].get(grade)}
    assert set(history.recordable_domains(grade)) == cited
    assert all(d.startswith("hs_") for d in history.recordable_domains(grade))


@pytest.mark.parametrize("year", range(3, 9))
def test_every_k8_catalog_year_from_grade_3_reads_a_narrative_history_and_plutarch(year):
    """The justification for grades 3-8 recording every K-8 domain: each
    year pairs a narrative history (people, places, order, causes, change)
    with Plutarch's Lives, an ancient account a child reads as a source."""
    books = _json.loads((catalog_service._DATA_DIR / f"year{year}.json").read_text())["books"]
    titles = [b["title"] for b in books if b.get("subject") == "history"]
    assert any("Plutarch" in t for t in titles), titles
    assert any("Plutarch" not in t for t in titles), titles


@pytest.mark.parametrize("grade,expected", [
    ("K", ()), ("1", ()), ("2", ()), ("", ()), ("Pre-K", ()),
    ("3", history.DOMAINS), ("5", history.DOMAINS), ("8", history.DOMAINS),
])
def test_k2_records_no_history_and_grades_3_8_record_the_k8_domains(grade, expected):
    assert history.recordable_domains(grade) == expected


def test_an_unreadable_scope_records_nothing_for_9_12(monkeypatch):
    monkeypatch.setattr(catalog_service, "_UPPER_SCHOOL_SCOPE", {})
    for grade in UPPER:
        assert history.recordable_domains(grade) == ()
    assert history.recordable_domains("5") == history.DOMAINS


def test_ids_are_namespaced_and_never_collide():
    assert not set(history.DOMAINS) & set(history.UPPER_DOMAINS)
    assert all(d.startswith("hs_") for d in history.UPPER_DOMAINS)
    assert not any(d.startswith("hs_") for d in history.DOMAINS)
    assert set(history.DOMAIN_LABELS) == set(history.DOMAIN_CHECKIN_HINTS) == set(history.ALL_DOMAINS)


# ── The refusals, in code ─────────────────────────────────────────────────────

def _history_surfaces() -> list[str]:
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "record_history_evidence")
    summary = history.build_summary_view({d: 0.5 for d in history.DOMAINS}, "Wren", 1, "2026-12-08")
    upper = history.build_summary_view({d: 0.5 for d in history.UPPER_DOMAINS}, "Wren", 1, "2026-12-08")
    return [
        *history.ALL_DOMAINS, *history.DOMAIN_LABELS.values(),
        *schema["input_schema"]["properties"], *schema["input_schema"]["properties"]["domain"]["enum"],
        _json.dumps(sorted(summary)), _json.dumps([d["domain"] for d in summary["domains"] + upper["domains"]]),
    ]


def _geography_surfaces() -> list[str]:
    summary = geography.build_summary_view({d: 0.5 for d in geography.DOMAINS}, "Wren", 1, "2026-12-08")
    return [*geography.DOMAINS, *geography.DOMAIN_LABELS.values(), _json.dumps(sorted(summary)),
            _json.dumps([d["domain"] for d in summary["domains"]])]


@pytest.mark.parametrize("module,surfaces", [(history, _history_surfaces), (geography, _geography_surfaces)])
def test_nothing_recorded_measures_the_forbidden(module, surfaces):
    for text in surfaces():
        for word in module.FORBIDDEN_DOMAIN_SUBSTRINGS:
            assert word not in text.lower(), f"{word!r} in {text!r}"


@pytest.mark.parametrize("name", [
    "agrees_with_the_patriots", "patriotism", "loyalty_to_country", "political_side", "favourite_ruler",
    "admires_the_hero", "moral_judgment", "faith_in_history", "personal_opinion", "national_pride",
    "love_of_country", "religious_view",
])
def test_the_history_word_list_catches_the_names_someone_would_reach_for(name):
    """A guard with a narrow vocabulary passes while the thing it forbids
    walks in under another name."""
    assert any(word in name for word in history.FORBIDDEN_DOMAIN_SUBSTRINGS), name


@pytest.mark.parametrize("name", [
    "home_location", "where_they_live", "home_town", "loves_maps", "enjoys_geography",
    "national_pride", "street_knowledge", "faith_places",
])
def test_the_geography_word_list_catches_the_names_someone_would_reach_for(name):
    assert any(word in name for word in geography.FORBIDDEN_DOMAIN_SUBSTRINGS), name


def test_the_tool_tells_the_model_what_it_must_never_record():
    schema = next(t for t in ai_service.TUTOR_TOOLS if t["name"] == "record_history_evidence")
    text = schema["description"]
    for phrase in ("NEVER record", "which side", "patriotism", "faith", "what would you have done"):
        assert phrase in text
    assert set(schema["input_schema"]["properties"]) == {"domain", "outcome", "quality", "distinction", "speed"}
    assert list(schema["input_schema"]["properties"]["domain"]["enum"]) == list(history.ALL_DOMAINS)
    assert tool_registry.is_dispatchable_by_tutor("record_history_evidence")
    assert "record_history_evidence" in tool_registry.SILENT_TOOLS


def test_geography_has_no_model_tool():
    """Geography's only instrument is the code-checked map round."""
    assert not any("geography" in t["name"] for t in ai_service.TUTOR_TOOLS)
    assert "_client" not in inspect.getsource(geography) and "anthropic" not in inspect.getsource(geography)


# ── The engines ───────────────────────────────────────────────────────────────

def test_history_uses_the_shared_blend_and_ignores_the_unknown():
    vector = history.new_vector("5")
    updated, updates = history.apply_evidence(vector, "chronology", "correct", 1.0)
    assert updated["chronology"] == 1.0 and len(updates) == 1
    same, none = history.apply_evidence(vector, "hs_interpretation", "correct", 1.0)
    assert same == vector and none == []
    same, none = history.apply_evidence(vector, "chronology", "loved_it", 1.0)
    assert same == vector and none == []


def test_history_summary_walks_in_order_and_splits_the_bands():
    k8 = history.build_summary_view({d: 0.5 for d in history.DOMAINS}, "Wren", 1, "x")
    assert [s["skill_id"] for s in k8["next_steps"]] == [f"history.{d}" for d in history.DOMAINS[:3]]
    assert k8["calibration"] is True
    upper = history.build_summary_view({"chronology": 0.9, "hs_interpretation": 0.5}, "Wren", 3, "x")
    assert [d["domain"] for d in upper["domains"]] == [history.DOMAIN_LABELS["hs_interpretation"]]
    assert upper["domains"][0]["skills"][0]["grade_band"] == "9-12"


def test_geography_domains_are_the_map_skills_banded_by_grade():
    assert geography.DOMAINS == maps.UPPER_SKILLS
    assert geography.recordable_domains("4") == maps.SKILLS["3"]
    assert geography.recordable_domains("7") == maps.SKILLS["6"]
    assert geography.recordable_domains("12") == maps.SKILLS["9"]
    for grade in ("K", "1", "2", "", "Pre-K"):
        assert geography.recordable_domains(grade) == ()


def test_geography_moves_by_exactly_the_weight():
    vector = geography.new_vector("4")
    one, _ = geography.apply_evidence(vector, "map_key", "correct", 0.5, geography.recordable_domains("4"))
    assert one["map_key"] == 0.75
    two, _ = geography.apply_evidence(one, "map_key", "correct", 0.5, geography.recordable_domains("4"))
    assert two["map_key"] == 0.875
    off, none = geography.apply_evidence(vector, "bearings", "correct", 0.5, geography.recordable_domains("4"))
    assert off == vector and none == []


def test_every_area_is_visible_to_the_parent():
    from routers.diagnostic import _SUMMARY_BUILDERS
    from services.content_curation import known_skill_ids
    from services.outcomes_evidence import CALIBRATION_THRESHOLDS

    assert _SUMMARY_BUILDERS["history"] is history.get_history_summary
    assert _SUMMARY_BUILDERS["geography"] is geography.get_geography_summary
    assert set(history.ALL_DOMAINS) | set(geography.DOMAINS) <= known_skill_ids()
    assert CALIBRATION_THRESHOLDS["history"] == history.CALIBRATION_THRESHOLD
    assert CALIBRATION_THRESHOLDS["geography"] == geography.CALIBRATION_THRESHOLD
    for d in history.ALL_DOMAINS:
        assert ai_service._work_label("history", d) == history.DOMAIN_LABELS[d]
    for d in geography.DOMAINS:
        assert ai_service._work_label("geography", d) == maps.SKILL_LABELS[d]


# ── The record path ───────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        from core.encryption import initialize_encryption
        await initialize_encryption(settings.master_secret, session)
        yield session
    for cache in ai_service._PROMPT_CACHES:
        cache.clear()
    await engine.dispose()


async def _stored(db, area, name="Wren"):
    row = (await db.execute(select(MasteryProfile).where(MasteryProfile.subject_area == area))).scalar_one_or_none()
    if row is None:
        return None, None
    return row, decrypt_json(row.profile_enc, student_aad("mastery_profiles", "profile_enc", name, area),
                             await student_keys.get_existing(db, name))


async def _ledger(db, area=None):
    q = select(SkillActivityLog)
    if area:
        q = q.where(SkillActivityLog.subject_area == area)
    return (await db.execute(q)).scalars().all()


def _tool_use_events(tool_name, tool_input):
    yield RawContentBlockStartEvent.model_validate({
        "type": "content_block_start", "index": 0,
        "content_block": {"type": "tool_use", "id": "t0", "name": tool_name, "input": {}},
    })
    yield RawContentBlockDeltaEvent.model_validate({
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "input_json_delta", "partial_json": _json.dumps(tool_input)},
    })
    yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": 0})


async def _turn(db, config, subject, tool, tool_input, demo_code=None):
    """One real stream_tutor_response turn whose model calls `tool` once.
    Returns the system prompt it was sent."""
    captured = {}
    events = list(_tool_use_events(tool, tool_input))

    @asynccontextmanager
    async def _fake(**kwargs):
        captured.update(kwargs)

        class _S:
            def __aiter__(self):
                return self._it()

            async def _it(self):
                for ev in events:
                    yield ev

            async def get_final_message(self):
                msg = MagicMock()
                msg.stop_reason = "tool_use"
                msg.content = []
                msg.usage = MagicMock(input_tokens=1, output_tokens=1,
                                      cache_creation_input_tokens=0, cache_read_input_tokens=0)
                return msg

        yield _S()

    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for _ in ai_service.stream_tutor_response(
            config=config, subject=subject, history=[], child_message="They crossed the river first.",
            db=db, demo_code=demo_code,
        ):
            pass
    return _json.dumps(captured.get("system", []))


@pytest.mark.asyncio
async def test_a_real_grade_5_history_turn_records_the_estimate_and_the_ledger(db_session):
    system = await _turn(db_session, _config("5"), Subject.history, "record_history_evidence",
                         {"domain": "cause_and_consequence", "outcome": "correct"})
    assert "<history_checkin>" in system and "record_history_evidence" in system
    assert "hs_interpretation" not in system
    row, vector = await _stored(db_session, "history")
    assert row is not None and row.evidence_count == 1, "the tool call never reached the engine"
    assert set(vector) == set(history.DOMAINS) and vector["cause_and_consequence"] > 0.5
    assert [r.skill_id for r in await _ledger(db_session, "history")] == ["cause_and_consequence"]


@pytest.mark.asyncio
async def test_a_real_grade_10_turn_records_against_the_course(db_session):
    system = await _turn(db_session, _config("10"), Subject.history, "record_history_evidence",
                         {"domain": "hs_sourcing_and_corroboration", "outcome": "partial"})
    assert "<history_checkin>" in system and "high-school domains" in system
    for domain in history.recordable_domains("10"):
        assert domain in system
    row, vector = await _stored(db_session, "history")
    assert row.evidence_count == 1 and set(vector) == set(history.recordable_domains("10"))


@pytest.mark.asyncio
@pytest.mark.parametrize("grade,subject,domain", [
    ("2", Subject.history, "chronology"),                 # K-2 records no history
    ("5", Subject.science, "chronology"),                 # not a History lesson
    ("5", Subject.history, "hs_interpretation"),          # a high-school domain at K-8
    ("11", Subject.history, "chronology"),                # a K-8 domain at 9-12
    ("5", Subject.history, "admiration_for_the_king"),    # not a domain at all
])
async def test_untaught_or_misplaced_history_evidence_is_turned_away(db_session, grade, subject, domain):
    system = await _turn(db_session, _config(grade), subject, "record_history_evidence",
                         {"domain": domain, "outcome": "correct"})
    if grade == "2" or subject != Subject.history:
        assert "<history_checkin>" not in system
    assert (await _stored(db_session, "history"))[0] is None
    assert await _ledger(db_session) == []


@pytest.mark.asyncio
async def test_the_demo_writes_a_k8_ledger_only_and_declines_9_12(monkeypatch):
    calls = []

    async def _demo(code, area, domain, outcome, ev=None):
        calls.append((area, domain))

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _demo)
    assert await ai_service._record_history_evidence(
        None, "ABC123", _config("6"), Subject.history, {"domain": "chronology", "outcome": "correct"}) is True
    for grade in DEMO_UPPER_GRADES:
        assert await ai_service._record_history_evidence(
            None, "ABC123", _config(grade), Subject.history,
            {"domain": "hs_chronology_and_context", "outcome": "correct"}) is False
    assert calls == [("history", "chronology")]
    assert ai_service._history_checkin_note(_config("10"), Subject.history, "ABC123") == ""


def test_the_checkin_note_carries_the_refusals():
    note = ai_service._history_checkin_note(_config("7"), Subject.history)
    for phrase in ("never what they", "which side", "patriotism", "faith", "Do NOT invent a quiz"):
        assert phrase in note
    for domain in history.DOMAINS:
        assert domain in note
    assert ai_service._history_checkin_note(_config("1"), Subject.history) == ""


def test_the_dispatch_loop_reaches_the_recorder():
    source = inspect.getsource(ai_service.stream_tutor_response)
    assert 'tc["name"] == "record_history_evidence"' in source
    assert "_record_history_evidence(db, demo_code, config, subject, tool_input)" in source


@pytest.mark.asyncio
async def test_the_upper_prompt_carries_the_checkin_and_the_map_invitation():
    prompt = await ai_service._build_subject_prompt(_config("12"), Subject.history)
    assert "<history_checkin>" in prompt and "<map_practice>" in prompt
    demo = await ai_service._build_subject_prompt(_config("12"), Subject.history, demo_code="ABC123")
    assert "<history_checkin>" not in demo and "<map_practice>" not in demo


def test_the_map_invitation_is_dropped_at_dispatch_outside_its_gate():
    source = inspect.getsource(ai_service.stream_tutor_response)
    assert 'tc["name"] == "invite_map_practice" and not _map_practice_allowed(' in source
    card = ai_service._process_tool_use("invite_map_practice", {}, "en")
    said = [ChatMessage(role="assistant", content=card)]
    assert not ai_service._map_practice_allowed(_config("6"), Subject.history, None, said)


# ── History ships on; a parent or operator can turn it off (owner ruling 2026-12-10)

def test_the_flag_ships_on_and_reaches_the_container():
    from pathlib import Path
    from core.config import Settings

    assert Settings.model_fields["new_evidence_engines_enabled"].default is True
    repo = Path(__file__).resolve().parents[3]
    compose = (repo / "docker-compose.yml").read_text()
    assert "NEW_EVIDENCE_ENGINES_ENABLED=${NEW_EVIDENCE_ENGINES_ENABLED:-true}" in compose
    for example in (repo / ".env.example", repo / "homeschool-api" / ".env.example"):
        assert "# NEW_EVIDENCE_ENGINES_ENABLED=true" in example.read_text()


@pytest.mark.history_off
@pytest.mark.asyncio
async def test_off_no_note_no_write_and_the_tool_is_refused_at_dispatch(db_session):
    for grade in ("5", "10"):
        assert ai_service._history_checkin_note(_config(grade), Subject.history) == ""
        system = await _turn(db_session, _config(grade), Subject.history, "record_history_evidence",
                             {"domain": history.recordable_domains(grade)[0] if grade == "5"
                              else "hs_sourcing_and_corroboration", "outcome": "correct"})
        assert "<history_checkin>" not in system
    assert (await _stored(db_session, "history"))[0] is None
    assert await _ledger(db_session) == []
    assert await ai_service._record_history_evidence(
        db_session, None, _config("5"), Subject.history, {"domain": "chronology", "outcome": "correct"}) is False
    assert "History" not in ai_service._diagnostic_guidance(_config("10"))
    source = inspect.getsource(ai_service.stream_tutor_response)
    refuse = source.index('tc["name"] == "record_history_evidence" and not history_evidence_enabled()')
    assert refuse < source.index('elif tc["name"] == "record_history_evidence":')


@pytest.mark.history_off
@pytest.mark.asyncio
async def test_off_the_parent_sees_no_history_row(db_session):
    """Even rows written while the engine was on are not shown once it is off."""
    settings.new_evidence_engines_enabled = True
    assert await ai_service._record_history_evidence(
        db_session, None, _config("5"), Subject.history, {"domain": "chronology", "outcome": "correct"}) is True
    assert await history.get_history_summary(db_session, "Wren") is not None
    settings.new_evidence_engines_enabled = False
    assert await history.get_history_summary(db_session, "Wren") is None
    from routers.diagnostic import get_evidence_areas
    assert await get_evidence_areas(auth={"role": "parent"}) == {"history": False, "geography": True}


@pytest.mark.asyncio
async def test_on_the_guidance_and_the_areas_name_history():
    assert "Mathematics, Science, Nature Study, History and reading" in ai_service._diagnostic_guidance(_config("10"))
    from routers.diagnostic import get_evidence_areas
    assert await get_evidence_areas(auth={"role": "parent"}) == {"history": True, "geography": True}


# ── Map rounds over real HTTP, grades 3, 6 and 10 ────────────────────────────

GRADES = {"Tess": "3", "Sam": "6", "Lena": "10", "Kit": "1"}


@pytest.fixture
def http(monkeypatch, test_client_with_database_context):
    import main
    import core.database as database_module
    import core.encryption as encryption_module
    from core.middleware import reset_rate_limiter

    reset_rate_limiter()
    monkeypatch.setattr(settings, "hosted_profile", False)
    url = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/maps.sqlite"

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
    if encryption_module._DATA_KEY is None:
        from Crypto.Random import get_random_bytes
        monkeypatch.setattr(encryption_module, "_DATA_KEY", get_random_bytes(32))
    student_keys.clear_cache()
    k2_routes._rounds.clear()
    map_routes._progress.clear()

    async def _override():
        async with factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = _override
    with test_client_with_database_context(main.app, engine) as c:
        parent = {"Authorization": f"Bearer {create_access_token({'sub': 'parent', 'role': 'parent'})}"}
        configs = [dict(student_name=name, grade=grade,
                        grade_stage="K-2" if grade == "1" else "3-5" if grade == "3" else "6-8",
                        subjects=["history"]) for name, grade in GRADES.items()]
        r = c.post("/pod/configs", headers=parent,
                   json={"configs": configs, "consent_notice_hash": consent.notice_hash()})
        assert r.status_code == 204, r.text

        def stored(name, area):
            async def _q():
                async with factory() as s:
                    row = (await s.execute(select(MasteryProfile).where(
                        MasteryProfile.student_name == name, MasteryProfile.subject_area == area))).scalar_one_or_none()
                    if row is None:
                        return None, None
                    key = await student_keys.get_existing(s, name)
                    return row.evidence_count, decrypt_json(
                        row.profile_enc, student_aad("mastery_profiles", "profile_enc", name, area), key)
            return c.portal.call(_q)

        def ledger(name):
            async def _q():
                async with factory() as s:
                    rows = (await s.execute(select(SkillActivityLog).where(
                        SkillActivityLog.student_name == name))).scalars().all()
                    key = await student_keys.get_existing(s, name)
                    return [(r.subject_area, r.skill_id, decrypt_json(r.detail_enc, student_aad(
                        "skill_activity_log", "detail_enc", name, r.subject_area, r.skill_id), key))
                        for r in rows]
            return c.portal.call(_q)

        yield c, parent, stored, ledger
        main.app.dependency_overrides.pop(get_db, None)
    student_keys.clear_cache()


def _new(c, headers, name, skill=None):
    r = c.get(f"/map-practice/{name}/lesson" + (f"?skill={skill}" if skill else ""), headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _task(name, lesson, phase, index):
    level, skill, seed = map_routes.read_lesson_id(name, lesson["lesson_id"])
    return maps.build_task(level, skill, seed, phase, index)


def _right(task):
    return {"cell": list(min(task.accept_cells))} if task.answer_kind == "tap" else {"choice": task.accept_choice}


def _wrong(task):
    if task.answer_kind == "tap":
        return {"cell": list(next(c for c in maps._all_cells(task.scene.cols, task.scene.rows)
                                  if c not in task.accept_cells))}
    return {"choice": next(c for c in task.choices if c != task.accept_choice)}


def _answer(c, headers, name, lesson, phase, index, body):
    r = c.post(f"/map-practice/{name}/lessons/{lesson['lesson_id']}/answers", headers=headers,
               json={"phase": phase, "index": index, **body})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("name,level,skill", [
    ("Tess", "3", "scale_distance"), ("Sam", "6", "latitude_longitude"), ("Lena", "9", "back_bearings"),
])
def test_a_first_try_answer_records_at_half_weight_at_each_band(http, name, level, skill):
    c, parent, stored, ledger = http
    lesson = _new(c, parent, name, skill)
    assert (lesson["level"], lesson["skill"]) == (level, skill)
    for step in [lesson["watch"], *lesson["together"], *lesson["your_turn"]]:
        assert set(i["symbol"] for i in step["scene"]["items"]) <= set(maps.SYMBOLS)
    for task in lesson["your_turn"]:
        assert "guide_cells" not in task and task["scene"]["compass"] not in ("labeled", "eight")
    # Together records nothing.
    together = _task(name, lesson, "together", 0)
    assert _answer(c, parent, name, lesson, "together", 0, _right(together))["correct"] is True
    assert stored(name, "geography") == (None, None) and ledger(name) == []
    # Your turn, right first time: a ledger row and a 0.5 observation.
    task = _task(name, lesson, "your_turn", 0)
    assert _answer(c, parent, name, lesson, "your_turn", 0, _right(task)) == {
        "understood": True, "correct": True, "recorded": True}
    count, vector = stored(name, "geography")
    assert count == 1 and vector[skill] == 0.75 and set(vector) == set(maps.SKILLS[level])
    ((area, skill_id, detail),) = ledger(name)
    assert (area, skill_id) == ("geography", skill)
    assert detail["assistance"] == "unaided" and detail["source"] == "practice_round"
    # The parent sees it.
    r = c.get(f"/diagnostic/{name}/summary?subject_area=geography", headers=parent)
    assert r.status_code == 200, r.text
    summary = r.json()
    assert summary["evidence_count"] == 1 and summary["calibration"] is True
    assert {s["skills"][0]["skill_id"] for s in summary["domains"]} == {f"geography.{s}" for s in maps.SKILLS[level]}


@pytest.mark.history_off  # geography ships on whatever the history flag says
def test_second_tries_misses_and_the_round_cap_follow_the_k2_rules(http):
    c, parent, stored, ledger = http
    lesson = _new(c, parent, "Sam", "bearings")
    # Second try: 0.25.
    t0 = _task("Sam", lesson, "your_turn", 0)
    assert _answer(c, parent, "Sam", lesson, "your_turn", 0, _wrong(t0))["tries_left"] == 1
    assert _answer(c, parent, "Sam", lesson, "your_turn", 0, _right(t0))["recorded"] is True
    assert stored("Sam", "geography")[1]["bearings"] == 0.625
    assert ledger("Sam")[0][2]["assistance"] == "with_a_hint"
    # Two misses: the answer is shown and nothing is written.
    t1 = _task("Sam", lesson, "your_turn", 1)
    _answer(c, parent, "Sam", lesson, "your_turn", 1, _wrong(t1))
    shown = _answer(c, parent, "Sam", lesson, "your_turn", 1, _wrong(t1))
    assert shown["tries_left"] == 0 and "reveal" in shown
    assert _answer(c, parent, "Sam", lesson, "your_turn", 1, _right(t1))["recorded"] is False
    # A retry never records twice.
    assert _answer(c, parent, "Sam", lesson, "your_turn", 0, _right(t0))["recorded"] is False
    t2 = _task("Sam", lesson, "your_turn", 2)
    assert _answer(c, parent, "Sam", lesson, "your_turn", 2, _right(t2))["recorded"] is True
    assert stored("Sam", "geography")[0] == 2 and len(ledger("Sam")) == 2
    # Another lesson in the same sign-in is practice only.
    again = _new(c, parent, "Sam")
    t = _task("Sam", again, "your_turn", 0)
    assert _answer(c, parent, "Sam", again, "your_turn", 0, _right(t)) == {
        "understood": True, "correct": True, "recorded": False, "practice_only": True}
    assert stored("Sam", "geography")[0] == 2 and len(ledger("Sam")) == 2


def test_the_round_holds_at_most_three_recorded_answers(http, monkeypatch):
    c, parent, stored, _ledger = http
    monkeypatch.setattr(k2_routes, "MAX_RECORDED_ANSWERS", 2)
    lesson = _new(c, parent, "Tess", "map_key")
    results = [_answer(c, parent, "Tess", lesson, "your_turn", i, _right(_task("Tess", lesson, "your_turn", i)))
               for i in range(3)]
    assert [r["recorded"] for r in results] == [True, True, False] and results[2]["practice_only"]
    assert stored("Tess", "geography")[0] == 2


def test_k2_map_practice_is_unchanged_a_ledger_row_and_no_estimate(http):
    c, parent, stored, ledger = http
    lesson = _new(c, parent, "Kit")
    assert lesson["level"] == "1"
    task = _task("Kit", lesson, "your_turn", 0)
    assert _answer(c, parent, "Kit", lesson, "your_turn", 0, _right(task)) == {
        "understood": True, "correct": True, "recorded": True}
    assert [(a, s) for a, s, _ in ledger("Kit")] == [("map_skills", lesson["skill"])]
    assert stored("Kit", "geography") == (None, None)


def test_a_grade_10_lesson_id_cannot_be_answered_as_another_learner(http):
    c, parent, _stored, ledger = http
    lesson = _new(c, parent, "Lena")
    r = c.post(f"/map-practice/Tess/lessons/{lesson['lesson_id']}/answers", headers=parent,
               json={"phase": "your_turn", "index": 0, "choice": "x"})
    assert r.status_code == 404
    assert ledger("Tess") == [] and ledger("Lena") == []


def test_retaining_no_estimate_still_writes_the_ledger(http, monkeypatch):
    c, parent, stored, ledger = http
    monkeypatch.setattr(settings, "retain_mastery_profiles", False)
    lesson = _new(c, parent, "Lena", "ratio_scale")
    task = _task("Lena", lesson, "your_turn", 0)
    assert _answer(c, parent, "Lena", lesson, "your_turn", 0, _right(task))["recorded"] is True
    assert stored("Lena", "geography") == (None, None) and len(ledger("Lena")) == 1
