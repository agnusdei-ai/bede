"""
Shared pytest fixtures. Sets required env vars before any app module is
imported — core.config.Settings() builds eagerly at import time (module
level `settings = Settings()`), so this has to happen in conftest.py rather
than inside individual test functions.
"""
import asyncio
import os
from contextlib import asynccontextmanager, contextmanager

os.environ.setdefault("ANTHROPIC_API_KEY", "sk-ant-test-key")
os.environ.setdefault("SECRET_KEY", "test-secret-key-" + "x" * 32)
os.environ.setdefault("MASTER_SECRET", "test-master-secret-" + "y" * 32)
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/testdb")
os.environ.setdefault("DEMO_PIN", "384756")

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool


@contextmanager
def _test_client_with_database(app, engine):
    """Keep the TestClient loop alive until its audit writes finish."""
    from core.audit import _background_tasks
    from fastapi.testclient import TestClient

    @asynccontextmanager
    async def _skip_lifespan(_app):
        yield

    original_lifespan = app.router.lifespan_context

    async def _drain_audit_tasks():
        loop = asyncio.get_running_loop()
        while pending := tuple(
            task for task in _background_tasks
            if task.get_loop() is loop and not task.done()
        ):
            await asyncio.gather(*pending, return_exceptions=True)

    try:
        app.router.lifespan_context = _skip_lifespan
        client = TestClient(app)
        with client:
            try:
                yield client
            finally:
                try:
                    client.portal.call(_drain_audit_tasks)
                finally:
                    client.portal.call(engine.dispose)
    finally:
        app.router.lifespan_context = original_lifespan


@pytest.fixture
def test_client_with_database_context():
    return _test_client_with_database


@pytest.fixture(autouse=True)
def _demo_open_window_unless_testing_deadline(request, monkeypatch):
    """Ordinary demo tests exercise an open beta, even after production closes.

    Only the explicit real_demo_beta tests exercise the fixed real deadline.
    Move the test deadline, not general token time: unrelated expiry tests
    can keep constructing timestamps relative to their actual wall clock.
    This fixture is test-only; there is no production extension switch.
    """
    if not request.node.get_closest_marker("real_demo_beta"):
        from datetime import timedelta
        from core import public_demo_beta
        monkeypatch.setattr(
            public_demo_beta, "PUBLIC_DEMO_CLOSES_AT",
            public_demo_beta.utc_now() + timedelta(days=365),
        )
    yield


@pytest.fixture(autouse=True)
def _clear_readonly_prompt_caches():
    """services/ai_service.py caches _load_mastery_vector_readonly,
    _load_processing_style_readonly, _load_lesson_bookmark_readonly and
    _load_music_vector_readonly per learner scope (core/learner_scope.py; a
    household name maps to one fixed legacy scope) for several minutes (a real perf fix — see
    _READONLY_PROMPT_CACHE_TTL_SECONDS' comment). Each cache is
    module-global, so without resetting them here, one test's result for a
    given student_name could silently leak into a later test reusing the
    same name (several test files use "Sam"). Autouse so no test file needs
    to remember to ask for this."""
    import services.ai_service as ai_service_module
    # Every read-only prompt cache, read from the module's own list so a new
    # cache is reset here without anyone remembering to add it.
    for cache in ai_service_module._PROMPT_CACHES:
        cache.clear()
    yield
    for cache in ai_service_module._PROMPT_CACHES:
        cache.clear()


@pytest.fixture(autouse=True)
def _clear_student_key_cache():
    """core/student_keys.py caches each student's unwrapped data key
    process-globally for _CACHE_TTL_SECONDS. Every test gets a fresh
    in-memory database but shares this process, so without a reset a key
    created for "Emma" in one test would be served from cache in the next —
    where no student_keys row exists — and writes would be encrypted under
    a key that isn't in that database. Same reasoning as the caches above,
    with a sharper failure mode: the symptom is unreadable data, not a
    stale value."""
    from core import student_keys
    student_keys.clear_cache()
    yield
    student_keys.clear_cache()


