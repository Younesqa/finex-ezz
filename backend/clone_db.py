"""Empties the test database and lists the tables of the source database.

    python clone_db.py --confirm-reset finex_cashbox_test

Connection strings come from the environment, never from this file: FINEX_SOURCE_DB_URL (only
read), FINEX_TEST_DB_URL, and FINEX_ALLOW_TEST_DB_RESET with the name of the test database.
db_safety.py says which databases are refused.
"""

import argparse
import os

import db_safety


def source_connection():
    """Read-only, whatever the account may do."""
    connection = db_safety.parse(
        os.environ.get("FINEX_SOURCE_DB_URL"), "FINEX_SOURCE_DB_URL").connect()
    connection.read_only = True
    return connection


def reset_from_command_line(description: str, **flags: str) -> argparse.Namespace:
    """Asks for the confirmation, then empties the test database."""
    parser = argparse.ArgumentParser(
        description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--confirm-reset", metavar="DATABASE",
                        help="the name of the test database that will be emptied")
    for flag, text in flags.items():
        parser.add_argument(f"--{flag.replace('_', '-')}", action="store_true", help=text)
    arguments = parser.parse_args()
    try:
        target = db_safety.reset_schema(
            os.environ.get("FINEX_TEST_DB_URL"), arguments.confirm_reset)
    except db_safety.UnsafeDatabase as refusal:
        raise SystemExit(f"Refused: {refusal}")
    print(f"Schema reset on {target}.")
    return arguments


def main() -> None:
    reset_from_command_line(__doc__)
    with source_connection() as source:
        tables = source.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema = 'public' AND table_type = 'BASE TABLE'""").fetchall()
    print("Found tables:", len(tables))


if __name__ == "__main__":
    main()
