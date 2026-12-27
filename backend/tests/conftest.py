"""Shared pytest fixtures.

Tests run against a real database when ``TEST_DATABASE_URL`` is set,
otherwise against an isolated in-memory SQLite database so the suite
always runs without external services.
"""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

# Configure the environment BEFORE importing the app: tests must never touch
# the developer's real database or run startup migrations against it.
# (TEST_DATABASE_URL, when set, opts a test run into a real PostgreSQL.)
os.environ["AUTO_CREATE_TABLES"] = "false"
os.environ["DATABASE_URL"] = "sqlite://"
# The normal suite must never make paid Gemini calls: force the key off
# unless a live run is explicitly requested (LIVE_GEMINI=1). Tests that need
# model behaviour inject a scripted fake instead.
if not os.environ.get("LIVE_GEMINI"):
    os.environ["GEMINI_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.db import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402

RESOURCE_DIR = settings.resource_dir


def _make_test_engine():
    test_url = os.environ.get("TEST_DATABASE_URL")
    if test_url:
        return create_engine(test_url, future=True)
    # File-backed SQLite in a per-run temp file: every session gets its own
    # DBAPI connection, exactly like PostgreSQL. An in-memory database would
    # need StaticPool (one shared connection), which concurrent requests —
    # the MCP server runs tool calls in worker threads — cannot use safely.
    db_file = Path(tempfile.gettempdir()) / f"twiggy-test-{os.getpid()}.db"
    db_file.unlink(missing_ok=True)
    return create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )


@pytest.fixture(scope="session")
def test_engine():
    engine = _make_test_engine()
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()
    if engine.url.database:
        Path(engine.url.database).unlink(missing_ok=True)


@pytest.fixture(scope="session")
def test_session_factory(test_engine) -> sessionmaker:
    return sessionmaker(
        bind=test_engine, autoflush=False, expire_on_commit=False, future=True
    )


@pytest.fixture()
def db_session(test_session_factory) -> Iterator[Session]:
    """One session per test; everything is rolled back at teardown."""
    session = test_session_factory()
    try:
        yield session
        session.rollback()
    finally:
        session.close()


@pytest.fixture()
def client(test_session_factory, api_seed) -> Iterator[TestClient]:
    """FastAPI test client with the DB dependency bound to the test engine.

    Depends on ``api_seed``: API requests run in their own sessions and only
    see committed reference data.
    """

    def override_get_db() -> Iterator[Session]:
        session = test_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def seeded_db(db_session) -> None:
    """Reference data (restaurants + dishes) seeded into the test session."""
    from app.services.seed import seed_reference_data

    seed_reference_data(db_session, RESOURCE_DIR)


@pytest.fixture(scope="session")
def api_seed(test_session_factory) -> None:
    """Reference data committed once per test session.

    API requests run in separate sessions, so they only see committed rows.
    Seeding is idempotent and safe to run against a database that already
    contains the data (e.g. a reused PostgreSQL test database).
    """
    from app.services.seed import seed_reference_data

    session = test_session_factory()
    try:
        seed_reference_data(session, RESOURCE_DIR)
        session.commit()
    finally:
        session.close()


@pytest.fixture(scope="module")
def live_base_url(test_session_factory, api_seed) -> Iterator[str]:
    """The full app on a real localhost socket, bound to the test database.

    Needed by anything that combines FastAPI endpoints with the MCP server
    (the agent's MCP client connects over real HTTP, and the SDK rejects the
    in-process TestClient host with 421). Both the ``get_db`` dependency and
    the ``SessionLocal`` factory used by MCP tools and streaming responses
    point at the test engine for the module's duration.
    """
    from app.core import db as db_module
    from app.core.db import get_db
    from app.main import app
    from live_server import start_server, stop_server

    original_session_factory = db_module.SessionLocal

    def override_get_db() -> Iterator[Session]:
        session = test_session_factory()
        try:
            yield session
        finally:
            session.close()

    db_module.SessionLocal = test_session_factory
    app.dependency_overrides[get_db] = override_get_db
    server, thread, base_url = start_server(app)
    try:
        yield base_url
    finally:
        stop_server(server, thread)
        app.dependency_overrides.pop(get_db, None)
        db_module.SessionLocal = original_session_factory
