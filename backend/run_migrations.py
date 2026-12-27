"""Upgrades the test database to the newest migration.

    python run_migrations.py

FINEX_TEST_DB_URL comes from the environment, never from this file. A new database is built
with build_database.py. db_safety.py says which databases are refused.
"""

import os
import subprocess

import build_database
import db_safety


def main() -> None:
    url = os.environ.get("FINEX_TEST_DB_URL")
    try:
        db_safety.connect_test_database(url).close()
        build_database.alembic(db_safety.check_test_target(url), "upgrade", "head")
    except db_safety.UnsafeDatabase as refusal:
        raise SystemExit(f"Refused: {refusal}")
    except subprocess.CalledProcessError:
        raise SystemExit("The migration failed.")
    print("Alembic upgrade successful!")


if __name__ == "__main__":
    main()
