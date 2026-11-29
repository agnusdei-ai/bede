"""
The K-8 science spine: each catalog year's science scope, plan and books
agree with each other and with what the science engine may record.

Before the spine, Years 1-2 had a one-paragraph science plan and no book,
Years 3-7 had a few books and no plan at all, and grades 6-7 read one
scientist's biography each and no science. The science engine
(services/diagnostic/science.py) then recorded any of its seven domains for
any grade, which is evidence about material the year may never have taught,
reported to a parent as the child's gap.

The contract, held here:

- every year 1-8 declares a `science_scope` in the engine's own domain ids,
  and that scope is the only copy of the year-to-domains map: the engine's
  record gate and its check-in note both read it;
- the year's plan names exactly the strands and practices the scope
  declares, by the engine's own labels, and the practices rise in the
  engine's developmental order and are never withdrawn;
- every science book names domains its year teaches, and from grade 6 every
  strand the year teaches has a book behind it;
- a book chosen for this curriculum is never shown under the Mater Amabilis
  heading, and its facts and public-domain status are on record;
- the real subject prompt carries the plan and the books, and the real
  record path drops evidence for a domain the year does not teach.

docs/SCIENCE_SPINE.md is the prose form of the same contract. Grades 9-12
are held to their own courses in tests/diagnostic/test_upper_school_science_nature.py.
"""

import json as _json
import pathlib
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

