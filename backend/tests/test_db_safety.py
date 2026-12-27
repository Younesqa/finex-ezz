"""The guard of the scripts that empty a database. No test here opens a connection: a fake
one records what would have been sent."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import build_database
import db_safety
from db_safety import MARK, RESET_VARIABLE, UnsafeDatabase


BACKEND = Path(__file__).resolve().parents[1]
GOOD = "postgresql://owner:hidden-pw@127.0.0.1:5999/finex_cashbox_test"
RESET_SCRIPTS = ("clone_db.py", "setup_test_db.py", "setup_test_db_full.py")


class FakeConnection:
    """Answers the questions of the guard and keeps every statement."""

    def __init__(self, database="finex_cashbox_test", hosted=(), mark=MARK, empty=True):
        self.database, self.mark, self.empty = database, mark, empty
        self.hosted = {database, "postgres", *hosted}
        self.changes = []
        self.closed = False

    def execute(self, statement, parameters=None):
        text = statement if isinstance(statement, str) else statement.as_string(None)
        rows = None
        if "current_database()" in text and "shobj" not in text:
            rows = [(self.database,)]
        elif "SELECT datname" in text:
            rows = [(name,) for name in self.hosted]
        elif "shobj_description" in text:
            rows = [(self.mark == parameters[0] if self.mark else None,)]
        elif "NOT EXISTS" in text:
            rows = [(self.empty,)]
        elif "rolsuper" in text:
            rows = [(True,)]
        else:
            self.changes.append(text)

        class Result(list):
            def fetchone(self):
                return self[0]
        return Result(rows or [])

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


@pytest.fixture(autouse=True)
def settings(monkeypatch, tmp_path):
    """A development computer: .env names ezz_finex_db on port 5433."""
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql+psycopg://api:x@localhost:5433/ezz_finex_db\n"
                   "POSTGRES_DB=ezz_finex_db\n", encoding="utf-8")
    monkeypatch.setattr(db_safety, "PROJECT_ENV", env)
    for name in ("DATABASE_URL", "POSTGRES_DB", RESET_VARIABLE, *db_safety.REDIRECTING_VARIABLES):
        monkeypatch.delenv(name, raising=False)
    return env


@pytest.fixture
def server(monkeypatch):
    """Replaces the connection. The tests change its answers."""
    fake = FakeConnection()
    monkeypatch.setattr(db_safety.psycopg, "connect", lambda **_: fake)
    return fake


def _url(database="finex_cashbox_test", host="127.0.0.1", port=5999, more=""):
    return f"postgresql://owner:hidden-pw@{host}:{port}/{database}{more}"


@pytest.mark.parametrize("url", [
    None, "", "not a url", "sqlite:///finex_test.db", "mysql://u:p@127.0.0.1/finex_test",
    "postgresql:///finex_test", "postgresql://127.0.0.1/finex_test",
    "postgresql://u:hidden-pw@127.0.0.1/",
    "postgresql://u:hidden-pw@127.0.0.1:port/finex_test",
    _url("ezz_finex_db"), _url("EZZ_FINEX_DB"), _url("finex_db"), _url("postgres"),
    _url("template1"), _url("finex_production"), _url("finex_latest"), _url("contest"),
    _url("finex-test"), _url("Finex_Test"),
    _url(host="db.example.com"), _url(host="10.0.0.5"), _url(host="0.0.0.0"),
    _url(port=5433), _url(host="localhost", port=5433), _url(host="[::1]", port=5433),
    _url(more="?host=db.example.com"), _url(more="?hostaddr=10.0.0.5"),
    _url(more="?service=production"), _url(more="?dbname=ezz_finex_db"),
])
def test_unexpected_or_protected_urls_are_refused(url):
    with pytest.raises(UnsafeDatabase) as refusal:
        db_safety.check_test_target(url)
    assert "hidden-pw" not in str(refusal.value)


def test_a_local_test_database_is_accepted():
    assert db_safety.check_test_target(GOOD).database == "finex_cashbox_test"
    assert "hidden-pw" not in repr(db_safety.check_test_target(GOOD))


def test_a_name_with_test_is_refused_when_the_application_uses_it(settings, monkeypatch):
    settings.write_text("POSTGRES_DB=finex_cashbox_test\n", encoding="utf-8")
    with pytest.raises(UnsafeDatabase, match="protected"):
        db_safety.check_test_target(GOOD)
    settings.unlink()
    monkeypatch.setenv("DATABASE_URL", _url(port=6000))
    with pytest.raises(UnsafeDatabase, match="protected"):
        db_safety.check_test_target(GOOD)


def test_an_unreadable_application_url_refuses_everything(settings):
    settings.write_text("DATABASE_URL=what is this\n", encoding="utf-8")
    with pytest.raises(UnsafeDatabase, match="unknown what to protect"):
        db_safety.check_test_target(GOOD)


@pytest.mark.parametrize("name", db_safety.REDIRECTING_VARIABLES)
def test_libpq_variables_cannot_redirect_the_connection(monkeypatch, server, name):
    monkeypatch.setenv(name, "x")
    with pytest.raises(UnsafeDatabase, match=name):
        db_safety.connect_test_database(GOOD)


@pytest.mark.parametrize("variable, option", [
    (None, None), ("finex_cashbox_test", None), (None, "finex_cashbox_test"),
    ("yes", "finex_cashbox_test"), ("finex_cashbox_test", "yes"),
    ("finex_other_test", "finex_other_test"),
])
def test_a_reset_needs_both_confirmations(monkeypatch, server, variable, option):
    if variable:
        monkeypatch.setenv(RESET_VARIABLE, variable)
    with pytest.raises(UnsafeDatabase, match="Nothing was deleted"):
        db_safety.reset_schema(GOOD, option)
    assert server.changes == []


@pytest.mark.parametrize("answers, reason", [
    ({"mark": None}, "not classified"),
    ({"mark": "some other comment"}, "not classified"),
    ({"database": "ezz_finex_db"}, "Connected to"),
    ({"hosted": {"finex_cashbox_test", "ezz_finex_db"}}, "hosts a protected database"),
])
def test_what_the_server_says_can_still_refuse_a_reset(monkeypatch, server, answers, reason):
    vars(server).update(answers)
    monkeypatch.setenv(RESET_VARIABLE, "finex_cashbox_test")
    with pytest.raises(UnsafeDatabase, match=reason):
        db_safety.reset_schema(GOOD, "finex_cashbox_test")
    assert server.changes == [] and server.closed


def test_a_classified_and_confirmed_test_database_is_emptied(monkeypatch, server):
    monkeypatch.setenv(RESET_VARIABLE, "finex_cashbox_test")
    db_safety.reset_schema(GOOD, "finex_cashbox_test")
    assert "DROP SCHEMA public CASCADE" in server.changes


def test_only_an_empty_database_can_be_classified(server):
    server.empty = False
    with pytest.raises(UnsafeDatabase, match="not empty"):
        db_safety.mark_as_disposable(server, db_safety.check_test_target(GOOD))
    assert server.changes == []


@pytest.mark.parametrize("url, confirmed, disposable, reason", [
    (_url("finex_new"), "finex_other", False, "--confirm"),
    (_url("postgres"), "postgres", False, "protected"),
    (_url("ezz_finex_db", port=5433), "ezz_finex_db", False, "protected"),
    (_url("finex_new"), "finex_new", True, "not a test database"),
    (_url("finex_new"), "finex_new", False, "not empty"),
    (GOOD, "finex_cashbox_test", True, "not empty"),
])
def test_the_builder_refuses(monkeypatch, server, url, confirmed, disposable, reason):
    server.empty = False
    monkeypatch.setattr(build_database.subprocess, "run", lambda *_, **__: pytest.fail("ran"))
    with pytest.raises(UnsafeDatabase, match=reason):
        build_database.build(url, confirmed, disposable)
    assert server.changes == []


@pytest.mark.parametrize("script", RESET_SCRIPTS)
@pytest.mark.parametrize("database, port", [
    ("ezz_finex_db", 5433), ("ezz_finex_db", 1), ("finex_production", 1), ("finex_latest", 1),
    (None, 1),
])
def test_the_scripts_refuse_protected_databases(script, database, port):
    """The real scripts, fully confirmed. Port 1 answers nobody, should a check be missing."""
    environment = {**os.environ, "FINEX_SOURCE_DB_URL": _url("ezz_finex_db", port=1),
                   "DATABASE_URL": _url("ezz_finex_db", port=5433)}
    environment.pop("FINEX_TEST_DB_URL", None)
    if database:
        environment |= {"FINEX_TEST_DB_URL": _url(database, port=port), RESET_VARIABLE: database}
    done = subprocess.run(
        [sys.executable, str(BACKEND / script), "--confirm-reset", database or "x"],
        cwd=BACKEND, env=environment, capture_output=True, text=True, timeout=60)
    assert done.returncode != 0
    assert "Refused: " in done.stderr
    assert "hidden-pw" not in done.stdout + done.stderr


def test_nothing_else_drops_a_schema():
    holders = {path.name for path in BACKEND.glob("*.py")
               if "DROP SCHEMA" in path.read_text(encoding="utf-8")}
    assert holders == {"db_safety.py"}
