"""Seed restaurants and dishes from the challenge dataset.

Idempotent: safe to run repeatedly; existing rows are updated, never
duplicated. Creates the schema first if it does not exist.

Usage, from the backend directory::

    python -m scripts.seed_db
"""

import sys

from app.core.db import engine, session_scope
from app.core.config import settings
from app.core.migrations import run_migrations
from app.services.seed import SeedError, seed_reference_data


def main() -> int:
    run_migrations(engine)
    try:
        with session_scope() as session:
            result = seed_reference_data(session, settings.resource_dir)
    except SeedError as exc:
        print(f"Seeding failed: {exc}", file=sys.stderr)
        return 1

    print("Seeding complete.")
    for key, value in result.to_dict().items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