import pytest
import pytest_asyncio
from anthropic.types import (
    RawContentBlockDeltaEvent,
    RawContentBlockStartEvent,
    RawContentBlockStopEvent,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core.config import settings
from core.database import Base, MasteryProfile, SkillActivityLog
from models.schemas import SessionConfig, Subject, grade_to_stage
from services import ai_service, catalog_service
from services.diagnostic import science

CATALOG_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "catalog"
PROVENANCE = _json.loads((CATALOG_DIR / "bede_selections_provenance.json").read_text())["books"]

SPINE_YEARS = list(range(1, 9))
# Years 1-7 carry their own science books; Year 8 is taught from the
# reviewed 36-week Grade 8 science course, so its plan follows that course
# and it lists no catalog books.
BOOK_YEARS = list(range(1, 8))
# One grade per catalog year (services/curriculum_delivery.catalog_year_for_grade:
# K and 1 are Year 1, then grade N is Year N).
GRADE_FOR_YEAR = {1: "K", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8"}
ALLOWED_SOURCE_HOSTS = {
    "www.gutenberg.org", "gutenberg.org", "archive.org", "babel.hathitrust.org",
    "catalog.hathitrust.org", "en.wikisource.org", "digital.sciencehistory.org",
    "catalog.princeton.edu", "edu.rsc.org",
}
#: A US work published in 1930 or earlier is in the public domain as of 2026.
LAST_PUBLIC_DOMAIN_YEAR = 1930


def _year(n: int) -> dict:
    return _json.loads((CATALOG_DIR / f"year{n}.json").read_text())


def _scope(n: int) -> dict:
    return _year(n)["science_scope"]


def _science_books(n: int) -> list[dict]:
    return [b for b in _year(n)["books"] if b["subject"] == "science"]


def _config(grade: str, **kw) -> SessionConfig:
    return SessionConfig(student_name="Sam", grade=grade, grade_stage=grade_to_stage(grade), **kw)


# ── The scope ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("year", SPINE_YEARS)
def test_every_spine_year_declares_a_scope_in_the_engines_vocabulary(year):
    scope = _scope(year)
    assert set(scope) == {"practices", "content"}
    assert scope["practices"] and set(scope["practices"]) <= set(science.PRACTICE_DOMAINS)
    assert scope["content"] and set(scope["content"]) <= set(science.CONTENT_DOMAINS)
    assert catalog_service.get_science_scope(year) == scope


def test_practices_rise_in_developmental_order_and_are_never_withdrawn():
    """Noticing, then measuring, then fair tests, then explaining with
    evidence: the order science.py's next_steps walks. Each year's practices
    are a prefix of that order, and no later year drops one."""
    previous = 0
    for year in SPINE_YEARS:
        practices = _scope(year)["practices"]
        assert practices == list(science.PRACTICE_DOMAINS[:len(practices)]), (
            f"Year {year} skips a practice or takes them out of order: {practices}"
        )
        assert len(practices) >= previous, f"Year {year} withdraws a practice"
        previous = len(practices)
    assert _scope(1)["practices"] == ["observation_and_questions"]
    assert _scope(7)["practices"] == list(science.PRACTICE_DOMAINS)


@pytest.mark.parametrize("year", SPINE_YEARS)
def test_the_plan_names_exactly_the_domains_the_scope_declares(year):
    """The plan is what Bede and the weekly lessons read; the scope is what
    the engine reads. They must say the same thing, so each taught domain is
    named in the plan by the engine's own label and no untaught one is."""
    plan = _year(year)["subject_plans"]["science"]
    taught = set(_scope(year)["practices"]) | set(_scope(year)["content"])
    for domain in science.DOMAINS:
        label = science.DOMAIN_LABELS[domain]
        if domain in taught:
            assert label in plan, f"Year {year} teaches {domain} but its plan never names '{label}'"
        else:
            assert label not in plan, f"Year {year}'s plan names '{label}', which its scope does not teach"


@pytest.mark.parametrize("year", SPINE_YEARS)
def test_the_plan_keeps_science_distinct_from_nature_study(year):
    """The two subjects are complementary: Nature Study is the child's own
    outdoor notebook, Science asks how and why. No Nature Study book is
    reused as a science book, and the plan never borrows the notebook."""
    data = _year(year)
    nature_titles = {b["title"] for b in data["books"] if b["subject"] == "nature_study"}
    assert not nature_titles & {b["title"] for b in _science_books(year)}
    assert "Handbook of Nature Study" not in data["subject_plans"]["science"]


# ── The books ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("year", BOOK_YEARS)
def test_every_book_year_has_a_science_spine_book(year):
    assert any(b["type"] == "spine" for b in _science_books(year))


@pytest.mark.parametrize("year", SPINE_YEARS)
def test_every_science_book_names_domains_its_year_teaches(year):
    content = set(_scope(year)["content"])
    for book in _science_books(year):
        domains = book.get("science_domains")
        assert domains, f"{book['id']} does not say which science strands it teaches"
        assert set(domains) <= content, f"{book['id']} teaches {domains}, outside Year {year}'s scope"


@pytest.mark.parametrize("year", [6, 7])
def test_grades_six_and_seven_read_actual_science_in_every_strand(year):
    """The defect the spine closed: Years 6-7 read one biography each and no
    life, earth or physical science. From grade 6 every strand the year
    teaches has a book behind it."""
    covered = {d for b in _science_books(year) for d in b["science_domains"]}
    assert set(_scope(year)["content"]) <= covered


def _selected_books() -> list[dict]:
    return [b for n in SPINE_YEARS for b in _year(n)["books"] if b.get("selected_by")]


def test_selected_by_only_ever_says_bede():
    assert {b["selected_by"] for b in _selected_books()} == {"bede"}


@pytest.mark.parametrize("book", _selected_books(), ids=lambda b: b["id"])
def test_every_selection_is_on_record_with_its_facts_and_public_domain_status(book):
    record = PROVENANCE.get(book["id"])
    assert record, f"{book['id']} is selected for this curriculum with no provenance entry"
    assert record["title"] == book["title"] and record["author"] == book["author"]
    assert record["first_published"] <= LAST_PUBLIC_DOMAIN_YEAR
    assert "public domain" in record["public_domain"].lower()
    assert record["sources"], f"{book['id']} cites no source"
    for url in record["sources"]:
        parsed = urlparse(url)
        assert parsed.scheme == "https" and parsed.netloc in ALLOWED_SOURCE_HOSTS, url
    assert any(urlparse(u).netloc in {"www.gutenberg.org", "archive.org"} for u in record["sources"]), (
        f"{book['id']} cites no full-text scan or transcription"
    )


def test_the_provenance_file_has_no_entry_without_a_book():
    assert set(PROVENANCE) == {b["id"] for b in _selected_books()}


@pytest.mark.parametrize("year", BOOK_YEARS)
def test_a_selection_never_renders_under_the_mater_amabilis_heading(year):
    note = catalog_service.get_catalog_note(year, "science")
    assert note
    listed_part, _, selected_part = note.partition(catalog_service.SELECTED_HEADING)
    for book in _science_books(year):
        if book.get("selected_by") == "bede":
            assert book["title"] in selected_part and book["title"] not in listed_part, book["id"]
        else:
            assert book["title"] in listed_part, book["id"]
    if all(b.get("selected_by") == "bede" for b in _science_books(year)):
        assert "Mater Amabilis Year" not in note


# ── The prompt ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("year", SPINE_YEARS)
@pytest.mark.asyncio
async def test_the_real_subject_prompt_carries_the_plan_and_the_books(year):
    prompt = await ai_service._build_subject_prompt(_config(GRADE_FOR_YEAR[year]), Subject.science)
    assert _year(year)["subject_plans"]["science"] in prompt
    for book in _science_books(year):
        assert book["title"] in prompt, f"Year {year}: {book['id']} never reaches the prompt"


@pytest.mark.parametrize("year", SPINE_YEARS)
def test_the_checkin_note_lists_only_what_the_year_teaches(year):
    note = ai_service._science_checkin_note(_config(GRADE_FOR_YEAR[year]), Subject.science)
    taught = science.taught_domains(GRADE_FOR_YEAR[year])
    for domain in science.DOMAINS:
        assert (f"  - {domain} (" in note) == (domain in taught), (year, domain)


# ── The gate ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("year", SPINE_YEARS)
def test_the_engine_gate_reads_each_years_scope(year):
    scope = _scope(year)
    assert science.taught_domains(GRADE_FOR_YEAR[year]) == frozenset(scope["practices"] + scope["content"])


def test_kindergarten_and_first_grade_share_year_one():
    assert science.taught_domains("K") == science.taught_domains("1")


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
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


async def _rows(db):
    profiles = (await db.execute(
        select(MasteryProfile).where(MasteryProfile.subject_area == "science")
    )).scalars().all()
    ledger = (await db.execute(
        select(SkillActivityLog).where(SkillActivityLog.subject_area == "science")
    )).scalars().all()
    return profiles, ledger


@pytest.mark.asyncio
async def test_the_recorder_drops_a_domain_the_year_has_not_taught(db_session):
    kinder = _config("K")
    assert await ai_service._record_science_evidence(
        db_session, None, kinder, Subject.science, {"domain": "fair_tests", "outcome": "correct"},
    ) is False
    assert await _rows(db_session) == ([], [])
    assert await ai_service._record_science_evidence(
        db_session, None, kinder, Subject.science,
        {"domain": "observation_and_questions", "outcome": "correct"},
    ) is True
    profiles, ledger = await _rows(db_session)
    assert len(profiles) == 1 and len(ledger) == 1


@pytest.mark.asyncio
async def test_a_demo_session_is_held_to_the_same_scope(monkeypatch):
    recorded = []

    async def _fake(code, area, skill, outcome, ev=None):
        recorded.append(skill)

    monkeypatch.setattr(ai_service, "_record_work_done_demo", _fake)
    assert await ai_service._record_science_evidence(
        None, "ABC123", _config("2"), Subject.science, {"domain": "fair_tests", "outcome": "correct"},
    ) is False
    assert recorded == []


def _tool_use_events(tool_input):
    yield RawContentBlockStartEvent.model_validate({
        "type": "content_block_start", "index": 0,
        "content_block": {"type": "tool_use", "id": "t0", "name": "record_science_evidence", "input": {}},
    })
    yield RawContentBlockDeltaEvent.model_validate({
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "input_json_delta", "partial_json": _json.dumps(tool_input)},
    })
    yield RawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": 0})


async def _run_turn(db, config, tool_input) -> dict:
    captured: dict = {}
    events = list(_tool_use_events(tool_input))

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
                msg.usage = MagicMock(
                    input_tokens=1, output_tokens=1,
                    cache_creation_input_tokens=0, cache_read_input_tokens=0,
                )
                return msg

        yield _S()

    with patch.object(ai_service._client.messages, "stream", side_effect=_fake):
        async for _ in ai_service.stream_tutor_response(
            config=config, subject=Subject.science, history=[],
            child_message="ready", db=db,
        ):
            pass
    return captured


@pytest.mark.asyncio
async def test_the_real_turn_drops_untaught_evidence_and_keeps_taught_evidence(db_session):
    """The invocation, end to end: a kindergarten science turn whose model
    emits a fair-test observation reaches the real dispatch loop and writes
    nothing, and its prompt never offered that domain; the same turn with
    an observation the year teaches writes the profile, proving the harness
    reaches the engine at all."""
    kinder = _config("K")
    captured = await _run_turn(db_session, kinder, {"domain": "fair_tests", "outcome": "correct"})
    system = _json.dumps(captured.get("system", []))
    assert "<science_checkin>" in system and "observation_and_questions (" in system
    assert "fair_tests (" not in system
    assert await _rows(db_session) == ([], [])

    await _run_turn(db_session, kinder, {"domain": "observation_and_questions", "outcome": "correct"})
    profiles, _ = await _rows(db_session)
    assert len(profiles) == 1 and profiles[0].evidence_count == 1


# ── Year 8: the reviewed Grade 8 course governs ──────────────────────────

COURSE = _json.loads(
    (CATALOG_DIR.parent / "curriculum" / "grade8-student" / "science.json").read_text()
)


def test_year_eight_teaches_every_domain_in_the_grade_eight_courses_order():
    """Grade 8 is taught by the reviewed 36-week course, which covers all
    three strands: matter and forces first, then the earth, then living
    things. Year 8's scope declares all seven domains, and its plan takes
    the strands in the course's own order, so neither can quietly go back
    to the physical-science-only plan it replaced."""
    assert science.taught_domains("8") == frozenset(science.DOMAINS)
    titles = [w["title"] for w in COURSE]
    course_order = [
        next(i for i, t in enumerate(titles) if marker in t)
        for marker in ("Particle models", "Earth's layers", "Cells")
    ]
    assert course_order == sorted(course_order), "the course no longer runs matter, earth, life"
    plan = _year(8)["subject_plans"]["science"]
    plan_order = [plan.index(science.DOMAIN_LABELS[d])
                  for d in ("physical_science", "earth_and_space", "life_science")]
    assert plan_order == sorted(plan_order), "Year 8's plan takes the strands out of the course's order"


@pytest.mark.asyncio
async def test_a_grade_eight_life_science_observation_reaches_the_engine(db_session):
    """The real turn for grade 8: a living-things observation, which the old
    physical-only plan never taught, is offered in the prompt and recorded."""
    captured = await _run_turn(db_session, _config("8"), {"domain": "life_science", "outcome": "correct"})
    assert "life_science (" in _json.dumps(captured.get("system", []))
    profiles, ledger = await _rows(db_session)
    assert len(profiles) == 1 and len(ledger) == 1
