"""Builds a complete FinEx database from the files of the project, in an EMPTY database.

    $env:FINEX_BUILD_DB_URL = 'postgresql://owner:...@127.0.0.1:5544/finex_dev_test'
    python build_database.py --confirm finex_dev_test --disposable-test

It never creates, empties or drops a database, and it refuses one that holds anything. An
existing database is upgraded with Alembic as before, never with this script.

The order matters, because later migrations take back some of the privileges:
    database/baseline/roles.sql, schema.sql, seed.sql   the state of revision f3ef77c12f2e
    Alembic to e5b9c1f04a37, then database/finex_app_privileges.sql
    Alembic to the head, then database/finex_system_owner.sql

FINEX_BUILD_DB_URL    the owner of the new database, a superuser (row-level security needs it)
FINEX_APP_LOGIN_PASSWORD  optional: a password for finex_app_login. Only its hash is sent.
                      Otherwise set it later with  \\password finex_app_login  in psql.
--disposable-test     classifies the database as one that tests may write to and empty.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import URL

import db_safety
from db_safety import Target, UnsafeDatabase


BACKEND = Path(__file__).resolve().parent
PROJECT = BACKEND.parent
SQL = PROJECT / "database"
VARIABLE = "FINEX_BUILD_DB_URL"
BASELINE = "f3ef77c12f2e"
PRIVILEGES_AFTER = "e5b9c1f04a37"


def _run_file(connection: psycopg.Connection, name: str) -> None:
    print(f"  {name}", flush=True)
    # read_text gives \n on every system; the functions keep the text they are given.
    connection.execute((SQL / name).read_text(encoding="utf-8"))


def alembic(target: Target, *arguments: str) -> None:
    print(f"  alembic {' '.join(arguments)}", flush=True)
    url = URL.create("postgresql+psycopg", target.user, target.password, target.host,
                     target.port, target.database)
    # The environment wins over .env. The migrations use no secret, the settings demand one.
    environment = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False),
                   "SECRET_KEY": "not-used-by-migrations"}
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(PROJECT / "alembic.ini"), *arguments],
        cwd=BACKEND, env=environment, check=True)


def head() -> str:
    return ScriptDirectory.from_config(Config(str(PROJECT / "alembic.ini"))).get_current_head()


def set_login_password(connection: psycopg.Connection, password: str) -> None:
    if len(password) < 16:
        raise UnsafeDatabase("FINEX_APP_LOGIN_PASSWORD needs at least 16 characters")
    hashed = connection.pgconn.encrypt_password(
        password.encode(), b"finex_app_login", b"scram-sha-256").decode()
    connection.execute(sql.SQL("ALTER ROLE finex_app_login PASSWORD {}").format(
        sql.Literal(hashed)))


def validate_constraints(connection: psycopg.Connection) -> None:
    """Migrations add some constraints NOT VALID, for the old rows of an existing database.
    There they were validated by hand; a new database has no old rows."""
    for table, name in connection.execute(
            """SELECT conrelid::regclass::text, conname FROM pg_constraint
               WHERE NOT convalidated AND connamespace = 'public'::regnamespace""").fetchall():
        connection.execute(sql.SQL("ALTER TABLE {} VALIDATE CONSTRAINT {}").format(
            sql.SQL(table), sql.Identifier(name)))
        print(f"  validated {name}", flush=True)


def build(url: str | None, confirmed: str, disposable: bool) -> Target:
    target = (db_safety.check_test_target(url, VARIABLE) if disposable
              else db_safety.parse(url, VARIABLE))
    if confirmed != target.database:
        raise UnsafeDatabase(f"--confirm must be the name of the database, {target.database}")
    if (target.database.lower() in db_safety.SYSTEM_DATABASES
            or db_safety.is_application_database(target)):
        raise UnsafeDatabase(f"{target.database} is protected")

    with target.connect(autocommit=True) as connection:
        if not db_safety.is_empty(connection):
            raise UnsafeDatabase(f"{target.database} is not empty; nothing was changed")
        if not connection.execute(
                "SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()[0]:
            raise UnsafeDatabase(f"{VARIABLE} must name a superuser")
        if disposable:
            db_safety.mark_as_disposable(connection, target)
        with connection.transaction():
            _run_file(connection, "baseline/roles.sql")
            _run_file(connection, "baseline/schema.sql")
            connection.execute("SET LOCAL search_path = public")
            _run_file(connection, "baseline/seed.sql")

    alembic(target, "stamp", BASELINE)
    alembic(target, "upgrade", PRIVILEGES_AFTER)
    with target.connect(autocommit=True) as connection:
        _run_file(connection, "finex_app_privileges.sql")
    alembic(target, "upgrade", "head")
    with target.connect(autocommit=True) as connection:
        _run_file(connection, "finex_system_owner.sql")
        validate_constraints(connection)
        if os.environ.get("FINEX_APP_LOGIN_PASSWORD"):
            set_login_password(connection, os.environ["FINEX_APP_LOGIN_PASSWORD"])
        revisions = [row[0] for row in
                     connection.execute("SELECT version_num FROM public.alembic_version")]
    if revisions != [head()]:
        raise RuntimeError(f"The database is at {revisions}, expected {head()}")
    print(f"Built {target} at {revisions[0]}")
    return target


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--confirm", required=True, metavar="DATABASE",
                        help="the name of the empty database, once more")
    parser.add_argument("--disposable-test", action="store_true")
    arguments = parser.parse_args()
    try:
        build(os.environ.get(VARIABLE), arguments.confirm, arguments.disposable_test)
    except UnsafeDatabase as refusal:
        raise SystemExit(f"Refused: {refusal}")
    except subprocess.CalledProcessError:
        raise SystemExit("A migration failed. The database is incomplete: do not use it.")


if __name__ == "__main__":
    main()
