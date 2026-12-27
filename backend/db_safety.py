"""Which database a test or a helper script may touch.

A database counts as disposable only when all of this holds:

1. its address is spelled out in the URL, on this computer, with nothing that redirects it;
2. its name has the word "test" between underscores (finex_latest has not) and is neither a
   protected name nor the one that .env or DATABASE_URL gives the application;
3. its server is not the application's server and hosts no protected database;
4. it was classified: build_database.py --disposable-test puts a mark on it, and does so only
   while the database is still empty.

Emptying it (reset_schema) needs two more statements of intent, both naming the database: the
variable FINEX_ALLOW_TEST_DB_RESET and the option --confirm-reset.
"""

import os
import re
from pathlib import Path
from typing import NamedTuple

import psycopg
from psycopg import sql
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


PROJECT_ENV = Path(__file__).resolve().parents[1] / ".env"
APPLICATION_DATABASES = frozenset({"ezz_finex_db", "finex_db"})
SYSTEM_DATABASES = frozenset({"postgres", "template0", "template1"})
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
TEST_NAME = re.compile(r"[a-z0-9]+(_[a-z0-9]+)*")
# libpq obeys these even when the URL says something else.
REDIRECTING_VARIABLES = ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")
RESET_VARIABLE = "FINEX_ALLOW_TEST_DB_RESET"
MARK = "finex: disposable test database"


class UnsafeDatabase(RuntimeError):
    """The database is not one that may be used for this. The text never holds a password."""


class Target(NamedTuple):
    host: str
    port: int
    database: str
    user: str
    password: str | None

    @property
    def address(self) -> tuple[str, int]:
        return ("127.0.0.1" if self.host in LOCAL_HOSTS else self.host.lower(), self.port)

    def __repr__(self) -> str:
        return f"{self.host}:{self.port}/{self.database}"

    __str__ = __repr__

    def connect(self, **options) -> psycopg.Connection:
        redirected = [name for name in REDIRECTING_VARIABLES if os.environ.get(name)]
        if redirected:
            raise UnsafeDatabase(f"Unset {', '.join(redirected)}: they redirect the connection")
        return psycopg.connect(
            host=self.host, port=self.port, dbname=self.database, user=self.user,
            password=self.password, connect_timeout=10, **options)


def parse(url: str | None, variable: str) -> Target:
    """The address in a URL. Anything unusual is refused instead of interpreted."""
    if not url:
        raise UnsafeDatabase(f"{variable} is not set")
    try:
        parsed = make_url(url)
        port = parsed.port or 5432
    except (ArgumentError, ValueError):
        raise UnsafeDatabase(f"{variable} is not a database URL") from None
    if parsed.drivername not in ("postgresql", "postgresql+psycopg"):
        raise UnsafeDatabase(f"{variable} must be a postgresql:// URL")
    if parsed.query:
        raise UnsafeDatabase(f"{variable} must not have options after a question mark")
    if not (parsed.host and parsed.database and parsed.username):
        raise UnsafeDatabase(f"{variable} must name the host, the user and the database")
    return Target(parsed.host, port, parsed.database, parsed.username, parsed.password)


def _application() -> tuple[set[tuple[str, int]], set[str]]:
    """The servers and database names that the application is configured with."""
    addresses, names = set(), set(APPLICATION_DATABASES)
    for values in (dotenv_values(PROJECT_ENV) if PROJECT_ENV.exists() else {}, os.environ):
        if values.get("POSTGRES_DB"):
            names.add(values["POSTGRES_DB"].lower())
        if values.get("DATABASE_URL"):
            try:
                target = parse(values["DATABASE_URL"].split("?")[0], "DATABASE_URL")
            except UnsafeDatabase:
                raise UnsafeDatabase(
                    "DATABASE_URL cannot be read, so it is unknown what to protect") from None
            addresses.add(target.address)
            names.add(target.database.lower())
    return addresses, names


def is_application_database(target: Target) -> bool:
    addresses, names = _application()
    return target.address in addresses and target.database.lower() in names


