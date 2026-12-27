"""PostgreSQL-only auth locking tests, run with real concurrent transactions.

They need an empty database whose name starts with ``finex_auth_test_``:

* FINEX_AUTH_TEST_DATABASE_URL may name one explicitly (an existing, empty,
  disposable database); its ORM tables are created and dropped again.
* Otherwise, when FINEX_TEST_DB_URL names the project's isolated test server,
  a fresh ``finex_auth_test_<random>`` database is created on that server for
  this run and dropped afterwards. The server is refused if it hosts the
  database configured in the project's .env, or is the server that .env
  points the application at.

Without either variable the tests are skipped. They never use DATABASE_URL or
run Alembic migrations.
"""

import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import app.models  # noqa: F401
from dotenv import dotenv_values
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.db_retry import run_with_deadlock_retry
from app.core.tokens import (
    RefreshTokenReuseError,
    create_auth_session,
    create_refresh_token,
    rotate_refresh_token,
)
from app.db.base import Base
from app.models.auth_session import AuthSession
from app.models.branch import Branch
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.services.token_service import revoke_refresh_token


EXPLICIT_DATABASE_URL = os.environ.get("FINEX_AUTH_TEST_DATABASE_URL")
TEST_SERVER_URL = os.environ.get("FINEX_TEST_DB_URL")
DATABASE_PREFIX = "finex_auth_test_"
PROJECT_ENV = Path(__file__).resolve().parents[2] / ".env"


def _configured_application_database():
    """(host, port, database names) of the database the project's .env names."""
    values = dotenv_values(PROJECT_ENV) if PROJECT_ENV.exists() else {}
    names = {values.get("POSTGRES_DB")}
    address = None
    if values.get("DATABASE_URL"):
        url = make_url(values["DATABASE_URL"])
        names.add(url.database)
        host = "127.0.0.1" if url.host in (None, "localhost") else url.host
        address = (host, url.port or 5432)
    return address, {name for name in names if name}


def _create_isolated_database():
    """Creates an empty finex_auth_test_<random> database on the isolated test
    server and returns (its URL, a function that drops it)."""
    server = make_url(TEST_SERVER_URL)
    if server.get_backend_name() != "postgresql":
        raise RuntimeError("FINEX_TEST_DB_URL must use the PostgreSQL backend")
    if "test" not in (server.database or "").lower():
        raise RuntimeError("FINEX_TEST_DB_URL must name a test database")

    configured_address, configured_names = _configured_application_database()
    host = "127.0.0.1" if server.host in (None, "localhost") else server.host
    if (host, server.port or 5432) == configured_address:
        raise RuntimeError(
            "Refusing to create databases on the server configured in .env"
        )

    name = f"{DATABASE_PREFIX}{uuid4().hex[:12]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            hosted = set(conn.scalars(text("SELECT datname FROM pg_database")))
            if hosted & configured_names:
                raise RuntimeError(
                    "Refusing to use a server that hosts the application database "
                    f"{sorted(hosted & configured_names)}"
                )
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        admin.dispose()

    def drop():
        # Only the database created above, by its exact generated name.
        assert name.startswith(DATABASE_PREFIX) and len(name) == len(DATABASE_PREFIX) + 12
        admin = create_engine(server, isolation_level="AUTOCOMMIT")
        try:
            with admin.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        finally:
            admin.dispose()

    return server.set(database=name).render_as_string(hide_password=False), drop


