"""Empties the test database, builds it again and copies rows of a source database into it.

    python setup_test_db_full.py --confirm-reset finex_cashbox_test --copy-personal-data

FINEX_SOURCE_DB_URL is only read. The copy holds real names, documents and password hashes,
so it needs its own option. Without it this does what setup_test_db.py does.
db_safety.py says which databases are refused.
"""

from clone_db import reset_from_command_line
from populate_test_db import populate
from setup_test_db import rebuild


def main() -> None:
    arguments = reset_from_command_line(
        __doc__, copy_personal_data="copy branches, users, customers and cashboxes")
    rebuild()
    if arguments.copy_personal_data:
        populate()
    print("Test database is ready.")


if __name__ == "__main__":
    main()
