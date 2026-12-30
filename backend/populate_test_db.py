"""Copies branches, users, customers and cashboxes of a source database into the test database.

    python populate_test_db.py --copy-personal-data

FINEX_SOURCE_DB_URL is only read, FINEX_TEST_DB_URL is written. The rows are real names,
documents and password hashes: that is what the option acknowledges. db_safety.py says which
databases are refused.
"""

import argparse
import os

from psycopg import sql

import db_safety
from clone_db import source_connection


# Table and key. Currencies and accounts are not here: every built database has them.
TABLES = {"branches": "branch_id", "users": "user_id", "customers": "customer_id",
          "beneficiaries": "beneficiary_id", "cashboxes": "cashbox_id"}


def populate() -> None:
    """All rows or none. Rows that are already there stay as they are."""
    with (db_safety.connect_test_database(os.environ.get("FINEX_TEST_DB_URL")) as target,
          source_connection() as source):
        currencies = "SELECT currency_id, currency_code FROM public.currencies ORDER BY 1"
        if source.execute(currencies).fetchall() != target.execute(currencies).fetchall():
            raise SystemExit("The currencies of the two databases have different numbers")
        # The rows are copied as they are: no trigger, no order of foreign keys.
        target.execute("SET LOCAL session_replication_role = replica")
        for table, key in TABLES.items():
            name = sql.Identifier("public", table)
            rows = source.execute(sql.SQL("SELECT * FROM {}").format(name))
            columns = [column.name for column in rows.description]
            with target.cursor() as cursor:
                cursor.executemany(
                    sql.SQL("INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE VALUES ({})"
                            " ON CONFLICT DO NOTHING").format(
                        name, sql.SQL(", ").join(map(sql.Identifier, columns)),
                        sql.SQL(", ").join([sql.Placeholder()] * len(columns))),
                    rows.fetchall())
                print(f"Copied {max(cursor.rowcount, 0)} rows to {table}")
            # The next new row must not get the number of a copied one.
            target.execute(sql.SQL(
                "SELECT setval(pg_get_serial_sequence({}, {}), max({})) FROM {}").format(
                    sql.Literal(f"public.{table}"), sql.Literal(key), sql.Identifier(key), name))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--copy-personal-data", action="store_true", required=True)
    parser.parse_args()
    try:
        populate()
    except db_safety.UnsafeDatabase as refusal:
        raise SystemExit(f"Refused: {refusal}")


if __name__ == "__main__":
    main()
