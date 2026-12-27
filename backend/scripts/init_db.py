"""Create the database schema (baseline + pending migrations).

Usage, from the backend directory::

    python -m scripts.init_db
"""

from app.core.db import engine
from app.core.migrations import run_migrations


def main() -> None:
    applied = run_migrations(engine)
    if applied:
        print(f"Applied schema versions: {applied}")
    else:
        print("Schema is already up to date.")


if __name__ == "__main__":
    main()
