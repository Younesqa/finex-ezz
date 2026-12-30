"""Empties the test database and builds it again, up to the newest migration.

    $env:FINEX_TEST_DB_URL = 'postgresql://owner:...@127.0.0.1:5544/finex_cashbox_test'
    $env:FINEX_ALLOW_TEST_DB_RESET = 'finex_cashbox_test'
    python setup_test_db.py --confirm-reset finex_cashbox_test

db_safety.py says which databases are refused.
"""

import os

import build_database
from clone_db import reset_from_command_line


def rebuild() -> None:
    url = os.environ["FINEX_TEST_DB_URL"]
    build_database.build(url, build_database.db_safety.check_test_target(url).database, True)


def main() -> None:
    reset_from_command_line(__doc__)
    rebuild()


if __name__ == "__main__":
    main()