def is_protected_name(database: str) -> bool:
    return database.lower() in _application()[1] | SYSTEM_DATABASES


def check_test_target(url: str | None, variable: str = "FINEX_TEST_DB_URL") -> Target:
    """Conditions 1 to 3, as far as the URL shows them. Opens no connection."""
    target = parse(url, variable)
    name = target.database
    addresses, _ = _application()
    if target.host not in LOCAL_HOSTS:
        raise UnsafeDatabase(f"{variable}: a test database must be on this computer")
    if is_protected_name(name):
        raise UnsafeDatabase(f"{variable} names a protected database: {name}")
    if not TEST_NAME.fullmatch(name) or "test" not in name.split("_"):
        raise UnsafeDatabase(f'{variable}: {name} is not a test database; expected "_test"')
    if target.address in addresses:
        raise UnsafeDatabase(f"{variable} names the server of the application")
    return target


def _check_server(connection: psycopg.Connection, target: Target) -> None:
    connected = connection.execute("SELECT current_database()").fetchone()[0]
    if connected != target.database:
        raise UnsafeDatabase(f"Connected to {connected} instead of {target.database}")
    hosted = {row[0] for row in connection.execute("SELECT datname FROM pg_database")}
    protected = {name for name in hosted if name.lower() in _application()[1]}
    if protected:
        raise UnsafeDatabase(f"This server hosts a protected database: {sorted(protected)}")


def is_marked(connection: psycopg.Connection) -> bool:
    return connection.execute(
        """SELECT shobj_description(oid, 'pg_database') = %s
           FROM pg_database WHERE datname = current_database()""", (MARK,)
    ).fetchone()[0] is True


def is_empty(connection: psycopg.Connection) -> bool:
    """No table, view, sequence, function, type or schema of anybody."""
    return connection.execute(
        """SELECT NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = relnamespace
                              WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
              AND NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = pronamespace
                              WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
              AND NOT EXISTS (SELECT 1 FROM pg_namespace
                              WHERE nspname !~ '^pg_'
                                AND nspname NOT IN ('information_schema', 'public'))"""
    ).fetchone()[0]


def connect_test_database(url: str | None, variable: str = "FINEX_TEST_DB_URL",
                          **options) -> psycopg.Connection:
    """A connection to a database that meets all four conditions."""
    target = check_test_target(url, variable)
    connection = target.connect(**options)
    try:
        _check_server(connection, target)
        if not is_marked(connection):
            raise UnsafeDatabase(
                f"{target.database} is not classified as disposable. Build it with "
                "build_database.py --disposable-test")
    except BaseException:
        connection.close()
        raise
    return connection


def mark_as_disposable(connection: psycopg.Connection, target: Target) -> None:
    """Only an empty test database can be classified, so none with data ever is by mistake."""
    _check_server(connection, target)
    if not is_empty(connection):
        raise UnsafeDatabase(f"{target.database} is not empty and cannot be classified")
    connection.execute(sql.SQL("COMMENT ON DATABASE {} IS {}").format(
        sql.Identifier(target.database), sql.Literal(MARK)))


def reset_schema(url: str | None, confirmed: str | None,
                 variable: str = "FINEX_TEST_DB_URL") -> Target:
    """Empties a disposable test database. Every check comes before the first change."""
    target = check_test_target(url, variable)
    for given, what in ((os.environ.get(RESET_VARIABLE), RESET_VARIABLE),
                        (confirmed, "--confirm-reset")):
        if given != target.database:
            raise UnsafeDatabase(f"Nothing was deleted: {what} must be {target.database}")
    with connect_test_database(url, variable) as connection:
        connection.execute("DROP SCHEMA IF EXISTS finex_private CASCADE")
        connection.execute("DROP SCHEMA public CASCADE")
        connection.execute("CREATE SCHEMA public AUTHORIZATION pg_database_owner")
        connection.execute("GRANT USAGE ON SCHEMA public TO PUBLIC")
    return target
