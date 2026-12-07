"""Essay Studio drafts linked to the sign-in they were worked on in
(docs/DECISIONS.md entry 56, accepted scope of 2026-12-07).

Kept apart from the mastery-trace change it builds on because the Essay
Studio scope fence forbids one change touching Essay Studio and
services/diagnostic/. The reference comes from the authenticated token on the
server, never the request; only while the trace collects, for a family
sign-in; capped at MAX_DRAFT_SIGN_INS with dropped links counted, so the
summary never claims a draft's links are complete when they are not. A link
records association, not that all the work happened then or that the child
worked alone. Sample learners only.
"""
import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from core import session_ref as refs
from core import student_keys, trace_state
from core.config import settings
from core.database import Base, EssayDraft, StudentConfig
from core.encryption import decrypt_json, encrypt_json, student_aad
from models.schemas import SessionConfig, Subject
from routers import essay_studio as essay_routes
from routers.pod import _config_aad
from services import session_summary

PARENT = {"sub": "parent", "role": "parent", "iat": 1, "exp": 2}
DEMO = {"sub": "demo", "role": "demo_code", "code": "ABC123", "iat": 5, "exp": 6}


@pytest.fixture(autouse=True)
def _clean():
    trace_state.reset_cache_for_tests()
    yield
    trace_state.reset_cache_for_tests()


@pytest.fixture
def installer(monkeypatch):
    monkeypatch.setattr(settings, "retain_mastery_profiles", True)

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
                               subjects=["mathematics", "language_arts"])
        session.add(StudentConfig(student_name="Ada", config_enc=encrypt_json(
            config.model_dump(), _config_aad("Ada"), key)))
        await session.commit()
        yield session
    await engine.dispose()


async def _start_essay(db, auth=PARENT):
    return await essay_routes.start("Ada", essay_routes.StartRequest(
        subject=Subject.language_arts, exercise="narrative", prompt=""), auth=auth, db=db)


async def _detail(db, draft_id):
    row = await db.get(EssayDraft, draft_id)
    await db.refresh(row)
    key = await student_keys.get_existing(db, "Ada")
    return decrypt_json(row.detail_enc, student_aad("essay_drafts", "detail_enc", "Ada", draft_id), key)


@pytest.mark.asyncio
async def test_a_draft_carries_the_authenticated_sign_in_only(db, installer):
    installer(True)
    draft = await _start_essay(db)
    assert (await _detail(db, draft["id"]))["sign_ins"] == [refs.session_ref(PARENT)]
    with pytest.raises(ValidationError):   # a reference can never be supplied
        essay_routes.SaveRequest(version=1, sign_ins=["a" * 24])
    assert "sign_ins" not in draft   # never shown to the student


@pytest.mark.asyncio
async def test_no_link_while_not_collecting(db, installer):
    installer(None)
    draft = await _start_essay(db)
    assert "sign_ins" not in await _detail(db, draft["id"])


@pytest.mark.asyncio
async def test_the_cap_drops_the_oldest_and_says_so(db, installer):
    installer(True)
    draft = await _start_essay(db)
    version = draft["version"]
    for i in range(session_summary.MAX_DRAFT_SIGN_INS + 3):
        auth = {**PARENT, "iat": 100 + i}
        version = (await essay_routes.save("Ada", draft["id"], essay_routes.SaveRequest(
            version=version, text=f"Once {i}"), auth=auth, db=db))["version"]
    d = await _detail(db, draft["id"])
    assert len(d["sign_ins"]) == session_summary.MAX_DRAFT_SIGN_INS
    assert d["sign_ins_dropped"] == 4    # the start's link plus three more
    assert d["sign_ins"][-1] == refs.session_ref({**PARENT, "iat": 100 + session_summary.MAX_DRAFT_SIGN_INS + 2})
    out = await session_summary._essay(db, "Ada", d["sign_ins"][-1], None, None)
    assert out["drafts_linked"] == ["active"] and out["links_incomplete"] is True


@pytest.mark.asyncio
async def test_a_repeated_sign_in_is_linked_once(db, installer):
    installer(True)
    draft = await _start_essay(db)
    version = draft["version"]
    for text in ("One", "Two", "Three"):
        version = (await essay_routes.save("Ada", draft["id"], essay_routes.SaveRequest(
            version=version, text=text), auth=PARENT, db=db))["version"]
    assert (await _detail(db, draft["id"]))["sign_ins"] == [refs.session_ref(PARENT)]


def test_the_demo_never_links(installer):
    installer(True)
    d: dict = {}
    essay_routes._link_sign_in(d, DEMO)
    assert d == {}
