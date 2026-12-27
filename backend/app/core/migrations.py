"""Lightweight, versioned schema management.

Phase 1 baseline creates every table from the SQLAlchemy metadata.
Future schema changes are appended to ``MIGRATIONS`` as
``(version, function)`` pairs; each runs exactly once inside a transaction
and is recorded in the ``schema_migrations`` table.

This intentionally avoids an Alembic dependency: the schema is small and
owned by this codebase. If the schema grows complex, migrating to Alembic
is a straightforward replacement of this module.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy import Connection, Engine, inspect, text

from app.models import Base

logger = logging.getLogger(__name__)

BASELINE_VERSION = 1


def _create_auth_tokens(conn: Connection) -> None:
    """Migration 2: bearer-token table for evaluation tokens and sessions."""
    Base.metadata.tables["auth_tokens"].create(bind=conn, checkfirst=True)


def _create_chat_tables(conn: Connection) -> None:
    """Migration 3: chat conversations/messages (Phase 5)."""
    Base.metadata.tables["conversations"].create(bind=conn, checkfirst=True)
    Base.metadata.tables["messages"].create(bind=conn, checkfirst=True)


# Append future migrations here as (version, function); each runs exactly
# once, inside a transaction, and is recorded in schema_migrations.
MIGRATIONS: list[tuple[int, callable]] = [
    (2, _create_auth_tokens),
    (3, _create_chat_tables),
]


def _ensure_migrations_table(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )


def _applied_versions(conn: Connection) -> set[int]:
    result = conn.execute(text("SELECT version FROM schema_migrations"))
    return {row[0] for row in result}


def _record_version(conn: Connection, version: int) -> None:
    conn.execute(
        text("INSERT INTO schema_migrations (version) VALUES (:v)"),
        {"v": version},
    )


def run_migrations(engine: Engine) -> list[int]:
    """Apply pending migrations. Returns the list of versions applied.

    Safe to call on every startup: it is idempotent.
    """
    _ensure_migrations_table(engine)
    applied_now: list[int] = []

    with engine.begin() as conn:
        applied = _applied_versions(conn)

        if BASELINE_VERSION not in applied:
            # Baseline: create all tables declared on the SQLAlchemy metadata.
            Base.metadata.create_all(engine, checkfirst=True)
            _record_version(conn, BASELINE_VERSION)
            applied_now.append(BASELINE_VERSION)
            logger.info("Applied baseline schema (version %s)", BASELINE_VERSION)

        for version, migration in sorted(MIGRATIONS):
            if version in applied:
                continue
            migration(conn)
            _record_version(conn, version)
            applied_now.append(version)
            logger.info("Applied migration version %s", version)

    return applied_now


def database_status(engine: Engine) -> dict:
    """Return a simple connectivity report for the health endpoint."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        if engine.dialect.name == "postgresql":
            version = conn.execute(text("SELECT version()")).scalar_one()
        else:
            version = conn.execute(text("SELECT sqlite_version()")).scalar_one()
    inspector = inspect(engine)
    return {
        "connected": True,
        "server_version": version,
        "tables": len(inspector.get_table_names()),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