@pytest_asyncio.fixture
async def demo_db(monkeypatch):
    """
    Backs core/demo_code_session.py and core/diagnostic_preview_quota.py
    (and anything else following core/audit.py's self-contained-session
    convention) with a fresh, isolated SQLite engine for the duration of
    one test. Both modules re-import AsyncSessionLocal from core.database
    inside every function call, so patching the module attributes here is
    picked up immediately — no call site elsewhere needs to change.

    Without this, those modules' real target (core.database.engine, built
    from DATABASE_URL at import time) is the fake Postgres URL set above,
    which just fails to connect — the same "swallow it" fire-and-forget
    shape core/audit.py's log_event() intentionally has is NOT what these
    two modules do (a demo code that never actually gets stored would
    silently break the whole public demo), so tests that reach them need a
    real, working database to talk to.
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        from core.database import Base
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    import core.database as database_module
    monkeypatch.setattr(database_module, "AsyncSessionLocal", session_factory)
    monkeypatch.setattr(database_module, "engine", engine)

    # core.demo_code_session/core.diagnostic_preview_quota encrypt/decrypt
    # via core.encryption's process-global _DATA_KEY, independent of which
    # engine holds the resulting ciphertext — it doesn't need to be
    # "registered" via the real initialize_encryption()/encryption_config
    # dance (that's production durability logic, irrelevant to a throwaway
    # in-memory engine). Only set it if nothing else in this test already
    # has (e.g. a test file's own `db_session` fixture calling the real
    # initialize_encryption) — never overwrite an already-initialized key,
    # since that would leave THAT fixture's already-encrypted rows
    # undecryptable for the rest of the test.
    import core.encryption as encryption_module
    if encryption_module._DATA_KEY is None:
        from Crypto.Random import get_random_bytes
        encryption_module._DATA_KEY = get_random_bytes(32)

    yield session_factory

    await engine.dispose()


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_open_sessions: refuse a token that names no open session (core/open_sessions.py), as a real install does",
    )
    config.addinivalue_line(
        "markers", "real_demo_beta: exercise the fixed production beta deadline",
    )
    config.addinivalue_line(
        "markers",
        "real_consent: run the real parental-consent gate (core/consent.py) instead of the test stub",
    )
    config.addinivalue_line(
        "markers",
        "real_content_screen: run the real upload content check (services/content_screen.py) instead of the test stub",
    )
    config.addinivalue_line(
        "markers",
        "engines_off: run with NEW_EVIDENCE_ENGINES_ENABLED off in a file whose other tests turn it on",
    )
    config.addinivalue_line(
        "markers",
        "history_off: run with NEW_EVIDENCE_ENGINES_ENABLED turned off (it ships on)",
    )
    config.addinivalue_line(
        "markers",
        "real_moderation: run the real moderation classifier (services/moderation.py) in the tutor route instead of the test stub",
    )


@pytest.fixture(autouse=True)
def _hand_made_tokens_need_no_open_session(request, monkeypatch):
    """Most tests sign a token themselves instead of signing in, so it names no
    session. Those are let through; a token that does name one is still
    checked for real, so every test that signs in runs the real check.
    `@pytest.mark.real_open_sessions` runs the refusal of the first kind too
    (tests/test_open_sessions.py)."""
    if not request.node.get_closest_marker("real_open_sessions"):
        from core import open_sessions
        monkeypatch.setattr(open_sessions, "SESSION_ROLES", frozenset())
    yield


@pytest.fixture(autouse=True)
def _safeguarding_alert_memory_starts_empty():
    """services/safeguarding_alerts.py remembers a concern's digest for half
    an hour so a retried turn emails once. Each test starts with none, so one
    test's concern is never a later test's "duplicate"."""
    from services import safeguarding_alerts

    safeguarding_alerts._recent.clear()
    yield
    safeguarding_alerts._recent.clear()


@pytest.fixture(autouse=True)
def _lesson_seats_start_empty():
    """services/lesson_seats.py holds a seat per learner for ten minutes in
    this process, so without a reset one test's children would fill the six
    seats for the next."""
    from services import lesson_seats
    lesson_seats._reset()
    yield
    lesson_seats._reset()


@pytest.fixture(autouse=True)
def _uploaded_pictures_pass_the_content_check_unless_a_test_asks_otherwise(request, monkeypatch):
    """Every uploaded picture is checked by a model before it is read
    (services/content_screen.py). Most upload tests use a fake model that
    answers with a reading, not a verdict, so the check is stubbed to pass for
    them. It is stubbed at `screen_images`, so the wiring around it (who calls
    it, what is charged, what is refused) still runs for real.

    Tests that are ABOUT the check carry `@pytest.mark.real_content_screen`;
    tests/test_content_screen.py proves through the real routes that every
    upload path calls it, so this stub cannot hide a missing call.
    """
    if request.node.get_closest_marker("real_content_screen"):
        yield
        return
    from services import content_screen

    async def passes(client, images, context):
        return None

    monkeypatch.setattr(content_screen, "screen_images", passes)
    yield


@pytest.fixture(autouse=True)
def _collection_consent_is_granted_unless_a_test_asks_otherwise(request, monkeypatch):
    """Parental consent gates every collection route (core/consent.py). Most
    tests exercise routes for their own behaviour and do not set up a consent
    record, so the gate is stubbed to permit collection for them.

    Tests that are ABOUT the gate carry `@pytest.mark.real_consent` and get the
    real check. tests/test_consent_gate.py is where each gated route is proven
    to refuse without consent through the real app, so this stub cannot hide a
    missing gate call from the suite as a whole.
    """
    if request.node.get_closest_marker("real_consent"):
        yield
        return

    import core.consent as consent_module

    async def _permitted(db, student_name):
        return None

    monkeypatch.setattr(consent_module, "require_collection", _permitted)
    yield


@pytest.fixture(autouse=True)
def _child_messages_pass_moderation_unless_a_test_asks_otherwise(request, monkeypatch):
    """The tutor route checks every child message with a model before the
    tutor sees it (services/moderation.py), and the check fails closed
    (docs/DECISIONS.md entry 51). Route tests that are about something else
    used to reach the tutor only because the real check called a provider
    with no key, failed and failed open; with fail-closed that stops the turn,
    and it also sent a request over the network from the suite. The check is
    stubbed in the route to a clean result for them.

    Tests that are ABOUT the check either stub `routers.tutor.
    classify_child_message` themselves (which wins over this) or carry
    `@pytest.mark.real_moderation`. tests/test_moderation_router.py proves the
    route consults the check and stops on every unchecked result, so this stub
    cannot hide a missing call.
    """
    if request.node.get_closest_marker("real_moderation"):
        yield
        return
    import routers.tutor as tutor_module

    async def clean(text, student_name=None):
        return {"status": "classified", "flagged": False, "categories": [],
                "confidence": "low", "should_block": False}

    monkeypatch.setattr(tutor_module, "classify_child_message", clean)
    # The same check outside a lesson turn: Essay Studio and the test chats
    # (services/safety_gate.py). tests/test_safety_gate_routes.py proves each
    # of those routes consults it.
    import services.safety_gate as safety_gate_module

    monkeypatch.setattr(safety_gate_module, "classify_child_message", clean)
    yield


@pytest.fixture(autouse=True)
def _no_answer_judge(monkeypatch):
    """The verdict asked for before a lesson reply is a real model call, so a
    test that stubs only the reply must not reach the network. A test about
    the verdict puts its own in place (tests/test_answer_judge.py)."""
    from services import ai_service

    async def no_verdict(*args, **kwargs):
        return None

    monkeypatch.setattr(ai_service, "_judge_answer", no_verdict)