@unittest.skipUnless(
    EXPLICIT_DATABASE_URL or TEST_SERVER_URL,
    "requires FINEX_AUTH_TEST_DATABASE_URL or the isolated FINEX_TEST_DB_URL server",
)
class AuthSessionConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drop_database = None
        if EXPLICIT_DATABASE_URL:
            database_url = EXPLICIT_DATABASE_URL
        else:
            database_url, cls.drop_database = _create_isolated_database()
        try:
            cls._connect(database_url)
        except BaseException:
            if cls.drop_database:
                cls.drop_database()
            raise

    @classmethod
    def _connect(cls, database_url):
        url = make_url(database_url)
        if url.get_backend_name() != "postgresql":
            raise RuntimeError(
                "FINEX_AUTH_TEST_DATABASE_URL must use the PostgreSQL backend"
            )
        if not url.database or not url.database.startswith(DATABASE_PREFIX):
            raise RuntimeError(
                "FINEX_AUTH_TEST_DATABASE_URL database name must start with finex_auth_test_"
            )

        cls.engine = create_engine(database_url, pool_size=5, max_overflow=5)
        existing_tables = inspect(cls.engine).get_table_names()
        if existing_tables:
            cls.engine.dispose()
            raise RuntimeError(
                "Auth concurrency tests require an empty disposable database"
            )

        Base.metadata.create_all(cls.engine)
        # ORM tables only: this database has no rules to prove an actor to. With them the
        # same races are tested in test_session_security_postgres.py.
        for module in ("app.core.tokens", "app.services.token_service"):
            no_proof = patch(f"{module}.act_as")
            no_proof.start()
            cls.addClassCleanup(no_proof.stop)
        cls.SessionLocal = sessionmaker(bind=cls.engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls):
        try:
            if hasattr(cls, "engine"):
                Base.metadata.drop_all(cls.engine)
                cls.engine.dispose()
        finally:
            if cls.drop_database:
                cls.drop_database()

    def make_session_and_token(self):
        with self.SessionLocal() as db:
            branch = Branch(
                branch_name="Auth test branch",
                location="Test address",
                phone="000000",
            )
            db.add(branch)
            db.flush()
            user = User(
                branch_id=branch.branch_id,
                full_name="Concurrency Test User",
                username=f"concurrent-{uuid4().hex}",
                password_hash="test-hash",
                role="employee",
                is_active=True,
            )
            db.add(user)
            db.flush()
            session = create_auth_session(db, user)
            raw = create_refresh_token(db, user, session.session_id)
            db.commit()
            return user.user_id, session.session_id, raw

    def run_pair(self, first_operation, second_operation):
        barrier = threading.Barrier(2)

        def run(operation):
            with self.SessionLocal() as db:
                barrier.wait(timeout=10)

                def transaction():
                    result = operation(db)
                    db.commit()
                    return result

                try:
                    return run_with_deadlock_retry(db, transaction)
                except (ValueError, RefreshTokenReuseError) as error:
                    db.rollback()
                    return type(error).__name__

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(run, first_operation)
            second = pool.submit(run, second_operation)
            return first.result(timeout=30), second.result(timeout=30)

    def test_concurrent_refresh_and_logout_leave_session_revoked(self):
        _user_id, session_id, raw = self.make_session_and_token()

        def refresh(db):
            _user, _new_token, _session_id = rotate_refresh_token(db, raw)
            return "refreshed"

        def logout(db):
            revoke_refresh_token(db, raw)
            return "logged_out"

        results = self.run_pair(refresh, logout)
        self.assertIn("logged_out", results)
        with self.SessionLocal() as db:
            session = db.get(AuthSession, session_id)
            self.assertIsNotNone(session.revoked_at)
            self.assertTrue(
                all(token.revoked_at is not None for token in db.scalars(
                    select(RefreshToken).where(RefreshToken.session_id == session_id)
                ))
            )

    def test_concurrent_reuse_detection_and_current_refresh_revoke_session(self):
        _user_id, session_id, old_raw = self.make_session_and_token()
        with self.SessionLocal() as db:
            _user, current_raw, _sid = rotate_refresh_token(db, old_raw)
            db.commit()

        def replay_old(db):
            try:
                rotate_refresh_token(db, old_raw)
            except RefreshTokenReuseError:
                db.commit()
                return "reuse_detected"

        def refresh_current(db):
            rotate_refresh_token(db, current_raw)
            return "refreshed"

        results = self.run_pair(replay_old, refresh_current)
        self.assertIn("reuse_detected", results)
        with self.SessionLocal() as db:
            session = db.get(AuthSession, session_id)
            self.assertIsNotNone(session.revoked_at)
            self.assertTrue(
                all(token.revoked_at is not None for token in db.scalars(
                    select(RefreshToken).where(RefreshToken.session_id == session_id)
                ))
            )



def _auth_test_databases():
    admin = create_engine(make_url(TEST_SERVER_URL))
    try:
        with admin.connect() as conn:
            return set(conn.scalars(text(
                "SELECT datname FROM pg_database WHERE datname LIKE 'finex\\_auth\\_test\\_%'"
            )))
    finally:
        admin.dispose()


@unittest.skipUnless(TEST_SERVER_URL, "requires the isolated FINEX_TEST_DB_URL server")
class IsolatedDatabaseGuardTests(unittest.TestCase):
    def setUp(self):
        self.original = _configured_application_database
        self.before = _auth_test_databases()

    def tearDown(self):
        globals()["_configured_application_database"] = self.original
        self.assertEqual(_auth_test_databases(), self.before, "a database was left behind")

    def test_refuses_the_server_configured_in_env(self):
        server = make_url(TEST_SERVER_URL)
        host = "127.0.0.1" if server.host in (None, "localhost") else server.host
        globals()["_configured_application_database"] = lambda: (
            (host, server.port or 5432), {"ezz_finex_db"}
        )
        with self.assertRaisesRegex(RuntimeError, "server configured in .env"):
            _create_isolated_database()

    def test_refuses_a_server_hosting_the_application_database(self):
        globals()["_configured_application_database"] = lambda: (
            ("192.0.2.1", 5432), {make_url(TEST_SERVER_URL).database}
        )
        with self.assertRaisesRegex(RuntimeError, "hosts the application database"):
            _create_isolated_database()

    def test_the_application_database_is_read_from_env(self):
        # A file of its own: .env exists on a development computer only. That the real one
        # points elsewhere is checked by conftest.py before any test.
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder) / ".env"
            env.write_text(
                "DATABASE_URL=postgresql+psycopg://api:x@localhost:5433/ezz_finex_db\n"
                "POSTGRES_DB=ezz_other_db\n", encoding="utf-8")
            with patch.dict(globals(), PROJECT_ENV=env):
                self.assertEqual(
                    self.original(),
                    (("127.0.0.1", 5433), {"ezz_finex_db", "ezz_other_db"}))

    def test_created_database_is_named_for_auth_tests_and_dropped(self):
        url, drop = _create_isolated_database()
        name = make_url(url).database
        try:
            self.assertRegex(name, r"^finex_auth_test_[0-9a-f]{12}$")
            self.assertIn(name, _auth_test_databases())
        finally:
            drop()
        self.assertNotIn(name, _auth_test_databases())


if __name__ == "__main__":
    unittest.main()
