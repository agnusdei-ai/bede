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
    ai_service_module._mastery_vector_cache.clear()
    ai_service_module._processing_style_cache.clear()
    ai_service_module._lesson_bookmark_cache.clear()
    ai_service_module._music_vector_cache.clear()
    yield
    ai_service_module._mastery_vector_cache.clear()
    ai_service_module._processing_style_cache.clear()
    ai_service_module._lesson_bookmark_cache.clear()
    ai_service_module._music_vector_cache.clear()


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
        "real_context_guard: run the real local-context check (services/adapters/context_guard.py) instead of the test stub",
    )
    config.addinivalue_line(
        "markers",
        "real_moderation: run the real moderation classifier (services/moderation.py) in the tutor route instead of the test stub",
    )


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
def _local_requests_fit_unless_a_test_asks_otherwise(request, monkeypatch):
    """The local adapter checks every request against the context its server
    loaded (services/adapters/context_guard.py), which asks that server
    questions no test stub answers. It is stubbed at `ContextGuard.check`,
    so the call itself still runs on every local request.

    Tests that are ABOUT the check carry `@pytest.mark.real_context_guard`;
    tests/test_local_context_guard.py proves through the router-built local
    adapter that every create and stream calls the real check."""
    if request.node.get_closest_marker("real_context_guard"):
        yield
        return
    from services.adapters import context_guard

    async def fits(self, model, req):
        return context_guard.FitReport("stub", None, context_guard.reply_allowance(req), 0)

    monkeypatch.setattr(context_guard.ContextGuard, "check", fits)
    yield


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
    yield
